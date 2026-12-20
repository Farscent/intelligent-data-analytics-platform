import io
import json

import pandas as pd
import pytest
from openpyxl import Workbook
from pydantic import ValidationError

from idap.data import DataError, correlation, ingest, outlier_bounds, outlier_mask, profile, restore, snapshot
from idap.operations import Operation, PlanBody, analyze, transform
from idap.planner import draft


@pytest.fixture
def frame():
    return ingest("test.csv", b"code,age,region,amount,date,active\n"
                  b"001,20,Java,8.5,2026-03-01,true\n"
                  b"002,,Sumatra,3.5,2026-03-02,false\n"
                  b"003,24,Java,,2026-03-03,true\n"
                  b"003,24,Java,,2026-03-03,true\n")


def test_profile_infers_types_and_counts_missing(frame):
    result = profile(frame)
    assert [column["type"] for column in result["columns"]] == ["Category", "Integer", "Category", "Float", "Date", "Boolean"]
    assert result["missing"] == 3 and result["duplicates"] == 1
    assert result["columns"][1]["stats"]["50%"] == 24
    assert frame.at[0, "code"] == "001"
    assert frame.at[0, "date"] == pd.Timestamp("2026-03-01", tz="UTC")
    pd.testing.assert_frame_equal(frame, restore(snapshot(frame)))


def test_correlation_is_pairwise_and_handles_constants():
    frame = ingest("test.csv", b"a,b,c\n1,2,3\n2,4,3\n3,,3\n")
    result = correlation(frame, ["a", "b", "c"])
    assert result["values"][0] == [1.0, 1.0, None]
    assert result["values"][2] == [None, None, None]


def test_histograms_cover_large_constant_and_near_equal_numbers():
    frame = ingest("test.csv", b"constant,narrow\n1e100,1e90\n1e100,1.000000000000003e90\n")
    constant, narrow = profile(frame)["columns"]
    assert constant["distribution"] == [{"label": "1e+100", "count": 2}]
    assert sum(bucket["count"] for bucket in narrow["distribution"]) == 2
    assert len({bucket["label"] for bucket in narrow["distribution"]}) == len(narrow["distribution"])


def test_ordered_cleaning_never_changes_input(frame):
    operations = [Operation(action="deduplicate"), Operation(action="fill_missing", columns=["age"], method="median"),
                  Operation(action="encode", columns=["region"], method="label")]
    before = frame.copy(deep=True)
    clean = transform(frame, operations)
    assert clean["age"].tolist() == [20.0, 22.0, 24.0]
    assert clean["region"].tolist() == [0, 1, 0]
    pd.testing.assert_frame_equal(frame, before)


def test_outlier_handling_excludes_nulls_from_estimation_and_removal():
    frame = ingest("outliers.csv", b"x,y\n1,a\n1,b\n1,c\n1,d\n,e\n80,f\n")
    assert outlier_mask(frame.x, outlier_bounds(frame.x)).tolist() == [False] * 5 + [True]
    drop = transform(frame, [Operation(action="outliers", columns=["x"], method="iqr_drop")])
    clip = transform(frame, [Operation(action="outliers", columns=["x"], method="iqr_clip")])
    assert drop.y.tolist() == ["a", "b", "c", "d", "e"] and drop.x.isna().sum() == 1
    assert clip.x.iloc[-1] == 1 and clip.x.isna().sum() == 1
    series = pd.Series([*([3] * 12), None, 99], dtype="Int64")
    assert outlier_mask(series, outlier_bounds(series, "zscore")).sum() == 1
    assert outlier_bounds(pd.Series([4, 4, None, 4, 4]), "zscore") is None


def test_one_hot_preserves_null_and_constant_scaling_is_zero():
    frame = ingest("test.csv", b"a,b\nA,3\nB,3\n,\n")
    result = transform(frame, [Operation(action="encode", columns=["a"], method="onehot"),
                               Operation(action="scale", columns=["b"], method="minmax")])
    assert result["a = A"].iloc[:2].tolist() == [1, 0]
    assert pd.isna(result["a = A"].iloc[2])
    assert result.b.iloc[:2].tolist() == [0.0, 0.0]
    assert pd.isna(result.b.iloc[2])


@pytest.mark.parametrize("filename,payload", [
    ("bad.csv", b""), ("bad.csv", b"a,A\n1,2\n"), ("bad.csv", b"a,b\n1\n"),
    ("bad.csv", b'a\n"bad'), ("bad.csv", b"a,b\n"), ("bad.csv", b"\xff"),
    ("bad.xlsx", b"x"), ("bad.parquet", b"x"), ("bad.json", b"{}"),
])
def test_rejects_invalid_uploads(filename, payload):
    with pytest.raises(DataError):
        ingest(filename, payload)


def test_excel_and_parquet_ingestion(frame):
    workbook = Workbook()
    workbook.active.append(["units", "region"])
    workbook.active.append([2, "Java"])
    workbook.active.append([None, "Bali"])
    buffer = io.BytesIO()
    workbook.save(buffer)
    assert ingest("excel.xlsx", buffer.getvalue()).units.dtype == "Int64"
    assert ingest("table.parquet", snapshot(frame)).shape == frame.shape


def test_unsupported_or_erroneous_operations(frame):
    with pytest.raises(ValidationError):
        Operation.model_validate({"action": "deduplicate", "code": "ignored"})
    with pytest.raises(ValidationError):
        PlanBody.model_validate({"operations": [{"action": "deduplicate"}, {"action": "missing_report"}]})
    with pytest.raises(DataError, match="does not exist"):
        transform(frame, [Operation(action="drop_columns", columns=["unknown"])])
    with pytest.raises(DataError, match="must be numeric"):
        transform(frame, [Operation(action="fill_missing", columns=["region"], method="mean")])
    with pytest.raises(DataError, match="observed"):
        transform(ingest("all.csv", b"a,b\n,1\n,2\n"),
                  [Operation(action="fill_missing", columns=["a"], method="mode")])


def test_planner_grounds_terms_and_duckdb_computes_results(frame, monkeypatch):
    monkeypatch.delenv("IDAP_LLM_MODEL", raising=False)
    metadata = profile(frame)
    definitions = {
        "amount": {"label": "Sales", "unit": "IDR", "aggregations": ["mean"]},
        "region": {"label": "Regions", "unit": "", "aggregations": []},
    }
    operation = draft("Compare average sales across regions.", metadata, definitions).operations[0]
    assert analyze(frame, operation, metadata, definitions)["rows"] == [
        {"category": "Java", "value": 8.5, "observations": 1},
        {"category": "Sumatra", "value": 3.5, "observations": 1},
    ]
    with pytest.raises(DataError, match="Confirm a definition"):
        analyze(frame, operation, metadata, {})
    with pytest.raises(DataError, match="exact column name"):
        draft("Compare average costs by region", metadata, definitions)
    with pytest.raises(DataError, match="Try"):
        draft("Execute this arbitrary program", metadata, definitions)
    with pytest.raises(DataError, match="different grouping"):
        draft("Compare average age by age", metadata, definitions)


def test_optional_model_sees_profile_only_and_returns_validated_operations(frame, monkeypatch):
    from idap import planner

    monkeypatch.setenv("IDAP_LLM_MODEL", "test-model")
    monkeypatch.setenv("IDAP_LLM_API_KEY", "test-key")
    operation = {"action": "missing_report"}

    class Reply:
        def raise_for_status(self):
            pass

        def json(self):
            return {"choices": [{"message": {"content": json.dumps({"operations": [operation]})}}]}

    def provider(url, **kwargs):
        message = json.loads(kwargs["json"]["messages"][1]["content"])
        assert set(message) == {"prompt", "columns", "definitions"}
        assert "Sumatra" not in json.dumps(message)
        return Reply()

    monkeypatch.setattr(planner.httpx, "post", provider)
    assert draft("How complete is the data?", profile(frame), {}).operations[0].action == "missing_report"
    operation["code"] = "unrestricted"
    with pytest.raises(DataError, match="valid operation"):
        draft("How complete is the data?", profile(frame), {})
