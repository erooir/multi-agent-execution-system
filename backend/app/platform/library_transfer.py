"""Move reusable definitions between installations, never task snapshots or executable handlers."""

from __future__ import annotations

import io
import zipfile
from copy import deepcopy
from typing import Literal

from pydantic import Field, ValidationError

from . import capability_service, library
from . import contracts as c
from . import service as s
from .db_schema import LIBRARY_ID


class Entry(c.Contract):
    key: str = Field(min_length=1, max_length=100)
    version: int = Field(ge=1)
    kind: Literal["skill", "agno_toolkit", "agent", "workflow", "skill_workflow"]
    spec: dict


class Package(c.Contract):
    format: Literal["hangzhi.library/1"] = "hangzhi.library/1"
    entries: list[Entry] = Field(max_length=1000)
    skipped: list[str] = Field(default_factory=list, max_length=1000)


def _table(kind):
    return {"agent": "agents", "workflow": "workflows", "skill_workflow": "workflows"}.get(
        kind, "capability_definitions"
    )


def _agent_spec(row):
    return {name: row[name] for name in c.AgentInput.model_fields if name in row and name != "project_id"}


def _flow_spec(row):
    return {
        "name": row["name"],
        "description": row.get("description", ""),
        "task_type": row["task_type"],
        "nodes": [
            {key: step[key] for key in (*c.WorkflowNode.model_fields, "agent_version") if key in step}
            for step in row["nodes"]
        ],
    }


def export(repository, user):
    """Export current system definitions without credentials, task data or files."""
    if user["role"] != "admin":
        s.fail("permission_denied", "只有平台管理员可以迁移系统资产", 403)
    entries, skipped = [], []
    with repository.transaction() as tx:
        available, equivalents = {}, {}

        def current(key, version):
            return key in available and str(available[key]) == str(version)

        def current_agent(key, version):
            if key not in available and version == 1:
                # A custom workflow from a workspace-based installation may still
                # pin an unmodified default. Translate only a byte-equivalent spec.
                old = tx.get("agents", key)
                if (
                    old
                    and old.get("project_id") == library.HISTORICAL_ID
                    and old.get("built_in")
                    and old["current_version"] == 1
                ):
                    target = defaults.get(s.digest(_agent_spec(old)))
                    if target:
                        equivalents[key] = (1, target)
                        available[key] = 1
            return current(key, version)

        def add(row, kind, spec):
            entry = Entry(key=row["id"], version=row["current_version"], kind=kind, spec=spec)
            if equivalents:
                entry.spec = _remap(entry, equivalents)
            entries.append(entry)
            available[row["id"]] = row["current_version"]

        for row in library.records(tx, "capability_definitions", status="published"):
            if row["kind"] not in {"skill", "agno_toolkit"}:
                skipped.append(row["name"])
                continue
            version = tx.get("capability_versions", f"{row['id']}:{row['current_version']}")
            if not version:
                skipped.append(row["name"])
                continue
            spec = version["spec"]
            if row["kind"] == "skill":
                add(
                    row,
                    "skill",
                    {
                        "name": row["name"],
                        "files": spec["files"],
                        "tool_bindings": spec.get("tool_bindings", {}),
                    },
                )
            else:
                add(
                    row,
                    "agno_toolkit",
                    {
                        "name": row["name"],
                        "description": row["description"],
                        "provider": spec["provider"],
                        "include_tools": spec["include_tools"],
                    },
                )

        pending, defaults = [], {}
        for row in library.records(tx, "agents", status="published"):
            if row.get("scope") == "reusable":
                skipped.append(row["name"])
                continue
            if (
                row.get("task_case_id")
                or row.get("candidate_id")
                or row.get("scope")
                or row.get("case_role")
                or row.get("explicit_workflow_only")
            ):
                continue
            if row.get("built_in") and row["current_version"] == 1:
                if len(row.get("capabilities", [])) == 1:
                    available[row["id"]] = row["current_version"]
                    defaults[s.digest(_agent_spec(row))] = row
                continue
            refs = row.get("runtime_bindings") or {}
            if any(
                ref.get("external") and not current(ref.get("definition_id"), ref.get("version"))
                for ref in [*refs.get("tools", []), *refs.get("skills", [])]
            ):
                skipped.append(row["name"])
                continue
            pending.append(row)

        while pending:
            ready = [
                row
                for row in pending
                if all(current_agent(m["agent_id"], m["version"]) for m in row.get("members", []))
            ]
            if not ready:
                skipped.extend(row["name"] for row in pending)
                break
            for row in ready:
                spec = _agent_spec(row)
                add(row, "agent", spec)
                pending.remove(row)

        for row in library.records(tx, "workflows", status="published"):
            if (
                (row.get("built_in") and row["current_version"] == 1)
                or library.managed(row)
                or row.get("task_case_id")
            ):
                continue
            if row.get("candidate_id") or row.get("source") not in (None, "downstream_v1"):
                skipped.append(row["name"])
                continue
            if not all(current_agent(n["agent_id"], n.get("agent_version")) for n in row["nodes"]):
                skipped.append(row["name"])
                continue
            if row.get("source") == "downstream_v1":
                add(
                    row,
                    "skill_workflow",
                    {key: value for key, value in row["template"].items() if key != "project_id"},
                )
            else:
                add(row, "workflow", _flow_spec(row))
    try:
        return Package(entries=entries, skipped=skipped)
    except ValidationError:
        s.fail("library_size", "一次最多迁移 1000 个自定义资产", 422)


def _remap(entry, mapped):
    """Compare and publish the same definition using destination IDs and version numbers."""
    spec = deepcopy(entry.spec)

    def resolve(key, version=None):
        if key not in mapped:
            return key, version
        source_version, record = mapped[key]
        if version is not None and str(source_version) != str(version):
            s.fail("version_unavailable", "引用了非当前版本，请在原系统更新依赖后重新导出", 409)
        return record["id"], record["current_version"]

    def tool(key, version=None):
        prefix, _, rest = key.partition(".")
        if prefix != "toolkit" or not rest:
            return key, version
        ref, _, fn = rest.partition(".")
        target, version = resolve(ref, version)
        return f"toolkit.{target}.{fn}", version

    if entry.kind == "skill":
        spec["tool_bindings"] = {name: tool(key)[0] for name, key in spec.get("tool_bindings", {}).items()}
    elif entry.kind == "agent":
        for ref in spec.get("members", []):
            ref["agent_id"], ref["version"] = resolve(ref["agent_id"], ref["version"])
        for ref in spec.get("skill_refs", []):
            ref["skill_id"], version = resolve(ref["skill_id"], ref["version"])
            ref["version"] = str(version)
        for ref in spec.get("tool_refs", []):
            ref["tool_id"], ref["version"] = tool(ref["tool_id"], ref["version"])
    elif entry.kind in {"workflow", "skill_workflow"}:
        for node in spec["nodes"]:
            node["agent_id"], node["agent_version"] = resolve(node["agent_id"], node["agent_version"])
            if entry.kind == "skill_workflow":
                node["skill_id"], version = resolve(node["skill_id"], node["skill_version"])
                node["skill_version"] = str(version)
    return spec


def _publish(kind, spec, user, tx):
    if kind == "skill":
        data = io.BytesIO()
        with zipfile.ZipFile(data, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            for name, text in spec["files"].items():
                if not isinstance(text, str):
                    raise TypeError("non-text skill")
                archive.writestr(name, text)
        draft = capability_service.import_skill(data.getvalue(), user, tx)
        return capability_service.publish(draft["id"], user, tx, spec["tool_bindings"])
    if kind == "agno_toolkit":
        body = c.NativeToolkitInput.model_validate(spec)
        draft = capability_service.create_native_toolkit(body.model_dump(), user, tx)
        return capability_service.publish(draft["id"], user, tx)
    if kind == "agent":
        interview = (spec.get("management_profile") or {}).get("creation_method") == "interview"
        draft = s.save_agent(spec, user, repository=tx, interview=interview)
        return s.agent_action(draft["id"], "publish", user, tx)
    if kind == "skill_workflow":
        from .v1 import workflows

        graph = workflows.Graph.model_validate({**spec, "project_id": LIBRARY_ID})
        return tx.get("workflows", workflows.save(tx, graph, user).id)
    for node in spec["nodes"]:
        agent = tx.get("agents", node["agent_id"])
        if not agent or agent["current_version"] != node.pop("agent_version"):
            s.fail("version_unavailable", "流程需要的智能体版本不可用，请更新依赖", 409)
    draft = s.save_workflow(spec, user, repository=tx)
    return s.publish_workflow(draft["id"], user, tx)


def load(package, user, repository):
    """Revalidate through the normal publishers, preserving references without overwriting any asset."""
    if user["role"] != "admin":
        s.fail("permission_denied", "只有平台管理员可以导入系统资产", 403)
    if len({e.key for e in package.entries}) != len(package.entries):
        s.fail("invalid_library", "资产包内有重复编号", 422)
    created = reused = 0
    with repository.transaction() as tx:
        tx.lock_project_initialization()
        known = {(item.kind, s.digest(item.spec)): item.key for item in export(tx, user).entries}
        mapped = {}
        order = ("agno_toolkit", "skill", "agent", "workflow", "skill_workflow")
        for entry in sorted(package.entries, key=lambda e: order.index(e.kind)):
            try:
                spec = _remap(entry, mapped)
                signature = (entry.kind, s.digest(spec))
                if signature in known:
                    record = tx.get(_table(entry.kind), known[signature])
                    reused += 1
                else:
                    record = _publish(entry.kind, spec, user, tx)
                    if not library.shared(record):
                        s.fail("private_dependency", "不能将依赖工作空间私有能力的资产导入系统", 422)
                    known[signature] = record["id"]
                    created += 1
            except s.DomainError:
                raise
            except (KeyError, TypeError, ValueError, AttributeError, zipfile.BadZipFile):
                s.fail("invalid_library", f"第 {created + reused + 1} 项格式不完整，未导入本批资产", 422)
            mapped[entry.key] = entry.version, record
        summary = {"created": created, "reused": reused}
        if created:
            s.audit(tx, LIBRARY_ID, "library.imported", LIBRARY_ID, user, summary)
        return summary
