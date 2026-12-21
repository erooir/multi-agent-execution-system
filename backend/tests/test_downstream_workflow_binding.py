"""Integration checks for published role bindings and the two workflow editors."""

import pytest

from backend.app.platform import (
    agent_candidates,
    library,
    library_transfer,
    runtime,
    service,
    task_case_runtime,
)
from backend.app.platform.contracts import AgentInput
from backend.app.platform.v1 import workflows
from backend.tests import test_downstream_v1 as downstream
from backend.tests.test_system_library import new_db
from backend.tests.test_task_cases import REQUESTER, drain
from backend.tests.test_v2_platform import ADMIN, OTHER, project, task_body
from scripts.v1_examples import EXAMPLES

db = downstream.db
site = downstream.site


def _role(db, project_id):
    source = next(a for a in db.list("agents", "system") if a["id"].endswith("-text_analysis"))
    spec = {k: source[k] for k in AgentInput.model_fields if k in source}
    spec.update(
        project_id=project_id,
        name="馆藏资料核验员",
        instructions="逐条检查阅览区名称。",
        parameters={"max_chars": 1234},
    )
    agent_id = service.save_agent(spec, ADMIN, repository=db)["id"]
    service.agent_action(agent_id, "publish", ADMIN, db)
    return agent_id, spec


def _template(client, project_id, agent_id):
    response = client.post(
        "/v1/workflows/draft",
        json={"project_id": project_id, "agent_id": agent_id, "description": "先核对原文再统计表格"},
    )
    assert response.status_code == 200, response.text
    graph = response.json()
    assert [n["skill_id"] for n in graph["nodes"]] == ["evidence-analysis", "table-analysis"]
    graph["nodes"][0].update(instructions="提取场馆资料。", review="来源必须可查。")
    graph["nodes"][1].update(instructions="列出阅览区域。", review="区域名称必须完整。")
    return graph


def test_legacy_project_editors_survive_upgrade_and_intermediate_revision(db, site):
    client, user, body, _ = site
    user.update(ADMIN)
    pid = body["project_id"]
    db.put("projects", {**db.get("projects", pid), "members": ["editor", "peer"]})
    graph = _template(client, pid, "system-text_analysis")
    # Before the shared library the project owned the row and there was no created_by.
    with db.transaction() as tx:
        flow = service.persist_workflow(
            tx,
            {"project_id": pid, "name": graph["name"], "source": "downstream_v1", "template": graph},
            ADMIN,
        )
    wid = flow["id"]
    url = f"/v1/workflows/{wid}"
    library.initialize(db)
    first = db.get("workflow_versions", f"{wid}:1")
    assert first["project_id"] == "system" and client.get(url).json()["project_id"] == pid

    with db.transaction() as tx:
        migrated = tx.get("workflows", wid)
        migrated["template"]["project_id"] = "system"
        migrated["created_by"] = ADMIN["id"]
        service.persist_workflow(tx, migrated, ADMIN)
    assert client.get(url).json()["project_id"] == pid
    user.update(OTHER)
    other = project(db, OTHER)
    edit = {**graph, "version": 2}
    assert client.put(url, json=edit).status_code == 403
    denied = client.put(url, json={**edit, "project_id": other["id"]})
    assert denied.status_code == 403 and denied.json()["detail"]["code"] == "immutable_project"
    for version, editor in enumerate(("editor", "peer"), 2):
        user.update(id=editor)
        assert client.put(url, json={**edit, "version": version}).json()["version"] == version + 1
    assert client.get(url + "?version=2").json()["project_id"] == pid
    assert db.get("workflow_versions", f"{wid}:1") == first
    service.delete_project(pid, ADMIN, db)
    user.update(OTHER)
    replacement = {**graph, "project_id": other["id"], "version": 4}
    assert client.put(url, json=replacement).status_code == 403
    user.update(ADMIN)
    assert client.put(url, json=replacement).json()["project_id"] == other["id"]


def test_import_and_project_removal_never_guess_or_rewrite_a_registration(db, site, tmp_path, monkeypatch):
    client, user, body, _ = site
    user.update(ADMIN)
    graph = _template(client, body["project_id"], "system-text_analysis")
    assert client.post("/v1/workflows", json=graph).status_code == 201
    bundle = library_transfer.export(db, ADMIN)
    assert body["project_id"] not in bundle.model_dump_json()
    target = tmp_path / "destination"
    target.mkdir()
    restored = new_db(target)
    library.initialize(restored)
    assert library_transfer.load(bundle, ADMIN, restored)["created"] == 1
    monkeypatch.setattr(service, "repo", restored)
    (flow,) = restored.list("workflows", source="downstream_v1")
    wid = flow["id"]
    url = f"/v1/workflows/{wid}"
    first = restored.get("workflow_versions", f"{wid}:1")
    pid = project(restored)["id"]
    other = project(restored, OTHER)["id"]
    missing = client.get(url)
    assert missing.status_code == 409 and missing.json()["detail"]["code"] == "workflow_project_required"
    user.update(OTHER)
    assert client.get(url, params={"project_id": pid}).status_code == 403
    temporary = client.get(url, params={"project_id": other}).json()
    assert temporary["project_id"] == other and restored.get("workflows", wid) == flow
    edit = {k: v for k, v in temporary.items() if k not in {"id", "saved", "skills"}}
    assert client.put(url, json=edit).status_code == 403
    user.update(ADMIN)
    assert client.put(url, json={**edit, "project_id": pid}).json()["project_id"] == pid
    assert client.get(url, params={"version": 1}).json()["project_id"] == pid
    assert library_transfer.load(bundle, ADMIN, restored)["reused"] == 1
    service.delete_project(pid, ADMIN, restored)
    assert client.get(url).status_code == 409
    with restored.transaction() as tx:
        config = {"workflow_id": wid, "workflow_version": 1}
        pinned, _, _ = workflows.prepare_template(tx, other, OTHER, config, [])
        assert pinned.project_id == other
    assert client.put(url, json={**edit, "version": 2}).json()["project_id"] == other
    assert restored.get("workflow_versions", f"{wid}:1") == first


async def test_template_executes_same_pinned_role_twice_with_distinct_grants(site, db, monkeypatch):
    client, user, body, source = site
    user.update(ADMIN)
    agent_id, spec = _role(db, body["project_id"])
    published = db.get("agent_versions", f"{agent_id}:1")
    graph = _template(client, body["project_id"], agent_id)
    saved = client.post("/v1/workflows", json=graph).json()
    wid = saved["id"]
    assert client.put(f"/v1/workflows/{wid}", json={**graph, "version": 1, "name": "新版"}).is_success
    service.save_agent({**spec, "instructions": "新版角色指令。"}, ADMIN, agent_id, db)
    service.agent_action(agent_id, "publish", ADMIN, db)
    original_ids = {kind: {v["id"] for v in db.list(kind)} for kind in ("agents", "workflows")}
    user.update(REQUESTER)
    params, delivery = EXAMPLES["research/qa"]
    downstream.model_double(monkeypatch, source, delivery)
    run_agent = runtime.model_gateway.run_agent
    calls = []

    async def observe(agent, *args, **kwargs):
        calls.append(agent)
        return await run_agent(agent, *args, **kwargs)

    monkeypatch.setattr(runtime.model_gateway, "run_agent", observe)
    for function in ("catalog", "prior_experience", "construct"):
        monkeypatch.setattr(task_case_runtime, function, lambda *a, **kw: pytest.fail("不应调用自主规划"))
    url = downstream.post(
        client, "research/qa", {**body, **params, "workflow_id": wid, "workflow_version": 1}
    )
    task = await drain(db, "fixed-template")
    assert task["status"] == "succeeded", (task["reason_code"], task.get("quality"))
    assert client.get(url + "/result").json() == delivery
    assert len(calls) == 2
    for index, (agent, node) in enumerate(zip(calls, graph["nodes"], strict=True)):
        assert (agent["id"], agent["version"], agent["name"]) == (agent_id, 1, spec["name"])
        assert spec["instructions"] in agent["instructions"] and "新版角色" not in agent["instructions"]
        assert node["instructions"] in agent["instructions"] and node["review"] in agent["instructions"]
        assert graph["nodes"][1 - index]["instructions"] not in agent["instructions"]
        assert agent["parameters"] == spec["parameters"]
        assert agent["tool_ids"] == agent["capabilities"] == ["text_analysis"]
        assert agent["skill_refs"] == [{"skill_id": node["skill_id"], "version": node["skill_version"]}]
        assert [s["id"] for s in agent["runtime_bindings"]["skills"]] == [node["skill_id"]]
    for key in ("snapshot", "submitted_snapshot"):
        flow = task[key]["workflow"]
        assert (flow["id"], flow["version"], flow["name"]) == (wid, 1, graph["name"])
    assert {(n["agent_id"], n["agent_version"]) for n in db.list("nodes")} == {(agent_id, 1)}
    assert all({v["id"] for v in db.list(kind)} == ids for kind, ids in original_ids.items())
    assert db.get("agent_versions", f"{agent_id}:1") == published
    assert not db.list("agent_candidates")
    assert not agent_candidates.evaluation_sample_eligible(task, db)


async def test_disabled_template_role_cannot_be_replaced_at_dispatch(site, db, monkeypatch):
    client, user, body, source = site
    user.update(ADMIN)
    agent_id, _ = _role(db, body["project_id"])
    graph = _template(client, body["project_id"], agent_id)
    saved = client.post("/v1/workflows", json=graph).json()
    user.update(REQUESTER)
    params, delivery = EXAMPLES["research/qa"]
    downstream.model_double(monkeypatch, source, delivery)
    request = {**body, **params, "workflow_id": saved["id"], "workflow_version": 1}
    downstream.post(client, "research/qa", request)
    service.agent_action(agent_id, "disable", ADMIN, db)
    rejected = client.post("/v1/research/qa", json={**request, "idempotency_key": "another"})
    assert rejected.status_code == 403
    assert len(db.list("task_cases")) == 1
    task = await drain(db, "disabled-role")
    assert task["status"] == "failed" and task["reason_code"] == "skill_denied"
    assert not db.list("instances")


def test_workflow_editors_keep_separate_publication_rules(site, db):
    client, user, body, source = site
    user.update(ADMIN)
    agent_id, _ = _role(db, body["project_id"])
    graph = _template(client, body["project_id"], agent_id)
    template = client.post("/v1/workflows", json=graph).json()
    wid = template["id"]
    assert db.get("workflows", wid)["status"] == "published"
    first = db.get("workflow_versions", f"{wid}:1")
    edit = {**graph, "name": "模板改版", "version": 1}
    assert client.put(f"/v1/workflows/{wid}", json=edit).json()["version"] == 2
    assert client.put(f"/v1/workflows/{wid}", json=edit).status_code == 409
    assert db.get("workflow_versions", f"{wid}:1") == first
    legacy = {
        "project_id": body["project_id"],
        "name": "管理端流程",
        "task_type": "text_analysis",
        "nodes": [{"id": "n1", "label": "核验", "agent_id": agent_id}],
    }
    for operation in (
        lambda: service.save_workflow(legacy, ADMIN, wid, db),
        lambda: service.publish_workflow(wid, ADMIN, db),
        lambda: service.create_task(
            task_body({"id": body["project_id"]}, source, task_type="text_analysis", workflow_id=wid),
            ADMIN,
            db,
        ),
    ):
        with pytest.raises(service.DomainError) as error:
            operation()
        assert error.value.code == "workflow_locked"
    draft = service.save_workflow(legacy, ADMIN, repository=db)
    lid = draft["id"]
    assert draft["status"] == "draft" and draft["current_version"] == 0
    assert not db.get("workflow_versions", f"{lid}:1")
    assert service.publish_workflow(lid, ADMIN, db)["current_version"] == 1
    first = db.get("workflow_versions", f"{lid}:1")
    second = service.save_workflow({**legacy, "name": "管理端改版"}, ADMIN, lid, db)
    assert second["status"] == "published" and second["current_version"] == 1
    assert second["name"] == first["name"] and second["pending_definition"]["name"] == "管理端改版"
    assert not db.get("workflow_versions", f"{lid}:2")
    assert client.put(f"/v1/workflows/{lid}", json=edit).status_code == 404
    assert service.publish_workflow(lid, ADMIN, db)["current_version"] == 2
    assert db.get("workflow_versions", f"{lid}:1") == first
    cyclic = {**legacy, "nodes": [{**legacy["nodes"][0], "depends_on": ["n1"]}]}
    with pytest.raises(service.DomainError) as error:
        service.save_workflow(cyclic, ADMIN, lid, db)
    assert error.value.code == "invalid_graph"
    assert db.get("workflows", lid)["status"] == "published"
    assert len(db.list("workflow_versions", definition_id=lid)) == 2
