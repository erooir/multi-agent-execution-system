"""Versioned assets, task intake, project policy and governed improvement."""

from __future__ import annotations

import copy
import hashlib
import json
import logging
import os
import uuid
from collections import Counter
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from pathlib import Path
from threading import Lock

from pydantic import ValidationError

from .contracts import (
    CASE_DOCUMENT_MEDIA_TYPES,
    AgentInput,
    AssetInput,
    TaskInput,
    ToolParameters,
    WorkflowInput,
    is_file_index,
)
from .db import QUEUE_AGING_SECONDS, QUEUE_POLICY_VERSION, ROOT, TERMINAL, json_scalar, now, repo, tables
from .tool_registry import freeze_bindings, permissions, validate_frozen

ASSET_DIR = ROOT / ".local" / "platform-assets"
log = logging.getLogger(__name__)
TOOLS = {
    "autonomous_analysis",
    "structured_transform",
    "source_summary",
    "text_analysis",
    "image_inspect",
    "image_ocr",
    "image_understand",
    "case_analysis",
}
CAPABILITIES = [
    {
        "id": "autonomous_analysis",
        "name": "自主任务分析",
        "modalities": ["text", "structured", "image", "audio", "video"],
        "available": True,
        "modes": ["cloud"],
        "tool_id": "autonomous_analysis",
        "description": "依据用户目标规划依赖图，并行执行独立步骤，调用授权工具并自动审核修订",
    },
    {
        "id": "structured_transform",
        "name": "结构化数据整理",
        "modalities": ["structured", "text"],
        "available": True,
        "modes": ["local", "rehearsal"],
        "tool_id": "structured_transform",
        "description": "本地 JSON / CSV 校验、筛选、去重和排序；需要模型自主分析表格时请选择文本分析与云端模式",
    },
    {
        "id": "source_summary",
        "name": "来源文本整理",
        "modalities": ["text", "structured"],
        "available": True,
        "modes": ["local", "cloud", "rehearsal"],
        "tool_id": "source_summary",
        "description": "本地提取原文片段；云端摘要需公开数据授权",
    },
    {
        "id": "text_analysis",
        "name": "文本分析",
        "modalities": ["text", "structured"],
        "available": True,
        "modes": ["local", "cloud", "rehearsal"],
        "tool_id": "text_analysis",
        "description": "本地为提取式整理；云端工具型 Agent 可自主分析文本和表格，选择已授权工具及技能",
    },
    {
        "id": "image_inspect",
        "name": "图像文件检查",
        "modalities": ["image"],
        "available": True,
        "modes": ["local", "rehearsal"],
        "tool_id": "image_inspect",
        "description": "解码、格式、尺寸和色彩模式，不等同于图像理解",
    },
    {
        "id": "image_ocr",
        "name": "图片 OCR",
        "modalities": ["image"],
        "available": True,
        "modes": ["local", "rehearsal"],
        "tool_id": "image_ocr",
        "description": "本地 RapidOCR 实际识别中英文文字，输出区域和真实置信度；无需外发图片",
    },
    {
        "id": "image_understand",
        "name": "图像理解",
        "modalities": ["image"],
        "available": True,
        "modes": ["cloud"],
        "tool_id": "image_understand",
        "description": "云端视觉模型理解公开图片；原图经统一预算网关发送并独立评审",
    },
    {
        "id": "audio_transcribe",
        "name": "音频转写",
        "modalities": ["audio"],
        "available": False,
        "modes": [],
        "description": "独立转写入口未发布；用例研判可使用已预配的离线转录模型",
    },
    {
        "id": "video_analyze",
        "name": "视频理解",
        "modalities": ["video"],
        "available": False,
        "modes": [],
        "description": "用例可解码抽帧、音轨转录；独立通用视频语义任务尚未开放",
    },
    {
        "id": "case_analysis",
        "name": "用例协作分析",
        "modalities": ["text", "structured", "image", "audio", "video"],
        "available": True,
        "modes": ["local", "cloud"],
        "tool_id": "case_analysis",
        "description": "同一三节点用例支持本地确定性工具或云端领域Agent；节点输入输出合同一致",
    },
]


class DomainError(ValueError):
    def __init__(self, code, message, status=400):
        super().__init__(message)
        self.code, self.message, self.status = code, message, status


def fail(code, message, status=400):
    raise DomainError(code, message, status)


def digest(value):
    return hashlib.sha256(
        json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    ).hexdigest()


def timestamp(value):
    try:
        parsed = datetime.fromisoformat(value)
        if parsed.tzinfo is None:
            raise ValueError()
        return parsed.astimezone(UTC)
    except (AttributeError, TypeError, ValueError):
        fail("invalid_timestamp", "时间必须为含时区的 ISO8601 格式", 422)


def project_access(project_id, user, write=False, repository=None):
    repository = repository or repo
    project = repository.get("projects", project_id, for_update=write and repository.connection is not None)
    if not project:
        fail("not_found", "项目不存在", 404)
    if user.get("role") != "admin" and user["id"] not in project.get("members", []):
        fail("permission_denied", "没有此项目的访问权限", 403)
    if write and user.get("role") not in ("admin", "operator"):
        fail("permission_denied", "当前身份只允许读取", 403)
    return project


def required(kind, record_id, user, write=False, repository=None):
    repository = repository or repo
    record = repository.get(kind, record_id)
    if not record:
        fail("not_found", "记录不存在", 404)
    project_access(record["project_id"], user, write, repository)
    if kind == "tasks" and record.get("deleted_at"):
        fail("not_found", "任务已删除", 404)
    if write and repository.connection is not None:
        record = repository.get(kind, record_id, for_update=True)
    return record


def visible(kind, user, repository=None):
    repository = repository or repo
    projects = {
        p["id"]
        for p in repository.list("projects")
        if user["role"] == "admin" or user["id"] in p.get("members", [])
    }
    return [r for r in repository.list(kind) if r.get("project_id") in projects]


def operational_metrics(
    user, repository=None, *, project_id=None, window_hours=24, include_rehearsal=False, current_time=None
):
    """Aggregate persisted evidence; never infer missing finish times or hidden projects."""
    repository = repository or repo
    current = current_time or datetime.now(UTC)
    start = current - timedelta(hours=window_hours)
    if project_id is not None:
        project_access(project_id, user, repository=repository)
        project_ids = [project_id]
    else:
        project_ids = sorted(
            project["id"]
            for project in repository.list("projects")
            if user.get("role") == "admin" or user["id"] in project.get("members", [])
        )
    tasks = repository.operational_tasks(project_ids)
    excluded_rehearsal = 0
    if not include_rehearsal:
        excluded_rehearsal = sum(task.get("mode") == "rehearsal" for task in tasks)
        tasks = [task for task in tasks if task.get("mode") != "rehearsal"]

    def parsed(value):
        try:
            return timestamp(value)
        except DomainError:
            return None

    def percentile(samples, quantile):
        if not samples:
            return None
        values = sorted(samples)
        position = (len(values) - 1) * quantile
        lower = int(position)
        upper = min(lower + 1, len(values) - 1)
        return round(values[lower] + (values[upper] - values[lower]) * (position - lower), 3)

    status_counts = Counter(task["status"] for task in tasks)
    active = [task for task in tasks if task["status"] not in TERMINAL]
    waiting = [
        task
        for task in active
        if not task.get("lease_owner") or task.get("lease_until", 0) < current.timestamp()
    ]
    queue_by_class = {"batch": 0, "interactive": 0}
    waiting_ages = []
    for task in waiting:
        service_class = task.get("service_class") or "batch"
        queue_by_class[service_class if service_class in queue_by_class else "batch"] += 1
        # Recovery wait starts at lease expiry, not at the original task's intake.
        if task.get("lease_token", 0) and task.get("lease_until", 0):
            wait_start = datetime.fromtimestamp(task["lease_until"], UTC)
        elif task.get("lease_token", 0):
            wait_start = parsed(task.get("updated_at"))
        else:
            wait_start = parsed(task.get("created_at"))
        if wait_start is not None:
            waiting_ages.append(max(0, (current - wait_start).total_seconds()))

    durations, failure_reasons = [], Counter()
    excluded = 0
    for task in tasks:
        if task["status"] not in TERMINAL:
            continue
        finished = parsed(task.get("finished_at"))
        created = parsed(task.get("created_at"))
        if finished is None:
            # Old cancellation records may lack finished_at. updated_at can also
            # change for maintenance, so it is never substituted as a measurement.
            excluded += 1
            continue
        if not start <= finished <= current:
            continue
        if task["status"] in {"failed", "partial"}:
            failure_reasons[task.get("reason_code") or "unspecified"] += 1
        if created is None or created > finished:
            excluded += 1
            continue
        durations.append((finished - created).total_seconds())

    workers = repository.list("workers")
    global_workers = user.get("role") == "admin" and project_id is None
    if not global_workers:
        active_ids = {task["id"] for task in active}
        lease_owners = {task.get("lease_owner") for task in active}
        workers = [
            worker
            for worker in workers
            if worker["id"] in lease_owners or active_ids.intersection(worker.get("active_task_ids", []))
        ]
    worker_counts = Counter()
    for worker in workers:
        heartbeat = parsed(worker.get("heartbeat_at"))
        age = (current - heartbeat).total_seconds() if heartbeat else None
        health = (
            "stopped"
            if worker.get("status") == "stopped"
            else "online"
            if age is not None and 0 <= age < 45
            else "stale"
        )
        worker_counts[health] += 1
    return {
        "generated_at": current.isoformat(),
        "window": {"start": start.isoformat(), "end": current.isoformat(), "hours": window_hours},
        "project_ids": project_ids,
        "include_rehearsal": include_rehearsal,
        "excluded_rehearsal_count": excluded_rehearsal,
        "counts": {
            "total": len(tasks),
            "queued": len(waiting),
            "active": len(active) - len(waiting),
            "terminal": len(tasks) - len(active),
        },
        "status_counts": dict(sorted(status_counts.items())),
        "queue": {
            "waiting_count": len(waiting),
            "oldest_wait_seconds": round(max(waiting_ages), 3) if waiting_ages else None,
            "by_service_class": queue_by_class,
        },
        "latency": {
            "sample_count": len(durations),
            "p50_seconds": percentile(durations, 0.5),
            "p95_seconds": percentile(durations, 0.95),
            "excluded_count": excluded,
        },
        "failure_reasons": [
            {"reason_code": reason, "count": count}
            for reason, count in sorted(failure_reasons.items(), key=lambda item: (-item[1], item[0]))
        ],
        "workers": {
            "scope": "global" if global_workers else "project_associated",
            "total": len(workers),
            **{key: worker_counts[key] for key in ("online", "stale", "stopped")},
        },
        "scheduling": {
            "policy_version": QUEUE_POLICY_VERSION,
            "aging_seconds": QUEUE_AGING_SECONDS,
            "preemptive": False,
            "order": ["cancel_requested", "lease_recovery", "aged_batch", "interactive", "batch"],
        },
    }


def audit(tx, project_id, action, entity_id, user, detail=None):
    return tx.put(
        "audits",
        {
            "project_id": project_id,
            "action": action,
            "entity_id": entity_id,
            "actor": user["id"],
            "detail": detail or {},
        },
    )


def capability_view(record):
    return {key: value for key, value in record.items() if key != "draft_spec"}


def capability_definitions(project_id, user, repository=None):
    repository = repository or repo
    project_access(project_id, user, repository=repository)
    return [capability_view(item) for item in repository.list("capability_definitions", project_id)]


def capability_versions(definition_id, user, repository=None):
    repository = repository or repo
    required("capability_definitions", definition_id, user, repository=repository)
    return repository.list("capability_versions", definition_id=definition_id)


def capability_catalog(project_id, user, repository=None):
    repository = repository or repo
    project_access(project_id, user, repository=repository)
    from .tool_registry import catalog

    return {"capabilities": CAPABILITIES, **catalog(project_id, repository)}


def import_skill(package, project_id, user, repository=None):
    repository = repository or repo
    from . import capability_service

    return capability_service.import_skill(package, project_id, user, repository)


def create_http_tool(body, user, repository=None):
    repository = repository or repo
    from . import capability_service

    return capability_service.create_http_tool(body, user, repository)


def create_native_toolkit(body, user, repository=None):
    repository = repository or repo
    from . import capability_service

    return capability_service.create_native_toolkit(body, user, repository)


def create_mcp_server(body, user, repository=None):
    repository = repository or repo
    from . import capability_service

    return capability_service.create_mcp_server(body, user, repository)


async def discover_mcp(definition_id, user, repository=None):
    repository = repository or repo
    from . import capability_service

    return await capability_service.discover_mcp(definition_id, user, repository)


def publish_capability(definition_id, user, repository=None, tool_bindings=None):
    repository = repository or repo
    from . import capability_service

    return capability_service.publish(definition_id, user, repository, tool_bindings)


def capability_action(definition_id, action_name, user, repository=None):
    repository = repository or repo
    from . import capability_service

    return capability_service.action(definition_id, action_name, user, repository)


def bootstrap_projects(user, repository=None):
    repository = repository or repo

    def accessible(tx):
        return [p for p in tx.list("projects") if user["role"] == "admin" or user["id"] in p["members"]]

    projects = accessible(repository)
    if projects or user["role"] not in ("admin", "operator"):
        return projects
    with repository.transaction() as tx:
        tx.lock_project_initialization()
        projects = accessible(tx)
        if not projects and not any(
            record.get("action") == "project.deleted"
            and (user["role"] == "admin" or user["id"] in record.get("detail", {}).get("former_members", []))
            for record in tx.list("audits", "platform")
        ):
            # Only executable templates are initialized, never runs or input data.
            projects = [
                create_project({"name": "我的工作空间", "description": "独立项目权限和任务数据"}, user, tx)
            ]
        return projects


def active_project_runs(project_ids, repository):
    current = datetime.now(UTC).timestamp()
    return {
        task["project_id"]
        for task in repository.operational_tasks(project_ids)
        if task["status"] not in TERMINAL
        and (
            task["status"] in {"planning", "running", "evaluating", "revising"}
            or (task.get("lease_owner") and (task.get("lease_until") or 0) >= current)
        )
    }


def delete_project(project_id, user, repository=None):
    from sqlalchemy import select

    repository = repository or repo
    if user["role"] != "admin":
        fail("permission_denied", "只有平台管理员可以永久删除工作空间", 403)
    with repository.transaction() as tx:
        # Worker claims use the same gate. Project writes lock the project row.
        tx.lock_project_initialization()
        project = project_access(project_id, user, True, tx)
        if active_project_runs([project_id], tx):
            fail("project_running", "工作空间有任务正在运行，暂不能删除", 409)
        owned_files = []
        assets = tables["data_assets"]
        for row in tx.list("data_assets", project_id):
            reference = row.get("content_ref")
            if not reference:
                continue
            path = Path(reference)
            if path.name != row["id"] or path.is_symlink() or path.resolve().parent != ASSET_DIR.resolve():
                continue
            shared = tx.connection.scalar(
                select(assets.c.id)
                .where(
                    assets.c.project_id != project_id,
                    json_scalar(tx.engine, assets.c.payload, "content_ref") == reference,
                )
                .limit(1)
            )
            if not shared:
                owned_files.append(path)
        tx.delete_project_records(project_id)
        audit(tx, "platform", "project.deleted", project_id, user, {"former_members": project["members"]})
    for path in owned_files:
        try:
            path.unlink(missing_ok=True)
        except OSError:
            log.warning("Deleted workspace asset file could not be removed")


def rename_project(project_id, name, user, repository=None):
    repository = repository or repo
    with repository.transaction() as tx:
        project = project_access(project_id, user, True, tx)
        if project["name"] != name:
            previous_name = project["name"]
            project = tx.put("projects", {**project, "name": name})
            audit(
                tx,
                project_id,
                "project.renamed",
                project_id,
                user,
                {"previous_name": previous_name, "name": name},
            )
        return project


def create_project(body, user, repository=None):
    repository = repository or repo
    if user["role"] not in ("admin", "operator"):
        fail("permission_denied", "只读身份不能创建项目", 403)
    with repository.transaction() as tx:
        project = tx.put(
            "projects", {**body, "members": [user["id"]], "owner_id": user["id"], "status": "active"}
        )
        seed_templates(tx, project["id"])
        audit(tx, project["id"], "project.created", project["id"], user)
        return project


def seed_templates(tx, project_id):
    """Executable, published tool definitions; no demo tasks or fabricated metrics."""
    for capability in (
        item
        for item in CAPABILITIES
        if item["available"] and item["id"] not in {"case_analysis", "autonomous_analysis"}
    ):
        agent_id = f"{project_id[:12]}-{capability['id']}"
        workflow_id = f"{project_id[:12]}-flow-{capability['id']}"
        if tx.get("agents", agent_id) or tx.get("workflows", workflow_id):
            continue
        agent = AgentInput(
            project_id=project_id,
            name=capability["name"],
            description=capability["description"],
            capabilities=[capability["id"]],
            modalities=capability["modalities"],
            tool_ids=[capability["id"]],
            model_policy="cloud" if "cloud" in capability["modes"] else "local",
        ).model_dump()
        if capability["id"] in {"source_summary", "text_analysis"}:
            from .tool_registry import DEFINITIONS, catalog

            available = catalog(project_id, tx)
            base_tool_ids = {item[0] for item in DEFINITIONS}
            base_tool_names = {item[1] for item in DEFINITIONS}
            agent.update(
                execution_strategy="tool_agent",
                tool_refs=[
                    {"tool_id": item["id"], "version": item["version"]}
                    for item in available["tools"]
                    if item["id"] in base_tool_ids
                ],
                skill_refs=[
                    {"skill_id": item["id"], "version": item["version"]}
                    for item in available["skills"]
                    if not set(item["required_tools"]) - (base_tool_ids | base_tool_names)
                ],
            )
            agent["runtime_bindings"] = freeze_bindings(agent, tx)
        agent.update(id=agent_id, status="published", current_version=1, built_in=True)
        tx.put("agents", agent)
        tx.put(
            "agent_versions",
            {
                **agent,
                "id": f"{agent_id}:1",
                "definition_id": agent_id,
                "agent_id": agent_id,
                "version": 1,
                "checksum": digest(agent),
            },
        )
        wf = {
            "id": workflow_id,
            "project_id": project_id,
            "name": capability["name"],
            "description": "可复用的单智能体流程",
            "task_type": capability["id"],
            "nodes": [
                {
                    "id": "process",
                    "label": capability["name"],
                    "agent_id": agent_id,
                    "agent_version": 1,
                    "depends_on": [],
                    "config": {},
                }
            ],
            "status": "published",
            "current_version": 1,
        }
        tx.put("workflows", wf)
        tx.put(
            "workflow_versions", {**wf, "id": f"{workflow_id}:1", "definition_id": workflow_id, "version": 1}
        )


def validate_agent(body, tx, agent_id=None):
    ToolParameters.model_validate(body.get("parameters", {}))
    if set(body["tool_ids"]) - TOOLS:
        fail("tool_not_allowed", "包含未登记工具")
    if body.get("execution_strategy") == "tool_agent" and (
        body["model_policy"] != "cloud" or not body.get("tool_refs")
    ):
        fail("invalid_agent_strategy", "工具型智能体需要云模型政策和已授权工具")
    if body.get("executor_bindings"):
        from ..casework.executors.registry import binding as executor_binding

        managed = tx.get("agents", agent_id) if agent_id else None
        stage = body.get("parameters", {}).get("case_stage")
        code = body.get("parameters", {}).get("case_scope")
        if (
            not managed
            or not managed.get("built_in")
            or managed.get("case_role") != stage
            or body["executor_bindings"] != executor_binding(stage, code)
        ):
            fail("invalid_agent_strategy", "领域执行器绑定只能由用例协作组升级发布", 422)
    if body.get("tool_refs") or body.get("skill_refs"):
        try:
            freeze_bindings(body, tx)
        except ValueError as exc:
            fail(str(exc), "工具或技能版本不可用，或技能所需工具未获授权", 422)
    if body["structure"] == "atomic" and body["members"]:
        fail("invalid_composite", "元智能体不能包含成员")
    if body["structure"] == "composite" and not body["members"]:
        fail("invalid_composite", "复合智能体必须包含成员")

    def walk(ref, chain, depth):
        if depth > 4 or ref["agent_id"] in chain:
            fail("invalid_composite", "复合智能体存在循环或超过4层")
        member = tx.get("agent_versions", f"{ref['agent_id']}:{ref['version']}")
        definition = tx.get("agents", ref["agent_id"])
        if not member or not definition or definition["status"] != "published":
            fail("unpublished_dependency", "成员必须绑定已发布的可用版本")
        if member["project_id"] != body["project_id"]:
            fail("permission_denied", "复合成员不能跨项目", 403)
        if permissions(member) - permissions(body):
            fail("permission_denied", "成员工具超出复合边界授权", 403)
        for child in member.get("members", []):
            walk(child, chain | {ref["agent_id"]}, depth + 1)

    for ref in body["members"]:
        walk(ref, {agent_id} if agent_id else set(), 1)


def save_agent(body, user, agent_id=None, repository=None, *, interview=False):
    repository = repository or repo
    body = AgentInput.model_validate(body).model_dump()
    if body.get("management_profile") is None:
        body.pop("management_profile", None)
    with repository.transaction() as tx:
        project_access(body["project_id"], user, True, tx)
        old = required("agents", agent_id, user, True, tx) if agent_id else {}
        if old.get("project_id", body["project_id"]) != body["project_id"]:
            fail("immutable_project", "不能移动智能体所属项目")
        if old.get("status") in ("retired", "destroyed"):
            fail("invalid_state", "退役或销毁的智能体不可编辑", 409)
        if body.get("management_profile"):
            previous_method = (old.get("management_profile") or {}).get("creation_method", "manual")
            body["management_profile"]["creation_method"] = "interview" if interview else previous_method
        elif not old.get("management_profile"):
            body["management_profile"] = {
                "business": "general",
                "creation_method": "manual",
                "reason": "通用任务能力",
            }
        validate_agent(body, tx, agent_id)
        result = tx.put(
            "agents", {**old, **body, "status": "draft", "current_version": old.get("current_version", 0)}
        )
        audit(tx, body["project_id"], "agent.saved", result["id"], user)
        return result


def agent_action(agent_id, action, user, repository=None):
    repository = repository or repo
    with repository.transaction() as tx:
        agent = required("agents", agent_id, user, True, tx)
        status = agent["status"]
        if status == "destroyed":
            fail("invalid_state", "智能体已经销毁", 409)
        if action == "publish":
            if status == "retired":
                fail("invalid_state", "退役智能体不能发布", 409)
            validate_agent(agent, tx, agent_id)
            if agent.get("tool_refs") or agent.get("skill_refs"):
                agent["runtime_bindings"] = freeze_bindings(agent, tx)
            else:
                agent.pop("runtime_bindings", None)
            version = (
                max((v["version"] for v in tx.list("agent_versions", definition_id=agent_id)), default=0) + 1
            )
            agent.update(current_version=version, status="published")
            tx.put(
                "agent_versions",
                {
                    **agent,
                    "id": f"{agent_id}:{version}",
                    "definition_id": agent_id,
                    "agent_id": agent_id,
                    "version": version,
                    "checksum": digest(agent),
                },
            )
        elif action == "disable":
            if status != "published":
                fail("invalid_state", "只有已发布智能体可以停用", 409)
            agent["status"] = "disabled"
        elif action == "enable":
            if status != "disabled":
                fail("invalid_state", "只有停用智能体可以启用", 409)
            agent["status"] = "published"
        elif action == "retire":
            agent["status"] = "retired"
        elif action == "destroy":
            workflows = [
                w
                for w in tx.list("workflows", agent["project_id"])
                if any(n["agent_id"] == agent_id for n in w["nodes"])
            ]
            composites = [
                a
                for a in tx.list("agents", agent["project_id"])
                if a["status"] != "destroyed" and any(m["agent_id"] == agent_id for m in a.get("members", []))
            ]
            active = [
                t
                for t in tx.list("tasks", agent["project_id"])
                if t["status"] not in TERMINAL
                and any(
                    a.get("agent_id", a["id"]) == agent_id for a in t.get("snapshot", {}).get("agents", [])
                )
            ]
            if workflows or composites or active:
                fail("reference_protected", "仍被流程、复合定义或运行任务引用，不能销毁", 409)
            agent["status"] = "destroyed"
        else:
            fail("invalid_action", "未知生命周期操作")
        result = tx.put("agents", agent)
        audit(tx, agent["project_id"], f"agent.{action}", agent_id, user)
        return result


def order_workflow_nodes(nodes):
    """Check common DAG constraints. Only planned flows require a single delivery node."""
    ids = {n["id"] for n in nodes}
    if len(ids) != len(nodes):
        return [], [{"code": "duplicate_node_id", "message": "节点 ID 必须唯一"}]
    errors = []
    for node in nodes:
        deps = node["depends_on"]
        if len(set(deps)) != len(deps) or any(dep not in ids for dep in deps):
            errors.append({"code": "invalid_dependency", "node": node["id"], "dependencies": deps})
    if errors:
        return [], errors
    ordered = []
    completed = set()
    while len(completed) < len(nodes):
        ready = [n for n in nodes if n["id"] not in completed and set(n["depends_on"]) <= completed]
        if not ready:
            return [], [{"code": "dependency_cycle", "nodes": sorted(ids - completed)}]
        completed.update(node["id"] for node in ready)
        ordered.extend(ready)
    return ordered, []


def validate_nodes(nodes, tx, project_id):
    ordered, errors = order_workflow_nodes(nodes)
    if errors:
        fail("invalid_graph", errors[0].get("message", "流程存在循环、重复或缺失依赖"))
    for node in ordered:
        agent = tx.get("agents", node["agent_id"])
        if not agent or agent["project_id"] != project_id or agent["status"] != "published":
            fail("unpublished_dependency", "流程节点需要同项目已发布智能体")
        allowed = {
            "operation",
            "select_fields",
            "filter",
            "sort_by",
            "descending",
            "deduplicate",
            "max_chars",
            "min_confidence",
        }
        config = node.get("config", {})
        ToolParameters.model_validate(config)
        if set(config) - allowed:
            fail("invalid_config", "节点配置含未授权字段")
        if config.get("operation", "normalize") not in {
            "normalize",
            "select",
            "deduplicate",
            "sort",
            "filter",
        }:
            fail("invalid_config", "未登记的结构化操作")
        node["agent_version"] = agent["current_version"]


def persist_workflow(tx, definition, user, *, publish):
    """Write a validated definition and, on publication, its immutable version under the project lock."""
    version = definition.get("current_version", 0)
    template = definition.get("source") == "downstream_v1"
    if publish:
        if wid := definition.get("id"):
            latest = max((v["version"] for v in tx.list("workflow_versions", definition_id=wid)), default=0)
            if template and latest != version:
                fail("revision_conflict", "流程已有更新版本，请重新读取", 409)
            version = max(version, latest)
        version += 1
    row = tx.put(
        "workflows", {**definition, "status": "published" if publish else "draft", "current_version": version}
    )
    wid = row["id"]
    if publish:
        snapshot = {
            **row,
            "id": f"{wid}:{version}",
            "definition_id": wid,
            "workflow_id": wid,
            "version": version,
        }
        if template:
            snapshot["checksum"] = digest(row["template"])
        tx.put("workflow_versions", snapshot)
    action = "workflow.published" if publish else "workflow.saved"
    if template:
        action = "workflow.v1.published"
    audit(tx, row["project_id"], action, wid, user, {"version": version} if template else None)
    return row


def _editable_workflow(tx, workflow_id, user):
    workflow = required("workflows", workflow_id, user, True, tx)
    if workflow.get("source") == "downstream_v1":
        fail("workflow_locked", "请通过 /v1/workflows 更新技能流程", 409)
    if workflow.get("source") == "task_planning":
        fail("generated_workflow_locked", "任务自动保存的执行版本只可查看", 409)
    return workflow


def save_workflow(body, user, workflow_id=None, repository=None):
    repository = repository or repo
    body = WorkflowInput.model_validate(body).model_dump()
    with repository.transaction() as tx:
        project_access(body["project_id"], user, True, tx)
        old = _editable_workflow(tx, workflow_id, user) if workflow_id else {}
        if old and old["project_id"] != body["project_id"]:
            fail("immutable_project", "不能移动流程所属项目")
        validate_nodes(body["nodes"], tx, body["project_id"])
        return persist_workflow(tx, {**old, **body}, user, publish=False)


def publish_workflow(workflow_id, user, repository=None):
    repository = repository or repo
    with repository.transaction() as tx:
        workflow = _editable_workflow(tx, workflow_id, user)
        validate_nodes(workflow["nodes"], tx, workflow["project_id"])
        return persist_workflow(tx, workflow, user, publish=True)


def create_asset(body, user, repository=None, file_data=None, *, original_filename=None):
    repository = repository or repo
    body = AssetInput.model_validate(body).model_dump()
    project_access(body["project_id"], user, True, repository)
    if original_filename is not None:
        from .asset_originals import valid_filename

        if not file_data or not valid_filename(original_filename):
            fail("invalid_filename", "请提供有效的原文件名", 422)
        body["uploaded_filename"] = original_filename
    serialized = (
        json.dumps(
            body["content"], ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
        ).encode()
        if not isinstance(body["content"], str)
        else body["content"].encode()
    )
    if len(serialized) > 2_000_000:
        fail("input_too_large", "内联内容上限2MB", 413)
    if body["modality"] in ("image", "audio", "video") and not file_data:
        fail("file_required", "媒体数据需通过文件上传登记", 422)
    expires = datetime.now(UTC) + timedelta(days=body["retention_days"])
    if body.get("expires_at"):
        expires = min(expires, timestamp(body["expires_at"]))
    if expires <= datetime.now(UTC):
        fail("expired_input", "不能登记已过期数据")
    body.update(
        id=uuid.uuid4().hex,
        status="active",
        expires_at=expires.isoformat(),
        received_at=now(),
        checksum=hashlib.sha256(file_data or serialized).hexdigest(),
        bytes=len(file_data or serialized),
    )
    with repository.transaction() as tx:
        project_access(body["project_id"], user, True, tx)
        if file_data:
            ASSET_DIR.mkdir(parents=True, exist_ok=True)
            target = ASSET_DIR / body["id"]
            target.write_bytes(file_data)
            body["content_ref"] = str(target)
        asset = tx.put("data_assets", body)
        audit(tx, body["project_id"], "data.registered", asset["id"], user)
    return asset


def usable_asset(asset):
    if asset["status"] != "active":
        fail("revoked_input", "来源数据已撤回", 409)
    if timestamp(asset["expires_at"]) <= datetime.now(UTC):
        fail("expired_input", "来源数据已过期", 409)


def usable_task_input(asset):
    usable_asset(asset)
    if is_file_index(asset):
        fail("unsupported_input", "档案索引仅供检索和下载，请选择包含可处理正文或数据的资料", 422)


def verify_frozen_asset(frozen, current):
    if not current:
        fail("missing_input", "冻结来源不存在", 409)
    usable_asset(current)
    keys = (
        "id",
        "project_id",
        "checksum",
        "source_id",
        "source_version",
        "media_type",
        "classification",
        "content_ref",
    )
    if any(frozen.get(key) != current.get(key) for key in keys):
        fail("input_changed", "来源版本、权限或完整性与冻结快照不一致", 409)
    if frozen.get("original_file") and frozen["original_file"] != current.get("original_file"):
        fail("input_changed", "原件登记与冻结来源版本不一致", 409)
    if digest(frozen.get("content")) != digest(current.get("content")):
        fail("input_changed", "登记来源内容与冻结快照不一致", 409)
    if frozen.get("content_ref"):
        path = Path(frozen["content_ref"]).resolve()
        if (
            not path.is_relative_to(ASSET_DIR.resolve())
            or not path.is_file()
            or path.stat().st_size
            > (128_000_000 if frozen.get("modality") in {"audio", "video"} else 20_000_000)
        ):
            fail("input_unavailable", "冻结文件不存在或不在受控存储范围内", 409)
        raw = path.read_bytes()
        actual = hashlib.sha256(raw).hexdigest()
        if frozen.get("modality") in {"text", "structured"} and frozen.get("content") is not None:
            try:
                parsed = raw.decode("utf-8-sig")
                if frozen.get("media_type") in {"application/json", "application/geo+json"}:
                    parsed = json.loads(parsed)
                if parsed != frozen["content"]:
                    fail("input_changed", "已解析内容与冻结文件不一致", 409)
            except (UnicodeDecodeError, json.JSONDecodeError):
                fail("input_changed", "冻结文件已无法按登记格式解析", 409)
    else:
        content = frozen.get("content")
        actual = hashlib.sha256(content.encode()).hexdigest() if isinstance(content, str) else digest(content)
    if actual != frozen.get("checksum"):
        fail("input_changed", "冻结来源内容校验失败", 409)
    return current


def revoke_asset(asset_id, user, repository=None):
    repository = repository or repo
    with repository.transaction() as tx:
        asset = required("data_assets", asset_id, user, True, tx)
        asset.update(status="revoked", revoked_at=now())
        tx.put("data_assets", asset)
        for memory in tx.list("memories", asset["project_id"]):
            if asset_id in memory.get("source_refs", []):
                tx.put("memories", {**memory, "status": "revoked"})
        audit(tx, asset["project_id"], "data.revoked", asset_id, user)
        return asset


def _freeze_agents(tx, refs, project_id):
    result = {}

    def freeze(agent_id, version, depth=0):
        if depth > 4:
            fail("invalid_composite", "组合超过最大深度")
        key = f"{agent_id}:{version}"
        if key in result:
            return
        definition = tx.get("agents", agent_id)
        agent = tx.get("agent_versions", key)
        if (
            not definition
            or definition["status"] != "published"
            or not agent
            or agent["project_id"] != project_id
        ):
            fail("unpublished_dependency", "流程引用智能体当前不可用", 409)
        result[key] = {**agent, "id": agent_id, "agent_id": agent_id, "version": version}
        for member in agent.get("members", []):
            freeze(member["agent_id"], member["version"], depth + 1)

    for ref in refs:
        freeze(ref["agent_id"], ref["agent_version"])
    return list(result.values())


def case_demo_sample(project_id, case_id, user, repository=None):
    """Only reuse the inputs and instructions of an accepted, verifiable project sample."""
    repository = repository or repo
    project_access(project_id, user, repository=repository)
    for task_id in repository.successful_case_sample_ids(project_id, case_id):
        task = repository.get("tasks", task_id)
        if not task or task["status"] != "succeeded" or task.get("deleted_at") or task.get("task_case_id"):
            continue
        try:
            request = TaskInput.model_validate(task["request"])
        except ValidationError:
            continue
        refs = request.input_refs
        inputs = (task.get("snapshot") or {}).get("inputs") or []
        frozen = {a["id"]: a for a in inputs if isinstance(a, dict) and a.get("id")}
        usage = (task.get("result") or {}).get("usage") or {}
        if (
            request.task_type != "case_analysis"
            or request.use_project_knowledge
            or not (task.get("quality_verdict") or {}).get("passed")
            or not usage.get("request_count", 0)
            or not refs
            or len(frozen) != len(inputs)
            or set(refs) != frozen.keys()
        ):
            continue
        current = repository.project_records_by_id("data_assets", project_id, refs)
        if len(current) != len(frozen) or any(
            a.get("classification") != "public" or a.get("task_case_id") or is_file_index(a)
            for a in current.values()
        ):
            continue
        try:
            for key in refs:
                verify_frozen_asset(frozen[key], current[key])
        except (DomainError, OSError):
            continue
        draft = request.model_dump(
            include={
                "name",
                "goal",
                "input_refs",
                "max_cost_cny",
                "max_revisions",
                "deadline_seconds",
                "quality",
            }
        )
        return {"available": True, "verified_task_id": task_id, "request": draft}
    return {"available": False, "verified_task_id": None, "request": None}


def compatible_agent(tx, definition, body, inputs, version=None, boundary=None, depth=0):
    if not definition or definition.get("status") != "published" or depth > 4:
        return False
    agent = tx.get("agent_versions", f"{definition['id']}:{version or definition['current_version']}")
    if not agent or agent["project_id"] != body["project_id"]:
        return False
    tools = permissions(agent)
    try:
        validate_frozen(agent, tx)
    except ValueError:
        return False
    if boundary is not None:
        tools &= boundary
    if body["task_type"] not in agent.get("capabilities", []) or body["task_type"] not in tools:
        return False
    if any(a["modality"] not in agent.get("modalities", []) for a in inputs):
        return False
    if body["mode"] == "cloud" and agent.get("model_policy") != "cloud":
        return False
    if (
        body.get("use_project_knowledge")
        and agent.get("structure") != "composite"
        and agent.get("execution_strategy") != "tool_agent"
    ):
        return False
    return all(
        compatible_agent(
            tx, tx.get("agents", ref["agent_id"]), body, inputs, ref["version"], tools, depth + 1
        )
        for ref in agent.get("members", [])
    )


def create_task(body, user, repository=None, *, preflight=False, task_case_id=None):
    repository = repository or repo
    body = TaskInput.model_validate(body).model_dump()
    if body["task_type"] == "autonomous_analysis" and not task_case_id:
        fail("task_case_required", "自主任务请使用创建任务入口", 422)
    capability = next(item for item in CAPABILITIES if item["id"] == body["task_type"])
    with repository.transaction() as tx:
        project_access(body["project_id"], user, True, tx)
        previous = tx.list("tasks", body["project_id"], idempotency_key=body["idempotency_key"])
        if previous:
            if previous[0].get("deleted_at"):
                fail("task_deleted", "原任务已删除，请使用新的提交标识创建任务", 409)
            if TaskInput.model_validate(previous[0]["request"]).model_dump() != body:
                fail("idempotency_conflict", "同一幂等键已有不同任务请求", 409)
            if preflight:
                response = {"ready": True, "existing_task_id": previous[0]["id"]}
                if "knowledge_scope" in previous[0]["snapshot"]:
                    response["knowledge_scope"] = previous[0]["snapshot"]["knowledge_scope"]
                return response
            return previous[0]
        if not capability["available"]:
            fail("unsupported_capability", "此任务能力尚未接入，请选择已验证能力", 422)
        if body["mode"] not in capability["modes"]:
            fail("unsupported_mode", "此任务不支持所选执行模式，请依据能力说明选择", 422)
        inputs = []
        requested_refs = body["input_refs"]
        if body["use_project_knowledge"]:
            requested_refs = list(dict.fromkeys(requested_refs))
        for asset_id in requested_refs:
            asset = required("data_assets", asset_id, user, repository=tx)
            if asset["project_id"] != body["project_id"]:
                fail("permission_denied", "任务不能引用其他项目数据", 403)
            if asset.get("task_case_id") and asset["task_case_id"] != task_case_id:
                fail("permission_denied", "资料仅授权给所属任务，不能跨任务引用", 403)
            usable_task_input(asset)
            if body["mode"] == "cloud" and asset["classification"] != "public":
                fail("data_egress_blocked", "云任务仅能处理已明确授权外发的公开资料", 403)
            inputs.append(asset)
        edition_case = None
        if body["task_type"] == "case_analysis":
            from ..casework import editions

            edition_case = editions.entry(tx.get("projects", body["project_id"]), body["case_id"])
        reference_batch = None
        if body["task_type"] == "case_analysis" and not edition_case and body["case_scope"] == "reference":
            from ..casework.reference_batches import freeze

            reference_batch = freeze(body["project_id"], body["case_id"])
        knowledge_scope = None
        if body.get("use_project_knowledge"):
            if body["mode"] != "cloud":
                fail("unsupported_knowledge_scope", "项目公开知识仅用于云端工具型智能体", 422)
            from .project_knowledge import select_project_knowledge

            extra, knowledge_scope = select_project_knowledge(
                tx, body, inputs, capability["modalities"], task_case_id, reference_batch=reference_batch
            )
            inputs.extend(extra)
            if not inputs and body["task_type"] != "autonomous_analysis":
                fail(
                    "insufficient_data",
                    "没有匹配的公开资料，请选择输入资料或在任务目标中填写资料名称或主题。",
                    422,
                )
        if not inputs and body["task_type"] != "autonomous_analysis":
            fail("insufficient_data", "请至少选择一份有效资料", 422)
        if body["task_type"] not in {"case_analysis", "autonomous_analysis"} and any(
            a.get("media_type") in CASE_DOCUMENT_MEDIA_TYPES for a in inputs
        ):
            fail("unsupported_input", "该文件需要用例协作组解析，请使用用例分析入口", 422)
        if any(a["modality"] not in capability["modalities"] for a in inputs):
            fail("unsupported_input", "所选资料类型不符合任务能力，请更换任务类型或资料", 422)
        reference_issues = []
        if reference_batch is not None:
            from ..casework.reference_batches import source_checks

            profile = {"case_id": body["case_id"], "reference_batch": reference_batch}
            reference_issues = [
                check["message"]
                for check in source_checks(profile, inputs, body["project_id"])
                if not check["passed"]
            ]
            if reference_issues and body["mode"] == "cloud":
                fail(
                    "reference_inputs_unavailable",
                    " ".join(reference_issues)
                    + " 请从场景卡片使用演示样本，或在自定义任务中选择相符的验收范围和资料。",
                    422,
                )
        if body["mode"] == "cloud" and body["max_cost_cny"] <= 0:
            fail("invalid_budget", "云任务必须指定正数费用上限")
        if body["mode"] == "cloud" and os.environ.get("HANGZHI_OFFLINE", "false").lower() == "true":
            fail("offline_policy", "离线部署禁止云模型调用", 403)
        if body["mode"] == "cloud":
            from ..config import get_api_key
            from ..model_gateway import model_gateway

            if not get_api_key():
                fail("model_not_configured", "尚未配置模型密钥，请先完成模型配置", 422)
            try:
                budget = model_gateway.budget()
            except RuntimeError:
                fail("ledger_unavailable", "预算账本不可用，云模型调用已关闭，请恢复历史账本", 503)
            if budget.get("provider") != "intranet" and (
                budget.get("accounting_violation") or budget.get("remaining_cny", 0) <= 0
            ):
                fail("budget_exhausted", "项目累计预算不可用，请检查费用与未决预留", 422)
        workflow = None
        agents = None
        case_contract = None
        if body["task_type"] == "case_analysis":
            from ..casework.team import assigned_workflow, frozen_profile

            case_contract = (
                editions.freeze(edition_case, inputs, body)
                if edition_case
                else frozen_profile(body["case_id"])
            )
            case_contract["scope"] = body["case_scope"]
            if body["case_scope"] in {"sample", "project"}:
                case_contract["report_title"] = body["name"]
            if body["case_scope"] == "project" and any(
                word in body["goal"].lower()
                for word in ("翻译", "译成", "译为", "译注", "translate", "translation")
            ):
                case_contract["translation_requested"] = True
            if reference_batch is not None:
                case_contract["reference_batch"] = reference_batch
            resolve_flow = editions.workflow_id if edition_case else assigned_workflow
            flow_id = resolve_flow(body["project_id"], body["case_id"])
            if body.get("workflow_id") and body["workflow_id"] != flow_id:
                fail("case_team_required", "必须使用与用例匹配的项目协作组", 422)
            template = tx.get("workflows", flow_id)
            if not template or template["status"] != "published":
                fail("case_team_required", "请先在本项目安装并启用用例协作组", 422)
            workflow = tx.get("workflow_versions", f"{flow_id}:{template['current_version']}")
            if not workflow:
                fail("case_team_required", "协作组缺少已发布版本", 422)
        if body.get("workflow_id"):
            definition = required("workflows", body["workflow_id"], user, repository=tx)
            case = tx.get("task_cases", task_case_id) if task_case_id else None
            config = (case or {}).get("downstream", {})
            if config.get("workflow_id"):
                from .v1 import workflows

                workflow, agents = workflows.intake_snapshot(tx, case, body, user, inputs)
            elif definition.get("source") == "downstream_v1":
                fail("workflow_locked", "技能流程须通过 /v1 业务接口指定流程编号和版本运行", 409)
            elif (
                definition["project_id"] != body["project_id"]
                or definition["status"] != "published"
                or definition["task_type"] != body["task_type"]
            ):
                fail("workflow_unavailable", "流程未发布、跨项目或与任务类型不匹配")
            else:
                workflow = tx.get("workflow_versions", f"{definition['id']}:{definition['current_version']}")
            if definition.get("task_case_id") and definition["task_case_id"] != task_case_id:
                fail("permission_denied", "任务级流程尚未通过跨任务复用评测", 403)
        if not workflow:
            candidates = [
                a
                for a in tx.list("agents", body["project_id"])
                if not a.get("explicit_workflow_only")
                and not a.get("task_case_id")
                and compatible_agent(tx, a, body, inputs)
            ]
            candidates.sort(
                key=lambda a: (a["purpose"] != "specialized", a["structure"] != "atomic", a["id"])
            )
            if candidates:
                a = candidates[0]
                workflow = {
                    "id": "task-scoped",
                    "name": "按能力匹配",
                    "version": 1,
                    "task_type": body["task_type"],
                    "nodes": [
                        {
                            "id": "process",
                            "label": a["name"],
                            "agent_id": a["id"],
                            "agent_version": a["current_version"],
                            "depends_on": [],
                            "config": {},
                        }
                    ],
                }
            else:
                fail("no_compatible_agent", "没有同时满足执行模式、资料类型和工具授权的已发布智能体", 422)
        if agents is None:
            for node in workflow["nodes"]:
                definition = tx.get("agents", node["agent_id"])
                if (
                    definition
                    and definition.get("task_case_id")
                    and definition["task_case_id"] != task_case_id
                ):
                    fail("permission_denied", "任务级智能体不能用于其他任务", 403)
                if not compatible_agent(tx, definition, body, inputs, node.get("agent_version")):
                    fail("no_compatible_agent", "流程包含不匹配或未授权的智能体，请更新流程版本", 422)
            agents = _freeze_agents(tx, workflow["nodes"], body["project_id"])
        if case_contract:
            from ..casework.team import verify_team

            verifier = editions.verify_team if edition_case else verify_team
            verifier(workflow, agents, body["project_id"], body["case_id"])
        if preflight:
            warnings = ["网络连通不代表密钥或模型调用已验证"] if body["mode"] == "cloud" else []
            warnings.extend(reference_issues)
            return {
                "ready": True,
                "selected_agents": [
                    {"agent_id": a.get("agent_id", a["id"]), "version": a["version"], "name": a["name"]}
                    for a in agents
                ],
                "checks": [
                    "mode",
                    "inputs",
                    "permissions",
                    "agents",
                    "budget",
                    "offline_policy",
                    "knowledge_scope",
                ],
                "warnings": warnings,
                **({"knowledge_scope": knowledge_scope} if knowledge_scope is not None else {}),
            }
        task_id = uuid.uuid4().hex
        accepted_at = datetime.now(UTC)
        scheduling = {
            "service_class": body["service_class"],
            "policy_version": QUEUE_POLICY_VERSION,
            "aging_seconds": QUEUE_AGING_SECONDS,
            "aging_at": (accepted_at + timedelta(seconds=QUEUE_AGING_SECONDS)).isoformat(),
        }
        task = tx.put(
            "tasks",
            {
                "id": task_id,
                "project_id": body["project_id"],
                "name": body["name"],
                "status": "accepted",
                "reason_code": None,
                "request": body,
                "request_hash": digest(body),
                "idempotency_key": body["idempotency_key"],
                "snapshot": {
                    "agents": agents,
                    "workflow": workflow,
                    "inputs": inputs,
                    **({"knowledge_scope": knowledge_scope} if knowledge_scope is not None else {}),
                    "scheduling": scheduling,
                    **({"case_profile": case_contract} if case_contract else {}),
                },
                "created_at": accepted_at.isoformat(),
                "attempt": 0,
                "revision": 0,
                "trace_id": task_id,
                **({"task_case_id": task_case_id} if task_case_id else {}),
                "created_by": user["id"],
                "authorization": {key: user[key] for key in ("id", "role", "username") if key in user},
                "deadline_at": (accepted_at + timedelta(seconds=body["deadline_seconds"])).isoformat(),
                "result": None,
            },
        )
        tx.event(
            task_id,
            "task.accepted",
            {"mode": body["mode"], "input_count": len(inputs), "service_class": body["service_class"]},
        )
        audit(tx, body["project_id"], "task.accepted", task_id, user)
        return task


def cancel_task(task_id, user, repository=None):
    repository = repository or repo
    with repository.transaction() as tx:
        task = required("tasks", task_id, user, True, tx)
        if task["status"] in TERMINAL:
            return task
        task["cancel_requested"] = True
        # A worker owns any in-flight cleanup. Unclaimed tasks can terminate immediately.
        if not task.get("lease_owner"):
            task.update(
                status="cancelled",
                reason_code="cancelled_by_user",
                finished_at=now(),
                result={
                    "task_id": task_id,
                    "status": "cancelled",
                    "reason_code": "cancelled_by_user",
                    "artifacts": [],
                    "quality_verdict": None,
                    "warnings": [],
                    "lineage": [],
                    "usage": {},
                    "version_refs": [],
                },
            )
        task = tx.put("tasks", task)
        tx.event(task_id, "task.cancel_requested", {})
        return task


def delete_task(task_id, user, repository=None):
    """Remove a terminal run from the workbench, preserving references and lifetime billing."""
    repository = repository or repo
    with repository.transaction() as tx:
        task = tx.get("tasks", task_id)
        if not task:
            fail("not_found", "任务不存在", 404)
        project_access(task["project_id"], user, True, tx)
        task = tx.get("tasks", task_id, for_update=True)
        if task.get("deleted_at"):
            return
        if task["status"] not in TERMINAL:
            fail("task_not_terminal", "只能删除已结束的任务，请先取消并等待执行结束", 409)
        if task.get("lease_owner") or any(
            item["status"] == "running" for item in tx.list("instances", task["project_id"], task_id=task_id)
        ):
            fail("task_cleanup_pending", "执行器尚未释放任务，请等待清理完成后再删除", 409)
        tx.put("tasks", {**task, "deleted_at": now(), "deleted_by": user["id"]})
        tx.event(task_id, "task.deleted", {"actor_id": user["id"]})
        audit(tx, task["project_id"], "task.deleted", task_id, user)


def original_file_metadata(record):
    if record.get("original_file") is not None:
        return record["original_file"]
    if record.get("uploaded_filename"):
        return {
            "filename": record["uploaded_filename"],
            "sha256": record["checksum"],
            "bytes": record["bytes"],
        }
    return None


def safe_asset(record):
    result = {
        **{k: v for k, v in record.items() if k not in ("content", "content_ref", "uploaded_filename")},
        "is_file_index": is_file_index(record),
        "parsed_content_available": record.get("content") is not None,
    }
    original = original_file_metadata(record)
    if original is not None:
        result["original_file"] = original
    return result


@lru_cache(maxsize=8)
def _project_asset_cache(repository, project_id):
    return Lock(), {}


def project_asset_summaries(project_id, repository):
    """Read display metadata for an authorized project, rechecking revisions on every request."""
    lock, cache = _project_asset_cache(repository, project_id)
    with lock:
        revisions = repository.project_asset_revisions(project_id)
        current = {
            key: cache[key]
            for key, stamp in revisions
            if stamp and key in cache and cache[key]["updated_at"] == stamp
        }
        missing = [key for key, _ in revisions if key not in current]
        for start in range(0, len(missing), 500):
            rows = repository.project_records_by_id("data_assets", project_id, missing[start : start + 500])
            current.update((key, safe_asset(row)) for key, row in rows.items())
        cache.clear()
        cache.update(current)
        return [copy.deepcopy(current[key]) for key, _ in revisions if key in current]


def safe_task(record):
    return {
        k: v
        for k, v in record.items()
        if k not in ("snapshot", "request_hash", "in_flight", "tool_checkpoints", "authorization")
    }


def unavailable_sources(source_refs, project_id, repository=None):
    repository = repository or repo
    unavailable = []
    for source_id in source_refs:
        asset = repository.get("data_assets", source_id)
        if not asset or asset.get("project_id") != project_id:
            unavailable.append(source_id)
            continue
        try:
            usable_asset(asset)
        except DomainError:
            unavailable.append(source_id)
    return unavailable


def redact_derived(record, blocked_sources):
    """Keep provenance/audit without returning withdrawn source text or model quotes."""
    output = copy.deepcopy(record)
    if not blocked_sources:
        return output
    output["content_withheld"] = True
    output["withheld_reason"] = "source_revoked_expired_or_unavailable"
    output["unavailable_source_refs"] = list(blocked_sources)
    for key in ("content", "output", "model_review", "quality_verdict", "samples"):
        if key in output:
            output[key] = None
    # Warnings and node errors may include provider-derived text; keep reason code.
    if "warnings" in output:
        output["warnings"] = ["来源已撤回或过期，派生产物内容不再提供"]
    if "tool_calls" in output:
        output["tool_calls"] = [{**item, "summary": {}} for item in output["tool_calls"]]
    if "repair_history" in output:
        output["repair_history"] = []
    for key in ("summary", "metrics"):
        if key in output:
            output[key] = {}
    if isinstance(output.get("payload"), dict):
        output["payload"] = redact_derived(output["payload"], blocked_sources)
    return output


def task_detail(task_id, user, repository=None):
    repository = repository or repo
    task = required("tasks", task_id, user, repository=repository)
    result = safe_task(task)
    snapshot = task["snapshot"]
    result["snapshot"] = {**snapshot, "inputs": [safe_asset(a) for a in snapshot["inputs"]]}
    for kind in ("nodes", "instances", "artifacts", "events"):
        result[kind] = repository.list(kind, task["project_id"], task_id=task_id)
    blocked = unavailable_sources(
        [asset["id"] for asset in snapshot["inputs"]], task["project_id"], repository
    )
    if blocked:
        result["nodes"] = [redact_derived(node, blocked) for node in result["nodes"]]
        result["artifacts"] = [redact_derived(artifact, blocked) for artifact in result["artifacts"]]
        result["events"] = [redact_derived(event, blocked) for event in result["events"]]
        if result.get("result"):
            result["result"] = redact_derived(result["result"], blocked)
        result["quality_verdict"] = None
        result["repair_history"] = []
        result["tool_calls"] = [{**item, "summary": {}} for item in result.get("tool_calls", [])]
        result["content_withheld"] = True
    elif (task.get("semantic_evidence") or {}).get("focus") == "scientific_terms":
        from .public_evidence import term_review_note

        if note := term_review_note(task, user, repository):
            result["scientific_review_note"] = note
    return result
