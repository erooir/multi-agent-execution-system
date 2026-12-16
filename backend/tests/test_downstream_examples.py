"""The offline files are raw downstream messages, not a second business contract."""

import json

from backend.app.platform.v1 import contracts, runs
from scripts.export_downstream import build
from scripts.export_downstream_examples import ROOT, build_examples


def read(name):
    return json.loads((ROOT / name).read_text(encoding="utf-8"))


def test_versioned_examples_are_current():
    spec, _ = build()
    expected = build_examples(spec)
    assert {p.relative_to(ROOT).as_posix() for p in ROOT.rglob("*") if p.is_file()} == set(expected)
    for name, value in expected.items():
        actual = (ROOT / name).read_text(encoding="utf-8")
        assert (json.loads(actual) if name.endswith(".json") else actual) == value, name
    manifest = read("manifest.json")
    assert manifest["synthetic"] and manifest["api_version"] == spec["info"]["version"]
    assert {case["operation"] for case in manifest["cases"]} == set(contracts.OPERATIONS)
    for operation in ("geo/overview", "geo/change"):
        types = {case["result_type"] for case in manifest["cases"] if case["operation"] == operation}
        assert types == {"GeoAnswer", "GeoReport"}


def test_offline_progress_deliveries_and_evidence_match():
    manifest = read("manifest.json")
    sources = {
        (s["source_id"], s["version"]): (ROOT / s["file"]).read_text(encoding="utf-8")
        for s in manifest["sources"]
    }
    run_ids = set()
    for case in manifest["cases"]:
        operation = case["operation"]
        flow = manifest["flows"][case["outcome"]]
        messages = [read(f"{case['id']}/{file}") for file in flow]
        request = contracts.OPERATIONS[operation][1].model_validate(messages[0])
        if case["outcome"] == "rejected":
            assert "run_id" not in case and messages[1]["detail"]["code"] == "idempotency_conflict"
            continue
        accepted = runs.Accepted.model_validate(messages[1])
        assert accepted.run_id == case["run_id"] and accepted.run_id not in run_ids
        run_ids.add(accepted.run_id)
        assert case["result_type"] == contracts.result_type(operation, messages[0]).__name__
        for status in messages[2:-1]:
            progress = runs.Progress.model_validate(status)
            assert progress.operation == operation and progress.run_id == accepted.run_id
            assert progress.parent_run_id == request.parent_run_id == case["parent_run_id"]
            assert progress.result_type == case["result_type"]
            assert bool(progress.citations) == (progress.status == "succeeded")
            for ref in progress.citations:
                start, end = map(int, ref.location.removeprefix("字符 ").split("–"))
                assert sources[ref.source_id, ref.version][start:end] == ref.excerpt
                assert f"/{progress.run_id}/" in ref.source_url
        assert messages[-2]["status"] == case["outcome"]
        if case["outcome"] == "succeeded":
            contracts.validate_result(operation, messages[0], messages[-1])
            if case["id"] == "R2":
                assert messages[-2]["missing"] and messages[-1]["replication"] is None
        else:
            assert messages[-2]["reason_code"] == "insufficient_data" and messages[-2]["missing"]
            assert messages[-1]["detail"]["code"] == "result_unavailable"


def test_follow_up_uses_a_new_key_and_replay_keeps_the_original_run():
    mapping = read("manifest.json")["task_mapping_example"]
    assert mapping["downstream_task_id"] == "D-42"
    assert [run["case_id"] for run in mapping["runs"]] == ["R3", "R3-follow"]
    for run in mapping["runs"]:
        request = read(f"{run['case_id']}/request.json")
        assert "downstream_task_id" not in request
        assert run["idempotency_key"] == request["idempotency_key"]
        assert run["parent_run_id"] == request.get("parent_run_id")
        assert run["run_id"] == read(f"{run['case_id']}/accepted.json")["run_id"]
    request = read("R3/request.json")
    run_id = read("R3/accepted.json")["run_id"]
    for name, status in (("replayed", "succeeded"), ("result-pending", "running")):
        assert read(f"R3/{name}.json") == {"run_id": run_id, "status": status}
    follow = read("R3-follow/request.json")
    assert follow["parent_run_id"] == run_id and not follow["source_ids"]
    assert follow["idempotency_key"] != request["idempotency_key"]
    conflict = read("R3-conflict/request.json")
    assert conflict["question"] != request["question"]
    assert conflict["idempotency_key"] == request["idempotency_key"]
