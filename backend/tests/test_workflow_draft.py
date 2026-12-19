"""Draft HTTP contract with real project bindings and synthetic planner responses."""

import json

import pytest

from backend.app import auth
from backend.app import model_gateway as gateway
from backend.tests import planning_fixtures as planning
from backend.tests import test_downstream_v1 as downstream
from backend.tests import test_intranet_model as intranet

db = downstream.db
site = downstream.site
endpoint = intranet.endpoint
URL = "/v1/workflows/draft"


@pytest.fixture
def editor(site, monkeypatch):
    planning.sandbox(monkeypatch)
    client, user, body, _ = site
    user.update(downstream.fixtures.ADMIN, username=downstream.fixtures.ADMIN["id"])
    auth.store.save("users", user)

    async def unexpected(*args, **kwargs):
        pytest.fail("A draft must not execute agents or call an unauthorized model")

    monkeypatch.setattr(gateway.model_gateway, "run_agent", unexpected)
    monkeypatch.setattr(gateway.model_gateway, "complete", unexpected)
    return client, {
        "project_id": body["project_id"],
        "description": "从两类材料中各自查找依据，再合并成一份结论",
        "public_egress_authorized": True,
    }


def proposal():
    return {
        "rationale": "分别提取两类信息再合并",
        "delivery_node": "merge",
        "steps": [
            {
                "id": key,
                "label": key,
                "depends_on": before,
                "skill_ids": [skill],
                "instructions": f"处理 {key} 对应的材料",
                "input_description": "资料或前置结论",
                "output_description": "带引用的结论",
                "success_criteria": ["来源可查", "结论可核对"],
            }
            for key, skill, before in [
                ("merge", "evidence-analysis", ["read", "count"]),
                ("read", "evidence-analysis", []),
                ("count", "table-analysis", []),
            ]
        ],
    }


def test_authorized_model_draft_is_editable_without_execution(db, editor, monkeypatch):
    client, body = editor
    catalog = client.get("/v1/skills", params={"project_id": body["project_id"]}).json()
    body["agent_id"] = catalog[0]["agent_id"]
    bindings = {v["skill_id"]: v for v in catalog if v["agent_id"] == body["agent_id"]}
    calls = []

    async def complete(prompt, *, purpose, run_id, **kwargs):
        calls.append(purpose)
        scope = gateway._request_scope.get()
        assert scope.task_id == run_id and scope.allow_external and scope.max_cost_cny == 1
        scope.before_dispatch()
        with pytest.raises(gateway.ModelCallError, match="已用完"):
            scope.before_dispatch()
        assert not kwargs.get("output_schema") and kwargs["json_mode"]
        data = json.loads(prompt[0]["content"])
        assert data["task"]["goal"] == body["description"] and not kwargs.get("evidence")
        assert {v["id"] for v in data["catalog"]["capabilities"]} == set(bindings)
        assert body["agent_id"] not in str(prompt) and body["project_id"] not in str(prompt)
        assert "compute_plan" in {v["name"] for v in data["tools"]}
        assert "update_plan" not in {v["name"] for v in data["tools"]}
        return {"text": json.dumps(planning.action(proposal()))}

    monkeypatch.setattr(gateway.model_gateway, "complete", complete)
    tables = ("agents", "workflows", "task_cases", "tasks", "plan_versions")
    before = {table: db.list(table) for table in tables}
    response = client.post(URL, json=body)
    assert response.status_code == 200, response.text
    assert calls == ["workflow_draft_planning"]
    assert before == {table: db.list(table) for table in tables}
    graph = response.json()
    assert graph["delivery_node"] == "merge"
    assert [(v["from"], v["to"]) for v in graph["links"]] == [
        ("input", "read"),
        ("input", "count"),
        ("read", "merge"),
        ("count", "merge"),
    ]
    for node in graph["nodes"]:
        skill = bindings[node["skill_id"]]
        assert node["agent_id"] == body["agent_id"] and node["agent_version"] == skill["agent_version"]
        assert node["skill_version"] == skill["version"]
        assert node["review"] == "来源可查；结论可核对"
        assert node["instructions"] == f"处理 {node['id']} 对应的材料"
    graph["name"] = "编辑后的草稿"
    assert client.post("/v1/workflows", json=graph).status_code == 201
    assert not db.list("tasks")


async def test_draft_via_gateway_then_run_saved_parallel_template(db, editor, site, endpoint, monkeypatch):
    # Loopback provider, real SDK and meter, synthetic computation receipt.
    client, body = editor
    model, seen, options = endpoint
    options["replies"] = [json.dumps(planning.action(proposal()), ensure_ascii=False)]
    monkeypatch.setattr(gateway, "model_gateway", model)
    existing = db.list("workflows")
    response = client.post(URL, json=body)
    assert response.status_code == 200, response.text
    assert len(seen) == 1 and seen[0][2]["response_format"]["type"] == "json_object"
    assert model.usage()["request_count"] == 1
    assert not db.list("tasks") and db.list("workflows") == existing
    graph = response.json()
    published = client.post("/v1/workflows", json=graph)
    assert published.status_code == 201, published.text
    saved = published.json()
    assert not db.list("tasks")
    _, _, common, source = site
    params, delivery = downstream.EXAMPLES["research/qa"]
    downstream.model_double(monkeypatch, source, delivery)
    url = downstream.post(
        client,
        "research/qa",
        {**common, **params, "workflow_id": saved["id"], "workflow_version": saved["version"]},
    )
    task = await downstream.drain(db, "saved-draft")
    assert task["status"] == "succeeded", task.get("reason_code")
    assert task["snapshot"]["workflow"]["delivery_node"] == "merge"
    assert {n["node_id"] for n in db.list("nodes")} == {"read", "count", "merge"}
    assert client.get(url + "/result").json() == delivery
    assert len(seen) == 1


def test_local_compatibility_and_authorization_before_dispatch(db, editor, site, monkeypatch):
    client, body = editor
    local = {**body, "description": "并行核对原文和统计表格"}
    del local["public_egress_authorized"]
    graph = client.post(URL, json=local).json()
    assert len(graph["nodes"]) == 3
    assert client.post(URL, json={**local, "public_egress_authorized": False}).json() == graph
    assert client.post(URL, json={**local, "public_egress_authorized": "true"}).status_code == 422
    assert client.post(URL, json={**body, "agent_id": "unknown"}).json()["detail"]["code"] == "no_skill"
    key = graph["nodes"][0]["agent_id"]
    first = db.get("agent_versions", f"{key}:1")
    db.put("agent_versions", {**first, "id": f"{key}:2", "version": 2, "agent_id": "other"})
    db.put("agents", {**db.get("agents", key), "current_version": 2})
    assert client.post(URL, json={**body, "agent_id": key}).json()["detail"]["code"] == "no_skill"
    monkeypatch.setenv("HANGZHI_OFFLINE", "true")
    assert client.post(URL, json=body).json()["detail"]["code"] == "offline_policy"
    site[1].update(downstream.fixtures.OTHER)
    assert client.post(URL, json=body).status_code == 403


def test_model_failures_never_fall_back_to_rules(db, editor, monkeypatch):
    client, body = editor
    replies = []

    async def complete(*args, **kwargs):
        reply = replies.pop()
        if isinstance(reply, Exception):
            raise reply
        return {"text": reply}

    monkeypatch.setattr(gateway.model_gateway, "complete", complete)
    for change in [
        {"skill_ids": ["unpublished"]},
        {"skill_ids": ["evidence-analysis", "table-analysis"]},
        {"tool_ids": ["ungranted"]},
        {"reuse_agent_id": "forged"},
        {"depends_on": ["merge"]},
        {"instructions": "长" * 1201},
    ]:
        plan = proposal()
        plan["steps"][1].update(change)
        replies.append(json.dumps(planning.action(plan)))
        result = client.post(URL, json=body)
        assert result.status_code == 422 and result.json()["detail"]["code"] == "invalid_draft_plan"
    for reply, status, code in [
        ("not JSON", 422, "invalid_draft_plan"),
        (gateway.ModelOutputTruncated({}), 422, "invalid_draft_plan"),
        (gateway.ModelCallError("model_not_configured", "synthetic"), 503, "model_not_configured"),
    ]:
        replies.append(reply)
        result = client.post(URL, json=body)
        assert result.status_code == status and result.json()["detail"]["code"] == code
    assert not db.list("tasks") and not db.list("task_cases")


def test_budget_and_revocation_checked_before_dispatch(tmp_path, editor, site, monkeypatch):
    client, body = editor
    ledger = gateway.BudgetLedger(tmp_path / "draft-budget.sqlite3")

    async def reserve(*args, purpose, run_id, **kwargs):
        scope = gateway._request_scope.get()
        scope.before_dispatch()
        ledger.reserve(1.01, purpose, run_id, task_limit=scope.max_cost_cny)
        pytest.fail("The reservation exceeded the draft budget")

    monkeypatch.setattr(gateway.model_gateway, "complete", reserve)
    result = client.post(URL, json=body)
    assert result.status_code == 422 and result.json()["detail"]["code"] == "budget_exhausted"
    auth.store.save("users", {**site[1], "enabled": False})
    result = client.post(URL, json=body)
    assert result.status_code == 403 and result.json()["detail"]["code"] == "permission_denied"
    assert ledger.budget()["blocked_count"] == 1 and ledger.budget()["request_count"] == 0


def test_permissions_rechecked_after_model_call(db, editor, monkeypatch):
    client, body = editor
    agent_id = client.get("/v1/skills", params={"project_id": body["project_id"]}).json()[0]["agent_id"]

    async def revoke(*args, **kwargs):
        gateway._request_scope.get().before_dispatch()
        db.put("agents", {**db.get("agents", agent_id), "status": "archived"})
        return {"text": json.dumps(planning.action(proposal()))}

    monkeypatch.setattr(gateway.model_gateway, "complete", revoke)
    result = client.post(URL, json={**body, "agent_id": agent_id})
    assert result.status_code == 403 and result.json()["detail"]["code"] == "skill_denied"


def test_multi_request_draft_reviews_skill_versions_and_stays_a_draft(db, editor, monkeypatch):
    client, body = editor
    drafts = db.list("workflows")
    calls = []

    async def complete(prompt, *, purpose, **kwargs):
        scope = gateway._request_scope.get()
        assert scope.max_cost_cny == 1
        scope.before_dispatch()
        calls.append(json.loads(prompt[0]["content"]))
        if len(calls) == 1:
            assert "inspect_capability" in {t["name"] for t in calls[0]["tools"]}
            assert "required_tools" not in calls[0]["catalog"]["capabilities"][0]
            return {"text": json.dumps(planning.action(proposal()))}
        assert len(calls) == 2 and calls[1]["remaining_physical_requests"] == 1
        details = calls[1]["selected_capability_details"]
        assert {v["id"] for v in details} == {"evidence-analysis", "table-analysis"}
        assert all(v["version"] and v["permissions"]["fixed_binding"] for v in details)
        assert all(t["version"] and t["input_schema"] for v in details for t in v["tool_details"])
        assert all(v["skills"][0]["input_types"] for v in details)
        return {
            "text": json.dumps({"tool": "submit", "arguments": {"expected_revision": calls[-1]["revision"]}})
        }

    monkeypatch.setattr(gateway.model_gateway, "complete", complete)
    for cap in (0, 9):
        assert client.post(URL, json={**body, "max_planning_requests": cap}).status_code == 422
    response = client.post(URL, json={**body, "max_planning_requests": 2})
    assert response.status_code == 200, response.text
    assert response.json()["delivery_node"] == "merge"
    assert len(calls) == 2 and not db.list("tasks") and drafts == db.list("workflows")


def test_missing_planner_container_never_spends_or_breaks_local_draft(editor, monkeypatch):
    from backend.app.platform import script_sandbox

    client, body = editor

    def unavailable():
        raise script_sandbox.PlanningUnavailable("请先启动本机容器服务。")

    monkeypatch.setattr(script_sandbox, "planning_environment", unavailable)
    response = client.post(URL, json=body)
    assert response.status_code == 503 and response.json()["detail"]["code"] == "planning_sandbox_unavailable"
    assert client.post(URL, json={**body, "public_egress_authorized": False}).status_code == 200


def test_draft_keeps_source_and_predecessor_on_the_same_node(db, editor, monkeypatch):
    from backend.app.platform import script_sandbox

    client, body = editor
    compute = script_sandbox.run_planning_program

    def include_original(*args):
        receipt = compute(*args)
        out = json.loads(receipt["stdout"])
        node = next(n for n in out["plan"]["nodes"] if n["id"] == "merge")
        node["inputs"].append({"name": "original", "kind": "PUBLIC", "source": "input", "output": ""})
        receipt["stdout"] = json.dumps(out)
        return receipt

    monkeypatch.setattr(script_sandbox, "run_planning_program", include_original)

    async def complete(*args, **kwargs):
        return {"text": json.dumps(planning.action(proposal()))}

    monkeypatch.setattr(gateway.model_gateway, "complete", complete)
    response = client.post(URL, json=body)
    assert response.status_code == 200, response.text
    links = response.json()["links"]
    assert {(e["from"], e["data_type"]) for e in links if e["to"] == "merge"} == {
        ("input", "sources"),
        ("read", "analysis"),
        ("count", "analysis"),
    }
    assert not db.list("tasks")
