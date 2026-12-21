"""End-to-end HTTP, worker, real tool calls and synthetic model responses."""

import json

import pytest
from fastapi.testclient import TestClient

from backend.app import auth
from backend.app.main import app
from backend.app.platform import runtime
from backend.app.platform.v1 import contracts
from backend.tests import test_v2_platform as fixtures
from backend.tests.test_task_cases import REQUESTER, drain, setup
from scripts.v1_examples import ALTERNATES, EXAMPLES, TEXT

db = fixtures.db


@pytest.fixture
def site(db, monkeypatch):
    project = setup(db, monkeypatch)
    source = fixtures.asset(db, project, TEXT, modality="text", media_type="text/plain")
    user = dict(REQUESTER)
    monkeypatch.setitem(app.dependency_overrides, auth.get_current_user, lambda: user)
    body = {
        "project_id": project["id"],
        "idempotency_key": "test-key",
        "source_ids": [source["source_id"]],
        "public_egress_authorized": True,
    }
    return TestClient(app), user, body, source


def model_double(monkeypatch, source, delivery, *, missing=()):
    from backend.tests import planning_fixtures as planning

    async def complete(prompt, *, purpose, **kwargs):
        if purpose.startswith("task_case_"):
            data = {
                "rationale": "提取可验证的引用",
                "missing_data": [],
                "steps": [
                    {
                        "label": "提取",
                        "instructions": "按原文定位证据并回答问题",
                        "tool_ids": ["data.read_source"],
                        "skill_ids": [],
                        "success_criteria": ["原文可核验"],
                    }
                ],
            }
        else:
            assert json.loads(prompt)["artifact"]["delivery"] == delivery
            data = {
                "verdict": "passed",
                "issues": [],
                "evidence_refs": [source["id"]],
                "suggested_changes": [],
            }
        return {
            "text": json.dumps(planning.reply(prompt, data), ensure_ascii=False),
            "request_id": purpose,
            "model": "synthetic",
        }

    async def agent(agent, prompt, bindings, **kwargs):
        native = {tool.name: tool for tool in kwargs["native_tools"] if hasattr(tool, "name")}
        await native["read_source"].entrypoint(source_id=source["id"], start=0, length=1000)
        citation = {
            "kind": "source_span",
            "source_id": source["id"],
            "source_version": source["source_version"],
            "quote": TEXT,
            "start": 0,
            "end": len(TEXT),
        }
        data = {
            "text": "合成资料显示，南园图书馆设有东区和西区两个阅览区。",
            "missing_information": list(missing),
            "citations": [citation],
        }
        fields = kwargs["output_schema"].model_fields
        instructions = agent["instructions"]
        assert ("最终仅输出JSON对象：text" in instructions) == ("delivery" not in fields)
        assert ("顶层只允许四个键" in instructions) == ("delivery" in fields)
        kind = fields["delivery"].annotation if "delivery" in fields else None
        assert ("每个组合恰好一行" in instructions) == (kind is contracts.Comparison)
        assert ("报告标题、章节名和顺序" in instructions) == (kind is contracts.GeoReport)
        if "delivery" in fields:
            data["delivery"] = delivery
        return {"text": json.dumps(data, ensure_ascii=False), "request_id": "agent", "model": "synthetic"}

    monkeypatch.setattr(runtime.model_gateway, "complete", complete)
    monkeypatch.setattr(runtime.model_gateway, "run_agent", agent)


def post(client, path, body):
    res = client.post("/v1/" + path, json=body)
    assert res.status_code == 202, res.text
    return "/v1/runs/" + res.json()["run_id"]


@pytest.mark.parametrize(("path", "pair"), [*EXAMPLES.items(), *ALTERNATES.items()])
async def test_delivery(db, monkeypatch, site, path, pair):
    client, user, body, source = site
    params, delivery = pair
    missing = ["未提供复测记录"] if path == "research/qa" else []
    model_double(monkeypatch, source, delivery, missing=missing * 2)
    request = {**body, **params}
    url = post(client, path, request)
    assert client.get(url + "/result").status_code == 202
    initial = client.get(url).json()
    assert initial["steps"] == [] and initial["missing"] == []
    assert initial["operation"] == path and initial["parent_run_id"] is None
    assert initial["result_type"] == contracts.result_type(path, params).__name__
    assert post(client, path, request) == url
    assert len(db.list("tasks")) == 1
    run = await drain(db, "v1")
    assert run["status"] == "succeeded", (run.get("reason_code"), run.get("quality"), run.get("error"))
    result = client.get(url + "/result")
    assert result.status_code == 200 and result.json() == delivery, result.text
    data = client.get(url + "?detail=true").json()
    assert data["missing"] == client.get(url).json()["missing"] == missing
    assert data["status"] == "succeeded" and data["steps"][0]["elapsed_ms"] >= 0
    assert data["citations"][0]["source_id"] == source["source_id"]
    if path == "geo/overview" and "question" in params:
        report = ALTERNATES[path][0]["report"]
        follow = {
            **body,
            "source_ids": [],
            "parent_run_id": data["run_id"],
            "idempotency_key": "geo-report",
            "report": report,
        }
        status = client.get(post(client, path, follow)).json()
        assert data["result_type"] == "GeoAnswer" and status["result_type"] == "GeoReport"
        assert status["operation"] == path and status["parent_run_id"] == data["run_id"]
    if path == "research/qa":
        follow = {
            **body,
            "source_ids": [],
            "parent_run_id": data["run_id"],
            "idempotency_key": "follow",
            "question": "请补充出处",
        }
        second = post(client, path, follow)
        assert second != url
        assert client.get(second).json()["parent_run_id"] == data["run_id"]
        assert db.get("task_cases", second.split("/")[-1])["input_refs"] == [source["id"]]
        assert client.post("/v1/events/verify", json={**follow, "idempotency_key": "bad"}).status_code == 403
        user.update(fixtures.ADMIN)
        assert client.post("/v1/" + path, json={**follow, "idempotency_key": "other"}).status_code == 403
        user.update(REQUESTER)
        db.put("data_assets", {**source, "status": "revoked", "classification": "local_only"})
        assert client.get(url + "/result").status_code == 409
        assert client.get(url).status_code == 409
        assert client.get(url + "?detail=true").status_code == 409


async def test_progress_only_exposes_verified_missing_information(db, monkeypatch, site):
    client, _, body, source = site
    params, delivery = EXAMPLES["research/track"]
    model_double(monkeypatch, source, delivery, missing=["缺少复测数据", "没有对照组"])
    url = post(client, "research/track", {**body, **params})
    task = await drain(db, "verify-missing")
    assert task["status"] == "succeeded"
    row = db.get("task_cases", task["task_case_id"])
    db.put("task_cases", {**row, "missing": ["未注明记录时间", "缺少复测数据"]})
    expected = ["未注明记录时间", "缺少复测数据", "没有对照组"]
    for query in ("", "?detail=true"):
        assert client.get(url + query).json()["missing"] == expected
    artifact = db.list("artifacts", task_id=task["id"])[-1]
    artifact["content"]["missing_information"] = ["未经校验的内容"]
    db.put("artifacts", artifact)
    for query in ("", "?detail=true", "/result"):
        response = client.get(url + query)
        assert response.status_code == 409 and response.json()["detail"]["code"] == "result_unavailable"
        assert "未经校验的内容" not in response.text


def test_guards(site, db):
    client, user, body, _ = site
    path = "/v1/research/qa"
    request = {**body, "question": "原文有哪些分区？"}
    for override, status in [
        ({"public_egress_authorized": False}, 403),
        ({"source_ids": ["absent"]}, 422),
        ({"workflow_id": "not_pinned"}, 422),
        ({"unexpected": 3}, 422),
    ]:
        assert client.post(path, json={**request, **override}).status_code == status
    assert client.get("/v1/runtime").status_code == 403
    assert (
        client.post(
            "/v1/workflows/draft", json={"project_id": body["project_id"], "description": "核对原文"}
        ).status_code
        == 403
    )
    assert not db.list("tasks")
    url = post(client, "research/qa", request)
    assert client.post(path, json={**request, "question": "另一个问题"}).status_code == 409
    user.update(fixtures.OTHER)
    assert client.get(url).status_code == 404
    assert client.post(path, json=request).status_code == 403


def test_quota(db, site):
    client, user, body, _ = site
    user.update(fixtures.ADMIN)
    current = client.get("/v1/runtime?pool=shared").json()
    assert current["batch"] is None and current["revision"] == "0"
    limit = {"pool": "shared", "batch": 1, "interactive": 0, "revision": "0"}
    assert client.put("/v1/runtime", json={**limit, "batch": current["capacity"] + 1}).status_code == 422
    assert client.put("/v1/runtime", json=limit).json()["revision"] == "1"
    assert client.put("/v1/runtime", json=limit).status_code == 409
    user.update(REQUESTER)
    for idx, kind in enumerate(["interactive", "batch", "batch"]):
        post(
            client,
            "research/qa",
            {**body, "question": "原文有哪些分区？", "idempotency_key": str(idx), "service_class": kind},
        )
    assert db.claim("one")["snapshot"]["scheduling"]["service_class"] == "batch"
    assert db.claim("two") is None
    user.update(fixtures.ADMIN)
    assert (
        client.put("/v1/runtime", json={**limit, "revision": "1", "interactive": 1, "batch": 0}).status_code
        == 200
    )
    assert db.claim("three")["snapshot"]["scheduling"]["service_class"] == "interactive"


def test_template_requires_real_project(site):
    client, user, body, _ = site
    user.update(fixtures.ADMIN)
    base = "/v1/workflows"
    prompt = {"description": "按原文核对引用"}
    graph = client.post(base + "/draft", json={**prompt, "project_id": body["project_id"]}).json()
    saved = client.post(base, json=graph).json()
    url = base + "/" + saved["id"]
    del graph["project_id"]
    for project, status in [({}, 422), ({"project_id": "system"}, 404)]:
        assert client.get("/v1/skills", params=project).status_code == status
        assert client.post(base + "/draft", json={**prompt, **project}).status_code == status
        assert client.post(base, json={**graph, **project}).status_code == status
        assert client.put(url, json={**graph, **project, "version": 1}).status_code == status


def test_template_edit_is_limited_to_creator_and_admin(db, site):
    client, user, body, _ = site
    project = db.get("projects", body["project_id"])
    db.put("projects", {**project, "members": [*project["members"], fixtures.OTHER["id"], "peer"]})
    user.update(fixtures.OTHER)
    base = "/v1/workflows"
    graph = client.post(base + "/draft", json={"project_id": project["id"], "description": "核对原文"}).json()
    url = base + "/" + client.post(base, json=graph).json()["id"]
    edit = {**graph, "version": 1, "name": "第二版"}
    user.update(id="peer")
    assert client.put(url, json=edit).status_code == 403
    user.update(fixtures.OTHER)
    assert client.put(url, json=edit).json()["version"] == 2
    user.update(fixtures.ADMIN)
    assert client.put(url, json={**edit, "version": 2, "name": "第三版"}).json()["version"] == 3


async def test_template(db, site, monkeypatch):
    client, user, body, source = site
    user.update(fixtures.ADMIN)
    project_id = body["project_id"]
    skills = client.get(
        "/v1/skills", params={"project_id": project_id, "skill_name": "evidence-analysis"}
    ).json()
    assert skills and skills[0]["skill_id"] == "evidence-analysis"
    base = "/v1/workflows"
    draft = client.post(
        base + "/draft", json={"project_id": project_id, "description": "按原文核对引用"}
    ).json()
    assert draft["project_id"] == project_id
    assert draft["nodes"][0]["skill_id"] == "evidence-analysis"
    assert (
        client.post(
            base, json={**draft, "links": [{"from": "input", "to": "n1", "data_type": "analysis"}]}
        ).status_code
        == 422
    )
    saved = client.post(base, json=draft)
    assert saved.status_code == 201, saved.text
    assert saved.json()["project_id"] == project_id
    url = base + "/" + saved.json()["id"]
    loaded = client.get(url + "?include=skills").json()
    assert loaded["skills"] and loaded["project_id"] == project_id
    edit = {k: v for k, v in loaded.items() if k not in {"id", "saved", "skills"}}
    edit["name"] = "第二版"
    updated = client.put(url, json=edit).json()
    assert updated["version"] == 2 and updated["project_id"] == project_id
    assert client.put(url, json=edit).status_code == 409
    first = client.get(url + "?version=1").json()
    assert first["name"] == draft["name"] and first["project_id"] == project_id
    user.update(REQUESTER)
    params, delivery = EXAMPLES["research/qa"]
    # Identical external source IDs in two workspaces must resolve to their own input records.
    other = fixtures.project(db)
    db.put("projects", {**other, "members": [*other["members"], REQUESTER["id"]]})
    other_source = fixtures.asset(db, other, TEXT, modality="text", media_type="text/plain")
    request = {**body, **params, "workflow_id": updated["id"], "workflow_version": updated["version"]}
    for workspace, record in [(updated["project_id"], source), (other["id"], other_source)]:
        model_double(monkeypatch, record, delivery)
        run_url = post(client, "research/qa", {**request, "project_id": workspace})
        task = await drain(db, "template")
        assert task["status"] == "succeeded", (task.get("reason_code"), task.get("quality"))
        assert task["project_id"] == workspace and task["snapshot"]["inputs"][0]["id"] == record["id"]
        assert client.get(run_url + "/result").json() == delivery
        assert any(
            call["kind"] == "skill"
            and call["capability_id"] == "evidence-analysis"
            and call["status"] == "completed"
            for call in task["tool_calls"]
        )
    assert client.get(url).json()["project_id"] == project_id
    assert db.get("workflows", updated["id"])["project_id"] == "system"


def test_only_readable_public_project_inputs(site, db):
    client, _, body, source = site
    project = {"id": body["project_id"]}
    private = fixtures.asset(db, project, source_id="project:local", classification="local")
    for keys in [[private["source_id"]], [source["source_id"], private["source_id"]]]:
        res = client.post("/v1/research/qa", json={**body, "question": "原文是什么？", "source_ids": keys})
        assert res.status_code == 422
    assert not db.list("tasks")
    second = fixtures.asset(
        db,
        project,
        "新版本",
        source_id=source["source_id"],
        source_version="2",
        modality="text",
        media_type="text/plain",
    )
    url = post(client, "research/qa", {**body, "question": "最新资料是什么？"})
    assert db.get("task_cases", url.split("/")[-1])["input_refs"] == [second["id"]]


def test_replay_with_same_key_is_atomic(site, db):
    from concurrent.futures import ThreadPoolExecutor

    client, _, body, _ = site
    request = {**body, "question": "两个阅览区叫什么？"}
    with ThreadPoolExecutor(max_workers=2) as workers:
        submissions = [workers.submit(post, client, "research/qa", request) for _ in range(2)]
    assert submissions[0].result() == submissions[1].result()
    assert len(db.list("tasks")) == 1


async def test_bad_delivery_remains_unavailable(site, db, monkeypatch):
    client, _, body, source = site
    params, delivery = EXAMPLES["research/compare"]
    model_double(
        monkeypatch, source, {**delivery, "comparison": delivery["comparison"][:-1]}, missing=["未通过审核"]
    )
    url = post(client, "research/compare", {**body, **params})
    task = await drain(db, "bad-matrix")
    assert task["status"] in ("partial", "failed")
    assert client.get(url + "/result").status_code == 409
    detail = client.get(url + "?detail=true").json()
    assert "未通过审核" not in detail["missing"] and not detail["citations"]
    steps = detail["steps"]
    assert steps and steps[0]["revision"] == 0


def test_invalid_inputs_and_cycles(site, db):
    client, user, body, source = site
    for fields in [
        {"source_ids": ["/etc/file"]},
        {"source_ids": ["file://test.txt"]},
        {"period": "2026-02-29/2026-03-01"},
        {"period": "2026-03-02/2026-03-01"},
    ]:
        assert (
            client.post("/v1/events/summary", json={**body, "topic": "阅读服务", **fields}).status_code == 422
        )
    assert (
        client.post(
            "/v1/geo/overview",
            json={**body, **EXAMPLES["geo/overview"][0], "report": EXAMPLES["geo/change"][0]["report"]},
        ).status_code
        == 422
    )
    user.update(fixtures.ADMIN)
    base = "/v1/workflows"
    data = {"project_id": body["project_id"], "description": "并行核对原文和统计表格"}
    draft = client.post(base + "/draft", json=data).json()
    assert len(draft["nodes"]) == 3
    invalid = {**draft, "links": [*draft["links"], {"from": "n3", "to": "n1", "data_type": "analysis"}]}
    assert client.post(base, json=invalid).status_code == 422
    draft["nodes"][1]["when"] = "has_table"
    saved = client.post(base, json=draft).json()
    from backend.app.platform.v1 import workflows

    with db.transaction() as tx:
        graph = workflows.fetch(tx, saved["id"], user)
        plan = workflows.compile_plan(tx, graph, [source])
        assert [v["id"] for v in plan["steps"]] == ["n1", "n3"]
        assert plan["steps"][-1]["depends_on"] == ["n1"]
    draft["nodes"][0]["skill_version"] = "forbidden"
    assert client.post(base, json=draft).status_code == 403


def test_login_and_missing_cookie(db, monkeypatch):
    client = TestClient(app)
    assert client.get("/v1/runtime").status_code == 401
    logged = client.post("/api/auth/login", json={"username": "admin", "password": "test-admin-password"})
    assert logged.status_code == 200
    assert client.get("/v1/runtime").status_code == 200
    assert (
        client.put(
            "/v1/runtime",
            headers={"Origin": "https://untrusted.example"},
            json={"pool": "shared", "batch": 1, "interactive": 0, "revision": "0"},
        ).status_code
        == 403
    )
    assert client.get("/v1/unknown").status_code == 404


def test_cross_checks():
    with pytest.raises(ValueError):
        contracts.Record(scheme="A", total=10, matched=2, rate="30%")
    params, data = EXAMPLES["research/compare"]
    with pytest.raises(ValueError):
        contracts.validate_result("research/compare", params, {**data, "comparison": data["comparison"][:-1]})
    params, data = EXAMPLES["geo/change"]
    with pytest.raises(ValueError):
        contracts.validate_result("geo/change", params, {**data, "sections": data["sections"][::-1]})


def test_published_reference_matches_routes():
    from scripts.export_downstream import ROOT, build

    spec, reference = build()
    assert len([m for entry in spec["paths"].values() for m in entry]) == 18
    assert (ROOT / "DOWNSTREAM_REFERENCE.md").read_text(encoding="utf-8") == reference
    assert json.loads((ROOT / "contracts" / "downstream-v1.openapi.json").read_text(encoding="utf-8")) == spec
