"""Published system scenarios and authorized source references. Old task snapshots continue to use their original contracts."""

import json
from functools import lru_cache
from hashlib import sha256
from pathlib import Path

from ..platform import service as s
from ..platform.tool_registry import digest

EDITION = "public-casework-v1"
AUDIT_POLICY = "edition-audit-v2"
STAGES = ("prepare", "analyze", "review")
NAMES = {"prepare": "原始资料核对", "analyze": "专题分析", "review": "独立证据审核"}


@lru_cache(maxsize=64)
def implementation(code, audit_policy=None):
    h = sha256()
    family = {
        "G": ["edition_geo_checks.py"],
        "B": ["edition_archive_checks.py"],
        "T": ["edition_tech_checks.py", "edition_battery.py"],
    }[code[0]]
    modules = ["edition_runtime.py", "edition_verify.py", "edition_files.py", *family]
    if audit_policy == AUDIT_POLICY:
        modules.append("edition_audit.py")
        h.update(audit_policy.encode())
    for name in modules:
        # Preserve the exact bytes and logical names pinned by legacy snapshots.
        filename = "edition_checks.py" if name == "edition_verify.py" else name
        if name == "edition_runtime.py" and audit_policy is None:
            filename = "edition_runtime_v1.py"
        path = Path(__file__).with_name(filename)
        h.update(name.encode())
        h.update(path.read_text(encoding="utf8").encode())
    return h.hexdigest()


@lru_cache(maxsize=1)
def catalog():
    """The shipped thirty case briefs. No customer documents, extracts or answers."""
    return json.loads(Path(__file__).with_name("scenarios.json").read_text(encoding="utf-8"))


def template(case):
    return {
        key: case[key]
        for key in ("id", "title", "goal", "scope", "files", "deliverables", "completion")
        if key in case
    }


def sources(case):
    return {
        "digest": digest(template(case)),
        "input_refs": case.get("input_refs", []),
        "checksums": case.get("checksums", {}),
    }


def profiles(repository):
    return {
        row["scenario_template"]["id"]: row["scenario_template"]
        for row in s.library.records(repository, "workflows", edition_executor=EDITION, status="published")
        if row.get("scenario_template")
    }


def with_sources(case, project):
    # Only migrated deployments can have legacy authorizations for workspace originals.
    binding = (project.get("case_sources") or {}).get(case["id"], {})
    if binding.get("digest") == digest(template(case)):
        return {**case, "input_refs": binding["input_refs"], "checksums": binding["checksums"]}
    return {**case, "input_refs": case.get("input_refs", []), "checksums": case.get("checksums", {})}


def entry(repository, project, code):
    flow = repository.get("workflows", workflow_id(code))
    if flow and flow.get("status") == "published" and "scenario_template" in flow:
        return with_sources(flow["scenario_template"], project)
    return None


def workflow_id(code):
    return f"{s.library.LIBRARY_ID}-edition-{code}"


def role_id(code, stage):
    return f"{s.library.LIBRARY_ID}-edition-{code if stage == 'analyze' else 'shared'}-{stage}"


def _check_published(tx, table, record):
    if not record:
        return
    pin = tx.get(table, f"{record['id']}:{record['current_version']}")
    if not pin or any(
        pin.get(k) != value for k, value in record.items() if k not in {"id", "updated_at", "created_at"}
    ):
        s.fail("asset_conflict", "已有项目定义和已发布版本不一致，请先核对修改", 409)


def provision(tx, case, *, catalogue=None):
    from ..platform.contracts import AgentInput
    from ..platform.tool_registry import catalog
    from .edition_guidance import role_bindings
    from .edition_method import guidance_signature

    project_id = s.library.LIBRARY_ID
    if catalogue is None:
        catalogue = catalog(include_readiness=False)
    changed = {"created": [], "updated": []}
    nodes = []
    code = case["id"]
    for stage in STAGES:
        aid = role_id(code, stage)
        old = tx.get("agents", aid)
        label = case["title"] + "专员" if stage == "analyze" else NAMES[stage]
        agent = AgentInput(
            project_id=project_id,
            name=label,
            description="公开原件专题分析岗位",
            purpose="specialized",
            capabilities=["case_analysis"],
            modalities=["structured"],
            tool_ids=["case_analysis"],
            model_policy="cloud",
            parameters={"case_stage": stage},
            instructions=NAMES[stage] + "须以冻结的项目公开资料及可定位的证据为依据。",
        ).model_dump()
        if stage != "prepare":
            agent.update(role_bindings(stage, code, catalogue))
        if stage == "analyze":
            analysis_grants = {
                "tools": [*agent["tool_ids"], *(ref["tool_id"] for ref in agent["tool_refs"])],
                "skills": [ref["skill_id"] for ref in agent["skill_refs"]],
            }
        agent.update(
            id=aid,
            built_in=True,
            case_role=stage,
            edition_case_id=code if stage == "analyze" else None,
            status="published",
            explicit_workflow_only=True,
            edition_executor=EDITION,
        )
        if old and (old.get("edition_executor") != EDITION or old["status"] != "published"):
            s.fail("asset_conflict", "新版协作岗位标识已占用或被停用", 409)
        if not old or any(old.get(k) != v for k, v in agent.items()):
            _check_published(tx, "agent_versions", old)
            changed["updated" if old else "created"].append(aid)
            version = (old or {}).get("current_version", 0) + 1
            agent["current_version"] = version
            tx.put("agents", agent)
            tx.put(
                "agent_versions",
                {
                    **agent,
                    "id": f"{aid}:{version}",
                    "agent_id": aid,
                    "definition_id": aid,
                    "version": version,
                    "checksum": digest(agent),
                },
            )
        else:
            version = old["current_version"]
        nodes.append(
            {
                "id": stage,
                "label": label,
                "agent_id": aid,
                "agent_version": version,
                "depends_on": list(STAGES[: STAGES.index(stage)]),
                "config": {},
            }
        )
    wid = workflow_id(code)
    flow = {
        "id": wid,
        "name": case["title"],
        "project_id": project_id,
        "status": "published",
        "task_type": "case_analysis",
        "description": "核对公开原件、专题分析和独立审核",
        "edition_executor": EDITION,
        "scenario_template": {
            **template(case),
            **{k: case[k] for k in ("input_refs", "checksums") if k in case},
        },
        "edition_guidance": guidance_signature(),
        "edition_analysis_grants": analysis_grants,
        "nodes": nodes,
    }
    old = tx.get("workflows", wid)
    if old and (old.get("edition_executor") != EDITION or old["status"] != "published"):
        s.fail("asset_conflict", "新版协作流程标识已占用或被停用", 409)
    if not old or any(old.get(k) != v for k, v in flow.items()):
        _check_published(tx, "workflow_versions", old)
        changed["updated" if old else "created"].append(wid)
        version = (old or {}).get("current_version", 0) + 1
        flow["current_version"] = version
        tx.put("workflows", flow)
        tx.put(
            "workflow_versions", {**flow, "id": f"{wid}:{version}", "definition_id": wid, "version": version}
        )
    return changed


def verify_team(workflow, agents, code):
    from .edition_guidance import skill_for
    from .edition_method import supported_signature

    if workflow.get("definition_id") != workflow_id(code) or workflow.get("edition_executor") != EDITION:
        s.fail("case_team_invalid", "用例流程与新版冻结合同不符", 422)
    by_id = {agent["agent_id"]: agent for agent in agents}
    signed = workflow.get("edition_guidance")
    if signed and not supported_signature(signed):
        s.fail("case_team_invalid", "请先升级本用例的证据工具与技能版本", 422)
    if [n["id"] for n in workflow["nodes"]] != list(STAGES):
        s.fail("case_team_invalid", "用例需要解析、分析、审核三个节点", 422)
    for i, node in enumerate(workflow["nodes"]):
        aid = role_id(code, node["id"])
        agent = by_id.get(aid, {})
        stage = node["id"]
        if signed and stage != "prepare":
            skills = agent.get("skill_refs", [])
            if len(skills) != 1 or skills[0]["skill_id"] != skill_for(stage, code):
                s.fail("case_team_invalid", "公开原件岗位未冻结对应的方法技能", 422)
        if (
            node["agent_id"] != aid
            or node.get("depends_on") != list(STAGES[:i])
            or node.get("config")
            or agent.get("edition_executor") != EDITION
            or agent.get("case_role") != node["id"]
            or agent.get("parameters") != {"case_stage": node["id"]}
            or agent.get("project_id") != s.library.LIBRARY_ID
            or agent.get("model_policy") != "cloud"
            or agent.get("tool_ids") != ["case_analysis"]
            or not agent.get("built_in")
            or node["agent_version"] != agent.get("version")
        ):
            s.fail("case_team_invalid", "新版用例的岗位、权限或依赖关系已变化", 422)


def freeze(case, inputs, body):
    if body["mode"] != "cloud" or body["case_scope"] != "project" or body.get("use_project_knowledge"):
        s.fail("case_source_scope", "此版用例采用模型调用，使用本项目随包公开原件。", 422)
    if not case.get("input_refs") or {a["id"] for a in inputs} != set(case["input_refs"]):
        s.fail("case_source_scope", "请使用新版案例所列的全部公开原件。", 422)
    for asset in inputs:
        if asset.get("classification") != "public" or asset["checksum"] != case["checksums"].get(asset["id"]):
            s.fail("input_changed", "案例资料的授权或版本已发生变化", 409)
    return {
        "case_id": case["id"],
        "edition": EDITION,
        "scope": "project",
        "profile": case,
        "audit_policy": AUDIT_POLICY,
        "signature": implementation(case["id"], AUDIT_POLICY),
    }


def upgrade(case_id, user, repository):
    from ..platform.tool_registry import catalog as tool_catalog
    from .edition_guidance import skill_for

    if user["role"] != "admin":
        s.fail("permission_denied", "仅管理员可以更新系统场景", 403)
    with repository.transaction() as tx:
        tx.lock_project_initialization()
        cases = {**catalog(), **profiles(tx)}
        if case_id and case_id not in cases:
            s.fail("case_not_found", "此场景不在当前目录", 404)
        selected = [cases[case_id]] if case_id else cases.values()
        catalogue = tool_catalog(include_readiness=False)
        changes = {"created": [], "updated": []}
        skills = {skill["id"] for skill in catalogue["skills"] if not skill["external"]}
        for case in selected:
            code = case["id"]
            if any(skill_for(stage, code) not in skills for stage in ("analyze", "review")):
                if case_id:
                    s.fail("missing_skill", "该场景所需的技能暂不可用，请恢复对应的技能文档。", 409)
                changes.setdefault("unavailable", []).append(code)
                continue
            for key, ids in provision(tx, case, catalogue=catalogue).items():
                changes[key].extend(ids)
        if changes["created"] or changes["updated"]:
            s.audit(
                tx, s.library.LIBRARY_ID, "casework.edition_roles_upgraded", case_id or "*", user, changes
            )
        return changes


def directory(project, repository):
    from .edition_method import guidance_signature

    pid = s.library.LIBRARY_ID
    try:
        cases = catalog()
    except (OSError, ValueError):
        cases = profiles(repository)
    flows = repository.project_records_by_id("workflows", pid, (workflow_id(code) for code in cases))
    versions = repository.project_records_by_id(
        "workflow_versions",
        pid,
        (
            f"{wid}:{flow['current_version']}"
            for wid, flow in flows.items()
            if flow.get("status") == "published"
        ),
    )
    pins = {version["definition_id"]: version for version in versions.values()}
    signature = guidance_signature()
    entries = []
    for code, metadata in sorted(cases.items()):
        wid = workflow_id(code)
        pin = pins.get(wid, {})
        case = with_sources(pin.get("scenario_template", metadata), project)
        grants = pin.get("edition_analysis_grants") or {}
        role = {
            "stage": "analyze",
            "case_id": code,
            "operation": "基于冻结原件的专题分析",
            "duty": case["goal"],
            "inputs": case["files"],
            "outputs": [case["deliverables"]],
            "acceptance": [case.get("completion") or case["scope"]],
            "grants": grants.get("tools", ["case_analysis"] if pin else []),
            "skills": grants.get("skills", []),
            "shared_cases": [code],
        }
        entries.append(
            {
                "id": code,
                "title": case["title"],
                "inputs": case["files"],
                "outputs": [case["deliverables"]],
                "edition": EDITION,
                "scope_note": case["scope"],
                "role_contract": role,
                "published": bool(pin),
                "requires_inputs": not case["input_refs"],
                "tools_current": pin.get("edition_guidance") == signature,
                "workflow_id": wid,
                "case_request": {
                    "name": case["title"],
                    "goal": case["goal"],
                    "input_refs": case.get("input_refs", []),
                },
                "specialists": list(NAMES.values()),
            }
        )
    return entries
