"""System definitions are stable across installations and do not grant access to workspace data."""

import io
import zipfile
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event

from backend.app.casework import editions
from backend.app.platform import api, capability_service, library, library_transfer
from backend.app.platform import service as s
from backend.app.platform.db import Repository
from backend.tests import test_v2_platform as fixtures
from backend.tests.test_native_capabilities import skill_zip
from backend.tests.test_v2_api_review import application
from backend.tests.test_v2_platform import ADMIN, OTHER, asset, project, task_body

db = fixtures.db


def new_db(root):
    return Repository("sqlite:///" + (root / "platform.sqlite3").as_posix())


def ids(db):
    return {kind: {r["id"]: r["updated_at"] for r in db.list(kind)} for kind in library.LIBRARY_KINDS}


def custom(db, user=ADMIN):
    agent = s.save_agent(
        {
            "name": "清洗表格",
            "capabilities": ["structured_transform"],
            "tool_ids": ["structured_transform"],
            "modalities": ["structured"],
        },
        user,
        repository=db,
    )
    agent = s.agent_action(agent["id"], "publish", user, db)
    workflow = s.save_workflow(
        {
            "name": "合并统计",
            "task_type": "structured_transform",
            "nodes": [{"id": "merge", "label": "核对表格", "agent_id": agent["id"]}],
        },
        user,
        repository=db,
    )
    return agent, s.publish_workflow(workflow["id"], user, db)


def test_concurrent_fresh_install_is_the_shipped_thirty_case_edition(tmp_path, monkeypatch):
    repo = new_db(tmp_path)
    monkeypatch.setattr(api, "repo", repo)
    monkeypatch.setattr(s, "repo", repo)
    with ThreadPoolExecutor(max_workers=3) as pool:
        list(pool.map(lambda _: library.initialize(Repository(engine=repo.engine)), range(3)))
    assert not repo.list("projects")
    first = ids(repo)
    assert len(first["agents"]) == len(first["agent_versions"]) == 39
    assert len(first["workflows"]) == len(first["workflow_versions"]) == 37
    assert len([a for a in repo.list("agents") if a.get("edition_executor")]) == 32
    assert not any("-case-" in key for key in first["agents"])
    cases = api.case_catalog(user=OTHER)
    assert {r["id"] for r in cases} == {f"{g}{n:02d}" for g in "BGT" for n in range(1, 11)}
    assert sum(len(c["inputs"]) for c in cases) == 71
    assert "也门港口" in next(c["title"] for c in cases if c["id"] == "B05")
    assert all(c["published"] and c["tools_current"] and c["requires_inputs"] for c in cases)
    assert all(not c["case_request"]["input_refs"] for c in cases)
    library.initialize(repo)
    assert ids(repo) == first
    assert not repo.list("tasks")
    statements = []

    def capture(conn, cursor, statement, params, ctx, executemany):
        if statement.strip().split()[0].lower() in {"insert", "update", "delete"}:
            statements.append(statement.lower().split())

    event.listen(repo.engine, "before_cursor_execute", capture)
    try:
        one = project(repo)
        two = project(repo, OTHER)
        assert api.case_catalog(one["id"], ADMIN) == api.case_catalog(two["id"], OTHER) == cases
    finally:
        event.remove(repo.engine, "before_cursor_execute", capture)
    assert not any(set(sql) & library.LIBRARY_KINDS for sql in statements)
    s.delete_project(one["id"], ADMIN, repo)
    assert ids(repo) == first


def test_system_agent_works_across_users_but_the_data_remains_private(db):
    agent, flow = custom(db, OTHER)
    one = project(db, OTHER)
    two = project(db)
    source = asset(db, one)
    secret = asset(db, two)
    assert s.required("agents", agent["id"], ADMIN, repository=db)["project_id"] == "system"
    with pytest.raises(s.DomainError) as denied:
        s.required("data_assets", secret["id"], OTHER, repository=db)
    assert denied.value.status == 403
    assert s.create_task(task_body(one, source, workflow_id=flow["id"]), OTHER, db, preflight=True)["ready"]
    old = ids(db)
    s.delete_project(one["id"], ADMIN, db)
    assert ids(db) == old
    run = s.create_task(task_body(two, secret, workflow_id=flow["id"]), ADMIN, db)
    assert run["snapshot"]["agents"][0]["agent_id"] == agent["id"]
    assert run["project_id"] == two["id"]
    outsider = {"id": "unrelated", "role": "operator"}
    assert any(x["id"] == agent["id"] for x in s.visible("agents", outsider, db))
    with pytest.raises(s.DomainError) as denied:
        s.agent_action(agent["id"], "disable", outsider, db)
    assert denied.value.status == 403
    with pytest.raises(s.DomainError) as protected:
        s.agent_action(agent["id"], "destroy", OTHER, db)
    assert protected.value.code == "reference_protected"


def test_upgrade_reuses_ids_and_keeps_private_snapshots_out_of_the_catalog(db):
    old = project(db)
    pid = old["id"]
    spec = db.get("agents", "system-structured_transform")
    key = f"{pid[:12]}-structured_transform"
    for identifier, extra in (
        (key, {}),
        ("my-published", {"built_in": False, "name": "自定义任务"}),
        ("task-only", {"task_case_id": "private-case", "instructions": "do not export"}),
    ):
        item = {**spec, "project_id": pid, "id": identifier, **extra}
        db.put("agents", item)
        db.put(
            "agent_versions",
            {
                **item,
                "id": identifier + ":1",
                "agent_id": identifier,
                "definition_id": identifier,
                "version": 1,
            },
        )
    flow = db.get("workflows", "system-flow-structured_transform")
    flow = {**flow, "id": "my-flow", "name": "旧版个人流程", "built_in": False, "project_id": pid}
    flow["nodes"][0]["agent_id"] = key
    db.put("workflows", flow)
    library.initialize(db)
    before = ids(db)
    exported = library_transfer.export(db, ADMIN)
    saved = next(e for e in exported.entries if e.key == "my-flow")
    assert saved.spec["nodes"][0]["agent_id"] == "system-structured_transform"
    assert db.get("workflows", "my-flow")["nodes"][0]["agent_id"] == key
    assert db.get("agents", key)["project_id"] == library.HISTORICAL_ID
    assert not {key, "task-only"} & {r["id"] for r in s.visible("agents", ADMIN, db)}
    assert db.get("agents", "my-published")["project_id"] == library.LIBRARY_ID
    assert db.get("agent_versions", "my-published:1")["project_id"] == library.LIBRARY_ID
    assert db.get("agents", "task-only")["project_id"] == pid
    assert "do not export" not in library_transfer.export(db, ADMIN).model_dump_json()
    library.initialize(db)
    assert ids(db) == before
    s.delete_project(pid, ADMIN, db)
    assert db.get("agent_versions", "my-published:1") and not db.get("agents", "task-only")


def test_moving_installation_validates_dependencies_and_is_idempotent(db, tmp_path):
    library.initialize(db)
    one = project(db)
    asset(db, one, source_id="never put this in a shared asset")
    custom(db)
    entry = s.import_skill(skill_zip(), ADMIN, db)
    s.publish_capability(entry["id"], ADMIN, db, {"list_sources": "data.list_sources"})
    toolkit = s.create_native_toolkit(
        {"name": "计算器", "description": "计算", "provider": "calculator", "include_tools": ["add"]},
        ADMIN,
        db,
    )
    s.publish_capability(toolkit["id"], ADMIN, db)
    s.publish_capability(toolkit["id"], ADMIN, db)
    agent = s.save_agent(
        {
            "name": "带工具的助理",
            "capabilities": ["text_analysis"],
            "model_policy": "cloud",
            "execution_strategy": "tool_agent",
            "tool_ids": ["text_analysis"],
            "tool_refs": [
                {"tool_id": "data.list_sources", "version": 4},
                {"tool_id": "toolkit." + toolkit["id"] + ".add", "version": 2},
            ],
            "skill_refs": [{"skill_id": entry["id"], "version": "1"}],
        },
        ADMIN,
        repository=db,
    )
    s.agent_action(agent["id"], "publish", ADMIN, db)
    bundle = library_transfer.export(db, ADMIN)
    assert len(bundle.entries) == 5 and bundle.skipped == []
    assert "never put" not in bundle.model_dump_json() and one["id"] not in bundle.model_dump_json()
    assert library_transfer.load(bundle, ADMIN, db) == {"created": 0, "reused": 5}
    target = tmp_path / "new"
    target.mkdir()
    restored = new_db(target)
    library.initialize(restored)
    assert library_transfer.load(bundle, ADMIN, restored) == {"created": 5, "reused": 0}
    before = ids(restored)
    assert library_transfer.load(bundle, ADMIN, restored) == {"created": 0, "reused": 5}
    assert ids(restored) == before
    assert not restored.list("projects") and not restored.list("tasks") and not restored.list("data_assets")
    copy = next(x for x in restored.list("agents") if x["name"] == "带工具的助理")
    assert copy["tool_refs"][1]["version"] == 1
    assert library_transfer.load(library_transfer.export(restored, ADMIN), ADMIN, db) == {
        "created": 0,
        "reused": 5,
    }
    assert restored.get("capability_definitions", copy["skill_refs"][0]["skill_id"])["status"] == "published"
    flow = next(w for w in restored.list("workflows") if w["name"] == "合并统计")
    assert restored.get("agents", flow["nodes"][0]["agent_id"])["name"] == "清洗表格"
    with pytest.raises(s.DomainError):
        library_transfer.load(bundle, OTHER, restored)


def test_import_rollback_and_session_permissions(db):
    custom(db)
    package = library_transfer.export(db, ADMIN)
    package.entries[0].key = "new-agent"
    package.entries[0].spec["name"] = "新助理"
    package.entries[-1].spec["nodes"][0]["agent_id"] = "missing"
    previous = ids(db)
    with pytest.raises(s.DomainError):
        library_transfer.load(package, ADMIN, db)
    assert ids(db) == previous
    with TestClient(application()) as client:
        assert client.get("/api/v2/system-assets/export").status_code == 200
        response = client.get("/api/v2/bootstrap?scope=current&include_library=false")
        assert response.status_code == 200 and "agents" not in response.json()
        assert client.post("/api/v2/casework/install").status_code == 404
        assert client.get("/api/v2/casework/G03/demo-sample").status_code == 404


@pytest.mark.parametrize(
    "name", ["../outside.md", "C:/other.md", "references/foo:bar.txt", "references/t./z.md"]
)
def test_document_import_never_accepts_unsafe_paths(name):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("SKILL.md", "test")
        archive.writestr(name, "test")
    with pytest.raises(s.DomainError) as caught:
        capability_service.parse_skill_package(buffer.getvalue())
    assert caught.value.code == "skill_path_blocked"


def test_publishing_edits_never_hides_live_versions_or_leaks_drafts(db):
    agent, flow = custom(db, OTHER)
    workspace = project(db)
    source = asset(db, workspace)
    reader = {"id": "shared-reader", "role": "operator"}
    agent_body = {**library_transfer._agent_spec(agent), "name": "新名称", "instructions": "尚未发布的草稿"}
    flow_body = {**library_transfer._flow_spec(flow), "name": "新流程"}
    for node in flow_body["nodes"]:
        node.pop("agent_version", None)
    s.save_agent(agent_body, OTHER, agent["id"], db)
    s.save_workflow(flow_body, OTHER, flow["id"], db)
    for kind, original in (("agents", agent), ("workflows", flow)):
        current = s.required(kind, original["id"], reader, repository=db)
        assert current["status"] == "published" and current["name"] == original["name"]
        assert "pending_definition" not in current
        assert "pending_definition" not in next(
            r for r in s.visible(kind, reader, db) if r["id"] == original["id"]
        )
        own = s.required(kind, original["id"], OTHER, repository=db)
        assert own["pending_definition"]["name"] != current["name"]
        assert library.summary(own, OTHER)["has_draft"] and not library.summary(current, reader).get(
            "has_draft"
        )
    assert "尚未发布的草稿" not in library_transfer.export(db, ADMIN).model_dump_json()
    task = s.create_task(task_body(workspace, source, workflow_id=flow["id"]), ADMIN, db)
    assert task["snapshot"]["agents"][0]["version"] == 1
    updated = s.agent_action(agent["id"], "publish", OTHER, db)
    second = s.publish_workflow(flow["id"], OTHER, db)
    assert updated["current_version"] == second["current_version"] == 2
    assert second["nodes"][0]["agent_version"] == 2
    assert second["name"] == "新流程" and updated["name"] == "新名称"
    for kind, record in (("agent_versions", updated), ("workflow_versions", second)):
        assert "pending_definition" not in record
        assert "pending_definition" not in db.get(kind, record["id"] + ":2")
    assert db.get("tasks", task["id"])["snapshot"]["agents"][0]["version"] == 1


def test_partial_catalog_repaired_without_modifying_history(db):
    library.initialize(db)
    before = ids(db)
    keys = [
        ("agents", editions.role_id("B01", "analyze")),
        ("workflows", editions.workflow_id("G02")),
        ("agents", "system-public-evidence-agent"),
        ("agents", "system-source_summary"),
        ("workflows", "system-flow-structured_transform"),
    ]
    for kind, key in keys:
        db.delete(kind, key)
    library.initialize(db)
    after = ids(db)
    for kind, key in keys:
        assert db.get(kind, key)["current_version"] == 1
        assert after[kind].pop(key)
        before[kind].pop(key)
    assert before == after
    with pytest.raises(s.DomainError, match="统一维护"):
        s.agent_action(keys[0][1], "disable", ADMIN, db)
    with pytest.raises(s.DomainError, match="统一维护"):
        s.publish_workflow(keys[1][1], ADMIN, db)


def test_instances_are_scoped_to_the_open_workspace(db):
    agent, _ = custom(db)
    one = project(db, OTHER)
    two = project(db)
    for p in (one, two):
        db.put(
            "instances",
            {
                "id": p["id"],
                "project_id": p["id"],
                "agent_id": agent["id"],
                "task_id": "run",
                "status": "done",
            },
        )
    assert len(api.instances(agent["id"], ADMIN)) == 2
    assert [r["id"] for r in api.instances(agent["id"], ADMIN, one["id"])] == [one["id"]]
    with pytest.raises(s.DomainError):
        api.instances(agent["id"], OTHER, two["id"])


def test_default_does_not_change_when_another_user_publishes_a_matching_specialist(db):
    owner = project(db)
    src = asset(db, owner)
    agent, flow = custom(db, OTHER)
    spec = library_transfer._agent_spec(agent)
    s.save_agent({**spec, "purpose": "specialized"}, OTHER, agent["id"], db)
    s.agent_action(agent["id"], "publish", OTHER, db)
    usual = s.create_task(task_body(owner, src), ADMIN, db)
    chosen = s.create_task(
        task_body(owner, src, idempotency_key="use-explicit", workflow_id=flow["id"]), ADMIN, db
    )
    assert usual["snapshot"]["agents"][0]["agent_id"] == "system-structured_transform"
    assert chosen["snapshot"]["agents"][0]["agent_id"] == agent["id"]


def test_bad_optional_records_only_affect_their_own_content(db):
    from datetime import UTC, datetime

    from backend.app.platform import task_intake

    info = {"status": "active", "project_id": "project", "content": "restricted"}
    for stamp in (None, "invalid", "9999-12-31T23:59:59-04:00"):
        data = api.derived_view("memories", {**info, "expires_at": stamp})
        assert data["content_withheld"] and data["content"] is None
    due = {"intake": {"next_at": "incorrect"}, "mode": "cloud", "status": "ready"}
    assert not task_intake._due(due, datetime.now(UTC))
    assert task_intake._due({**due, "public_egress_authorized": True}, datetime.now(UTC))


def test_lost_generic_pair_does_not_republish_other_assets(db, tmp_path):
    library.initialize(db)
    aid, wid = "system-structured_transform", "system-flow-structured_transform"
    frozen = db.get("agent_versions", aid + ":1")
    disabled = {**db.get("agents", aid), "status": "disabled"}
    root = tmp_path / "partial"
    root.mkdir()
    db = new_db(root)
    db.put("agent_versions", frozen)
    agent = db.put("agents", disabled)
    library.initialize(db)
    assert db.get("agents", aid) == agent
    assert db.get("workflows", wid)["nodes"][0]["agent_id"] == aid
    assert len(db.list("workflow_versions", definition_id=wid)) == 1


def test_unreadable_skill_defers_only_related_scenarios(tmp_path, monkeypatch):
    import shutil

    from backend.app.platform import tool_registry

    root = tmp_path / "skills"
    shutil.copytree(tool_registry.SKILL_ROOT, root)
    monkeypatch.setattr(tool_registry, "SKILL_ROOT", root)
    source = root / "document-comparison" / "SKILL.md"
    good = source.read_bytes()
    source.write_text("---\nname: [invalid\n---\n", encoding="utf-8")
    repo = new_db(tmp_path)
    library.initialize(repo)
    current = {entry["id"]: entry for entry in editions.directory({}, repo)}
    assert len(current) == 30
    assert current["B01"]["published"]
    assert not current["T01"]["published"]
    before = repo.get("workflows", editions.workflow_id("B01"))
    source.write_bytes(good)
    library.initialize(repo)
    assert repo.get("workflows", editions.workflow_id("B01")) == before
    assert len(repo.list("agents")) == 39
    assert all(entry["published"] for entry in editions.directory({}, repo))
    after = ids(repo)
    library.initialize(repo)
    assert ids(repo) == after


def test_export_includes_edited_flow_and_flags_obsolete_custom_dependencies(db):
    library.initialize(db)
    built_in = db.get("workflows", "system-flow-text_analysis")
    edited = library_transfer._flow_spec(built_in)
    edited["name"] = "自定义分析步骤"
    edited["nodes"][0].pop("agent_version")
    s.save_workflow(edited, ADMIN, built_in["id"], db)
    s.publish_workflow(built_in["id"], ADMIN, db)
    agent, flow = custom(db)
    s.agent_action(agent["id"], "publish", ADMIN, db)
    package = library_transfer.export(db, ADMIN)
    assert {entry.spec["name"] for entry in package.entries} == {agent["name"], edited["name"]}
    assert package.skipped == [flow["name"]]
