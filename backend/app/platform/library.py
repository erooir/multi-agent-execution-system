"""One system catalogue. Workspaces own conversations, task instances and their data only.

The six existing tables use a reserved storage marker to avoid a schema rebuild
on DM8. There is no library project, membership list or per-workspace binding.
"""

from __future__ import annotations

import logging

from sqlalchemy import select

from .db_schema import HISTORICAL_ID, LIBRARY_ID, LIBRARY_KINDS, tables

BUILTIN_PUBLISHER = {"id": "platform-templates", "role": "admin"}
MIGRATION = "system-library-v1"
log = logging.getLogger(__name__)


def shared(record):
    return record.get("project_id") in {LIBRARY_ID, HISTORICAL_ID}


def available(record, project_id):
    """Old execution snapshots and task-only roles must still resolve exactly."""
    return bool(record and (shared(record) or record.get("project_id") == project_id))


def scenario_source(asset, code=None):
    return bool(
        asset
        and asset.get("project_id") == LIBRARY_ID
        and asset.get("system_scenario")
        and (code is None or asset["system_scenario"] == code)
        and asset.get("classification") == "public"
        and not asset.get("task_case_id")
    )


def source_allowed(asset, project_id, code=None):
    return bool(asset and (asset.get("project_id") == project_id or (code and scenario_source(asset, code))))


def can_edit(record, user):
    return user["role"] == "admin" or (user["role"] == "operator" and record.get("created_by") == user["id"])


def managed(record):
    return bool(
        record.get("edition_executor")
        or record.get("edition_case_id")
        or record.get("id") in {f"{LIBRARY_ID}-public-evidence-agent", f"{LIBRARY_ID}-public-evidence-flow"}
    )


def view(record, user):
    if record.get("pending_definition") and not can_edit(record, user):
        return {k: v for k, v in record.items() if k != "pending_definition"}
    return record


def save_draft(tx, kind, previous, body):
    """A change to a live definition takes effect only when published."""
    if previous.get("status") in {"published", "disabled"}:
        return tx.put(kind, {**previous, "pending_definition": body})
    return tx.put(
        kind, {**previous, **body, "status": "draft", "current_version": previous.get("current_version", 0)}
    )


def readable(record, user):
    return not shared(record) or can_edit(record, user) or record.get("status") != "draft"


def authorize(kind, record, user, write):
    from .service import fail

    if kind == "data_assets" and scenario_source(record):
        access(user)
        if write and user["role"] != "admin":
            fail("permission_denied", "只有管理员可以修改场景配套资料", 403)
        return
    if kind not in LIBRARY_KINDS or not readable(record, user):
        fail("not_found", "没有找到该系统资产", 404)
    if write and managed(record):
        fail("asset_locked", "内置场景和公开取证由系统统一维护，不能在此更改。", 409)
    if write and (not can_edit(record, user) or record["project_id"] == HISTORICAL_ID):
        fail("permission_denied", "系统资产只能由创建人或平台管理员修改，历史副本只可查看", 403)


def access(user, *, write=False):
    from .service import fail

    roles = {"admin", "operator"} if write else {"admin", "operator", "reviewer", "requester"}
    if user["role"] not in roles:
        fail("permission_denied", "当前身份不能修改系统资产" if write else "当前身份无权查看系统资产", 403)


def definition(body, previous, user):
    access(user, write=True)
    if previous and not shared(previous):
        from .service import fail

        fail("asset_locked", "任务中的临时配置只能在原任务内查看", 409)
    return {**body, "project_id": LIBRARY_ID, "created_by": previous.get("created_by", user["id"])}


def records(repository, kind, user=None, **filters):
    if kind not in LIBRARY_KINDS:
        raise ValueError("Not a system definition")
    rows = repository.list(kind, LIBRARY_ID, **filters)
    return rows if user is None else [view(row, user) for row in rows if readable(row, user)]


def summary(row, user):
    """Serve labels and pin identifiers, never duplicate entire tool packages on list pages."""
    out = {
        k: v
        for k, v in row.items()
        if k
        not in {
            "runtime_bindings",
            "executor_bindings",
            "template",
            "scenario_template",
            "draft_spec",
            "pending_definition",
        }
    }
    out["can_edit"] = can_edit(row, user) and not managed(row)
    if row.get("pending_definition") and out["can_edit"]:
        out["has_draft"] = True
    if pins := row.get("runtime_bindings"):
        out["runtime_bindings"] = {
            group: [{k: item.get(k) for k in ("id", "version", "checksum")} for item in pins.get(group, ())]
            for group in ("tools", "skills")
        }
    if executors := row.get("executor_bindings"):
        out["executor_bindings"] = {
            mode: {k: spec.get(k) for k in ("id", "version")}
            for mode, spec in executors.items()
            if isinstance(spec, dict)
        }
    return out


def _destination(kind, item, defaults):
    """Leave generated artifacts with their tasks. Keep old pins addressable by ID."""
    if (
        item.get("task_case_id")
        or item.get("scope") in {"task", "candidate", "evaluation"}
        or item.get("source") == "task_planning"
    ):
        return None
    if item.get("candidate_id") and item.get("scope") != "reusable":
        return None
    if kind == "capability_definitions":
        return LIBRARY_ID
    if (
        item.get("built_in")
        or item.get("case_role")
        or item.get("explicit_workflow_only")
        or kind == "workflows"
    ):
        prefix = item["project_id"]
        identifier = item["id"]
        if item.get("edition_executor") or identifier.startswith(
            (f"{prefix}-case-", f"{prefix}-public-evidence-")
        ):
            return HISTORICAL_ID
        if (
            identifier.startswith(prefix[:12] + "-")
            and item.get("current_version") == 1
            and item.get("status") == "published"
        ):
            canonical = defaults.get(LIBRARY_ID + identifier[len(prefix[:12]) :])
            if (
                canonical
                and item["name"] == canonical["name"]
                and item.get("instructions") == canonical.get("instructions")
            ):
                return HISTORICAL_ID
    return LIBRARY_ID


def _migrate(tx):
    """Only move the ownership column. Existing IDs and immutable version payloads stay intact."""
    from . import service

    moved = archived = 0
    for kind, versions in (
        ("agents", "agent_versions"),
        ("workflows", "workflow_versions"),
        ("capability_definitions", "capability_versions"),
    ):
        table, pins = tables[kind], tables[versions]
        defaults = {row["id"]: row for row in records(tx, kind)}
        old = select(table).where(table.c.project_id.not_in([LIBRARY_ID, HISTORICAL_ID]))
        targets = {LIBRARY_ID: [], HISTORICAL_ID: []}
        for row in tx.connection.execute(old):
            item = tx._record(row)
            dest = _destination(kind, item, defaults)
            if dest:
                targets[dest].append(item["id"])
        for target, keys in targets.items():
            for offset in range(0, len(keys), 300):
                batch = keys[offset : offset + 300]
                tx.connection.execute(table.update().where(table.c.id.in_(batch)).values(project_id=target))
                tx.connection.execute(
                    pins.update().where(pins.c.definition_id.in_(batch)).values(project_id=target)
                )
        moved += len(targets[LIBRARY_ID])
        archived += len(targets[HISTORICAL_ID])
    from ..casework import editions

    # Old grants stay in the workspace that supplied the private source files.
    for project in tx.list("projects"):
        edition = project.pop("scenario_edition", None)
        if not edition:
            continue
        bindings = {}
        for code, case in edition.get("cases", {}).items():
            if isinstance(case, dict) and case.get("input_refs"):
                bindings[code] = editions.sources(case)
        tx.put("projects", {**project, "case_sources": bindings})
    service.audit(
        tx,
        LIBRARY_ID,
        "library.upgraded",
        MIGRATION,
        BUILTIN_PUBLISHER,
        {"moved": moved, "historical": archived},
    )


def _restore_definitions(tx, expected):
    """Repair a partial restore from the latest system pin without replacing version history."""
    remaining = False
    for kind, ids in expected.items():
        table = tables[kind]
        absent = ids.difference(tx.connection.scalars(select(table.c.id).where(table.c.id.in_(ids))))
        for key in absent:
            versions = tx.list(kind[:-1] + "_versions", LIBRARY_ID, definition_id=key)
            if not versions:
                remaining = True
                continue
            pin = max(versions, key=lambda row: row["version"])
            record = {
                k: v
                for k, v in pin.items()
                if k
                not in {
                    "agent_id",
                    "workflow_id",
                    "definition_id",
                    "version",
                    "checksum",
                    "created_at",
                    "updated_at",
                }
            }
            tx.put(kind, {**record, "id": key})
    return remaining


def initialize(repository):
    """Run once per installation, independent of who signs in or opens a workspace."""
    from ..casework import editions
    from . import public_evidence, service

    base = _base_capabilities()
    with repository.transaction() as tx:
        tx.lock_project_initialization()
        if _restore_definitions(
            tx,
            {
                "agents": {f"{LIBRARY_ID}-{item['id']}" for item in base},
                "workflows": {f"{LIBRARY_ID}-flow-{item['id']}" for item in base},
            },
        ):
            _seed(tx)
        if not tx.get("audits", MIGRATION):
            _migrate(tx)
            tx.put(
                "audits",
                {
                    "id": MIGRATION,
                    "project_id": LIBRARY_ID,
                    "action": "library.initialized",
                    "actor": BUILTIN_PUBLISHER["id"],
                },
            )
    # Optional assets retry on startup without blocking unrelated work on a missing dependency.
    if not repository.get("workflows", "system-public-evidence-flow") or not repository.get(
        "agents", "system-public-evidence-agent"
    ):
        try:
            with repository.transaction() as tx:
                tx.lock_project_initialization()
                if _restore_definitions(
                    tx,
                    {
                        "agents": {"system-public-evidence-agent"},
                        "workflows": {"system-public-evidence-flow"},
                    },
                ):
                    public_evidence._workflow(tx)
        except (ValueError, ImportError, OSError, service.DomainError) as exc:
            log.warning("Public evidence support unavailable: %s", type(exc).__name__)
    try:
        codes = editions.catalog()
        expected = {
            "workflows": {editions.workflow_id(code) for code in codes},
            "agents": {editions.role_id(code, stage) for code in codes for stage in editions.STAGES},
        }
        with repository.transaction() as tx:
            tx.lock_project_initialization()
            missing = _restore_definitions(tx, expected)
        if missing:
            editions.upgrade(None, BUILTIN_PUBLISHER, repository)
    except (ValueError, ImportError, OSError, StopIteration, service.DomainError) as exc:
        log.warning("Scenario activation deferred: %s", type(exc).__name__)


def _base_capabilities():
    from .service import CAPABILITIES

    return [
        item
        for item in CAPABILITIES
        if item["available"] and item["id"] not in {"case_analysis", "autonomous_analysis"}
    ]


def _seed_agent(tx, capability, agent_id, available):
    from .contracts import AgentInput
    from .service import digest
    from .tool_registry import DEFINITIONS, freeze_bindings

    agent = AgentInput(
        project_id=LIBRARY_ID,
        name=capability["name"],
        description=capability["description"],
        capabilities=[capability["id"]],
        modalities=capability["modalities"],
        tool_ids=[capability["id"]],
        model_policy="cloud" if "cloud" in capability["modes"] else "local",
    ).model_dump()
    if capability["id"] in {"source_summary", "text_analysis"}:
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
        agent["runtime_bindings"] = freeze_bindings(agent, tx, catalogue=available)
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


def _seed(tx):
    """Provision only absent built-ins and leave existing publication states untouched."""
    from .tool_registry import catalog

    available = catalog(include_readiness=False)
    for capability in _base_capabilities():
        agent_id = f"{LIBRARY_ID}-{capability['id']}"
        workflow_id = f"{LIBRARY_ID}-flow-{capability['id']}"
        current = tx.get("agents", agent_id)
        if not current:
            _seed_agent(tx, capability, agent_id, available)
        if tx.get("workflows", workflow_id):
            continue
        wf = {
            "id": workflow_id,
            "project_id": LIBRARY_ID,
            "name": capability["name"],
            "description": "可复用的单智能体流程",
            "built_in": True,
            "task_type": capability["id"],
            "nodes": [
                {
                    "id": "process",
                    "label": capability["name"],
                    "agent_id": agent_id,
                    "agent_version": current["current_version"] if current else 1,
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
