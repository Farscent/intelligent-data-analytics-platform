"""The only operations the execution engine accepts."""

from typing import Annotated, Literal

import duckdb
import numpy as np
import pandas as pd
from pydantic import BaseModel, ConfigDict, Field, model_validator

from .data import DataError, MAX_COLUMNS, headers, kind, outlier_bounds, outlier_mask, records

ColumnName = Annotated[str, Field(min_length=1, max_length=120)]
Aggregation = Literal["sum", "mean", "min", "max", "count"]


class Operation(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    action: Literal["deduplicate", "drop_columns", "drop_missing", "fill_missing",
                    "outliers", "scale", "encode", "group_summary", "missing_report", "profile_report"]
    columns: list[ColumnName] = Field(default_factory=list, max_length=MAX_COLUMNS)
    method: str | None = Field(default=None, max_length=24)
    group_by: ColumnName | None = None

    @model_validator(mode="after")
    def check_shape(self):
        methods = {
            "fill_missing": {"mean", "median", "mode"},
            "outliers": {"iqr_drop", "iqr_clip", "zscore_drop", "zscore_clip"},
            "scale": {"standard", "minmax"},
            "encode": {"onehot", "label"},
            "group_summary": {"mean", "sum", "min", "max", "count"},
        }
        requires = methods.get(self.action, {None})
        if self.method not in requires:
            raise ValueError(f"Invalid method for {self.action}.")
        if self.action in {"deduplicate", "missing_report", "profile_report"}:
            if self.columns:
                raise ValueError("This operation uses the entire dataset.")
        elif not self.columns or len(set(self.columns)) != len(self.columns):
            raise ValueError("Select one or more distinct columns.")
        if self.action == "group_summary":
            if len(self.columns) != 1 or not self.group_by or self.group_by in self.columns:
                raise ValueError("Choose one metric and a different grouping column.")
        elif self.group_by is not None:
            raise ValueError("Grouping is available for group summaries.")
        return self

    @property
    def reads_only(self):
        return self.action in {"group_summary", "missing_report", "profile_report"}


class PlanBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    operations: list[Operation] = Field(min_length=1, max_length=12)

    @model_validator(mode="after")
    def check_mode(self):
        if any(op.reads_only for op in self.operations) and len(self.operations) != 1:
            raise ValueError("A read-only plan contains exactly one operation.")
        return self


class Definition(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    label: str = Field(min_length=1, max_length=80)
    meaning: str = Field(min_length=1, max_length=500)
    unit: str = Field(default="", max_length=40)
    aggregations: set[Aggregation] = Field(default_factory=set)
    confirmed: Literal[True]


def validate_columns(frame, op):
    for column in [*op.columns, *([op.group_by] if op.group_by else [])]:
        if column not in frame:
            raise DataError(f"Column {column!r} does not exist in this version.")


def require_numeric(series):
    if kind(series) not in {"Integer", "Float"}:
        raise DataError(f"{series.name!r} must be numeric.")


def transform(source, operations):
    frame = source.copy(deep=True)
    for op in operations:
        validate_columns(frame, op)
        if op.action == "deduplicate":
            frame = frame.drop_duplicates()
        elif op.action == "drop_columns":
            if len(op.columns) == len(frame.columns):
                raise DataError("Keep at least one column.")
            frame = frame.drop(columns=op.columns)
        elif op.action == "drop_missing":
            frame = frame.dropna(subset=op.columns)
        elif op.action == "encode":
            frame = encode(frame, op)
        elif op.action in {"fill_missing", "scale", "outliers"}:
            for column in op.columns:
                frame = transform_column(frame, column, op)
        else:
            raise DataError("A read-only operation cannot transform a dataset.")
    return frame.reset_index(drop=True)


def transform_column(frame, column, op):
    series = frame[column]
    observed = series.dropna()
    if op.action == "fill_missing":
        if op.method != "mode":
            require_numeric(series)
        if not series.isna().any():
            return frame
        if observed.empty:
            raise DataError(f"{column!r} has no observed values to impute from.")
        if op.method == "mode":
            frame[column] = series.fillna(observed.mode().iloc[0])
        else:
            value = observed.mean() if op.method == "mean" else observed.median()
            frame[column] = series.astype("Float64").fillna(value)
        return frame
    require_numeric(series)
    if op.action == "scale":
        if observed.empty:
            raise DataError(f"{column!r} has no observed values to scale.")
        values = series.astype("Float64")
        if op.method == "standard":
            center, spread = values.mean(), values.std(ddof=0)
        else:
            center, spread = values.min(), values.max() - values.min()
        frame[column] = (values - center) / (spread or 1)
        return frame
    method, treatment = op.method.split("_")
    bounds = outlier_bounds(series, method)
    if bounds is None:
        return frame
    mask = outlier_mask(series, bounds)
    if treatment == "drop":
        return frame.loc[~mask].copy()
    frame[column] = series.astype("Float64").clip(*bounds)
    return frame


def encode(frame, op):
    for column in op.columns:
        series = frame[column]
        if kind(series) not in {"Category", "Text", "Boolean"}:
            raise DataError(f"{column!r} must contain labels or booleans.")
        categories = sorted(series.dropna().unique().tolist())
        if op.method == "label":
            frame[column] = series.map({value: i for i, value in enumerate(categories)}).astype("Int64")
            continue
        if not categories:
            raise DataError(f"{column!r} has no labels to encode.")
        if len(frame.columns) - 1 + len(categories) > MAX_COLUMNS:
            raise DataError(f"One-hot encoding would exceed {MAX_COLUMNS} columns.")
        names = [f"{column} = {value}" for value in categories]
        generated = {name: series.eq(value).astype("Int64").mask(series.isna())
                     for name, value in zip(names, categories)}
        kept = frame.drop(columns=column)
        headers([*kept.columns, *generated])
        frame = kept.assign(**generated)
    return frame


def validate_analysis(frame, op, definitions):
    validate_columns(frame, op)
    if op.action != "group_summary":
        return
    metric = op.columns[0]
    definition = definitions.get(metric)
    if not definition or op.method not in definition["aggregations"]:
        raise DataError(f"Confirm a definition allowing {op.method} for {metric!r} in Settings.")
    if op.group_by not in definitions:
        raise DataError(f"Confirm the grouping column {op.group_by!r} in Settings.")
    if op.method != "count":
        require_numeric(frame[metric])
    if frame[op.group_by].nunique() > 100:
        raise DataError("Choose a grouping column with at most 100 distinct values.")


def analyze(frame, op, metadata, definitions):
    validate_analysis(frame, op, definitions)
    if op.action == "missing_report":
        return {"kind": op.action, "rows": [
            {key: column[key] for key in ("name", "missing", "missing_pct")}
            for column in metadata["columns"]]}
    if op.action == "profile_report":
        return {"kind": op.action, "rows": [{key: metadata[key] for key in ("rows", "width", "missing", "duplicates", "score")}]}
    metric = op.columns[0]
    definition = definitions[metric]
    inputs = frame[[op.group_by, metric]].copy()
    inputs.columns = ["category", "metric"]
    function = {"mean": "avg", "sum": "sum", "count": "count", "min": "min", "max": "max"}[op.method]
    with duckdb.connect(config={"threads": "1", "enable_external_access": "false"}) as connection:
        connection.register("dataset_input", inputs)
        result = connection.execute(
            f"SELECT category, {function}(metric) AS value, count(metric) AS observations "
            "FROM dataset_input WHERE category IS NOT NULL GROUP BY category "
            "ORDER BY value DESC NULLS LAST, category ASC"
        ).fetchdf()
    if np.isinf(pd.to_numeric(result["value"], errors="coerce")).any():
        raise DataError("The aggregate exceeds the supported numeric range.")
    return {"kind": op.action, "label": definition["label"], "unit": definition["unit"],
            "rows": records(result)}
