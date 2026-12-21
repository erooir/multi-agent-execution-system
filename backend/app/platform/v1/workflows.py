"""System skill templates compiled into the existing autonomous DAG."""

import os
import re
from functools import partial
from typing import Literal
from uuid import uuid4

from pydantic import Field, ValidationError

from ... import auth
from ... import model_gateway as gateway
from .. import service as s
from ..planning import construct
from ..planning.actions import ToolError
from ..planning.graph import review_graph
from ..planning.sandbox import PlanningUnavailable
from ..tool_registry import catalog as tool_catalog
from ..tool_registry import freeze_bindings, validate_frozen
from .contracts import Item, Key, Strict


class Skill(Strict):
    agent_id: str = Field(description="发布智能体编号")
    agent_name: str = Field(description="智能体名称")
    agent_version: int = Field(description="不可变智能体版本")
    skill_id: str = Field(description="技能编号")
    name: str = Field(description="技能名称")
    version: str = Field(description="技能包版本")
    description: str = Field(description="用途")
    input_types: list[str] = Field(description="允许的来源模态")
    output_type: str = Field(description="交接结果类型")
    tools: list[str] = Field(description="该技能依赖的工具编号")


class Step(Strict):
    id: str = Field(pattern=r"^[A-Za-z][A-Za-z0-9_-]{0,39}$", description="图内唯一键，input 为保留字")
    label: Key = Field(description="节点名称")
    agent_id: Key = Field(description="系统中已发布的智能体编号")
    agent_version: int = Field(ge=1, description="目录中的智能体版本")
    skill_id: Item = Field(description="该智能体已获授权的技能编号")
    skill_version: Key = Field(description="目录中的技能版本")
    instructions: str = Field(min_length=1, max_length=1200, description="节点处理要求，不改变工具权限")
    when: Literal["always", "has_text", "has_table", "has_image", "has_pdf", "has_audio", "has_video"] = (
        Field("always", description="按冻结输入的模态或文件类型选择分支")
    )
    min_citations: int = Field(1, ge=1, le=100, description="本步需验证的最少不同引用数")
    review: str = Field(
        "结论可由资料支持", min_length=1, max_length=300, description="附加复核标准；独立审核仍由系统强制执行"
    )


class Link(Strict):
    source: Key = Field(alias="from", description="上游节点 ID 或 input（冻结的项目资料）")
    to: Key = Field(description="接收节点 ID")
    data_type: Literal["sources", "analysis"] = Field(description="input 传 sources，节点之间传 analysis")


class Graph(Strict):
    project_id: Key = Field(description="流程登记项目编号。跨项目执行时，业务请求填写实际运行项目编号")
    name: Key = Field(description="流程名称")
    nodes: list[Step] = Field(min_length=1, max_length=16, description="技能节点")
    links: list[Link] = Field(min_length=1, max_length=128, description="资料与上一步分析结果的连线")
    delivery_node: Key = Field(description="唯一交付节点，须汇合全部处理分支并总是执行")


class Revision(Graph):
    version: int = Field(ge=1, description="编辑基准版本，须与当前最新版本相符")


class Saved(Revision):
    id: str = Field(description="流程编号")
    saved: bool = Field(description="已保存为不可变版本")
    skills: list[str] | None = Field(
        None, description="include=skills 时返回当前可选技能名称，版本和编号见技能目录"
    )


class Draft(Strict):
    project_id: Key = Field(description="生成草稿的项目编号")
    description: str = Field(
        min_length=2, max_length=1200, description="自然语言任务描述，支持技能名、先后和并行提示"
    )
    agent_id: Key | None = Field(None, description="限定智能体，不填优先已发布文本分析智能体")
    public_egress_authorized: bool = Field(
        False,
        description="true 允许模型根据公开描述和可用技能在隔离环境中生成流程，省略或 false 时只生成本地骨架",
    )
    max_planning_requests: int = Field(
        1,
        ge=1,
        le=8,
        description="模型请求总上限。默认 1 次直接生成，2 至 8 次可按需查阅技能、咨询和修订，须在上限内确认。整次草稿限 1 元",
    )


def _task_type(agent):
    # The enclosing task is autonomous, but the node must run under its own published grant.
    return next(
        (
            kind
            for kind in ("autonomous_analysis", "text_analysis", "source_summary")
            if kind in agent.get("capabilities", []) and kind in agent.get("tool_ids", [])
        ),
        None,
    )


def _allowed(agent):
    return (
        agent.get("status") == "published"
        and not agent.get("task_case_id")
        and agent.get("model_policy") == "cloud"
        and agent.get("execution_strategy") == "tool_agent"
        and agent.get("structure") == "atomic"
        and not agent.get("case_role")
        and _task_type(agent) is not None
    )


def _skills(agent):
    binding = agent.get("runtime_bindings", {})
    tools = {
        key: tool["id"]
        for tool in binding.get("tools", [])
        if not tool.get("external")
        for key in (tool["id"], tool["name"])
    }
    for skill in binding.get("skills", []):
        required = skill["required_tools"]
        if skill.get("external") or set(required) - tools.keys():
            continue
        yield Skill(
            agent_id=agent["agent_id"],
            agent_name=agent["name"],
            agent_version=agent["version"],
            skill_id=skill["id"],
            version=str(skill["version"]),
            name=skill["name"],
            description=skill["description"],
            input_types=agent["modalities"],
            output_type="analysis",
            tools=[tools[k] for k in required],
        )


def catalog(tx, user, agent_name=None, skill_name=None, agent_id=None):
    s.library.access(user)
    result = []
    for item in s.library.records(tx, "agents", user, status="published"):
        if (
            not _allowed(item)
            or (agent_name and item["name"] != agent_name)
            or (agent_id and item["id"] != agent_id)
        ):
            continue
        agent = tx.get("agent_versions", f"{item['id']}:{item['current_version']}")
        if (
            not agent
            or not s.library.shared(agent)
            or agent.get("agent_id") != item["id"]
            or agent.get("version") != item["current_version"]
            or not _allowed(agent)
        ):
            continue
        try:
            validate_frozen(agent, tx)
        except ValueError:
            continue
        result.extend(v for v in _skills(agent) if not skill_name or skill_name in (v.name, v.skill_id))
    return result


def _draft_skills(tx, body, user):
    s.project_access(body.project_id, user, True, tx)
    options = catalog(tx, user, agent_id=body.agent_id)
    if not options:
        s.fail("no_skill", "没有匹配的已发布技能", 422)
    options.sort(key=lambda v: (not v.agent_id.endswith("-text_analysis"), v.agent_id))
    unique = {}
    for item in options:
        unique.setdefault(item.skill_id, item)
    return unique


def _local_plan(body, unique):
    words = body.description.lower()
    matched = []
    for item in unique.values():
        aliases = [item.name.lower(), item.skill_id.lower()]
        if item.skill_id == "table-analysis":
            aliases += ["表格", "统计", "分组", "汇总数据", "csv"]
        if item.skill_id == "evidence-analysis":
            aliases += ["引用", "证据", "核对", "原文", "摘要", "核验"]
        hits = [words.index(alias) for alias in aliases if alias in words]
        if hits:
            matched.append((min(hits), item))
    order = [v for _, v in sorted(matched, key=lambda pair: pair[0])][:15]
    if not order:
        order = [unique.get("evidence-analysis", next(iter(unique.values())))]
    parallel = bool(re.search("并行|同时|分别|parallel", words)) and len(order) > 1
    if parallel:
        order.append(unique.get("evidence-analysis", order[-1]))
    steps = []
    for i, item in enumerate(order):
        last = i == len(order) - 1
        before = [] if parallel or not i else [steps[-1]["id"]]
        if parallel and last:
            before = [step["id"] for step in steps]
        steps.append(
            {
                "id": f"n{i + 1}",
                "label": ("汇总复核" if last and parallel else item.name)[:100],
                "skill_ids": [item.skill_id],
                "instructions": body.description,
                "depends_on": before,
            }
        )
    return {"steps": steps, "delivery_node": steps[-1]["id"]}


def _current_editor(user):
    current = auth.store.get("users", user.get("username") or user["id"])
    if not current or current["id"] != user["id"] or not current.get("enabled", True):
        s.fail("permission_denied", "当前账号已不可用", 403)
    return current


async def _model_plan(body, unique, user):
    if os.environ.get("HANGZHI_OFFLINE", "").lower() == "true":
        s.fail("offline_policy", "当前部署已禁止模型请求", 503)
    skills = [
        {
            "id": item.skill_id,
            "description": item.description,
            "version": item.version,
            "name": item.name,
            "input_types": item.input_types,
            "output_type": item.output_type,
            "required_tools": item.tools,
        }
        for item in unique.values()
    ]
    granted = {key for item in unique.values() for key in item.tools}
    # validate_frozen checked these built-in contracts against the selected publications.
    tools = [t for t in tool_catalog(include_readiness=False)["tools"] if t["id"] in granted]
    run_id = f"workflow-draft-{uuid4().hex}"
    dispatched = 0

    def before_dispatch():
        # The gateway may have waited for a model slot. Recheck before reserving any money.
        nonlocal dispatched
        if dispatched >= body.max_planning_requests:
            raise gateway.ModelCallError("model_call_limit", "已用完本次草稿的模型请求次数")
        with s.repo.transaction() as tx:
            current = _draft_skills(tx, body, _current_editor(user))
            if any(current.get(key) != item for key, item in unique.items()):
                s.fail("version_unavailable", "待规划的技能目录已变化，请重新生成", 409)
        dispatched += 1

    try:
        with gateway.request_scope(run_id, 1, body.public_egress_authorized, before_dispatch=before_dispatch):
            result = await construct(
                {
                    "id": "draft",
                    "goal": body.description,
                    "deliverables": ["按任务描述提交汇总结果"],
                    "public_sources": {
                        "input": {"description": "运行时提供的原始资料", "sha256": s.digest("input")}
                    },
                },
                complete=partial(gateway.model_gateway.complete, run_id=run_id, json_mode=True),
                purpose="workflow_draft_planning",
                system=(
                    "本次只生成可编辑的技能流程草稿。input 表示任务运行时提供的原件。"
                    "无需资料内容，不判断资料缺失。"
                    + ("请直接调用 compute_plan 生成流程。" if body.max_planning_requests == 1 else "")
                ),
                skills=skills,
                tools=tools,
                reusable=[],
                draft=True,
                max_requests=body.max_planning_requests,
            )
    except PlanningUnavailable as exc:
        s.fail("planning_sandbox_unavailable", str(exc), 503)
    except ToolError as exc:
        if str(exc) == "PLANNING_TOKEN_LIMIT":
            s.fail("invalid_draft_plan", "规划内容超出本次容量，请缩短描述或减少可用技能后重试。", 422)
        s.fail("invalid_draft_plan", "规划记录不完整，请重新生成。", 422)
    except TimeoutError:
        s.fail("invalid_draft_plan", "规划记录不完整或规划超时，请重新生成。", 422)
    except gateway.BudgetExceeded:
        s.fail("budget_exhausted", "可用预算不足，无法生成模型草稿", 422)
    except gateway.ModelCallError as exc:
        s.fail(exc.code, "模型未能生成草稿，请检查模型配置和服务状态", 503)
    if result["status"] != "COMMITTED":
        s.fail(
            "invalid_draft_plan",
            "没有在请求上限内生成符合技能和资料要求的流程，请细化目标或允许更多规划轮次。",
            422,
        )
    return result["execution_plan"]["plan"], result["plan"]["nodes"]


def _draft_graph(body, unique, plan, *, raw_nodes=()):
    # A merge can read both original material and predecessor results.
    reads_original = {n["id"] for n in raw_nodes if any(b["kind"] == "PUBLIC" for b in n["inputs"])}
    nodes, links = [], []
    for step in plan["steps"]:
        item = unique[step["skill_ids"][0]]
        key = step["id"]
        nodes.append(
            Step(
                id=key,
                label=step["label"],
                agent_id=item.agent_id,
                agent_version=item.agent_version,
                skill_id=item.skill_id,
                skill_version=item.version,
                instructions=step["instructions"],
                **({"review": "；".join(step["success_criteria"])} if "success_criteria" in step else {}),
            )
        )
        incoming = step["depends_on"]
        if not incoming or key in reads_original:
            incoming = ["input", *incoming]
        for source in incoming:
            links.append(
                Link(
                    **{"from": source, "to": key, "data_type": "sources" if source == "input" else "analysis"}
                )
            )
    return Graph(
        name=body.description[:100],
        project_id=body.project_id,
        nodes=nodes,
        links=links,
        delivery_node=plan["delivery_node"],
    )


async def draft(body, user):
    with s.repo.transaction() as tx:
        unique = _draft_skills(tx, body, user)
        if not body.public_egress_authorized:
            return _draft_graph(body, unique, _local_plan(body, unique))

    # No project lock or database transaction across a potentially slow model call.
    plan, raw_nodes = await _model_plan(body, unique, user)
    try:
        graph = _draft_graph(body, unique, plan, raw_nodes=raw_nodes)
    except ValidationError:
        s.fail("invalid_draft_plan", "模型返回的节点字段不符合流程要求", 422)
    with s.repo.transaction() as tx:
        s.project_access(body.project_id, _current_editor(user), True, tx)
        validate(tx, graph)
    return graph


def _bind(tx, node):
    current = tx.get("agents", node.agent_id)
    if not current or not s.library.shared(current) or not _allowed(current):
        s.fail("skill_denied", f"节点 {node.id} 未绑定已发布的系统智能体", 403)
    version = tx.get("agent_versions", f"{node.agent_id}:{node.agent_version}")
    if (
        not version
        or not s.library.shared(version)
        or version.get("agent_id") != node.agent_id
        or version.get("version") != node.agent_version
        or not _allowed(version)
    ):
        s.fail("version_unavailable", f"节点 {node.id} 智能体版本不可用", 409)
    try:
        validate_frozen(version, tx)
    except ValueError:
        s.fail("version_unavailable", f"节点 {node.id} 的已发布技能或工具已变化", 409)
    skill = next(
        (x for x in _skills(version) if x.skill_id == node.skill_id and x.version == node.skill_version), None
    )
    if not skill:
        s.fail("skill_denied", f"节点 {node.id} 未获该技能版本授权", 403)
    return skill, version


def validate(tx, graph):
    nodes = {n.id: n for n in graph.nodes}
    if len(nodes) != len(graph.nodes) or "input" in nodes:
        s.fail("invalid_graph", "节点键重复或占用 input", 422)
    if graph.delivery_node not in nodes or nodes[graph.delivery_node].when != "always":
        s.fail("invalid_graph", "交付节点必须存在，且不允许附带分支条件", 422)
    incoming = {key: [] for key in nodes}
    for link in graph.links:
        if link.to not in nodes or (link.source != "input" and link.source not in nodes):
            s.fail("invalid_link", f"连线 {link.source} → {link.to} 引用了不存在的节点", 422)
        if (link.source == "input") != (link.data_type == "sources"):
            s.fail("link_type", f"节点 {link.to} 的输入数据类型不匹配", 422)
        if link.source in incoming[link.to]:
            s.fail("duplicate_link", f"节点 {link.to} 存在重复连线", 422)
        incoming[link.to].append(link.source)
    if empty := next((k for k, v in incoming.items() if not v), None):
        s.fail("missing_input", f"节点 {empty} 缺少输入连线", 422)
    plan = {
        "delivery_node": graph.delivery_node,
        "steps": [{"id": k, "depends_on": [v for v in deps if v != "input"]} for k, deps in incoming.items()],
    }
    if errors := review_graph(plan):
        s.fail("invalid_graph", str(errors[0]), 422)
    return [
        (nodes[item["id"]], incoming[item["id"]], *_bind(tx, nodes[item["id"]])) for item in plan["steps"]
    ]


def _registration(tx, definition):
    """An intermediate release replaced the project and recorded the editor as creator."""
    origin = definition
    if definition["template"]["project_id"] == s.library.LIBRARY_ID and definition["current_version"] > 1:
        origin = _version(tx, definition, 1)
    project_id = origin["template"]["project_id"]
    if project_id == s.library.LIBRARY_ID or not tx.get("projects", project_id):
        project_id = None
    return project_id, origin.get("created_by")


def save(tx, body, user, workflow_id=None):
    s.project_access(body.project_id, user, True, tx)
    old = {}
    if workflow_id:
        old = tx.get("workflows", workflow_id, for_update=True)
        if not old or old["project_id"] != s.library.LIBRARY_ID:
            s.fail("not_found", "未找到此技能流程", 404)
        _version(tx, old, old["current_version"])
        registered, old["created_by"] = _registration(tx, old)
        if registered and registered != body.project_id:
            s.fail("immutable_project", "不能跨项目更改流程的登记项目", 403)
        # Pre-library templates had project editors but no owner. Keep that policy
        # across revisions, without granting the first editor exclusive ownership.
        if old["created_by"] or not registered:
            s.library.authorize("workflows", old, user, write=True)
        if old["current_version"] != body.version:
            s.fail("revision_conflict", "流程已有更新版本，请重新读取", 409)
    row = publish_template(tx, body, user, old)
    return Saved(**row["template"], id=row["id"], version=row["current_version"], saved=True)


def publish_template(tx, body, user, previous=None):
    """Publish an authorized V1 graph or a project-independent library import."""
    items = validate(tx, body)
    data = {
        **(previous or {"created_by": user["id"]}),
        "source": "downstream_v1",
        "project_id": s.library.LIBRARY_ID,
        "name": body.name,
        "description": "按技能编排的下游任务模板",
        "task_type": "autonomous_analysis",
        "template": body.model_dump(by_alias=True, exclude={"version"}),
        "nodes": [
            {
                "id": n.id,
                "label": n.label,
                "agent_id": n.agent_id,
                "agent_version": n.agent_version,
                "depends_on": [k for k in before if k != "input"],
                "config": {},
            }
            for n, before, _, _ in items
        ],
    }
    return s.persist_workflow(tx, data, user)


def _version(tx, definition, version):
    if definition.get("source") != "downstream_v1":
        s.fail("not_found", "未找到此技能流程", 404)
    workflow_id = definition["id"]
    row = tx.get("workflow_versions", f"{workflow_id}:{version}")
    if not row or row["definition_id"] != workflow_id or row["project_id"] != definition["project_id"]:
        s.fail("not_found", "流程版本不存在", 404)
    if (
        row["version"] != version
        or row["checksum"] != s.digest(row["template"])
        or definition["status"] != "published"
    ):
        s.fail("version_unavailable", "流程版本已失效", 409)
    return row


def _read_template(tx, workflow_id, user, version):
    definition = s.required("workflows", workflow_id, user, repository=tx)
    return definition, _version(tx, definition, version or definition["current_version"])


def _saved(row, project_id, skills=None):
    return Saved(
        **{**row["template"], "project_id": project_id},
        id=row["definition_id"],
        version=row["version"],
        saved=True,
        skills=skills,
    )


def fetch(tx, workflow_id, user, version=None, with_skills=False, project_id=None):
    definition, row = _read_template(tx, workflow_id, user, version)
    registered, _ = _registration(tx, definition)
    if not registered:
        if project_id is None:
            s.fail(
                "workflow_project_required",
                "此流程没有有效的登记项目。请用查询参数 project_id 指定本次使用的项目，保存下一版时可重新登记。",
                409,
            )
        s.project_access(project_id, user, repository=tx)
    skills = sorted({item.name for item in catalog(tx, user)}) if with_skills else None
    return _saved(row, registered or project_id, skills)


def freeze_step(version, step):
    """Scope a pinned publication to one node, without changing or republishing the agent."""
    frozen = {
        **version,
        "id": version["agent_id"],
        "v1_node_id": step["id"],
        "instructions": f"{version.get('instructions', '')}\n本流程节点要求：{step['instructions']}",
        "tool_refs": [r for r in version["tool_refs"] if r["tool_id"] in step["tool_ids"]],
        "skill_refs": [r for r in version["skill_refs"] if r["skill_id"] in step["skill_ids"]],
    }
    # Resolve against the publication itself, never today's catalog or a different agent.
    frozen["runtime_bindings"] = freeze_bindings(frozen, catalogue=version["runtime_bindings"])
    return frozen


def prepare_template(tx, project_id, user, config, assets):
    s.project_access(project_id, user, repository=tx)
    _, row = _read_template(tx, config["workflow_id"], user, config["workflow_version"])
    graph = _saved(row, project_id)
    versions = {}
    plan = compile_plan(tx, graph, assets, versions=versions)
    return graph, plan, versions


def intake_snapshot(tx, case, body, user, assets):
    config = case["downstream"]
    if (
        config["workflow_id"] != body["workflow_id"]
        or not config.get("workflow_version")
        or case["project_id"] != body["project_id"]
        or body["task_type"] != "autonomous_analysis"
    ):
        s.fail("invalid_workflow", "任务与已指定的技能流程不匹配", 409)
    graph, plan, versions = prepare_template(tx, body["project_id"], user, config, assets)
    workflow = {
        "id": graph.id,
        "version": graph.version,
        "name": graph.name,
        "source": "downstream_v1",
        "task_type": body["task_type"],
        "delivery_node": graph.delivery_node,
        "nodes": plan["steps"],
    }
    return workflow, [freeze_step(versions[step["id"]], step) for step in plan["steps"]]


def compile_plan(tx, graph, assets, *, versions=None):
    types = {a["modality"] for a in assets}
    flags = {"always", *("has_" + kind for kind in types)}
    if "structured" in types:
        flags.add("has_table")
    if any(a["media_type"].partition(";")[0] == "application/pdf" for a in assets):
        flags.add("has_pdf")
    active = set()
    steps = []
    for node, sources, skill, agent in validate(tx, graph):
        before = [k for k in sources if k in active]
        if node.when not in flags or ("input" not in sources and not before):
            continue
        if types - set(skill.input_types):
            s.fail("node_input_type", f"节点 {node.id} 的智能体不支持指定资料类型", 422)
        authorized = [t["id"] for t in agent["runtime_bindings"]["tools"] if not t.get("external")]
        tools = list(dict.fromkeys([*skill.tools, *authorized]))[:16]
        if set(skill.tools) - set(tools):
            s.fail("skill_tools_unavailable", f"节点 {node.id} 工具依赖超出限制", 422)
        if versions is not None:
            versions[node.id] = agent
        steps.append(
            {
                "id": node.id,
                "depends_on": before,
                "label": node.label,
                "agent_id": node.agent_id,
                "agent_version": node.agent_version,
                "task_type": _task_type(agent),
                "instructions": node.instructions,
                "input_description": "冻结来源与前驱产物",
                "output_description": "包含证据引用的分析",
                "success_criteria": [node.review],
                "tool_ids": tools,
                "skill_ids": [node.skill_id],
                "skill_version": skill.version,
                "min_citations": node.min_citations,
            }
        )
        active.add(node.id)
    plan = {
        "steps": steps,
        "delivery_node": graph.delivery_node,
        "rationale": "执行已发布的技能流程",
        "missing_data": [],
    }
    if not steps or graph.delivery_node not in active or review_graph(plan):
        s.fail("inactive_delivery", "当前资料的分支条件无法组成完整交付流程", 422)
    return plan
