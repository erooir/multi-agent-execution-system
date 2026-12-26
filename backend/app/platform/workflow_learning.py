"""Reusable workflow publications and non-content-bearing repair experience."""

from . import service as s
from .tool_registry import granted_bindings, validate_frozen

# Only platform-defined checks can cross a task boundary. Never copy free-form model
# corrections, source snippets, task goals, figures or file names into a later prompt.
REPAIR_GUIDANCE = {
    "grounded_citations": "先定位并核对原文引用，再根据证据写结论。",
    "source_refs": "先核对使用的来源属于本次冻结输入，再登记引用。",
    "nonempty_output": "核验每一步确有产物，然后继续下游步骤。",
    "decimal_reconciliation": "重新核算明确列出的加减等式，修正摘要与表格中的冲突。",
    "min_length": "在交付步骤核验文本覆盖要求，同时保留来源。",
    "automatic_review_failed": "将当前交付要求逐项列为验收条件，独立复核完整性。",
    "review_protocol_failed": "先核对审核响应的结构，再判断产物质量。",
}


def _source_type(asset):
    return (str(asset.get("modality", "")), str(asset.get("media_type", "")).lower())


def input_shape(task):
    return sorted(_source_type(a) for a in task["snapshot"].get("inputs", []))


def source_slots(inputs):
    """Use type and occurrence, never a previous task's source identifier, in a publication."""
    counts, by_slot = {}, {}
    for asset in inputs:
        kind = _source_type(asset)
        counts[kind] = counts.get(kind, 0) + 1
        by_slot[s.digest([kind, counts[kind]])] = asset["id"]
    return by_slot


def bind_sources(nodes, inputs):
    slots = source_slots(inputs)
    for node in nodes:
        for binding in node.get("inputs", []):
            if binding["kind"] == "PUBLIC":
                if binding["source"] not in slots:
                    s.fail("sample_inputs_mismatch", "本次资料的类型或数量与流程分工不匹配，请更换样本", 422)
                binding["source"] = slots[binding["source"]]


def match_key(task):
    return s.digest([task["request"]["goal"].strip(), task["request"].get("quality"), input_shape(task)])


def verified_repairs(task):
    if not (task.get("quality_verdict") or {}).get("passed") or task["status"] != "succeeded":
        return []
    lessons = []
    approved = {
        ref["tool_id"] for agent in task["snapshot"].get("agents", []) for ref in agent.get("tool_refs", [])
    }
    for entry in task.get("repair_history", []):
        if entry.get("action") != "targeted_replanning" or not (entry.get("outcome") or {}).get("passed"):
            continue
        delta = entry.get("plan_diff") or {}
        if not delta.get("after") or delta["after"] == delta.get("before"):
            continue
        before_tools = {tid for step in delta.get("before", []) for tid in step.get("tool_ids", [])}
        after_tools = {tid for step in delta["after"] for tid in step.get("tool_ids", [])}
        for code in entry.get("failed_checks", []):
            if code in REPAIR_GUIDANCE:
                added = sorted((after_tools - before_tools) & approved)
                guidance = REPAIR_GUIDANCE[code]
                if added:
                    guidance += (
                        " 此前通过复核的修订增加了 " + "、".join(added) + "；须在本次授权范围内判断是否适用。"
                    )
                lessons.append(
                    {
                        "check": code,
                        "guidance": guidance,
                        "revision": entry["revision"],
                        "before_failed": (entry.get("before") or {}).get("failed_checks"),
                        "after_failed": entry["outcome"].get("failed_checks"),
                    }
                )
    return lessons


def source_available(tx, task, project):
    if not task or task["project_id"] != project or task.get("deleted_at"):
        return False
    case = tx.get("task_cases", task.get("task_case_id"))
    if not case or case.get("deleted_at") or case["project_id"] != project:
        return False
    try:
        for asset in task["snapshot"].get("inputs", []):
            if asset["project_id"] != project and not s.library.scenario_source(asset):
                return False
            s.verify_frozen_asset(asset, tx.get("data_assets", asset["id"]))
    except s.DomainError:
        return False
    return True


def _qualification(tx, candidate, flow):
    project = candidate["project_id"]
    if (
        candidate.get("status") != "promoted"
        or candidate.get("promoted_workflow_id") != flow["definition_id"]
    ):
        return None
    evaluation = tx.get("evaluations", flow.get("evaluation_id"))
    if (
        not evaluation
        or evaluation["project_id"] != project
        or evaluation.get("candidate_id") != candidate["id"]
    ):
        return None
    if (
        evaluation.get("verdict") != "passed"
        or evaluation.get("status") != "completed"
        or evaluation.get("candidate_checksum") != s.digest(candidate["specs"])
    ):
        return None
    origin = tx.get("tasks", candidate["source_task_id"])
    if not source_available(tx, origin, project) or not (origin.get("quality_verdict") or {}).get("passed"):
        return None
    for sample in evaluation["samples"]:
        # Both arms have the same inputs by construction. Check the actual baseline
        # snapshot so withdrawing a holdout sample also withdraws reuse eligibility.
        if not source_available(tx, tx.get("tasks", sample["baseline"]), project):
            return None
    return {
        "checksum": flow["checksum"],
        "checks": [{"name": c["name"], "passed": c["passed"]} for c in evaluation["checks"]],
        "repairs": verified_repairs(origin),
        "shape": [list(item) for item in input_shape(origin)],
        "match": match_key(origin),
    }


def retain_qualifications(tx, project_id, actor):
    """Keep only a verified receipt for published assets when their workspace is deleted."""
    for candidate in tx.list("agent_candidates", project_id, status="promoted"):
        wid = candidate.get("promoted_workflow_id")
        flow = tx.get("workflow_versions", wid + ":1") if wid else None
        if (
            not flow
            or flow.get("project_id") != s.library.LIBRARY_ID
            or flow.get("candidate_id") != candidate["id"]
        ):
            continue
        if receipt := _qualification(tx, candidate, flow):
            tx.put(
                "audits",
                {
                    "id": "qualified-" + candidate["id"],
                    "project_id": s.library.LIBRARY_ID,
                    "actor": actor["id"],
                    "entity_id": wid,
                    "action": "workflow.qualification_retained",
                    "detail": receipt,
                },
            )


def published_role(tx, ref, *, lock=False):
    aid, version = ref["agent_id"], ref["version"]
    head = tx.get("agents", aid, for_update=lock)
    pin = tx.get("agent_versions", f"{aid}:{version}")
    if (
        not head
        or not pin
        or head["status"] != "published"
        or head["current_version"] != version
        or pin["agent_id"] != aid
        or pin["version"] != version
        or pin.get("checksum") != ref["checksum"]
        or any(a.get("project_id") != s.library.LIBRARY_ID or a.get("task_case_id") for a in (head, pin))
    ):
        return None
    if owner := pin.get("candidate_id"):
        previous = publication(tx, owner, lock=lock)
        if not previous or not any(a["id"] == aid for a in previous["agents"]):
            return None
    try:
        team = s.analysis_team(tx, pin)
        if ref.get("limited_method"):
            bound = granted_bindings(team[0][1], ref)
            bound["limited_method"] = ref["limited_method"]
            team[0] = ("", bound)
        return team
    except ValueError:
        return None


def publication(tx, cid, *, lock=False):
    """Return only the evaluated pins and neutral checks, never the source question or examples."""
    candidate = tx.get("agent_candidates", cid, for_update=lock)
    receipt = tx.get("audits", "qualified-" + cid) if not candidate else None
    if not candidate and not receipt:
        return None
    wid = candidate.get("promoted_workflow_id") if candidate else receipt["entity_id"]
    if not wid:
        return None
    flow = tx.get("workflow_versions", wid + ":1")
    head = tx.get("workflows", wid)
    if not flow or not head or head["status"] != "published" or head["current_version"] != 1:
        return None
    if any(
        row["project_id"] != s.library.LIBRARY_ID
        or row.get("candidate_id") != cid
        or row.get("scope") != "reusable"
        for row in (head, flow)
    ):
        return None
    qualification = _qualification(tx, candidate, flow) if candidate else receipt["detail"]
    if not qualification or qualification["checksum"] != flow["checksum"]:
        return None
    agents = []
    for node in flow["nodes"]:
        aid = node["agent_id"]
        if ref := node.get("published_ref"):
            if ref["agent_id"] != aid or ref["version"] != node["agent_version"]:
                return None
            team = published_role(tx, ref, lock=lock)
            if not team:
                return None
            agents.append(team[0][1])
            continue
        current = tx.get("agents", aid)
        version = tx.get("agent_versions", f"{aid}:{node['agent_version']}")
        if (
            not current
            or not version
            or current["status"] != "published"
            or current["current_version"] != node["agent_version"]
        ):
            return None
        if any(
            a.get("scope") != "reusable"
            or a.get("candidate_id") != cid
            or a.get("project_id") != s.library.LIBRARY_ID
            for a in (current, version)
        ):
            return None
        try:
            validate_frozen(version, tx)
        except ValueError:
            return None
        agents.append({**version, "id": aid})
    return {"flow": flow, "agents": agents, **qualification}


def prior_experience(tx, task, ready_tools, ready_skills):
    agents, lessons, match = {}, [], None
    shape = [list(it) for it in input_shape(task)]
    key = match_key(task)
    for flow in reversed(s.library.records(tx, "workflows", scope="reusable", status="published")):
        item = publication(tx, flow["candidate_id"])
        if not item:
            continue
        if any(
            any(ref["tool_id"] not in ready_tools for ref in a.get("tool_refs", []))
            or any(ref["skill_id"] not in ready_skills for ref in a.get("skill_refs", []))
            for a in item["agents"]
        ):
            continue
        agents.update({a["id"]: a for a in item["agents"]})
        if item["shape"] != shape:
            continue
        if match is None and item["match"] == key:
            match = item
        for lesson in item["repairs"]:
            if lesson["guidance"] not in lessons:
                lessons.append(lesson["guidance"])
    return list(agents.values()), lessons, match


def reused_plan(item, inputs=()):
    from copy import deepcopy

    flow = item["flow"]
    plan = {
        "rationale": "任务目标、验收配置和资料格式与已评测流程匹配；使用已发布版本处理本次输入。",
        "missing_data": [],
        **(
            {k: flow[k] for k in ("deliveries", "delivery_node") if k in flow}
            or {"delivery_node": flow["nodes"][-1]["id"]}
        ),
        "steps": [
            {
                "id": node["id"],
                "depends_on": node.get("depends_on", []),
                **{k: deepcopy(node[k]) for k in ("inputs", "outputs") if k in node},
                "label": node["label"],
                "instructions": agent["instructions"],
                "reuse_agent_id": agent["id"],
                "tool_ids": [t["tool_id"] for t in agent.get("tool_refs", [])],
                "skill_ids": [t["skill_id"] for t in agent.get("skill_refs", [])],
                "success_criteria": ["满足本次交付要求并通过独立审核"],
            }
            for node, agent in zip(item["flow"]["nodes"], item["agents"], strict=True)
        ],
    }
    bind_sources(plan["steps"], inputs)
    return plan


def frozen_components(agent):
    bindings = agent.get("runtime_bindings") or {}
    return {
        k: [
            {"id": item["id"], "version": item["version"], "checksum": item.get("checksum") or s.digest(item)}
            for item in bindings.get(k, [])
        ]
        for k in ("tools", "skills", "mcp_servers")
    }
