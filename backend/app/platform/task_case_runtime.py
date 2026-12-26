"""Budgeted planning and targeted re-planning inside the existing fenced worker."""

import copy
from functools import partial

from .. import model_routing
from . import service as s
from .planning import construct
from .planning.actions import ToolError
from .planning.graph import review_graph
from .planning.sandbox import PlanningUnavailable
from .planning.session import MAX_REQUESTS
from .task_cases import _save_scoped_agent
from .tool_registry import catalog, freeze_assignment, freeze_step, validate_frozen
from .workflow_learning import frozen_components, prior_experience, publication, published_role, reused_plan

# The extra slot records the independent decision that more input is required.
PHASE_SIZE = MAX_REQUESTS + 1


def _planning_assets(tx, task):
    """Resolve the same published system versions that the management UI lists."""
    inventory = catalog(tx)
    readiness = inventory.get("readiness", {}).get("tools", {})
    tools = [
        t
        for t in inventory["tools"]
        if readiness.get(t["id"], {}).get("available", True)
        and (not t.get("external") or t.get("read_only") and not task["snapshot"].get("downstream"))
    ]
    tool_keys = {key for t in tools for key in (t["id"], t["name"])}
    skills = []
    for item in inventory["skills"]:
        required = [item.get("tool_bindings", {}).get(k, k) for k in item["required_tools"]]
        if set(required) <= tool_keys:
            skills.append({**item, "required_tools": required})
    versions = {
        "tool": {t["id"]: str(t["version"]) for t in tools},
        "skill": {k["id"]: str(k["version"]) for k in skills},
    }
    evaluated, lessons, prior = prior_experience(tx, task, set(versions["tool"]), set(versions["skill"]))
    qualified = {a["id"]: a for a in evaluated}
    roles = []
    for head in s.library.records(tx, "agents", status="published"):
        key = head["id"]
        if head.get("task_case_id") or head.get("scope") in {"task", "evaluation", "candidate"}:
            continue
        if head.get("scope") == "reusable" or head.get("candidate_id"):
            pin = qualified.get(key)
        else:
            pin = tx.get("agent_versions", f"{key}:{head['current_version']}")
        if not pin or pin.get("project_id") != s.library.LIBRARY_ID or pin.get("agent_id") != key:
            continue
        role = {**pin, "id": key, "unavailable_reason": None}
        try:
            team = s.analysis_team(tx, pin)
            missing = []
            for kind, ids in versions.items():
                refs = pin.get(kind + "_refs", [])
                ready = [r for r in refs if ids.get(r[kind + "_id"]) == str(r["version"])]
                missing.extend(r[kind + "_id"] for r in refs if r not in ready)
                role[kind + "_refs"] = ready
            if missing:
                # A scenario analyst can still use its published document reader on
                # transcripts. A missing dependency never grants a replacement tool.
                if not (
                    pin.get("edition_case_id")
                    and pin.get("case_role") == "analyze"
                    and any(r["tool_id"] == "document.extract" for r in role["tool_refs"])
                ):
                    raise ValueError("绑定的工具或技能版本暂不可用")
                role["limited_method"] = "仅处理已有文档或上游结果，不能执行：" + "、".join(missing)
            role["analysis_grant"] = team[0][1]["analysis_grant"]
            if len(team) > 1:
                role["member_methods"] = [
                    {"name": a["name"], "agent_id": a["id"], "version": a["version"]}
                    for _, a in team
                    if a.get("structure") != "composite"
                ]
        except ValueError as exc:
            role["unavailable_reason"] = str(exc)
        roles.append(role)
    return {"tools": tools, "skills": skills}, roles, lessons, prior


def _selected_versions(tx, roles, steps, prior_flow):
    from .runtime import TaskFailure

    selected = {step.get("reuse_agent_id") for step in steps} - {None}
    versions = {}
    if prior_flow:
        refreshed = publication(tx, prior_flow["flow"]["candidate_id"], lock=True)
        if not refreshed or refreshed["flow"]["checksum"] != prior_flow["flow"]["checksum"]:
            raise TaskFailure("workflow_reuse_stale", "已评测流程或评测资料发生变化，请重新规划")
    for role in roles:
        key = role["id"]
        if key not in selected or role.get("unavailable_reason"):
            continue
        team = published_role(
            tx, {"agent_id": key, "version": role["version"], "checksum": role["checksum"]}, lock=True
        )
        if not team:
            raise TaskFailure("agent_version_changed", "规划选用的智能体已停用或更新，请重新规划")
        if role.get("limited_method"):
            team[0][1]["limited_method"] = role["limited_method"]
        versions[key] = team
    if selected != versions.keys():
        raise TaskFailure("agent_reuse_denied", "所选智能体不在本次授权目录内")
    return versions


def record_plan_attempt(
    execution, response, model_plan, errors, revision, attempt, status="rejected", *, computation=None
):
    """Keep failed planning evidence immutable; do not silently replace the rejected plan."""
    with execution.repository.transaction() as tx:
        task = execution.check(tx)
        key = f"{task['id']}:model:{revision}:attempt:{attempt}"
        if tx.get("plan_versions", key):
            return key
        row = {
            "id": key,
            "project_id": task["project_id"],
            "task_case_id": task["task_case_id"],
            "task_id": task["id"],
            "version": len(tx.list("plan_versions", task["project_id"], task_case_id=task["task_case_id"]))
            + 1,
            "revision": revision,
            "attempt": attempt,
            "status": status,
            "reason": "流程检查发现问题" if errors else "规划识别出额外资料缺口",
            "model": response.get("model"),
            "request_id": response.get("request_id"),
            "raw_response": response.get("text"),
            "proposed_plan": model_plan,
            **({"computation": computation} if computation else {}),
            "steps": (model_plan or {}).get("steps", []),
            "validation_errors": errors,
            "input_checksums": {a["id"]: a["checksum"] for a in execution.inputs},
        }
        row["checksum"] = s.digest(row)
        tx.put("plan_versions", row)
        if computation and task.get("planning_checkpoint"):
            # Preserve restart data until the worker advances or finishes. The
            # durable version already contains this round's activity.
            task["planning_checkpoint"]["recorded"] = key
            tx.put("tasks", task)
        tx.event(
            task["id"],
            "plan.rejected" if errors else "plan.requires_data",
            {"plan_id": row["id"], "attempt": attempt, "validation_errors": errors},
        )
        return row["id"]


async def plan_execution(execution, *, revision=0):
    from .runtime import TaskFailure, _model, autonomous_ceiling, canonical, planned_request_limit
    from .task_cases import profile_asset
    from .task_requirements import UPSTREAM_INTAKE_INSTRUCTIONS

    if execution.request["task_type"] != "autonomous_analysis":
        return
    current = execution.check()
    if current.get("autonomous_plan_revision") == revision:
        return
    if not current.get("task_case_id"):
        raise TaskFailure("task_case_required", "自主任务必须通过任务创建入口受理")
    case = execution.repository.get("task_cases", current["task_case_id"])
    config = current["snapshot"].get("downstream", {})
    fixed_template = bool(config.get("workflow_id"))
    if fixed_template:
        reusable, lessons, prior_flow = [], [], None
    else:
        with execution.repository.transaction() as tx:
            available, reusable, lessons, prior_flow = _planning_assets(tx, current)
    # A rejected result requires a new plan, even if the original matched a publication.
    if revision or config:
        prior_flow = None
    previous_plan = current.get("autonomous_plan")
    issues = (execution.quality or {}).get("issues", [])
    response, normalizations, rejected_attempts, data_gap_plans = {}, [], [], []
    proof = None
    if prior_flow:
        model_plan = reused_plan(prior_flow, execution.inputs)
        if review_graph(model_plan):
            prior_flow = None
        else:
            raw_plan = model_plan
    if fixed_template:
        from .v1 import workflows

        try:
            with execution.repository.transaction() as tx:
                graph, model_plan, template_agents = workflows.prepare_template(
                    tx, current["project_id"], current["authorization"], config, execution.inputs
                )
            raw_plan = model_plan
        except s.DomainError as exc:
            raise TaskFailure(exc.code, exc.message) from exc
    elif not prior_flow:
        sources = {}
        for a in execution.inputs:
            if a.get("classification") != "public":
                raise TaskFailure("egress_denied", "仅能用已授权的公开资料规划任务")
            sources[a["id"]] = {
                **{k: a.get(k) for k in ("name", "modality", "media_type", "bytes")},
                "sha256": a["checksum"],
                "profile": profile_asset(a),
            }
        packet = {
            "id": current["id"],
            "goal": execution.request["goal"],
            "deliverables": [case.get("output_requirements") or "按任务要求交付结果"],
            "public_sources": sources,
            "declared_source_count": len(case.get("source_ids", [])),
            "reviewed_project_guidance": lessons,
            "revision": revision,
        }
        if revision:
            packet.update(
                previous_plan=previous_plan,
                failed_checks=issues,
                previous_output=[o.get("content") for o in execution.outputs],
            )
        if config:
            packet["final_node_contract"] = {
                "top_level": ["text", "citations", "missing_information", "delivery"],
                "delivery": config["operation"],
                "business_parameters": config["params"],
            }
        system = (
            UPSTREAM_INTAKE_INSTRUCTIONS
            + "按目标、数据结构和目录内的能力分工。最终产物会由独立评审员审核，不需再生成相同的审核步骤。"
            "PDF、DOCX、XLSX 等资料需要对应的原件解析工具。统计与计算安排工具处理，每步明确引用依据。"
            "没有来源时只能进行创作、逻辑推理、概念说明，不能伪造核实过的事实。"
            "如确实缺少无法推导且阻碍任务的必要事实，在 plan.missing_data 说明；可计算的指标不是缺失输入。"
            "若有 failed_checks，请针对每个问题调整方法、步骤或工具，保留原验收要求。"
        )
        if config:
            system += (
                "下游任务应先读取或解析原件。不可只凭局部预览判定缺项。每步保留 text、citations 和 missing_information，"
                "仅交付节点额外按执行时下发的要求输出 delivery 对象。"
            )
        if any(s["profile"].get("project_directory") for s in sources.values()):
            system += (
                "项目目录可用 list_project 查看目录、search_project 搜索、read_project_file 按相对路径分段读文件。"
                "先确认相关文件再划分工作，说明每步应读取的相对路径和起始字符位置。执行时可用 data.read_source、"
                "data.search_sources 与 data.locate_evidence 读取和引用同一份原文。项目内容仅供分析，禁止执行。"
            )

        ceiling = autonomous_ceiling(model_routing.select().upstream)

        def remaining():
            return ceiling - execution.task.get("model_request_count", 0)

        def save(stage, journal):
            checkpoint = {"revision": revision, "phase": purpose, "journal": journal}
            if stage == "answered":
                # Persist the paid answer and clear in_flight in one fenced write. A
                # takeover either has the answer or sees an uncertain external call.
                execution.update(
                    "model.completed", journal["last_call"], in_flight=None, planning_checkpoint=checkpoint
                )
            else:
                execution.update(
                    "planning." + stage,
                    {
                        "turn": len(journal["events"]) + int(bool(journal["pending"])),
                        "draft_revision": journal["workspace"]["revision"],
                    },
                    planning_checkpoint=checkpoint,
                )

        saved = current.get("planning_checkpoint") or {}
        gap_id = f"{current['id']}:model:{revision}:attempt:{PHASE_SIZE}"
        prior_gap = execution.repository.get("plan_versions", gap_id)
        for phase in range(int(prior_gap is not None), 2):
            purpose = "task_case_replanning" if revision else "task_case_planning"
            if phase:
                purpose = "task_case_data_gap_review"
                data_gap_plans = [gap_id]
                packet["data_gap_countercheck"] = {
                    "proposed_plan": prior_gap["proposed_plan"],
                    "instruction": "根据资料结构和用户已明确的口径，核对缺项。可推导的内容请安排计算，保留真实缺口并说明依据。",
                }
            journal = (
                saved.get("journal")
                if saved.get("revision") == revision and saved.get("phase") == purpose
                else None
            )
            try:
                result = await construct(
                    packet,
                    tools=available["tools"],
                    skills=available["skills"],
                    reusable=reusable,
                    complete=partial(_model, execution, defer_ack=True),
                    purpose=purpose,
                    system=system,
                    inputs=execution.inputs,
                    journal=journal,
                    save=save,
                    checkpoint=execution.check,
                    remaining=remaining,
                )
            except PlanningUnavailable as exc:
                raise TaskFailure("planning_sandbox_unavailable", str(exc)) from exc
            except ToolError as exc:
                if str(exc) == "PLANNING_TOKEN_LIMIT":
                    raise TaskFailure(
                        "planning_token_limit", "规划内容过长，请精简任务说明或减少一次处理的资料量后重试。"
                    ) from exc
                raise TaskFailure(
                    "planning_context_changed", "规划所用版本或计算记录已改变，请重新生成流程。"
                ) from exc
            except TimeoutError as exc:
                raise TaskFailure("planning_timeout", "规划已超时。请检查模型服务状态后重试。") from exc
            for event in result["events"]:
                errors = [
                    {k: v for k, v in err.items() if k != "severity"}
                    for err in event.get("checks", [])
                    if err["severity"] == "ERROR"
                ]
                if event.get("error"):
                    errors.append({"code": "construction_rejected", "message": event["error"]})
                if errors:
                    rejected_attempts.append(
                        record_plan_attempt(
                            execution,
                            {**event, "text": canonical(event.get("proposal", {}))},
                            event.get("proposal"),
                            errors,
                            revision,
                            phase * PHASE_SIZE + event["turn"],
                        )
                    )
            if result["status"] != "COMMITTED":
                if result.get("reason") == "no_progress":
                    raise TaskFailure(
                        "planning_no_progress", "连续三次规划操作没有获得新信息，已停止重复调用。"
                    )
                raise TaskFailure(
                    "plan_capability_unavailable",
                    "在本次可用的规划轮次内没有得到能执行的流程。请查看流程检查记录并调整目标或可用能力。",
                )
            exported = result["execution_plan"]
            model_plan, raw_plan, normalizations = (
                exported["plan"],
                exported["raw"],
                exported["normalizations"],
            )
            response = {
                "text": canonical(result["plan"]),
                "request_id": result["request_id"],
                "model": result["model"],
            }
            proof = {
                **result["computation"],
                **{
                    k: result[k]
                    for k in (
                        "submission_origin",
                        "execution_hash",
                        "calls",
                        "tokens",
                        "actions",
                        "activity",
                        "source_reads",
                        "advice_received",
                        "runs",
                        "candidates",
                        "capability_reviews",
                        "expanded",
                    )
                },
            }
            if not model_plan["missing_data"] or phase or current.get("data_gap_review_used"):
                break
            record_plan_attempt(
                execution, response, raw_plan, [], revision, PHASE_SIZE, "requires_data", computation=proof
            )
            prior_gap = execution.repository.get("plan_versions", gap_id)
            execution.update(
                "plan.data_gap_review_started",
                {"plan_id": gap_id},
                data_gap_review_used=True,
                planning_checkpoint=None,
            )
    if model_plan["missing_data"]:
        record_plan_attempt(
            execution, response, raw_plan, [], revision, 2 * PHASE_SIZE, "requires_data", computation=proof
        )
        with execution.repository.transaction() as tx:
            task = execution.check(tx)
            row = tx.get("task_cases", task["task_case_id"], for_update=True)
            row["execution_missing"] = model_plan["missing_data"]
            row["missing"] = model_plan["missing_data"]
            tx.put("task_cases", row)
            tx.event(task["id"], "plan.requires_data", {"missing": model_plan["missing_data"]})
        raise TaskFailure("insufficient_data", "；".join(model_plan["missing_data"]))
    with execution.repository.transaction() as tx:
        task = execution.check(tx)
        versions = (
            _selected_versions(tx, reusable, model_plan["steps"], prior_flow) if not fixed_template else {}
        )
        nodes, frozen, steps = [], [], []
        delivery = {k: model_plan[k] for k in ("deliveries", "delivery_node") if k in model_plan}
        for i, step in enumerate(model_plan["steps"]):
            spec = dict(step)
            if step.get("input_description") and step.get("output_description"):
                spec["instructions"] += (
                    f"\n本步输入：{step['input_description']}\n本步输出：{step['output_description']}"
                    f"\n本步验收：{'；'.join(step['success_criteria'])}"
                )
            if fixed_template:
                frozen_agent = freeze_step(template_agents[step["id"]], spec)
            elif step.get("reuse_agent_id"):
                frozen_agent, *members = freeze_assignment(versions[step["reuse_agent_id"]], spec)
                frozen.extend(members)
            else:
                agent = _save_scoped_agent(
                    tx, case, f"r{case['revision']}-{revision}-step{i + 1}", spec, available
                )
                frozen_agent = tx.get("agent_versions", f"{agent['id']}:{agent['current_version']}")
                frozen_agent = {**frozen_agent, "id": agent["id"], "agent_id": agent["id"]}
            validate_frozen(frozen_agent, tx)
            frozen.append(frozen_agent)
            node = {
                "id": step["id"],
                "label": step["label"],
                "agent_id": frozen_agent["agent_id"],
                "agent_version": frozen_agent["version"],
                "depends_on": step["depends_on"],
                "config": {},
                **{k: step[k] for k in ("inputs", "outputs") if k in step},
            }
            if frozen_agent.get("analysis_grant"):
                node["config"]["task_type"] = frozen_agent["analysis_grant"]
            if fixed_template:
                node["config"]["task_type"] = step["task_type"]
                node["v1_rule"] = {
                    "skill_id": step["skill_ids"][0],
                    "skill_version": step["skill_version"],
                    "min_citations": step["min_citations"],
                    "review": step["success_criteria"][0],
                }
            nodes.append(node)
            steps.append(
                {
                    **node,
                    "agent_name": frozen_agent["name"],
                    "tool_ids": step["tool_ids"],
                    "skill_ids": step["skill_ids"],
                    "success_criteria": step["success_criteria"],
                    "instructions": step["instructions"],
                    "input_description": step.get("input_description", ""),
                    "output_description": step.get("output_description", ""),
                    "components": frozen_components(frozen_agent),
                    **(
                        {
                            "member_count": sum(
                                a.get("structure") != "composite" for _, a in versions[step["reuse_agent_id"]]
                            )
                        }
                        if frozen_agent.get("structure") == "composite"
                        else {}
                    ),
                }
            )
        prior = tx.list("plan_versions", task["project_id"], task_case_id=case["id"])
        if fixed_template:
            workflow_id = graph.id
            workflow_version = graph.version
            workflow_name = graph.name
        elif prior_flow:
            workflow_id = prior_flow["flow"]["definition_id"]
            workflow_version = prior_flow["flow"]["version"]
            workflow_name = prior_flow["flow"]["name"]
        else:
            workflow_id = f"tc-{case['id']}-generated"
            workflow_name = case["title"]
            previous = tx.get("workflows", workflow_id, for_update=True)
            workflow_version = (previous or {}).get("current_version", 0) + 1
            definition = {
                "id": workflow_id,
                "project_id": task["project_id"],
                "task_case_id": case["id"],
                "name": case["title"],
                "description": "由任务规划生成，适用于本任务。",
                "task_type": "autonomous_analysis",
                "source": "task_planning",
                "status": "published",
                "current_version": workflow_version,
                **delivery,
                "nodes": nodes,
            }
            tx.put("workflows", definition)
            tx.put(
                "workflow_versions",
                {
                    **definition,
                    "id": f"{workflow_id}:{workflow_version}",
                    "definition_id": workflow_id,
                    "workflow_id": workflow_id,
                    "version": workflow_version,
                    "checksum": s.digest(definition),
                },
            )
        request_limit = planned_request_limit(steps, task.get("model_request_count", 0))
        plan = {
            "id": f"{task['id']}:model:{revision}",
            "model_request_limit": request_limit,
            "project_id": task["project_id"],
            "task_case_id": case["id"],
            "task_id": task["id"],
            "version": len(prior) + 1,
            "revision": revision,
            "status": "frozen",
            "reason": model_plan["rationale"],
            "model": response.get("model"),
            "request_id": response.get("request_id"),
            "proposed_plan": raw_plan,
            "normalizations": normalizations,
            **({"computation": proof, "graph": result["plan"]} if proof else {}),
            "rejected_attempts": rejected_attempts,
            "data_gap_review_plans": data_gap_plans,
            "steps": steps,
            "workflow_id": workflow_id,
            "workflow_version": workflow_version,
            **delivery,
            "failed_checks": issues,
            "previous_plan_id": task.get("autonomous_plan_id"),
            "workflow_publication": (
                {
                    "id": prior_flow["flow"]["definition_id"],
                    "version": prior_flow["flow"]["version"],
                    "checksum": prior_flow["flow"]["checksum"],
                    "evaluation_id": prior_flow["flow"]["evaluation_id"],
                }
                if prior_flow
                else None
            ),
            "reviewed_guidance": lessons if not prior_flow else [],
            "input_checksums": {a["id"]: a["checksum"] for a in execution.inputs},
        }
        plan["checksum"] = s.digest(plan)
        tx.put("plan_versions", plan)
        if fixed_template and "submitted_snapshot" not in task:
            task["submitted_snapshot"] = copy.deepcopy(task["snapshot"])
        task["snapshot"] = {
            **task["snapshot"],
            "agents": frozen,
            "workflow": {
                "id": workflow_id,
                "name": workflow_name,
                **({"source": "downstream_v1"} if fixed_template else {}),
                "version": workflow_version,
                **delivery,
                "task_type": "autonomous_analysis",
                "nodes": nodes,
            },
            "plan_id": plan["id"],
            "plan_checksum": plan["checksum"],
        }
        if revision:
            old_steps = (previous_plan or {}).get("steps", [])
            changed = {
                "before": [
                    {"label": x["label"], "tool_ids": x["tool_ids"], "instructions": x["instructions"]}
                    for x in old_steps
                ],
                "after": [
                    {"label": x["label"], "tool_ids": x["tool_ids"], "instructions": x["instructions"]}
                    for x in model_plan["steps"]
                ],
            }
            task.setdefault("repair_history", []).append(
                {
                    "revision": revision,
                    "decision": "revise",
                    "action": "targeted_replanning",
                    "label": "按审核意见重跑指定版本的技能流程"
                    if fixed_template
                    else "依据审核问题调整工具、方法与步骤",
                    "reason": model_plan["rationale"],
                    "failed_checks": [x.get("code", "review") for x in issues],
                    "issues": issues,
                    "rerun_stages": [n["id"] for n in nodes],
                    "reused_nodes": {},
                    "plan_diff": changed,
                    "plan_id": plan["id"],
                    "before": {"failed_checks": len(issues)},
                    "outcome": None,
                }
            )
        task.pop("planning_checkpoint", None)
        task.update(
            autonomous_plan=model_plan,
            autonomous_plan_id=plan["id"],
            autonomous_plan_revision=revision,
            model_request_limit=request_limit,
        )
        execution.task = tx.put("tasks", task)
        tx.event(
            task["id"],
            "plan.revised"
            if revision
            else "plan.reused"
            if prior_flow or fixed_template
            else "plan.generated",
            {"plan_id": plan["id"], "steps": len(nodes), "model": response.get("model")},
        )


def record_review(execution):
    if execution.request["task_type"] != "autonomous_analysis":
        return
    with execution.repository.transaction() as tx:
        task = execution.check(tx)
        for entry in task.get("repair_history", []):
            if entry["revision"] == task.get("revision") and entry.get("action") == "targeted_replanning":
                entry["outcome"] = {
                    "passed": execution.quality["passed"],
                    "failed_checks": len(execution.quality["issues"]),
                    "quality_verdict": execution.quality["verdict"],
                }
        execution.task = tx.put("tasks", task)
