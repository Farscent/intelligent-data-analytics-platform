import os
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg import sql
from psycopg.conninfo import make_conninfo

from idap.api import create_app


@pytest.fixture
def db():
    base = os.getenv("IDAP_TEST_DATABASE_URL")
    if not base:
        pytest.skip("Set IDAP_TEST_DATABASE_URL to a PostgreSQL test database.")
    name = "test_" + uuid4().hex
    with psycopg.connect(base, autocommit=True) as admin:
        admin.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(name)))
        try:
            yield make_conninfo(base, options=f"-csearch_path={name}")
        finally:
            admin.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(name)))


def test_approval_is_atomic_immutable_and_retry_safe(db):
    with TestClient(create_app(db)) as client:
        assert client.get("/health").status_code == 200
        uploaded = client.post("/datasets", files={"file": ("study.csv", b"age,x\n5,1\n,2\n7,3\n7,3\n")})
        assert uploaded.status_code == 201, uploaded.text
        dataset = uploaded.json()["id"]
        base = f"/datasets/{dataset}"
        original = client.get(base + "/download?version=1").content
        request = {"version": 1, "operations": [{"action": "deduplicate"},
                   {"action": "fill_missing", "method": "median", "columns": ["age"]}]}
        first = client.post(base + "/plans", json=request)
        assert first.status_code == 201, first.text
        first = first.json()
        second = client.post(base + "/plans", json=request).json()
        assert first["preview"]["before"]["rows"] == 4
        assert first["preview"]["after"]["rows"] == 3
        assert first["preview"]["after"]["missing"] == 0
        assert client.get(base).json()["version"] == 1
        endpoints = [f"/plans/{plan['id']}/decision" for plan in (first, second)]
        with ThreadPoolExecutor(2) as workers:
            results = list(workers.map(lambda url: client.post(url, json={"approve": True}).json(), endpoints))
        assert {event["status"] for event in results} == {"executed", "failed"}
        winner = next(i for i, entry in enumerate(results) if entry["status"] == "executed")
        assert client.post(endpoints[winner], json={"approve": True}).json()["id"] == results[winner]["id"]
        assert client.get(base + "/download?version=1").content == original
        assert client.get(base + "/preview").json()["rows"][1]["age"] == 6.0
        assert len(client.get(base + "/history").json()) == 3
        assert [item["version"] for item in client.get(base + "/versions").json()] == [1, 2]
        restore = client.post(base + "/restore", json={"current": 2, "target": 1}).json()
        response = client.post(f"/plans/{restore['id']}/decision", json={"approve": True}).json()
        assert response["output_version"] == 3
        assert client.get(base + "/download?version=3").content == original
        assert client.get(base + "/download?version=2").content != original
        with psycopg.connect(db) as conn:
            with pytest.raises(psycopg.errors.RaiseException), conn.transaction():
                conn.execute("DELETE FROM versions WHERE dataset_id=%s AND version=1", (dataset,))
            with pytest.raises(psycopg.errors.RaiseException), conn.transaction():
                conn.execute("UPDATE execution_log SET status='changed' WHERE dataset_id=%s", (dataset,))


def test_errors_rejection_and_semantic_context(db, monkeypatch):
    monkeypatch.delenv("IDAP_LLM_MODEL", raising=False)
    with TestClient(create_app(db)) as client:
        assert client.post("/datasets", files={"file": ("bad.csv", b"a,b\n1\n")}).status_code == 422
        assert client.get(f"/datasets/{uuid4()}").status_code == 404
        base = "/datasets/" + client.post("/demo").json()["id"]
        assert client.get(base + "/preview?offset=-1").status_code == 422
        assert client.get(base + "/correlation?columns=region").status_code == 422
        payload = {"version": 1, "prompt": "Compare average revenue across regions"}
        plan = client.post(base + "/assistant", json=payload)
        assert plan.status_code == 201, plan.text
        endpoint = f"/plans/{plan.json()['id']}/decision"
        assert client.post(endpoint, json={"approve": "true"}).status_code == 422
        execution = client.post(endpoint, json={"approve": True}).json()
        assert execution["output_version"] is None
        assert len(execution["detail"]["result"]["rows"]) == 5
        assert client.get(base).json()["current_version"] == 1
        reject = client.post(base + "/assistant", json=payload).json()
        assert client.post(f"/plans/{reject['id']}/decision", json={"approve": False}).json()["status"] == "rejected"
        scale = client.post(base + "/plans", json={"version": 1, "operations": [
            {"action": "scale", "method": "standard", "columns": ["revenue"]}]}).json()
        assert client.post(f"/plans/{scale['id']}/decision", json={"approve": True}).json()["output_version"] == 2
        assert "revenue" not in client.get(base).json()["definitions"]
        assert "revenue" in client.get(base + "?version=1").json()["definitions"]
        assert client.post(base + "/assistant", json={**payload, "version": 2}).status_code == 422
