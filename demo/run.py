"""Run one independent capstone demonstration against a running API."""

import argparse
import json
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen


def request(base, path, data=None, upload=None):
    headers = {}
    body = None
    if data is not None:
        headers["Content-Type"] = "application/json"
        body = json.dumps(data).encode()
    if upload is not None:
        boundary = "idap-demo-tabular-file"
        headers["Content-Type"] = f"multipart/form-data; boundary={boundary}"
        body = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"demo_quality.csv\"\r\n"
                "Content-Type: text/csv\r\n\r\n").encode() + upload + f"\r\n--{boundary}--\r\n".encode()
    try:
        with urlopen(Request(base + path, data=body, headers=headers), timeout=60) as response:
            return json.load(response)
    except HTTPError as exc:
        raise SystemExit(f"{path} returned HTTP {exc.code}: {exc.read().decode()}") from exc


def decide(base, plan):
    execution = request(base, f"/plans/{plan['id']}/decision", {"approve": True})
    assert execution["status"] == "executed", execution
    return execution


def run(phase, base):
    if phase == 1:
        uploaded = request(base, "/datasets", upload=Path(__file__).with_name("demo_quality.csv").read_bytes())
        path = f"/datasets/{uploaded['id']}"
        profile = request(base, path)["profile"]
        preview = request(base, path + "/preview?limit=4")
        correlation = request(base, path + "/correlation")
        plan = request(base, path + "/plans", {"version": 1, "operations": [
            {"action": "fill_missing", "method": "median", "columns": ["age"]}]})
        execution = decide(base, plan)
        assert profile["missing"] > plan["preview"]["after"]["missing"]
        return {"dataset": uploaded, "profile": profile, "preview": preview,
                "pearson": correlation, "cleaned_version": execution["output_version"]}
    uploaded = request(base, "/demo", {})
    path = f"/datasets/{uploaded['id']}"
    if phase == 2:
        plan = request(base, path + "/plans", {"version": 1, "operations": [
            {"action": "deduplicate"}, {"action": "fill_missing", "method": "median", "columns": ["age"]}]})
        before = request(base, path + "?version=1")
        assert request(base, path)["current_version"] == 1
        event = decide(base, plan)
        after = request(base, path)
        assert event["output_version"] == 2 and after["profile"]["duplicates"] == 0
        assert request(base, path + "?version=1")["digest"] == before["digest"]
        return {"dataset": uploaded, "operations": plan["operations"],
                "rows_before": before["profile"]["rows"], "rows_after": after["profile"]["rows"],
                "lineage": request(base, path + "/versions"), "execution_id": event["id"]}
    plan = request(base, path + "/assistant", {"version": 1, "prompt": "Compare average revenue across regions."})
    event = decide(base, plan)
    assert event["output_version"] is None and len(event["detail"]["result"]["rows"]) == 5
    return {"dataset": uploaded, "operations": plan["operations"], "definitions": plan["semantic_context"],
            "result": event["detail"]["result"], "execution_id": event["id"]}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("phase", type=int, choices=(1, 2, 3))
    parser.add_argument("--api", default="http://127.0.0.1:8000")
    args = parser.parse_args()
    print(json.dumps(run(args.phase, args.api.rstrip("/")), indent=2, ensure_ascii=False))
