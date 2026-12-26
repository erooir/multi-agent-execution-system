"""Synthetic gateway replies with the real planner sandbox, worker and result projection."""

import json

import pytest

from backend.app.platform import agent_candidates, runtime, service, task_cases
from backend.app.platform.contracts import NamedResults
from backend.app.platform.planning.graph import TaskAdapter
from backend.app.platform.task_case_runtime import _planning_assets, _selected_versions
from backend.tests import planning_fixtures as planning
from backend.tests import test_task_cases as cases
from backend.tests.conftest import skill_zip

db = cases.db


def branch_graph():
    def step(key, outputs, source=None):
        return {
            "id": key,
            "description": key,
            "method": "按分工编写",
            "capability_id": "model.reason",
            "inputs": [{"kind": "NODE", "source": "split", "name": "参考", "output": source}]
            if source
            else [],
            "depends_on": [],
            "outputs": outputs,
        }

    deliveries = [
        {"name": "使用手册", "node": "guide", "output": "text"},
        {"name": "架构说明", "node": "spec", "output": "text"},
        {"name": "模块表", "node": "split", "output": "modules"},
    ]
    return {
        "goal": "设计一个示例项目",
        "resources": {},
        "deliveries": deliveries,
        "deliverables": [d["name"] for d in deliveries],
        "nodes": [
            step("split", {"modules": "模块列表", "actions": "用户操作"}),
            step("spec", {"text": "架构说明"}, "modules"),
            step("guide", {"text": "使用手册"}, "actions"),
        ],
    }


def test_independent_branches_are_valid_but_orphans_cycles_and_invalid_ports_are_not():
    adapter = TaskAdapter([], [], [])

    def errors(graph, target=adapter):
        return {e["code"] for e in target.validate(graph, {}, target.catalog) if e["severity"] == "ERROR"}

    graph = branch_graph()
    assert not errors(graph)
    assert "downstream_delivery" in errors(graph, TaskAdapter([], [], [], single_delivery=True))
    graph["nodes"][0]["depends_on"] = ["spec"]
    assert "CYCLE" in errors(graph)
    graph = branch_graph()
    graph["nodes"][1]["inputs"][0]["output"] = "unknown"
    assert "OUTPUT_REFERENCE" in errors(graph)
    graph = branch_graph()
    graph["deliverables"].pop(0)
    graph["deliveries"].pop(0)
    assert "incomplete_delivery" in errors(graph)
    graph = branch_graph()
    graph["deliveries"][0].update(node="spec", output="text")
    assert "DUPLICATE_DELIVERY_OUTPUT" in errors(graph)


def test_project_evidence_keeps_file_and_line_boundaries_in_each_delivery():
    from backend.app.platform.asset_originals import PROJECT_HEADER

    text = PROJECT_HEADER + '["文档/a.md",5]\n甲📦\r\nx\n["另一个/a.md",1]\n乙\n'
    asset = {"id": "a", "name": "演示.project.txt", "content": text}
    cache = {}

    def location(quote):
        start = text.index(quote)
        citation = {"source_id": "a", "quote": quote, "start": start, "end": start + len(quote)}
        return task_cases.result_citations(
            {"id": "case"}, {}, {"a": asset}, {"citations": [citation]}, projects=cache
        )[0]["location"]

    assert location("x") == "文档/a.md · 第 2 行"
    assert location("甲📦\r\nx") == "文档/a.md · 第 1–2 行"
    assert location("乙") == "另一个/a.md · 第 1 行"
    assert location('x\n["').startswith("字符 ")


def test_system_specialists_can_use_documents_without_granting_absent_audio_tools(db, monkeypatch):
    from backend.app.platform import tool_registry

    cases.setup(db, monkeypatch)
    service.library.initialize(db)
    monkeypatch.setattr(
        tool_registry,
        "capability_readiness",
        lambda _: {"tools": {"audio.transcribe": {"available": False}}, "skills": {}},
    )
    task = {"request": {"goal": "分析文字稿", "quality": {}}, "snapshot": {"inputs": []}}
    with db.transaction() as tx:
        choices, roles, _, _ = _planning_assets(tx, task)
        specialists = [r for r in roles if r.get("edition_case_id") and r.get("case_role") == "analyze"]
        assert len({r["edition_case_id"] for r in specialists}) == 30
        assert all(not r["unavailable_reason"] for r in specialists)
        assert all(t["id"] != "audio.transcribe" for t in choices["tools"])
        readers = [r for r in specialists if r.get("limited_method")]
        assert readers
        for role in readers:
            grants = [ref["tool_id"] for ref in role["tool_refs"]]
            assert "document.extract" in grants and "audio.transcribe" not in grants
            step = {
                "reuse_agent_id": role["id"],
                "id": "reader",
                "instructions": "分析文字稿",
                "tool_ids": grants,
                "skill_ids": [],
            }
            team = _selected_versions(tx, roles, [step], None)[role["id"]]
            pin = tool_registry.freeze_assignment(team, step)[0]
            assert role["limited_method"] in pin["instructions"]
            assert "audio.transcribe" not in {t["id"] for t in pin["runtime_bindings"]["tools"]}


def test_scheduling_only_edge_does_not_copy_content():
    assert (
        runtime._bound_inputs(None, {"inputs": [], "depends_on": ["a"]}, {"a": {"content": "private"}}) == []
    )
    assert runtime._bound_inputs(None, {"depends_on": ["a"]}, {"a": {"content": "legacy"}}) == [
        {"content": "legacy"}
    ]


async def test_repeated_tool_read_is_not_dispatched_a_third_time(monkeypatch):
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    from backend.app.platform.domain_session import DomainToolSession
    from backend.app.platform.tool_registry import digest
    from backend.app.platform.tool_trace import NodeDomainToolSession

    call = {
        "node_id": "n",
        "revision": 0,
        "status": "completed",
        "capability_id": "data.read_source",
        "arguments_checksum": digest({"start": 0}),
        "result_checksum": "same",
    }
    task = {"request": {"task_type": "autonomous_analysis"}, "tool_calls": [call, dict(call)]}
    execution = SimpleNamespace(task=task, active_node_id="n", check=lambda: None, repository=None)
    role = {"runtime_bindings": {"tools": [], "skills": []}}
    session = NodeDomainToolSession(execution, role, 0, set(), "instance")
    session.tools["read"] = {"id": "data.read_source", "read_only": True}
    dispatch = AsyncMock(return_value={"data": {"text": "下一段"}})
    monkeypatch.setattr(DomainToolSession, "invoke", dispatch)
    repeated = await session.invoke("read", None, {"start": 0}, None)
    assert repeated["data"]["error_code"] == "repeated_read"
    dispatch.assert_not_awaited()
    assert (await session.invoke("read", None, {"start": 200}, None))["data"]["text"] == "下一段"
    dispatch.assert_awaited_once()


def test_projected_result_only_inherits_its_own_citations():
    a = {"source_id": "a", "tool_call_id": "tool1"}
    b = {"source_id": "b", "tool_call_id": "tool2"}
    raw = {
        "content": {
            "outputs": {
                "first": {"text": "first", "citations": [a]},
                "second": {"text": "second", "citations": [b]},
            }
        },
        "source_refs": ["a", "b"],
        "derived_evidence": [a, b],
        "external_evidence": [],
    }
    selected = runtime._select_output(raw, "first")
    assert selected["content"]["text"] == "first"
    assert selected["source_refs"] == ["a"] and selected["derived_evidence"] == [a]
    assert "second" not in str(selected)


def graph_action(graph):
    value = planning.action(graph)
    value["arguments"]["code"] = """
import json
p = json.load(open('/input/payload.json'))
plan = p['design']
plan['goal'] = p['task']['goal']
print(json.dumps({'plan':plan}))
"""
    return value


@pytest.mark.parametrize("bad_evidence", [False, True])
async def test_one_project_reader_delivers_two_independently_cited_files(
    tmp_path, db, monkeypatch, bad_evidence
):
    from urllib.parse import unquote

    from backend.app.platform.asset_originals import PROJECT_HEADER

    project = cases.setup(db, monkeypatch)
    monkeypatch.setattr(service, "ASSET_DIR", tmp_path / "assets")
    case = cases.create(db, project, goal="查阅示例项目，分别给出客户端和服务端的入口")
    files = {"api/main.py": "# 合成示例📦\r\nstart_api()", "web/main.ts": "startWeb()"}
    data = PROJECT_HEADER + "".join(
        json.dumps([path, len(body)]) + "\n" + body + "\n" for path, body in files.items()
    )
    upload = task_cases.attach_materials(
        case["id"], [("演示.project.txt", data.encode())], [], None, "project", cases.REQUESTER, db
    )
    (source,) = upload["input_refs"]
    steps = []
    locations = {}

    async def complete(prompt, *, purpose, **kwargs):
        if purpose == "task_case_requirements":
            value = {
                "summary": "依据项目源代码定位两个入口",
                "needs_data": True,
                "assumptions": [],
                "requirements": [
                    {
                        "id": "project",
                        "title": "项目",
                        "description": "项目源代码",
                        "formats": ["PROJECT"],
                        "fields": [],
                    }
                ],
            }
        elif purpose == "v2_independent_review":
            assert len(json.loads(prompt)["artifact"]) == 2
            value = {"verdict": "passed", "issues": [], "evidence_refs": [source], "suggested_changes": []}
        elif purpose == "task_case_capability_review":
            value = {"tool": "submit", "arguments": {"expected_revision": 1}}
        else:
            assert purpose in {"task_case_planning", "task_case_replanning"}, prompt[-1]
            if steps and purpose == "task_case_planning":
                observed = json.loads(prompt[-1]["content"])["observation"]
                path = steps[-1]
                assert observed["text"] == files[path]
                locations[path] = observed["source_start"]
            if len(steps) < len(files):
                path = list(files)[len(steps)]
                steps.append(path)
                value = {"tool": "read_project_file", "arguments": {"source": source, "path": path}}
            else:
                node = branch_graph()["nodes"][0]
                if purpose == "task_case_replanning":
                    context = json.loads(prompt[0]["content"])["task"]
                    assert context["failed_checks"]
                    node["method"] = f"逐步核对每个文件的引用，第 {context['revision']} 轮"
                node.update(
                    outputs={"api": "服务端", "web": "客户端"},
                    inputs=[{"name": "源码", "kind": "PUBLIC", "source": source, "output": ""}],
                    tool_ids=["data.read_source", "data.locate_evidence"],
                )
                value = graph_action(
                    {
                        "nodes": [node],
                        "resources": {},
                        "deliverables": ["客户端", "服务端"],
                        "deliveries": [
                            {"name": label, "node": "split", "output": key}
                            for key, label in (("web", "客户端"), ("api", "服务端"))
                        ],
                    }
                )
        return {"text": json.dumps(value), "request_id": purpose, "model": "fixture"}

    async def execute(agent, prompt, bindings, **kwargs):
        assert json.loads(prompt)["sources"][0]["bindings"] == ["源码"]
        native = {t.name: t for t in kwargs["native_tools"] if hasattr(t, "name")}
        outputs = {}
        for path, code in files.items():
            body = await native["read_source"].entrypoint(
                source_id=source, start=locations[path], length=len(code)
            )
            assert body["data"]["source_text"] == code
            quote = code.splitlines()[-1]
            found = await native["locate_evidence"].entrypoint(source_id=source, quote=quote)
            outputs[path.split("/")[0]] = {
                "text": quote,
                "citations": [{"kind": "source_span", **found["data"]}],
            }
        if bad_evidence:
            outputs["web"]["citations"][0]["quote"] = "文件中无此内容"
        return {"text": json.dumps({"outputs": outputs}), "request_id": "project", "model": "fixture"}

    monkeypatch.setattr(runtime.model_gateway, "complete", complete)
    monkeypatch.setattr(runtime.model_gateway, "run_agent", execute)
    cases.task_case_api.authorize_cloud(case["id"], cases.REQUESTER)
    run = await cases.drain(db, "project")
    assert run["status"] == ("partial" if bad_evidence else "succeeded"), run.get("result")
    detail = task_cases.get(case["id"], cases.REQUESTER, db)
    assert len(run["snapshot"]["workflow"]["nodes"]) == 1
    items = detail["result"]["deliveries"]
    for item in items:
        response = cases.task_case_api.artifact_download(case["id"], item["artifact_id"], cases.REQUESTER)
        filename = unquote(response.headers["content-disposition"])
        assert filename.endswith("01-客户端.json" if item["name"] == "客户端" else "02-服务端.json")
        assert json.loads(response.body)["text"] == item["answer"]
    if bad_evidence:
        assert run["revision"] == 2
        assert [item["name"] for item in items] == ["服务端"]
        assert detail["result"]["missing"] == ["未交付「客户端」"]
        assert "文件中无此内容" not in str(detail["result"])
        return
    assert [o["name"] for o in items] == ["客户端", "服务端"]
    assert [[c["location"] for c in o["citations"]] for o in items] == [
        ["web/main.ts · 第 1 行"],
        ["api/main.py · 第 2 行"],
    ]


@pytest.mark.parametrize("incomplete", [False, True])
async def test_named_handoff_and_joint_review_in_delivery_order(db, monkeypatch, incomplete):
    project = cases.setup(db, monkeypatch)
    case = cases.create(
        db, project, goal="设计一个示例项目，交付手册、说明和模块表", public_egress_authorized=True
    )
    reviews = []
    nodes = []

    async def complete(prompt, *, purpose, **kwargs):
        if purpose == "task_case_requirements":
            value = cases.no_data_analysis()
        elif purpose == "v2_independent_review":
            reviews.append(json.loads(prompt)["artifact"])
            value = {"verdict": "passed", "issues": [], "evidence_refs": [], "suggested_changes": []}
        elif purpose == "task_case_capability_review":
            value = {"tool": "submit", "arguments": {"expected_revision": 1}}
        else:
            value = graph_action(branch_graph())
        return {"text": json.dumps(value, ensure_ascii=False), "request_id": purpose, "model": "fixture"}

    async def agent(role, prompt, bindings, **kwargs):
        name = role["name"]
        nodes.append(name)
        if name == "split":
            assert kwargs["output_schema"] is NamedResults
            result = {"outputs": {"modules": {"text": "仅供架构分析"}, "actions": {"text": "仅供操作指导"}}}
            if incomplete:
                del result["outputs"]["modules"]
        else:
            (previous,) = json.loads(prompt)["previous_outputs"]
            assert previous["binding"]["name"] == "参考"
            expect, exclude = (
                ("仅供架构分析", "仅供操作指导") if name == "spec" else ("仅供操作指导", "仅供架构分析")
            )
            assert previous["content"]["text"] == expect and exclude not in prompt
            result = {"text": f"原文-{name}"}
        return {"text": json.dumps(result), "model": "fixture", "request_id": name}

    monkeypatch.setattr(runtime.model_gateway, "complete", complete)
    monkeypatch.setattr(runtime.model_gateway, "run_agent", agent)
    run = await cases.drain(db, "multi-delivery")
    if incomplete:
        assert run["status"] == "failed" and set(nodes) == {"split"} and not reviews
        return
    assert run["status"] == "succeeded", run["result"]
    assert sorted(nodes) == ["guide", "spec", "split"]
    assert len(reviews) == 1 and [d["node"] for d in reviews[0]] == ["guide", "spec", "split"]
    flow = run["snapshot"]["workflow"]
    assert "delivery_node" not in flow and flow["deliveries"] == branch_graph()["deliveries"]
    assert run["quality_verdict"]["reviewer"] == "joint-delivery"
    detail = task_cases.get(case["id"], cases.REQUESTER, db)
    result = detail["result"]
    assert [d["answer"] for d in result["deliveries"]] == ["原文-guide", "原文-spec", "仅供架构分析"]
    assert [a["name"] for a in result["artifacts"]] == ["使用手册", "架构说明", "模块表"]
    assert all(d["answer"] in result["answer"] for d in result["deliveries"])
    specs = db.get("agent_candidates", "candidate-" + run["id"])["specs"]
    assert "模块列表" not in str(specs) and "使用手册" not in str(specs)
    replay = agent_candidates._replay_delivery(specs, flow["nodes"])
    assert [d["node"] for d in replay["deliveries"]] == ["step3", "step2", "step1"]


def publish_role(db, project, **values):
    agent = service.save_agent(
        {
            "project_id": project["id"],
            "name": "架构顾问",
            "capabilities": ["text_analysis"],
            "tool_ids": ["text_analysis"],
            "model_policy": "cloud",
            "instructions": "根据可核对的资料分析结构",
            **values,
        },
        cases.ADMIN,
        repository=db,
    )
    return service.agent_action(agent["id"], "publish", cases.ADMIN, db)


@pytest.mark.parametrize("composite", [False, True])
async def test_new_published_role_runs_twice_in_another_project_without_cloning(db, monkeypatch, composite):
    project = cases.setup(db, monkeypatch)
    role = publish_role(db, cases.project(db))
    member = role
    if composite:
        role = publish_role(
            db,
            project,
            name="顾问小组",
            structure="composite",
            members=[{"agent_id": member["id"], "version": 1}] * 2,
        )
    old = db.get("agent_versions", role["id"] + ":1")
    seen = set()
    case = cases.create(db, project, goal="从两个方向分析系统结构", public_egress_authorized=True)

    async def complete(prompt, *, purpose, **kwargs):
        if purpose == "task_case_requirements":
            value = cases.no_data_analysis()
        elif purpose == "v2_independent_review":
            value = {"verdict": "passed", "issues": [], "evidence_refs": [], "suggested_changes": []}
        elif purpose == "task_case_capability_review":
            value = {"tool": "submit", "arguments": {"expected_revision": 1}}
        else:
            catalog = json.loads(prompt[0]["content"])["catalog"]["capabilities"]
            choice = next(c for c in catalog if c.get("agent_id") == role["id"])
            assert choice["available"] and choice["agent_version"] == 1
            value = planning.action(
                {
                    "steps": [
                        {"label": label, "instructions": label, "success_criteria": ["清楚"]}
                        for label in ("划分职责", "明确调用方向")
                    ],
                    "rationale": "从结构及调用两方面分析",
                }
            )
            value["arguments"]["code"] = planning.PROGRAM.replace("'model.reason'", repr(choice["id"]))
        return {"text": json.dumps(value), "model": "fixture", "request_id": purpose}

    async def dispatch(agent, prompt, bindings, **kwargs):
        seen.add(agent["planned_node_id"])
        assert agent["id"] == member["id"] and role["instructions"] in agent["instructions"]
        assert ("划分职责" in agent["instructions"]) == agent["planned_node_id"].startswith("step1")
        if agent["planned_node_id"] in ("step2", "step2.0"):
            assert json.loads(prompt)["previous_outputs"][0]["binding"]["source"] == "step1"
        return {"text": json.dumps({"text": "按要求分析系统结构"}), "model": "fixture"}

    monkeypatch.setattr(runtime.model_gateway, "complete", complete)
    monkeypatch.setattr(runtime.model_gateway, "run_agent", dispatch)
    run = await cases.drain(db, "reuse-role")
    assert run["status"] == "succeeded", run["result"]
    assert seen == ({"step1.0", "step1.1", "step2.0", "step2.1"} if composite else {"step1", "step2"})
    assert db.get("agent_versions", role["id"] + ":1") == old
    assert not db.list("agents", project["id"], task_case_id=case["id"])
    assert not db.get("agent_candidates", "candidate-" + run["id"])
    assert agent_candidates.evaluation_sample_eligible(run, db)


def test_public_aliases_narrow_domain_and_source_tools(monkeypatch):
    from backend.app.platform.domain_session import DomainToolSession

    inputs = [{"id": k, "name": k, "classification": "public", "content": k} for k in ("left", "right")]
    monkeypatch.setattr(runtime.Execution, "check", lambda self: None)
    execution = runtime.Execution(
        None,
        {"snapshot": {"inputs": inputs}},
        "worker",
        1,
        active_step={"inputs": [{"name": "材料", "kind": "PUBLIC", "source": "right", "output": ""}]},
    )
    session = DomainToolSession(
        execution.tool_context(),
        {"runtime_bindings": {"tools": [], "skills": []}},
        0,
        set(),
        instance_id="test",
    )
    assert execution.inputs == inputs and session.execution.inputs == [inputs[1]]
    assert session.source("right")["name"] == "right"
    with pytest.raises(runtime.TaskFailure, match="只能读取"):
        session.source("left")


async def test_mixed_team_replays_and_promotes_only_temporary_work(db, monkeypatch):
    from backend.app.platform.workflow_learning import publication
    from backend.tests.test_agent_candidates import gateway

    project = cases.setup(db, monkeypatch)
    role = publish_role(db, project)
    gateway(monkeypatch, published_id=role["id"])
    records = []
    for goal in ("给出写作建议", "给出阅读建议", "给出沟通建议"):
        case = cases.create(
            db,
            project,
            goal=goal,
            data_requirement="none",
            public_egress_authorized=True,
            idempotency_key=goal,
        )
        cases.task_cases.start(case["id"], cases.REQUESTER, db)
        run = await cases.drain(db, "mixed")
        assert run["status"] == "succeeded", run["result"]
        records.append((case["id"], run))
    cid = "candidate-" + records[0][1]["id"]
    candidate = db.get("agent_candidates", cid)
    assert candidate["specs"][0]["published_ref"]["agent_id"] == role["id"]
    assert "确认本次工作范围" not in str(candidate["specs"])
    original = db.list("agents", project["id"])
    agent_candidates.evaluate(cid, [key for key, _ in records[1:]], 4, cases.ADMIN, db)
    for _ in range(4):
        run = await runtime.process_claim(db, db.claim("eval-mixed"), "eval-mixed")
        assert run["status"] == "succeeded", run["result"]
        assert run["snapshot"]["workflow"]["nodes"][0]["agent_id"] == role["id"]
    assert {a["id"] for a in db.list("agents", project["id"])} == {a["id"] for a in original}
    agent_candidates.promote(cid, cases.ADMIN, db)
    with db.transaction() as tx:
        item = publication(tx, cid)
        assert item["agents"][0]["id"] == role["id"] and item["agents"][1]["scope"] == "reusable"
    assert (
        len([a for a in db.list("agents", service.library.LIBRARY_ID) if a.get("candidate_id") == cid]) == 1
    )
    service.agent_action(role["id"], "disable", cases.ADMIN, db)
    with db.transaction() as tx:
        assert publication(tx, cid) is None


def test_replay_source_slots_bind_only_current_data():
    from backend.app.platform.workflow_learning import bind_sources

    original = [{"id": "private-source", "modality": "text", "media_type": "text/plain"}]
    step = {
        "id": "a",
        "depends_on": [],
        "outputs": {"answer": "reply"},
        "inputs": [{"kind": "PUBLIC", "name": "user-label", "source": "private-source", "output": ""}],
    }
    (spec,) = agent_candidates._topology(
        {"nodes": [step], "deliveries": [{"node": "a", "name": "reply", "output": "answer"}]}, original
    )
    assert "private-source" not in str(spec) and "user-label" not in str(spec)
    bind_sources([spec], [{**original[0], "id": "new"}])
    assert spec["inputs"][0]["source"] == "new"


def test_catalog_includes_imported_skills_and_approved_bindings_only(db, monkeypatch):
    project = cases.setup(db, monkeypatch)
    task = {"snapshot": {"inputs": []}, "request": {"goal": "分析材料", "quality": {}}}
    skill = service.import_skill(skill_zip(), cases.ADMIN, db)
    service.publish_capability(skill["id"], cases.ADMIN, db, {"list_sources": "data.list_sources"})
    toolkit = service.create_native_toolkit(
        {"name": "计算器", "description": "计算", "provider": "calculator", "include_tools": ["add"]},
        cases.ADMIN,
        db,
    )
    service.publish_capability(toolkit["id"], cases.ADMIN, db)
    tool_id = "toolkit." + toolkit["id"] + ".add"
    role = publish_role(
        db,
        project,
        execution_strategy="tool_agent",
        tool_refs=[{"tool_id": "data.list_sources", "version": 4}, {"tool_id": tool_id, "version": 1}],
        skill_refs=[{"skill_id": skill["id"], "version": "1"}],
    )
    disabled = publish_role(db, project, name="已停用")
    service.agent_action(disabled["id"], "disable", cases.ADMIN, db)
    with db.transaction() as tx:
        assets, roles, _, _ = _planning_assets(tx, task)
        assert disabled["id"] not in {a["id"] for a in roles}
        adapter = TaskAdapter(**assets, reusable=roles)
        assert skill["id"] in adapter.options and tool_id not in adapter.options
        option = adapter.options["agent." + role["id"]]
        assert option["available"] and adapter.details(option)["permissions"]["external_tools"]
        plan = branch_graph()
        plan["nodes"][0]["capability_id"] = option["id"]
        assert not [e for e in adapter.validate(plan, {}, adapter.catalog) if e["severity"] == "ERROR"]
        plan["nodes"][1]["tool_ids"] = [tool_id]
        assert "external_grant_required" in {e["code"] for e in adapter.validate(plan, {}, adapter.catalog)}
    service.agent_action(role["id"], "disable", cases.ADMIN, db)
    with db.transaction() as tx, pytest.raises(runtime.TaskFailure) as caught:
        _selected_versions(tx, roles, [{"reuse_agent_id": role["id"]}], None)
    assert caught.value.code == "agent_version_changed"
