"""Built-in, domain and system capabilities with immutable runtime bindings."""

from __future__ import annotations

import hashlib
import json
import logging
import re
from copy import deepcopy
from functools import lru_cache
from pathlib import Path

from agno.skills import LocalSkills
from agno.skills.errors import SkillValidationError

from .contracts import (
    Contract,
    EvidenceLocate,
    SourceRead,
    SourceSearch,
    TableAggregate,
    TableOperation,
    ToolResult,
)

ROOT = Path(__file__).resolve().parents[3]
SKILL_ROOT = ROOT / "skills"
RUNTIME_CONTRACT_VERSION = 1
DEFINITIONS = [
    ("data.list_sources", "list_sources", "授权资料目录", "tool", Contract),
    ("data.read_source", "read_source", "阅读原文片段", "tool", SourceRead),
    ("data.search_sources", "search_sources", "检索授权资料", "tool", SourceSearch),
    ("data.locate_evidence", "locate_evidence", "定位原文证据", "tool", EvidenceLocate),
    ("mcp.tables.transform", "table_transform", "MCP 表格筛选/排序/去重", "mcp", TableOperation),
    ("mcp.tables.aggregate", "table_aggregate", "MCP 分组与统计", "mcp", TableAggregate),
]
BASE_TOOL_IDS = frozenset(d[0] for d in DEFINITIONS)


def digest(value):
    return hashlib.sha256(
        json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    ).hexdigest()


def safe_name(value: str) -> str:
    normalized = re.sub(r"[^A-Za-z0-9_]+", "_", value).strip("_")
    return (normalized or "capability")[:48]


def _revision(paths):
    return tuple((p, stat.st_mtime_ns, stat.st_size) for p in sorted(paths) if (stat := p.stat()))


def _tool_specs(requested=None):
    from .domain_tool import operation_catalog

    operations = operation_catalog()
    paths = {
        Path(__file__).with_name(name) for name in ("domain_tool.py", "domain_session.py", "tool_runtime.py")
    }
    for op in operations.values():
        paths.add(Path(op.execute.__code__.co_filename))
        paths.update(ROOT / name for name in op.dependencies)
    tools = _built_in_tools(_revision(paths), tuple(operations), Path.read_text)
    return [deepcopy(tool) for tool in tools if requested is None or tool["id"] in requested]


@lru_cache(maxsize=2)
def _built_in_tools(revision, operation_ids, read_text):
    # Changes to deployed code invalidate the cache. Never cache external grants or availability.
    base = DEFINITIONS
    runtime_source = (
        read_text(Path(__file__).with_name("tool_runtime.py"), encoding="utf-8") if base else None
    )
    tools = [
        {
            "id": tool_id,
            "name": name,
            "label": label,
            "kind": kind,
            "version": 4,
            "adapter": "builtin",
            "input_schema": model.model_json_schema(),
            "output_schema": ToolResult.model_json_schema(),
            "read_only": True,
            "external": False,
            "runtime_contract_version": RUNTIME_CONTRACT_VERSION,
            "checksum": digest(
                {
                    "id": tool_id,
                    "runtime": runtime_source,
                    "schema": model.model_json_schema(),
                }
            ),
        }
        for tool_id, name, label, kind, model in base
    ]
    from .domain_tool import operation_catalog

    operations = list(operation_catalog().values())
    if any(op.id in BASE_TOOL_IDS or op.name in {r[1] for r in DEFINITIONS} for op in operations):
        raise ValueError("duplicate_domain_tool")
    # Read shared dependencies once within this catalog snapshot; the next snapshot
    # still detects replaced code or package versions.
    checksums, installed = {}, {}
    tools.extend(operation.spec(checksums, installed) for operation in operations)
    return tools


def _skill_specs(requested=None):
    if requested is not None and not requested:
        return []
    revisions = _revision(p for p in SKILL_ROOT.rglob("*") if p.is_file() and not p.is_symlink())
    return [
        deepcopy(skill)
        for skill in _built_in_skills(revisions)
        if requested is None or skill["id"] in requested
    ]


@lru_cache(maxsize=2)
def _built_in_skills(revisions):
    skills = []
    logger = logging.getLogger(__name__)
    for markdown in sorted(SKILL_ROOT.glob("*/SKILL.md")):
        directory = markdown.parent
        if directory.name.startswith(".") or directory.is_symlink() or markdown.is_symlink():
            continue
        try:
            (skill,) = LocalSkills(str(directory)).load()
            path = Path(skill.source_path).resolve()
            if path.parent != SKILL_ROOT.resolve() or skill.scripts:
                raise ValueError("skill_package_not_allowed")
            files = {"SKILL.md": markdown.read_text(encoding="utf-8")}
            for name in skill.references:
                target = (path / "references" / name).resolve()
                if not target.is_relative_to(path / "references"):
                    raise ValueError("skill_reference_not_allowed")
                files[f"references/{name}"] = target.read_text(encoding="utf-8")
        except (SkillValidationError, ValueError, TypeError, OSError) as exc:
            logger.warning("Skipped unreadable built-in skill %s (%s)", directory.name, type(exc).__name__)
            continue
        skills.append(
            {
                "id": skill.name,
                "name": (skill.metadata or {}).get("title")
                or {"evidence-analysis": "证据分析", "table-analysis": "表格分析"}.get(
                    skill.name, skill.name
                ),
                "description": skill.description,
                "version": (skill.metadata or {}).get("version", "1.0.0"),
                "checksum": digest(files),
                "references": skill.references,
                "required_tools": skill.allowed_tools or [],
                "files": files,
                "external": False,
                "runtime_contract_version": RUNTIME_CONTRACT_VERSION,
            }
        )
    return skills


def _mcp_servers():
    return [
        {
            "id": "project-tables",
            "version": 3,
            "transport": "stdio",
            "external": False,
            "runtime_contract_version": RUNTIME_CONTRACT_VERSION,
            "checksum": hashlib.sha256(Path(__file__).with_name("mcp_server.py").read_bytes()).hexdigest(),
        }
    ]


def _external_items(definition, version):
    spec = version["spec"]
    kind = definition["kind"]
    common = {
        "version": version["version"],
        "checksum": version["checksum"],
        "runtime_contract_version": version.get("runtime_contract_version", RUNTIME_CONTRACT_VERSION),
        "external": True,
        "definition_id": definition["id"],
        "native_driver": "agno",
    }
    if kind == "skill":
        return {
            "skills": [
                {
                    **common,
                    "id": definition["id"],
                    "name": definition["name"],
                    "description": definition.get("description", ""),
                    "references": spec["references"],
                    "required_tools": spec["required_tools"],
                    "tool_bindings": spec.get("tool_bindings", {}),
                    "files": spec["files"],
                }
            ]
        }
    if kind == "http_tool":
        tool_id = definition["id"]
        name = f"ext__{safe_name(definition['name'])}__{version['checksum'][:8]}"
        return {
            "tools": [
                {
                    **common,
                    "id": tool_id,
                    "name": name,
                    "label": definition["name"],
                    "description": definition.get("description", ""),
                    "kind": "tool",
                    "adapter": "http_json",
                    "input_schema": spec["input_schema"],
                    "output_schema": spec["output_schema"],
                    "read_only": True,
                    "handler": {
                        key: spec[key] for key in ("url", "secret_ref", "timeout_seconds", "max_result_bytes")
                    },
                }
            ]
        }
    if kind == "agno_toolkit":
        tools = []
        for remote in spec.get("tools", []):
            remote_name = remote["name"]
            tools.append(
                {
                    **common,
                    "id": f"toolkit.{definition['id']}.{remote_name}",
                    "name": remote_name,
                    "label": f"{definition['name']} / {remote_name}",
                    "description": remote.get("description", ""),
                    "kind": "tool",
                    "adapter": "agno_toolkit",
                    "native_driver": spec["native_driver"],
                    "input_schema": remote.get("inputSchema") or {"type": "object"},
                    "read_only": spec["read_only"],
                    "handler": {
                        "provider": spec["provider"],
                        "include_tools": spec["include_tools"],
                    },
                }
            )
        return {"tools": tools}
    if kind == "mcp_server":
        server = {
            **common,
            "id": definition["id"],
            "name": definition["name"],
            "transport": spec["transport"],
            "handler": {
                key: spec.get(key)
                for key in ("transport", "url", "launcher_id", "secret_ref", "tools")
                if spec.get(key) is not None
            },
        }
        tools = []
        for remote in spec.get("tools", []):
            remote_name = remote["name"]
            tools.append(
                {
                    **common,
                    "id": f"mcp.{definition['id']}.{remote_name}",
                    "name": f"mcp__{safe_name(definition['name'])}__{safe_name(remote_name)}__{version['checksum'][:8]}",
                    "label": f"{definition['name']} / {remote_name}",
                    "description": remote.get("description", ""),
                    "kind": "mcp",
                    "adapter": "mcp",
                    "server_id": definition["id"],
                    "remote_name": remote_name,
                    "transport": spec["transport"],
                    "input_schema": remote.get("inputSchema") or {"type": "object"},
                    "output_schema": remote.get("outputSchema"),
                    "read_only": True,
                    "handler": server["handler"],
                }
            )
        return {"tools": tools, "mcp_servers": [server]}
    raise ValueError("capability_kind_unsupported")


def catalog(repository=None, *, include_readiness=True):
    result = {
        "tools": _tool_specs(),
        "skills": _skill_specs(),
        "mcp_servers": _mcp_servers(),
        "definitions": [],
    }
    if include_readiness:
        result["readiness"] = capability_readiness(result)
    if repository is None:
        return result
    from .library import records

    for definition in records(repository, "capability_definitions"):
        result["definitions"].append(
            {key: value for key, value in definition.items() if key not in {"spec", "draft_spec", "secret"}}
        )
        if definition.get("status") != "published" or not definition.get("current_version"):
            continue
        version = repository.get("capability_versions", f"{definition['id']}:{definition['current_version']}")
        try:
            if not version or version.get("checksum") != digest(version["spec"]):
                raise ValueError("capability_version_unavailable")
            items_by_kind = _external_items(definition, version)
        except (ValueError, KeyError, TypeError):
            # Keep unaffected skills usable. A task explicitly requesting this one
            # still fails at binding time instead of running a different version.
            result["definitions"][-1]["unavailable_reason"] = "版本内容不完整，请重新发布"
            logging.getLogger(__name__).warning("Skipping damaged capability %s", definition["id"])
            continue
        for key, items in items_by_kind.items():
            result.setdefault(key, []).extend(items)
    return result


def analysis_grant(agent):
    """The enclosing task may be autonomous, but its nodes use the published role's grant."""
    return next(
        (
            kind
            for kind in ("autonomous_analysis", "text_analysis", "source_summary")
            if kind in agent.get("capabilities", []) and kind in agent.get("tool_ids", [])
        ),
        None,
    )


def step_sources(plan, inputs):
    """Explicit source bindings narrow all tool readers. Older flows grant all task inputs."""
    ids = {b["source"] for b in plan.get("inputs", []) if b["kind"] == "PUBLIC"}
    return [item for item in inputs if item["id"] in ids] if ids else inputs


def freeze_step(version, step):
    """Bind a published version to one assignment without changing its instructions or grants in storage."""
    instructions = version.get("instructions", "")
    if step["instructions"] and step["instructions"] != instructions:
        instructions += f"\n本流程节点要求：{step['instructions']}"
    if version.get("limited_method"):
        instructions += "\n" + version["limited_method"]
    return {
        **granted_bindings(version, step),
        "id": version["agent_id"],
        "planned_node_id": step["id"],
        "instructions": instructions,
    }


def granted_bindings(version, grant):
    """Only narrow a frozen version. Never acquire dependencies from the current installation."""
    frozen = {
        **version,
        "tool_refs": [r for r in version.get("tool_refs", []) if r["tool_id"] in grant["tool_ids"]],
        "skill_refs": [r for r in version.get("skill_refs", []) if r["skill_id"] in grant["skill_ids"]],
    }
    frozen["runtime_bindings"] = freeze_bindings(
        frozen, catalogue=version.get("runtime_bindings") or {"tools": [], "skills": [], "mcp_servers": []}
    )
    return frozen


def freeze_assignment(team, step):
    """A repeated role gets one assignment per graph node. Members retain their own grants."""
    assignments = []
    parents = {}
    for suffix, member in team:
        node = {**step, "id": step["id"] + suffix}
        if suffix:
            node["instructions"] = parents[suffix.rsplit(".", 1)[0]]
        frozen = freeze_step(member, node)
        parents[suffix] = frozen["instructions"]
        assignments.append(frozen)
    return assignments


def capability_readiness(catalogue):
    """Operational readiness is separate from immutable capability definitions."""
    import importlib.metadata
    import os
    import time

    from ..casework.provider_versions import binary
    from .domain_tool import operation_catalog
    from .script_sandbox import _prefix, _verify_engine, configuration

    operations = operation_catalog()
    tool_states = {}
    for tool in catalogue["tools"]:
        reasons = []
        op = operations.get(tool["id"])
        for package in op.packages if op else ():
            try:
                importlib.metadata.version(package)
            except importlib.metadata.PackageNotFoundError:
                reasons.append("缺少依赖 " + package)
        if tool["id"] in {"media.probe", "audio.transcribe", "video.sample_frames"} and not binary("ffprobe"):
            reasons.append("未配置本地 ffprobe")
        if tool["id"] == "audio.transcribe":
            if not binary("ffmpeg"):
                reasons.append("未配置本地 ffmpeg")
            model = Path(os.getenv("HANGZHI_ASR_MODEL_DIR", "/not-configured"))
            if not all(
                (model / filename).is_file() for filename in ("model.bin", "config.json", "tokenizer.json")
            ):
                reasons.append("未配置完整的本地语音模型")
        if tool["id"] == "script.execute":
            config = configuration()
            if not config["ready"]:
                reasons.append("未启用带固定镜像摘要的 Podman 隔离执行器")
            else:
                try:
                    _verify_engine(tuple(_prefix(config)), config["image"], int(time.monotonic() / 30))
                except ValueError as exc:
                    reasons.append("隔离执行器检查未通过：" + str(exc))
        tool_states[tool["id"]] = {
            "available": not reasons,
            "status": "unavailable" if reasons else "ready",
            "reason": "；".join(reasons) if reasons else "本机依赖检查通过，实际任务仍须通过授权及输入校验",
        }
    names = {tool["name"]: tool["id"] for tool in catalogue["tools"]}
    skill_states = {}
    for skill in catalogue["skills"]:
        missing = [
            name
            for name in skill["required_tools"]
            if not tool_states.get(names.get(name, name), {}).get("available")
        ]
        skill_states[skill["id"]] = {
            "available": not missing,
            "status": "unavailable" if missing else "ready",
            "reason": "依赖未就绪：" + "、".join(missing)
            if missing
            else "依赖工具已就绪；仍需为智能体逐项授权",
        }
    return {"tools": tool_states, "skills": skill_states}


def freeze_bindings(agent, repository=None, *, catalogue=None):
    available = catalogue if catalogue is not None else catalog(repository, include_readiness=False)
    tools, skills = [], []
    for key, id_key, target in (("tool_refs", "tool_id", tools), ("skill_refs", "skill_id", skills)):
        pool = available["tools" if key == "tool_refs" else "skills"]
        for ref in agent.get(key, []):
            found = next(
                (
                    item
                    for item in pool
                    if item["id"] == ref[id_key] and str(item["version"]) == str(ref["version"])
                ),
                None,
            )
            if not found or any(item["id"] == found["id"] for item in target):
                raise ValueError("capability_version_unavailable")
            target.append(deepcopy(found))
    allowed = {item["name"] for item in tools} | {item["id"] for item in tools}
    for skill in skills:
        mapped = [skill.get("tool_bindings", {}).get(name, name) for name in skill["required_tools"]]
        if set(mapped) - allowed:
            raise ValueError("skill_tools_not_authorized")
        skill["required_tools"] = mapped
    server_ids = {item.get("server_id") for item in tools if item["kind"] == "mcp"}
    return {
        "tools": tools,
        "skills": skills,
        "mcp_servers": [
            item
            for item in available["mcp_servers"]
            if (item["id"] in server_ids or (not item["external"] and any(t["kind"] == "mcp" for t in tools)))
        ],
    }


def permissions(agent):
    return (
        set(agent.get("tool_ids", []))
        | {f"tool:{item['tool_id']}@{item['version']}" for item in agent.get("tool_refs", [])}
        | {f"skill:{item['skill_id']}@{item['version']}" for item in agent.get("skill_refs", [])}
    )


def validate_frozen(agent, repository=None):
    if agent.get("executor_bindings"):
        from ..casework.executors.registry import validate_binding

        validate_binding(agent)
    if agent.get("execution_strategy") != "tool_agent" and not agent.get("runtime_bindings"):
        return
    bindings = agent.get("runtime_bindings") or {}
    tools = bindings.get("tools", [])
    skills = bindings.get("skills", [])
    for item in [*tools, *skills]:
        if item.get("runtime_contract_version", RUNTIME_CONTRACT_VERSION) != RUNTIME_CONTRACT_VERSION:
            raise ValueError("capability_version_changed")
        if item.get("external") and not item.get("checksum"):
            raise ValueError("capability_version_changed")

    for items, lookup in (
        ([item for item in tools if not item.get("external")], _tool_specs),
        ([item for item in skills if not item.get("external")], _skill_specs),
    ):
        current = {item["id"]: item for item in lookup({item["id"] for item in items})}
        for item in items:
            candidate = current.get(item["id"])
            if candidate != item or str(item["version"]) != str(candidate["version"]):
                raise ValueError("capability_version_changed")
    current_servers = {item["id"]: item for item in _mcp_servers()}
    for item in bindings.get("mcp_servers", []):
        current = current_servers.get(item["id"]) if not item.get("external") else item
        if current != item or str(item["version"]) != str(current["version"]):
            raise ValueError("capability_version_changed")

    if repository is not None:
        for kind, items in (("tools", tools), ("skills", skills)):
            for item in items:
                if not item.get("external"):
                    continue
                definition = repository.get("capability_definitions", item.get("definition_id"))
                if not definition or definition.get("status") in {"revoked", "destroyed"}:
                    raise ValueError("capability_revoked")
                version = repository.get("capability_versions", f"{definition['id']}:{item['version']}")
                if not version or version["checksum"] != item["checksum"]:
                    raise ValueError("capability_version_changed")
                expected = next(
                    (
                        candidate
                        for candidate in _external_items(definition, version)[kind]
                        if candidate["id"] == item["id"]
                    ),
                    None,
                )
                if expected is not None and kind == "skills":
                    bindings_map = expected.get("tool_bindings", {})
                    expected["required_tools"] = [
                        bindings_map.get(name, name) for name in expected["required_tools"]
                    ]
                if expected != item:
                    raise ValueError("capability_version_changed")

    allowed = {item["name"] for item in tools} | {item["id"] for item in tools}
    if any(set(item["required_tools"]) - allowed for item in skills):
        raise ValueError("capability_version_changed")
