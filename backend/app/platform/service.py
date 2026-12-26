"""Versioned assets, task intake, project policy and governed improvement."""

from __future__ import annotations

import copy
import hashlib
import json
import logging
import os
import re
import sqlite3
import uuid
from collections import Counter
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from pathlib import Path, PureWindowsPath
from threading import Lock

from ..config import DATA_DIR
from . import library
from .contracts import (
    CASE_DOCUMENT_MEDIA_TYPES,
    AgentInput,
    AssetInput,
    TaskInput,
    ToolParameters,
    WorkflowInput,
    is_file_index,
)
from .db import QUEUE_AGING_SECONDS, QUEUE_POLICY_VERSION, TERMINAL, now, repo
from .tool_registry import freeze_bindings, permissions, validate_frozen

ASSET_DIR = DATA_DIR / "platform-assets"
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
    except (AttributeError, TypeError, ValueError, OverflowError):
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
    if library.shared(record):
        library.authorize(kind, record, user, write)
    else:
        project_access(record["project_id"], user, write, repository)
    if kind == "tasks" and record.get("deleted_at"):
        fail("not_found", "任务已删除", 404)
    if write and repository.connection is not None:
        record = repository.get(kind, record_id, for_update=True)
    return record if write else library.view(record, user)


def visible(kind, user, repository=None):
    repository = repository or repo
    if kind in library.LIBRARY_KINDS:
        return library.records(repository, kind, user)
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


def capability_definitions(user, repository=None):
    repository = repository or repo
    library.access(user)
    return [
        {**capability_view(item), "can_edit": library.can_edit(item, user)}
        for item in library.records(repository, "capability_definitions", user)
    ]


def capability_versions(definition_id, user, repository=None):
    repository = repository or repo
    required("capability_definitions", definition_id, user, repository=repository)
    return repository.list("capability_versions", definition_id=definition_id)


def capability_catalog(user, repository=None):
    repository = repository or repo
    library.access(user)
    from .tool_registry import catalog

    result = catalog(repository)
    result["definitions"] = [v for v in result["definitions"] if library.readable(v, user)]
    return {"capabilities": CAPABILITIES, **result}


def import_skill(package, user, repository=None):
    repository = repository or repo
    from . import capability_service

    return capability_service.import_skill(package, user, repository)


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
    from .asset_originals import original_path

    repository = repository or repo
    if user["role"] != "admin":
        fail("permission_denied", "只有平台管理员可以永久删除工作空间", 403)
    if project_id in {library.LIBRARY_ID, library.HISTORICAL_ID}:
        fail("not_found", "工作空间不存在", 404)
    with repository.transaction() as tx:
        # Worker claims use the same gate. Project writes lock the project row.
        tx.lock_project_initialization()
        project = project_access(project_id, user, True, tx)
        if active_project_runs([project_id], tx):
            fail("project_running", "工作空间有任务正在运行，暂不能删除", 409)
        owned_files = set()
        for row in tx.list("data_assets", project_id):
            # A file is owned by its globally unique asset ID. Never unlink a supplied path.
            try:
                if row.get("content_ref"):
                    owned_files.add(asset_file(row))
                original = row.get("original_file")
                if isinstance(original, dict):
                    owned_files.add(original_path(project_id, original.get("sha256")))
            except (DomainError, OSError):
                log.warning("Skipped invalid storage reference during workspace removal")
        from .workflow_learning import retain_qualifications

        retain_qualifications(tx, project_id, user)
        tx.delete_project_records(project_id)
        audit(tx, "platform", "project.deleted", project_id, user, {"former_members": project["members"]})
    for path in owned_files:
        _remove_file(path)


def _remove_file(path):
    try:
        path.unlink(missing_ok=True)
    except OSError:
        log.warning("Unused asset file could not be removed")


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
        audit(tx, project["id"], "project.created", project["id"], user)
        return project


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
        if not library.available(member, body["project_id"]):
            fail("permission_denied", "组合智能体只能引用系统中已发布的成员", 403)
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
        old = required("agents", agent_id, user, True, tx) if agent_id else {}
        body = library.definition(body, old, user)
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
        result = library.save_draft(tx, "agents", old, body)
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
            agent.update(agent.pop("pending_definition", {}))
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
            scope = None if library.shared(agent) else agent["project_id"]
            workflows = [
                w
                for w in tx.list("workflows", scope)
                if any(
                    n["agent_id"] == agent_id
                    for n in w["nodes"] + w.get("pending_definition", {}).get("nodes", [])
                )
            ]
            composites = [
                a
                for a in tx.list("agents", scope)
                if a["status"] != "destroyed"
                and any(
                    m["agent_id"] == agent_id
                    for m in a.get("members", []) + a.get("pending_definition", {}).get("members", [])
                )
            ]
            active = [
                t
                for t in tx.list("tasks", scope)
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
    """Check common DAG constraints, independently of which results are deliverable."""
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
        if (
            not library.available(agent, project_id)
            or agent["status"] != "published"
            or agent.get("task_case_id")
        ):
            fail("unpublished_dependency", "请选择已发布的系统智能体")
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


def persist_workflow(tx, definition, user):
    """Publish a validated workflow and its immutable snapshot in one transaction."""
    version = definition.get("current_version", 0)
    template = definition.get("source") == "downstream_v1"
    if wid := definition.get("id"):
        latest = max((v["version"] for v in tx.list("workflow_versions", definition_id=wid)), default=0)
        if template and latest != version:
            fail("revision_conflict", "流程已有更新版本，请重新读取", 409)
        version = max(version, latest)
    version += 1
    row = tx.put("workflows", {**definition, "status": "published", "current_version": version})
    wid = row["id"]
    snapshot = {**row, "id": f"{wid}:{version}", "definition_id": wid, "workflow_id": wid, "version": version}
    if template:
        snapshot["checksum"] = digest(row["template"])
    tx.put("workflow_versions", snapshot)
    action = "workflow.v1.published" if template else "workflow.published"
    audit(tx, row["project_id"], action, wid, user, {"version": version})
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
        old = _editable_workflow(tx, workflow_id, user) if workflow_id else {}
        body = library.definition(body, old, user)
        validate_nodes(body["nodes"], tx, body["project_id"])
        record = library.save_draft(tx, "workflows", old, body)
        audit(tx, record["project_id"], "workflow.saved", record["id"], user)
        return record


def publish_workflow(workflow_id, user, repository=None):
    repository = repository or repo
    with repository.transaction() as tx:
        workflow = _editable_workflow(tx, workflow_id, user)
        workflow.update(workflow.pop("pending_definition", {}))
        validate_nodes(workflow["nodes"], tx, workflow["project_id"])
        return persist_workflow(tx, workflow, user)


def asset_file(asset, root: Path | None = None) -> Path:
    """Resolve only the asset's own identifier under this installation's upload directory."""
    root = ASSET_DIR if root is None else root
    key = asset.get("id")
    ref = asset.get("content_ref")
    if not isinstance(key, str) or not re.fullmatch("[0-9a-f]{32}", key) or not isinstance(ref, str):
        fail("invalid_storage_ref", "上传文件存储标识无效", 409)
    path = root / key
    if ref != key:
        # Older snapshots used an absolute Windows or POSIX path. Do not access the old volume.
        old = PureWindowsPath(ref)
        if (
            not old.root
            or ".." in old.parts
            or old.name != key
            or (old.parent.name != "platform-assets" and old != PureWindowsPath(path))
        ):
            fail("invalid_storage_ref", "上传文件引用与登记编号不一致", 409)
    if any(part.is_symlink() or part.is_junction() for part in (root.parent, root, path)):
        fail("invalid_storage_ref", "上传文件存储路径不能包含链接", 409)
    return path


def read_upload(asset) -> bytes:
    path = asset_file(asset)
    limit = 128_000_000 if asset.get("modality") in {"audio", "video"} else 20_000_000
    try:
        if path.is_file() and path.stat().st_size <= limit:
            with path.open("rb") as stream:
                data = stream.read(limit + 1)
                if len(data) <= limit:
                    return data
    except OSError:
        pass
    fail("input_unavailable", "找不到上传文件、文件过大或无法读取，请检查资料是否已迁移", 409)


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
            body["content_ref"] = body["id"]
            target = asset_file(body)
            try:
                ASSET_DIR.mkdir(parents=True, exist_ok=True)
                with target.open("xb") as stream:
                    tx.on_rollback.callback(_remove_file, target)
                    stream.write(file_data)
            except OSError:
                fail("upload_failed", "文件保存失败，请检查存储空间和目录权限后重试", 507)
        asset = tx.put("data_assets", body)
        audit(tx, body["project_id"], "data.registered", asset["id"], user)
    return asset


def expired(record):
    """An invalid retention date invalidates that record, never the whole listing."""
    try:
        return timestamp(record.get("expires_at")) <= datetime.now(UTC)
    except DomainError:
        return True


def usable_asset(asset):
    if asset["status"] != "active":
        fail("revoked_input", "来源数据已撤回", 409)
    if expired(asset):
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
        raw = read_upload(frozen)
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
            or not library.available(agent, project_id)
        ):
            fail("unpublished_dependency", "流程引用智能体当前不可用", 409)
        result[key] = {**agent, "id": agent_id, "agent_id": agent_id, "version": version}
        for member in agent.get("members", []):
            freeze(member["agent_id"], member["version"], depth + 1)

    for ref in refs:
        freeze(ref["agent_id"], ref["agent_version"])
    return list(result.values())


def analysis_team(tx, role):
    """Resolve one published method and its ordered members under the enclosing grant."""
    from .task_case_contracts import MAX_AUTONOMOUS_REQUESTS
    from .tool_registry import analysis_grant

    grant = analysis_grant(role)
    if (
        role.get("edition_case_id")
        and role.get("case_role") == "analyze"
        and "case_analysis" in role.get("capabilities", [])
        and "case_analysis" in role.get("tool_ids", [])
    ):
        grant = "case_analysis"
    if not grant or role.get("model_policy") != "cloud":
        raise ValueError("仅适用于指定的处理方式或场景")
    team = []
    workers = 0

    def visit(agent, suffix, ancestors):
        nonlocal workers
        aid = agent["agent_id"]
        if agent.get("structure") != "composite":
            workers += 1
            if workers >= MAX_AUTONOMOUS_REQUESTS:
                raise ValueError("组合成员所需请求已超出整项任务的上限")
        if (
            aid in ancestors
            or len(ancestors) > 4
            or agent.get("task_case_id")
            or agent.get("project_id") != library.LIBRARY_ID
            or agent.get("model_policy") != "cloud"
            or grant not in agent.get("capabilities", [])
            or grant not in agent.get("tool_ids", [])
        ):
            raise ValueError("成员不支持此任务或超出已发布的授权范围")
        if agent.get("structure") == "composite" and not agent.get("members"):
            raise ValueError("组合中没有已发布成员")
        try:
            validate_frozen(agent, tx)
        except ValueError as exc:
            raise ValueError("发布依赖已改变") from exc
        team.append((suffix, {**agent, "id": aid, "analysis_grant": grant}))
        for index, ref in enumerate(agent.get("members", [])):
            head = tx.get("agents", ref["agent_id"])
            child = tx.get("agent_versions", f"{ref['agent_id']}:{ref['version']}")
            if (
                not child
                or not head
                or head["status"] != "published"
                or head.get("candidate_id")
                or permissions(child) - permissions(agent)
            ):
                raise ValueError("组合成员或其授权已变化")
            visit(child, f"{suffix}.{index}", ancestors | {aid})

    visit(role, "", set())
    return team


def compatible_agent(tx, definition, body, inputs, version=None, boundary=None, depth=0):
    if not definition or definition.get("status") != "published" or depth > 4:
        return False
    agent = tx.get("agent_versions", f"{definition['id']}:{version or definition['current_version']}")
    if not library.available(agent, body["project_id"]):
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
            if not library.source_allowed(asset, body["project_id"], body.get("case_id")):
                fail("permission_denied", "只能使用当前工作空间的资料或所选场景的配套原件", 403)
            if asset.get("task_case_id") and asset["task_case_id"] != task_case_id:
                fail("permission_denied", "资料仅授权给所属任务，不能跨任务引用", 403)
            usable_task_input(asset)
            if body["mode"] == "cloud" and asset["classification"] != "public":
                fail("data_egress_blocked", "云任务仅能处理已明确授权外发的公开资料", 403)
            inputs.append(asset)
        edition_case = None
        if body["task_type"] == "case_analysis":
            from ..casework import editions

            edition_case = editions.entry(tx, tx.get("projects", body["project_id"]), body["case_id"])
            if not edition_case and tx.get("audits", library.MIGRATION):
                fail("case_archived", "该场景已不在当前目录，请重新选择", 422)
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
                    " ".join(reference_issues) + " 请核对场景的配套原件，或新建任务并选择自己的资料。",
                    422,
                )
        if body["mode"] == "cloud" and body["max_cost_cny"] <= 0:
            fail("invalid_budget", "云任务必须指定正数费用上限")
        if body["mode"] == "cloud" and os.environ.get("HANGZHI_OFFLINE", "false").lower() == "true":
            fail("offline_policy", "离线部署禁止云模型调用", 403)
        if body["mode"] == "cloud":
            from .. import model_routing
            from ..config import get_api_key
            from ..model_gateway import model_gateway

            with model_routing.using():
                if not get_api_key():
                    fail("model_not_configured", "没有可用的模型凭据，请联系管理员检查模型设置", 422)
                try:
                    budget = model_gateway.budget()
                except (RuntimeError, OSError, sqlite3.Error, ValueError):
                    fail("ledger_unavailable", "暂时无法读取费用记录，请检查账本文件和目录权限", 503)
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
            flow_id = (
                editions.workflow_id(body["case_id"])
                if edition_case
                else assigned_workflow(body["project_id"], body["case_id"])
            )
            if body.get("workflow_id") and body["workflow_id"] != flow_id:
                fail("case_team_required", "所选流程与当前场景不匹配", 422)
            template = tx.get("workflows", flow_id)
            if not template or template["status"] != "published":
                fail("case_team_required", "该场景的协作流程暂不可用，请联系管理员更新场景", 422)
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
                not library.available(definition, body["project_id"])
                or definition["status"] != "published"
                or definition["task_type"] != body["task_type"]
            ):
                fail("workflow_unavailable", "流程未发布、已停用或与任务类型不匹配")
            else:
                workflow = tx.get("workflow_versions", f"{definition['id']}:{definition['current_version']}")
            if definition.get("task_case_id") and definition["task_case_id"] != task_case_id:
                fail("permission_denied", "任务级流程尚未通过跨任务复用评测", 403)
        if body["task_type"] == "autonomous_analysis" and not body.get("workflow_id"):
            # Intake records the authorized inputs. No agent or graph exists until planning succeeds.
            workflow, agents = {"nodes": []}, []
        elif not workflow:
            # A shared custom definition must not replace another user's default by ID order.
            a = tx.get("agents", f"{library.LIBRARY_ID}-{body['task_type']}")
            if a and a.get("built_in") and compatible_agent(tx, a, body, inputs):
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

            if edition_case:
                editions.verify_team(workflow, agents, body["case_id"])
            else:
                verify_team(workflow, agents, body["project_id"], body["case_id"])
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
            from .planning.state import finish_unsubmitted

            finish_unsubmitted(task)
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
def _project_cache(engine, kind, project_id):
    return Lock(), {}


def project_summaries(kind, project_id, repository):
    """Read display metadata for an authorized project, rechecking revisions on every request."""
    summarize = {"data_assets": safe_asset, "tasks": task_summary}[kind]
    lock, cache = _project_cache(repository.engine, kind, project_id)
    with lock:
        revisions = repository.project_revisions(kind, project_id)
        current = {
            key: cache[key]
            for key, stamp in revisions
            if stamp and key in cache and cache[key]["updated_at"] == stamp
        }
        missing = [key for key, _ in revisions if key not in current]
        for start in range(0, len(missing), 500):
            rows = repository.project_records_by_id(kind, project_id, missing[start : start + 500])
            current.update((key, summarize(row)) for key, row in rows.items())
        cache.clear()
        cache.update(current)
        return [
            copy.deepcopy(current[key])
            for key, _ in revisions
            if key in current and not current[key].get("deleted_at")
        ]


def task_summary(record):
    """List pages need the request label, never raw output, traces or frozen inputs."""
    keys = (
        "id",
        "project_id",
        "status",
        "created_at",
        "updated_at",
        "deleted_at",
        "name",
        "task_case_id",
        "revision",
        "cancel_requested",
        "reason_code",
        "finished_at",
    )
    request = record.get("request") or {}
    return {
        **{k: record[k] for k in keys if k in record},
        "request": {k: request[k] for k in ("name", "task_type", "mode", "input_refs") if k in request},
    }


def safe_task(record):
    return {
        k: v
        for k, v in record.items()
        if k
        not in (
            "snapshot",
            "request_hash",
            "in_flight",
            "tool_checkpoints",
            "planning_checkpoint",
            "unfinished_planning",
            "submitted_snapshot",
            "authorization",
        )
    }


def unavailable_sources(source_refs, project_id, repository=None):
    repository = repository or repo
    unavailable = []
    for source_id in source_refs:
        asset = repository.get("data_assets", source_id)
        if not library.source_allowed(asset, project_id) and not library.scenario_source(asset):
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
    for key in ("content", "output", "model_review", "quality_verdict", "samples", "autonomous_plan"):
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
        result.pop("autonomous_plan", None)
        result["repair_history"] = []
        result["tool_calls"] = [{**item, "summary": {}} for item in result.get("tool_calls", [])]
        result["content_withheld"] = True
    elif (task.get("semantic_evidence") or {}).get("focus") == "scientific_terms":
        from .public_evidence import term_review_note

        if note := term_review_note(task, user, repository):
            result["scientific_review_note"] = note
    return result
