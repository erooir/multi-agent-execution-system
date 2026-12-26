"""Generated plans are computed in isolation, versioned and checked before any business node runs."""

import hashlib
import json
from copy import deepcopy
from unittest.mock import AsyncMock

import pytest

from backend.app import model_gateway
from backend.app.platform import service
from backend.app.platform.planning import construct, sandbox
from backend.app.platform.planning.actions import ToolError
from backend.app.platform.planning.computation import _decode_result
from backend.app.platform.planning.graph import TaskAdapter
from backend.app.platform.planning.session import PlanningSession, parse_action


def task_input():
    return {
        "id": "synthetic",
        "goal": "分别整理两份活动建议，再汇总",
        "public_sources": {"a": {"sha256": hashlib.sha256("建议甲".encode()).hexdigest()}},
        "deliverables": ["简报"],
    }


def node(key):
    return {
        "id": key,
        "method": "根据资料整理建议",
        "description": key,
        "capability_id": "model.reason",
        "inputs": [],
        "outputs": {"summary": "要点"},
        "depends_on": [],
    }


def valid():
    left, right, end = map(node, ("left", "right", "brief"))
    left["inputs"] = [{"name": "original", "kind": "PUBLIC", "source": "a", "output": ""}]
    end["inputs"] = [
        {"name": key, "kind": "NODE", "source": key, "output": "summary"} for key in ("left", "right")
    ]
    return {
        "goal": task_input()["goal"],
        "resources": {},
        "deliverables": ["简报"],
        "nodes": [left, right, end],
        "deliveries": [{"name": "简报", "node": "brief", "output": "summary"}],
    }


def action(name, **args):
    return {"tool": name, "arguments": args}


def compute(rev=0, design=None, code="# synthetic"):
    return action("compute_plan", code=code, design=design or {}, expected_revision=rev)


def session(*actions, task=None, runtime_id="synthetic", **kwargs):
    responses = iter(actions)

    async def complete(messages, **request):
        turn = next(responses)
        if isinstance(turn, Exception):
            raise turn
        return {"text": json.dumps(turn), "model": "synthetic", "request_id": "example"}

    adapter = kwargs.pop("adapter", TaskAdapter([], [], []))
    kwargs.setdefault("progressive", False)
    kwargs.setdefault("candidate_policy", "first_valid")
    return PlanningSession(
        task or task_input(),
        adapter.catalog,
        adapter,
        runtime_id,
        purpose="task_case_planning",
        complete=AsyncMock(side_effect=complete),
        inputs=kwargs.pop(
            "inputs",
            [
                {
                    "id": "a",
                    "content": "建议甲",
                    "classification": "public",
                    "media_type": "text/plain",
                    "checksum": task_input()["public_sources"]["a"]["sha256"],
                }
            ],
        ),
        **kwargs,
    )


@pytest.fixture
def jobs(monkeypatch):
    packets = []

    async def run(code, payload):
        packets.append(payload)
        assert code == "# synthetic"
        if payload["design"].get("exit"):
            return {"returncode": 1, "stderr": "invalid design"}
        graph = valid()
        if variant := payload["design"].get("variant"):
            graph["nodes"][0]["description"] = variant
        if payload["design"].get("empty"):
            graph["nodes"] = []
        return {"returncode": 0, "stdout": json.dumps({"plan": graph, "decision_trace": {"branches": 2}})}

    monkeypatch.setattr(sandbox, "run_program", run)
    return packets


@pytest.mark.parametrize("stage", ["answered", "scheduled", "computed", "checked", "submitted"])
async def test_durable_resume_once_per_paid_turn(jobs, stage):
    class Interrupted(Exception):
        pass

    snapshot = None

    def save(label, journal):
        nonlocal snapshot
        if stage == label:
            snapshot = json.loads(json.dumps(journal, sort_keys=True))
            raise Interrupted

    planner = session(compute(), save=save)
    with pytest.raises(Interrupted):
        await planner.run()
    assert planner.complete.await_count == 1
    if stage == "submitted":
        assert "# synthetic" not in json.dumps(snapshot)
    resumed = session(journal=snapshot)
    result = await resumed.run()
    resumed.complete.assert_not_awaited()
    assert len(jobs) == 1
    assert result["status"] == "COMMITTED" and result["calls"] == 1 and result["runs"] == 1
    assert result["submission_origin"] == "host_first_valid"
    assert result["execution_plan"]["plan"]["steps"][-1]["depends_on"] == ["left", "right"]
    assert result["computation"]["decision_trace"] == {"branches": 2}
    assert result["candidates"][0]["plan_hash"] == service.digest(valid())
    assert not {"code", "compute_runs", "pending"} & result.keys()


async def test_only_checked_snapshot_can_be_selected_after_a_failed_search(jobs):
    planner = session(
        compute(),
        compute(1, {"empty": True}),
        compute(2, {"exit": True}),
        action("submit_candidate", run=1, expected_revision=2),
        candidate_policy="explicit",
    )
    done = await planner.run()
    assert done["plan"] == valid() and done["revision"] == 3
    assert done["computation"]["run"] == done["candidate_run"] == 1
    assert done["candidate_revision"] == 1 and len(done["candidates"]) == 1
    assert done["events"][1]["checks"][0]["code"] == "NODES_REQUIRED"
    assert done["events"][2]["status"] == "COMPUTATION_REJECTED"
    assert done["calls"] == 4 and done["runs"] == len(jobs) == 3
    assert await session(journal=planner.journal, candidate_policy="explicit").run() == done
    assert len(jobs) == 3
    altered = deepcopy(planner.journal)
    altered["workspace"]["candidates"]["1"]["checks"] = []
    with pytest.raises(ToolError):
        await session(journal=altered, candidate_policy="explicit").run()


async def test_limit_policy_never_beats_a_transport_or_budget_failure(jobs):
    p = session(compute(), max_requests=1, candidate_policy="explicit")
    assert (await p.run())["status"] == "INCOMPLETE"
    p = session(compute(), max_requests=1, candidate_policy="first_on_limit")
    assert (await p.run())["submission_origin"] == "host_first_on_limit"
    p = session(compute(), model_gateway.BudgetExceeded(), candidate_policy="first_on_limit")
    with pytest.raises(model_gateway.BudgetExceeded):
        await p.run()
    p = session(compute(), TimeoutError(), candidate_policy="first_on_limit")
    with pytest.raises(TimeoutError):
        await p.run()
    assert p.workspace.state["status"] == "ACTIVE"


async def test_replay_checks_receipt_history_context_and_execution(jobs):
    p = session(compute())
    await p.run()
    with pytest.raises(ToolError, match="CONTEXT_CHANGED"):
        session(task={**task_input(), "goal": "other"}, journal=p.journal)
    for field in ("program", "receipt", "history", "output", "evidence"):
        changed = deepcopy(p.journal)
        state = changed["workspace"]
        saved = state["submission"]
        run = changed["compute_runs"]["main/0"]
        if field == "program":
            run["program_sha256"] = "0" * 64
        elif field == "receipt":
            run["receipt"]["stdout"] += " "
        elif field == "history":
            state["history"][1]["plan"]["nodes"].clear()
        elif field == "output":
            saved["execution_plan"]["plan"]["steps"][0]["instructions"] = "unexpected"
            saved["execution_hash"] = service.digest(saved["execution_plan"])
        else:
            state["events"] = [item for item in state["events"] if item["kind"] != "update"]
        with pytest.raises(ToolError):
            await session(journal=changed).run()
    assert len(jobs) == 1


async def test_only_authorized_observations_reach_isolated_computation(jobs):
    p = session(
        action("inspect_source", source="unknown"),
        action("inspect_source", source="a"),
        action("search_sources", query="建议"),
        compute(),
    )
    result = await p.run()
    assert result["events"][0]["error"] == "UNKNOWN_SOURCE"
    assert len(jobs) == 1 and len(jobs[0]["observations"]) == 2
    assert jobs[0]["observations"][0]["text"] == "建议甲"
    assert "code" not in jobs[0] and "agent_id" not in jobs[0]["catalog"]["capabilities"][0]
    assert "source_observation" in str(jobs[0])
    assert p._public_observations([dict(jobs[0]["observations"][0], sha256="new")]) == []


async def test_consultant_is_read_only_shares_request_budget_and_reserves_main_turns(jobs):
    consult = action("consult", question="是否可以并行？", allowance=8)
    p = session(consult, compute(), {"answer": "独立步骤可以并行"}, compute(), max_requests=5)
    result = await p.run()
    assert result["status"] == "COMMITTED" and result["calls"] == 4 and len(jobs) == 1
    calls = p.complete.await_args_list
    assert [c.kwargs["purpose"] for c in calls] == [
        "task_case_planning",
        "planning_consultation",
        "planning_consultation",
        "task_case_planning",
    ]
    assert "only use planning_read" in str(calls[2].args[0][-1])
    assert "独立步骤可以并行" in str(calls[3].args[0][-1])
    p = session(consult, compute(), max_requests=3)
    result = await p.run()
    assert result["calls"] == 2 and result["events"][0]["status"] == "NOT_CALLED"


async def test_identical_reads_stop_but_distinct_observations_can_extend_a_plan(jobs):
    same = action("inspect_source", source="a", max_chars=1)
    stalled = session(same, same, same, adaptive=True, max_requests=12)
    result = await stalled.run()
    assert result["status"] == "INCOMPLETE" and result["reason"] == "no_progress" and result["calls"] == 3
    assert not jobs
    varied = session(
        *(action("query_capabilities", query=q) for q in ["model", "reason", "推理", "创作", "整合", "上游"]),
        same,
        action("inspect_source", source="a", start=1, max_chars=1),
        compute(),
        adaptive=True,
        max_requests=12,
    )
    assert varied._remaining() == 8 and varied.max_compute_runs == 4
    result = await varied.run()
    assert result["status"] == "COMMITTED" and result["calls"] == 9 and result["expanded"]
    assert varied.max_compute_runs == 6 and varied.max_seconds == 1800


def test_execution_budget_is_assigned_after_planning_and_cycles_are_independent_of_size():
    from itertools import pairwise
    from types import SimpleNamespace

    from backend.app.platform.runtime import autonomous_ceiling, planned_request_limit

    plan = valid()
    adapter = TaskAdapter([], [], [])
    nodes = [node("step" + str(i)) for i in range(32)]
    for prev, n in pairwise(nodes):
        n["depends_on"].append(prev["id"])
    plan["nodes"] = nodes
    plan["deliveries"][0]["node"] = nodes[-1]["id"]
    assert not [e for e in adapter.validate(plan, {}, adapter.catalog) if e["severity"] == "ERROR"]
    assert planned_request_limit(nodes, 12) > 32 + 12 + 1
    assert planned_request_limit([{"tool_ids": ["a"]}] * 32, 12) > planned_request_limit(nodes, 12)
    assert planned_request_limit(nodes, 250) == autonomous_ceiling(None)
    assert autonomous_ceiling(SimpleNamespace(max_task_requests=40)) == 40
    nodes.append(node("extra"))
    assert any(e["code"] == "NODE_LIMIT" for e in adapter.validate(plan, {}, adapter.catalog))


async def test_no_direct_plan_or_unregistered_tool_and_no_truncated_submission(jobs):
    err = model_gateway.ModelOutputTruncated({"request_id": "charged"})
    p = session(valid(), action("update_plan", plan=valid()), err, compute())
    result = await p.run()
    assert result["calls"] == 4 and result["runs"] == len(jobs) == 1
    assert all(row["error"] for row in result["events"][:3])
    assert result["events"][2]["request_id"] == "charged"
    with pytest.raises(ToolError, match="REVISION_CONFLICT"):
        p._submit_candidate(1, 0)


@pytest.mark.parametrize("broken", ['{"a":1,"a":2}', '{"a":NaN}', '{"a":1}{}', '{"a":1', "[]"])
def test_malformed_model_actions_are_never_completed_by_the_host(broken):
    with pytest.raises(ToolError):
        parse_action(broken)


@pytest.mark.parametrize(
    "result",
    [
        {"stdout": '{"plan":{},"plan":{}}'},
        {"stdout": '{"plan":{"amount":NaN}}'},
        {"stdout": '{"plan":{}}', "stdout_truncated": True},
        {"stdout": '{"plan":{}}', "timed_out": True},
        {"stdout": '{"plan":{},"unexpected":true}'},
        {"stdout": '{"plan":{}} trailing'},
    ],
)
def test_only_one_complete_finite_plan_is_accepted(result):
    with pytest.raises(ValueError):
        _decode_result({"returncode": 0, **result})


@pytest.mark.parametrize(
    ("field", "value", "code"),
    [
        ("agent_id", "somebody", "AGENT_SELECTION_MISMATCH"),
        ("reuse_agent_id", "somebody", "AGENT_SELECTION_MISMATCH"),
        ("depends_on", ["brief"], "CYCLE"),
        ("capability_id", "other", "UNKNOWN_CAPABILITY"),
        ("inputs", [{"kind": "PUBLIC", "name": "x", "source": "secret", "output": ""}], "PUBLIC_REFERENCE"),
        ("inputs", [{"kind": "NODE", "name": "x", "source": "right", "output": "fake"}], "OUTPUT_REFERENCE"),
        ("tool_ids", ["missing"], "unknown_tool"),
        ("skill_ids", ["missing"], "unknown_skill"),
    ],
)
def test_capability_grants_and_handoffs_are_checked_before_export(field, value, code):
    d = valid()
    d["nodes"][0][field] = value
    a = TaskAdapter([], [], [])
    assert code in [c["code"] for c in a.validate(d, task_input(), a.catalog)]


async def test_missing_dependency_blocks_only_planning_before_model(monkeypatch):
    def unavailable():
        raise sandbox.PlanningUnavailable("请重新安装项目依赖")

    monkeypatch.setattr(sandbox, "prepare", unavailable)
    complete = AsyncMock()
    with pytest.raises(sandbox.PlanningUnavailable, match="项目依赖"):
        await construct(
            task_input(), tools=[], skills=[], reusable=[], complete=complete, purpose="test", system=""
        )
    complete.assert_not_awaited()


async def test_isolated_planner_reads_only_payload_and_builds_a_real_graph(monkeypatch, tmp_path):
    monkeypatch.setenv("DEEPSEEK_API_KEY_ZX", "synthetic-local-only")
    monkeypatch.setenv("PATH", "")
    monkeypatch.chdir(tmp_path)
    code = """import json,os
packet = json.load(open('/input/payload.json'))
assert 'DEEPSEEK_API_KEY_ZX' not in os.environ
assert os.listdir('/input') == ['payload.json']
task = packet['task']
nodes=[]
for k in [*packet['design']['branches'], 'join']:
    deps=[] if k!='join' else [n['id'] for n in nodes]
    links=[dict(kind='NODE',name=v,source=v,output='text') for v in deps]
    nodes.append(dict(id=k,capability_id=packet['catalog']['capabilities'][0]['id'],description=k,
        depends_on=deps,method=task['goal'],inputs=links,outputs={'text':'brief'}))
print(json.dumps({'plan':dict(goal=task['goal'],deliverables=task['deliverables'],resources={},
    nodes=nodes,deliveries=[dict(name=task['deliverables'][0],node='join',output='text')])}))
"""
    p = session(compute(design={"branches": ["x", "y"]}, code=code), runtime_id=sandbox.prepare())
    done = await p.run()
    assert not list(tmp_path.iterdir())
    assert done["status"] == "COMMITTED" and done["execution_plan"]["plan"]["steps"][-1]["depends_on"] == [
        "x",
        "y",
    ]


def progressive_session(*actions, **kwargs):
    return session(*actions, progressive=True, candidate_policy="explicit", **kwargs)


async def test_consultant_inspection_never_confirms_the_main_planners_choice(jobs):
    planner = progressive_session(
        action("consult", question="这个方案需要哪些授权？"),
        action("inspect_capability", id="model.reason"),
        {"answer": "不必调用外部工具"},
        {**compute(), "arguments": {**compute()["arguments"], "submit": True}},
        action("submit", expected_revision=1),
    )
    result = await planner.run()
    assert result["status"] == "COMMITTED"
    assert result["actions"] == ["consult", "compute_plan", "submit"]
    assert result["advice_received"] == 1 and result["source_reads"] == 0
    assert result["calls"] == 5 and len(jobs) == 1
    assert result["events"][1]["status"] == "DETAILS_AVAILABLE_REVIEW_BEFORE_COMMIT"
    assert planner.journal["consult_evidence"] == result["capability_reviews"]
    assert planner.journal["capability_disclosures"]["model.reason"]["logical_id"] == "main/1"
    calls = planner.complete.await_args_list
    consult = json.loads(calls[1].args[0][0]["content"])
    assert {v["effect"] for v in consult["tools"]} == {"planning_read"}
    assert "read_candidates" in {v["name"] for v in consult["tools"]}
    assert consult["calls_remaining"] == 2
    assert json.loads(calls[2].args[0][-1]["content"])["calls_remaining"] == 1
    assert calls[-1].kwargs["purpose"] == "task_case_capability_review"
    last = json.loads(calls[-1].args[0][0]["content"])
    assert last["selected_capability_details"][0]["permissions"]["external_tools"] is False
    changed = deepcopy(planner.journal)
    changed["capability_disclosures"]["model.reason"]["details"]["permissions"]["external_tools"] = True
    with pytest.raises(ToolError, match="CAPABILITY_REVIEW_MISMATCH"):
        await progressive_session(journal=changed).run()


def test_shared_tool_details_are_sent_once_but_each_grant_remains_verifiable():
    tool = {"id": "read", "name": "read_source", "version": 1, "input_schema": {"description": "x" * 6000}}
    roles = [
        {"id": f"role{i}", "name": f"role{i}", "current_version": 1, "tool_refs": [{"tool_id": "read"}]}
        for i in range(32)
    ]
    planner = progressive_session(adapter=TaskAdapter([tool], [], roles))
    plan = planner.workspace._state["plan"]
    plan["nodes"] = [{**node(f"n{i}"), "capability_id": "agent." + a["id"]} for i, a in enumerate(roles)]
    planner.journal["pending"] = {"logical_id": "main/0"}
    message = planner._review_new_capabilities(plan, 0)
    assert len(message["new_capabilities"]) == 32 and "x" * 6000 not in str(message)
    packet = planner._messages()[0]["content"]
    assert packet.count("x" * 6000) == 1 and len(packet.encode()) < 100000
    shared = json.loads(packet)["selected_capability_details"]
    assert len(shared) == 32 and shared[1]["tool_details"][0]["same_definition_as"] == "agent.role0"
    planner._check_disclosures(plan)
    assert (
        planner._inspect_capability("agent.role1")["tool_details"][0]["input_schema"] == tool["input_schema"]
    )


async def test_explicit_inspection_can_precede_compute_and_uses_real_binding(monkeypatch):
    tools = [
        {
            "id": "tables",
            "name": "data_rows",
            "version": 3,
            "input_schema": {"required": ["source"], "properties": {"source": {"type": "string"}}},
            "code": "PRIVATE_CODE",
        }
    ]
    skills = [
        {
            "id": "summary",
            "required_tools": ["data_rows"],
            "description": "表格统计",
            "version": "2",
            "secret": "PRIVATE_SKILL",
        }
    ]
    agent = {
        "id": "table",
        "name": "表格助手",
        "current_version": 5,
        "instructions": "只处理数字",
        "tool_refs": [{"tool_id": "tables"}],
        "skill_refs": [{"skill_id": "summary"}],
    }
    adapter = TaskAdapter(tools, skills, [agent])
    plan = valid()
    for n in plan["nodes"]:
        n["capability_id"] = "agent.table"
    monkeypatch.setattr(
        sandbox,
        "run_program",
        AsyncMock(return_value={"returncode": 0, "stdout": json.dumps({"plan": plan})}),
    )
    proposal = compute()
    proposal["arguments"]["submit"] = True
    planner = progressive_session(
        action("query_capabilities", query="表格"),
        action("inspect_capability", id="agent.table"),
        proposal,
        adapter=adapter,
    )
    result = await planner.run()
    assert result["status"] == "COMMITTED" and result["calls"] == 3
    assert set(result["capability_reviews"]) == {"agent.table"}
    calls = planner.complete.await_args_list
    assert "只处理数字" not in str(calls[1].args)
    assert "PRIVATE_" not in str(calls)
    first = json.loads(calls[0].args[0][0]["content"])
    assert not first["selected_capability_details"] and "input_schema" not in str(first["catalog"])
    packet = json.loads(calls[2].args[0][0]["content"])
    details = packet["inspected_capability_details"][0]
    assert details["agent_version"] == 5 and details["permissions"]["fixed_binding"]
    assert details["tool_details"][0]["version"] == 3 and details["skills"][0]["id"] == "summary"
    assert result["execution_plan"]["plan"]["steps"][0]["reuse_agent_id"] == "table"


@pytest.mark.parametrize("policy", ["explicit", "first_valid", "first_on_limit"])
async def test_disclosure_needs_a_following_turn_even_for_a_saved_candidate(jobs, policy):
    planner = session(compute(), max_requests=1, progressive=True, candidate_policy=policy)
    result = await planner.run()
    assert result["status"] == "INCOMPLETE"
    assert result["events"][0]["status"] == "DETAILS_AVAILABLE_REVIEW_BEFORE_COMMIT"
    assert len(planner.workspace.state["candidates"]) == 1


@pytest.mark.parametrize(
    "mime,content,table,value",
    [
        ("text/csv", "name,value\nA,1\nB,4\nC,7\n", "records", "4"),
        ("application/json", '{"data":[{"value":1},{"value":4},{"value":7}]}', "data", 4),
        ("application/x-ndjson", '{"value":1}\n{"value":4}\n{"value":7}', "records", 4),
    ],
)
async def test_structured_material_is_read_in_pinned_windows(jobs, mime, content, table, value):
    pin = hashlib.sha256(content.encode()).hexdigest()
    task = task_input()
    task["public_sources"]["a"].update(sha256=pin, path="PRIVATE_PATH", text="PRIVATE_PREVIEW")
    asset = {"id": "a", "classification": "public", "media_type": mime, "content": content, "checksum": pin}
    read = action("inspect_table", source="a", table=table, start=1, limit=1)
    planner = progressive_session(
        action("inspect_source", source="a", max_chars=5),
        read,
        read,
        compute(),
        action("submit_candidate", run=1, expected_revision=1),
        task=task,
        inputs=[asset],
    )
    result = await planner.run()
    assert result["candidate_run"] == 1 and len(jobs) == 1
    first, row, _ = jobs[0]["observations"]
    assert first["next_start"] == 5 and first["tables"] == [{"name": table, "rows": 3}]
    assert row["rows"][0]["value"] == value and row["next_start"] == 2
    assert "PRIVATE_" not in str(jobs) and "PRIVATE_" not in str(planner.complete.await_args_list)
    packet = json.loads(planner.complete.await_args_list[-1].args[0][0]["content"])
    assert len(packet["planning_support"]["source_read_index"]) == 2
    assert len(packet["planning_support"]["observations"]) == 2
    for change in ({"classification": "local"}, {"checksum": "wrong"}):
        with pytest.raises(PermissionError):
            progressive_session(task=task, inputs=[{**asset, **change}])


async def test_project_planner_lists_and_searches_only_the_selected_snapshot(jobs):
    from backend.app.platform.asset_originals import PROJECT_HEADER

    text = PROJECT_HEADER + '["api/index.ts",5]\n甲📦\r\nx\n["前端/index.ts",1]\n乙\n'
    pin = hashlib.sha256(text.encode()).hexdigest()
    task = task_input()
    task["public_sources"]["a"].update(sha256=pin, profile={"project_directory": True})
    asset = {
        "id": "a",
        "classification": "public",
        "media_type": "text/plain",
        "checksum": pin,
        "content": text,
    }
    planner = progressive_session(
        action("list_project", source="a", limit=1),
        action("list_project", source="a", directory="api/"),
        action("search_project", source="a", query="x", directory="api"),
        action("read_project_file", source="a", path="api/index.ts", start=4),
        action("read_project_file", source="a", path="前端/index.ts"),
        compute(),
        action("submit_candidate", run=1, expected_revision=1),
        task=task,
        inputs=[asset],
    )
    result = await planner.run()
    assert result["candidate_run"] == 1
    assert [a["file_read"]["path"] for a in result["activity"] if a.get("file_read")] == [
        "api/index.ts",
        "前端/index.ts",
    ]
    assert "甲📦" not in str(result["activity"])
    root, folder, search, first, second = jobs[0]["observations"]
    assert root["next_start"] == 1 and root["entries"] == [{"path": "api/", "type": "directory"}]
    assert folder["entries"][0]["source_start"] == text.index("甲")
    assert len(search["matches"]) == 1 and search["matches"][0]["line"] == 2
    assert first["text"] == "x" and first["source_start"] == text.index("\nx") + 1
    assert first["line"] == 2 and second["text"] == "乙"
    for path in ("../outside.py", "/etc/hosts", "C:\\private\\a.txt", "index.ts"):
        with pytest.raises(ToolError):
            planner.sources.read_project_file("a", path)
    with pytest.raises(ToolError):
        planner.sources.list_project("other")


def test_large_source_late_window_and_search_never_use_preview_or_local_path():
    text = "abc\n" * 1300 + "正文结束"
    pin = hashlib.sha256(text.encode()).hexdigest()
    task = task_input()
    task["public_sources"]["a"].update(sha256=pin)
    asset = {
        "id": "a",
        "classification": "public",
        "media_type": "text/plain",
        "content": text,
        "checksum": pin,
    }
    planner = progressive_session(task=task, inputs=[asset])
    assert planner.sources.inspect("a", start=5200)["text"] == "正文结束"
    found = planner.sources.search("abc", limit=2)
    assert found["total_matches"] == 1300 and len(found["matches"]) == 2 and found["truncated"]
    with pytest.raises(ToolError, match="UNKNOWN_SOURCE"):
        planner.sources.inspect("../input.txt")


@pytest.mark.parametrize("file_type", ["xlsx", "docx"])
def test_planner_reads_office_table_names_and_rows_from_frozen_content(file_type, monkeypatch):
    import io

    from backend.app.platform import runtime

    stream = io.BytesIO()
    if file_type == "xlsx":
        from openpyxl import Workbook

        book = Workbook()
        book.active.title = table = "活动表"
        book.active.append(["name", "value"])
        book.active.append(["周五", 4])
        book.save(stream)
        mime = "spreadsheetml.sheet"
        expected = {"name": "周五", "value": 4}
    else:
        from docx import Document

        doc = Document()
        table = "table-1"
        row = doc.add_table(rows=1, cols=2).rows[0]
        row.cells[0].text = "周五"
        row.cells[1].text = "4"
        doc.save(stream)
        mime = "wordprocessingml.document"
        expected = {"cells": ["周五", "4"]}
    payload = stream.getvalue()
    monkeypatch.setattr(runtime, "_asset_bytes", lambda _: payload)
    pin = hashlib.sha256(payload).hexdigest()
    asset = {
        "id": "a",
        "classification": "public",
        "media_type": "application/vnd.openxmlformats-officedocument." + mime,
        "content_ref": "test-upload",
        "source_version": "1",
        "checksum": pin,
    }
    task = task_input()
    task["public_sources"]["a"].update(sha256=pin)
    p = progressive_session(task=task, inputs=[asset])
    assert p.sources.inspect("a")["tables"] == [{"name": table, "rows": 1}]
    assert p.sources.inspect_table("a", table)["rows"] == [expected]


async def test_consultation_reserves_tokens_as_well_as_requests(jobs):
    planner = progressive_session(
        action("consult", question="有替代方案吗？"), compute(), action("submit", expected_revision=1)
    )
    planner.max_tokens = planner._completion_reserve()["tokens"] + 1000
    result = await planner.run()
    assert result["status"] == "COMMITTED" and result["calls"] == 3
    assert result["events"][0]["status"] == "NOT_CALLED"
    assert all(c.kwargs["purpose"] != "planning_consultation" for c in planner.complete.await_args_list)
    blocked = progressive_session(compute(), max_tokens=1)
    with pytest.raises(ToolError, match="PLANNING_TOKEN_LIMIT"):
        await blocked.run()
    blocked.complete.assert_not_awaited()


async def test_files_and_environment_are_private_per_calculation(tmp_path, monkeypatch):
    import asyncio

    monkeypatch.setenv("HANGZHI_PORTABLE_TEST", "not-for-the-guest")
    monkeypatch.chdir(tmp_path)
    outside = tmp_path / "only-on-the-host"
    outside.write_text("test", encoding="utf-8")
    code = """import json, os
from pathlib import Path
with open('/input/payload.json', encoding='utf-8') as f:
    data = json.load(f)
assert not Path(data['path']).exists()
assert not os.getenv('HANGZHI_PORTABLE_TEST')
scratch = Path('/input/scratch')
assert not scratch.exists()
scratch.write_text(data['label'])
print(json.dumps([scratch.read_text(), data['goal']],ensure_ascii=False))"""
    goal = "带中文、引号'、换行\n和反斜线\\的资料"
    labels = ["one", "二", "三"]
    replies = await asyncio.gather(
        *(sandbox.run_program(code, {"label": k, "goal": goal, "path": str(outside)}) for k in labels)
    )
    assert [json.loads(r["stdout"]) for r in replies] == [[k, goal] for k in labels]
    assert list(tmp_path.iterdir()) == [outside]


async def test_failed_limited_and_cancelled_programs_do_not_leave_files(tmp_path, monkeypatch):
    import asyncio

    monkeypatch.chdir(tmp_path)
    write = "open('/input/scratch','w').write('temporary')\n"
    for operation in ["raise ValueError('invalid')", "print('x'*140000)", "while True: pass"]:
        result = await sandbox.run_program(write + operation, {})
        assert result["returncode"] and not result.get("stdout")
    task = asyncio.create_task(sandbox.run_program(write + "while True: pass", {}))
    await asyncio.sleep(0.02)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    after = await sandbox.run_program("import os; print(os.listdir('/input'))", {})
    assert after["stdout"].strip() == "['payload.json']"
    assert not list(tmp_path.iterdir())


async def test_valid_alternative_history_survives_source_cleanup_and_restart(jobs):
    p = session(
        compute(),
        compute(1, {"variant": "备选"}),
        action("submit_candidate", run=1, expected_revision=2),
        candidate_policy="explicit",
    )
    result = await p.run()
    assert result["computation"]["run"] == 1
    assert result["computation"]["program_sha256"] == hashlib.sha256(b"# synthetic").hexdigest()
    assert result["activity"][-1]["status"] == "COMMITTED"
    first, other = result["candidates"]
    assert "graph" not in first and other["graph"]["nodes"][0]["description"] == "备选"
    snapshot = json.dumps(p.journal)
    assert "# synthetic" not in snapshot
    again = session(journal=json.loads(snapshot), candidate_policy="explicit")
    assert await again.run() == result
    again.complete.assert_not_awaited()
    assert len(jobs) == 2
