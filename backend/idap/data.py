"""Ingestion, typed snapshots, and deterministic profiling."""

import csv
import io
import json
import math
import re
from pathlib import Path
from zipfile import ZipFile

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
from openpyxl import load_workbook

MAX_BYTES = 100_000_000
MAX_ROWS = 1_000_000
MAX_COLUMNS = 200
NUMBER = r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?"
ISO_DATE = r"\d{4}-\d{2}-\d{2}(?:[T ].+)?"


class DataError(ValueError):
    pass


def headers(values):
    names = [str(value).strip() if value is not None else "" for value in values]
    if not 1 <= len(names) <= MAX_COLUMNS:
        raise DataError(f"Expected 1 to {MAX_COLUMNS} columns.")
    if any(not name or len(name) > 120 or any(ord(c) < 32 for c in name) for name in names):
        raise DataError("Column names must contain 1 to 120 printable characters.")
    if len({name.casefold() for name in names}) != len(names):
        raise DataError("Column names must be unique, ignoring case.")
    return names


def from_records(names, records, skip_empty=False):
    rows = []
    for row in records:
        if not row or (skip_empty and all(value is None for value in row)):
            continue
        if len(row) != len(names):
            raise DataError(f"Data row {len(rows) + 1} has {len(row)} fields. Expected {len(names)}.")
        rows.append(row)
        if len(rows) > MAX_ROWS:
            raise DataError(f"Dataset exceeds {MAX_ROWS:,} rows.")
    return pd.DataFrame(rows, columns=names, dtype=object)


def ingest(filename: str, payload: bytes) -> pd.DataFrame:
    if not payload or len(payload) > MAX_BYTES:
        raise DataError("Upload a nonempty file of at most 100 MB.")
    suffix = Path(filename).suffix.lower()
    try:
        if suffix == ".csv":
            csv_rows = csv.reader(io.StringIO(payload.decode("utf-8-sig"), newline=""), strict=True)
            frame = from_records(headers(next(csv_rows, [])), csv_rows)
        elif suffix == ".xlsx":
            with ZipFile(io.BytesIO(payload)) as archive:
                if sum(entry.file_size for entry in archive.infolist()) > 512_000_000:
                    raise DataError("The expanded workbook exceeds 512 MB.")
            workbook = load_workbook(io.BytesIO(payload), read_only=True, data_only=True)
            try:
                sheet = workbook.worksheets[0]
                names = headers(next(sheet.values, ()))
                frame = from_records(names, iter_sheet_rows(sheet), skip_empty=True)
            finally:
                workbook.close()
        elif suffix == ".parquet":
            file = pq.ParquetFile(io.BytesIO(payload))
            names = headers(file.schema_arrow.names)
            if file.metadata.num_rows > MAX_ROWS:
                raise DataError(f"Dataset exceeds {MAX_ROWS:,} rows.")
            if any(pa.types.is_nested(field.type) for field in file.schema_arrow):
                raise DataError("Parquet uploads require flat scalar columns.")
            frame = file.read().to_pandas()
            frame.columns = names
        else:
            raise DataError("Supported formats are CSV, XLSX, and Parquet.")
    except DataError:
        raise
    except Exception as exc:
        raise DataError(f"Could not read the {suffix.lstrip('.').upper()} file.") from exc
    if frame.empty:
        raise DataError("Dataset must contain at least one data row.")
    return pd.DataFrame({name: infer(frame[name]) for name in frame})


def iter_sheet_rows(sheet):
    yield from sheet.iter_rows(min_row=2, values_only=True)


def infer(series: pd.Series) -> pd.Series:
    if pd.api.types.is_datetime64_any_dtype(series):
        return pd.to_datetime(series, utc=True)
    text = series.astype("string").str.strip()
    text = text.mask(text.eq(""))
    observed = text.dropna()
    if observed.empty:
        return text
    folded = observed.str.lower()
    if folded.isin(["true", "false"]).all():
        return text.str.lower().map({"true": True, "false": False}).astype("boolean")
    if observed.str.fullmatch(ISO_DATE).all():
        dates = pd.to_datetime(text, format="ISO8601", errors="coerce", utc=True)
        if dates.notna().sum() == len(observed):
            return dates
    leading_zeros = observed.str.fullmatch(r"[+-]?0\d+").any()
    if not leading_zeros and observed.str.fullmatch(NUMBER).all():
        if observed.str.fullmatch(r"[+-]?\d+").all():
            if observed.str.len().max() > 17:
                return text
            ints = [int(value) if pd.notna(value) else None for value in text]
            if all(value is None or abs(value) <= 2**53 - 1 for value in ints):
                return pd.Series(ints, dtype="Int64", index=series.index)
            return text
        values = pd.to_numeric(text, errors="coerce").astype("Float64")
        if values.count() == len(observed) and values.dropna().abs().le(1e100).all():
            return values
    return text


def snapshot(frame: pd.DataFrame) -> bytes:
    buffer = io.BytesIO()
    frame.to_parquet(buffer, index=False)
    return buffer.getvalue()


def restore(payload: bytes) -> pd.DataFrame:
    return pd.read_parquet(io.BytesIO(payload))


def records(frame: pd.DataFrame) -> list[dict]:
    return json.loads(frame.to_json(orient="records", date_format="iso", double_precision=15))


def kind(series: pd.Series) -> str:
    dtype = series.dtype
    if pd.api.types.is_bool_dtype(dtype):
        return "Boolean"
    if pd.api.types.is_integer_dtype(dtype):
        return "Integer"
    if pd.api.types.is_float_dtype(dtype):
        return "Float"
    if pd.api.types.is_datetime64_any_dtype(dtype):
        return "Date"
    return "Category" if series.nunique() <= 30 else "Text"


def number(value):
    return float(value) if pd.notna(value) and math.isfinite(value) else None


def outlier_bounds(series: pd.Series, method="iqr"):
    observed = series.dropna().astype(float)
    if len(observed) < 4:
        return None
    if method == "zscore":
        mean, deviation = observed.mean(), observed.std(ddof=0)
        return (mean - 3 * deviation, mean + 3 * deviation) if deviation > 0 else None
    low, high = observed.quantile([0.25, 0.75])
    distance = 1.5 * (high - low)
    return low - distance, high + distance


def outlier_mask(series, bounds):
    if bounds is None:
        return pd.Series(False, index=series.index)
    low, high = bounds
    return ((series < low) | (series > high)).fillna(False)


def histogram(series: pd.Series) -> list[dict]:
    if series.empty:
        return []
    low, high = series.min(), series.max()
    if low == high:
        return [{"label": f"{low:.8g}", "count": len(series)}]
    edges = np.unique(np.linspace(low, high, num=13))
    counts, _ = np.histogram(series, bins=edges)
    labels = [f"{left:.8g}–{right:.8g}" for left, right in zip(edges[:-1], edges[1:])]
    if len(set(labels)) != len(labels):
        labels = [f"{left:.17g}–{right:.17g}" for left, right in zip(edges[:-1], edges[1:])]
    return [{"label": label, "count": int(count)} for label, count in zip(labels, counts)]


def profile(frame: pd.DataFrame) -> dict:
    rows, width = frame.shape
    details = []
    for name, series in frame.items():
        dtype = kind(series)
        missing = int(series.isna().sum())
        unique = int(series.nunique())
        item = {"name": name, "type": dtype, "missing": missing, "unique": unique,
                "missing_pct": round(100 * missing / rows, 2) if rows else 0, "outliers": 0}
        observed = series.dropna()
        if dtype in {"Integer", "Float"}:
            numeric = observed.astype(float)
            item["stats"] = {key: number(value) for key, value in numeric.describe().items()}
            item["outliers"] = int(outlier_mask(series, outlier_bounds(series)).sum())
            item["distribution"] = histogram(numeric)
        else:
            top = observed.value_counts().head(10)
            item["stats"] = {"count": int(len(observed)), "unique": unique,
                             "top": str(top.index[0]) if len(top) else None,
                             "freq": int(top.iloc[0]) if len(top) else 0}
            item["distribution"] = [{"label": str(value), "count": int(count)} for value, count in top.items()]
        details.append(item)
    missing = sum(item["missing"] for item in details)
    duplicates = int(frame.duplicated().sum())
    missing_pct = round(100 * missing / (rows * width), 2) if rows and width else 0
    score = max(0, round(100 - missing_pct - (100 * duplicates / rows if rows else 0)))
    return {"rows": rows, "width": width, "missing": missing, "missing_pct": missing_pct,
            "duplicates": duplicates, "score": score, "columns": details}


def correlation(frame, names):
    if any(name not in frame or kind(frame[name]) not in {"Integer", "Float"} for name in names):
        raise DataError("Correlation requires numeric columns from this version.")
    matrix = frame[names].astype(float).corr(min_periods=2)
    return {"columns": names, "values": [[number(value) for value in row] for row in matrix.to_numpy()]}
