"""Project-scoped skill templates compiled into the existing autonomous DAG."""

import re
from typing import Literal

from pydantic import Field

from .. import service as s
from ..task_case_runtime import review_graph
from ..tool_registry import validate_frozen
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
    agent_id: Key = Field(description="同一项目中已发布的智能体编号")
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
    project_id: Key = Field(description="工作流所属项目")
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
    project_id: Key = Field(description="所属项目")
    description: str = Field(
        min_length=2, max_length=1200, description="自然语言任务描述，支持技能名、先后和并行提示"
    )
    agent_id: Key | None = Field(None, description="限定智能体，不填优先已发布文本分析智能体")


def _allowed(agent):
    return (
        agent.get("status") == "published"
        and not agent.get("task_case_id")
        and agent.get("model_policy") == "cloud"
        and agent.get("execution_strategy") == "tool_agent"
        and agent.get("structure") == "atomic"
        and not agent.get("case_role")
        and bool(
            set(agent.get("capabilities", [])) & {"source_summary", "text_analysis", "autonomous_analysis"}
        )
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


def catalog(tx, project_id, user, agent_name=None, skill_name=None, agent_id=None):
    s.project_access(project_id, user, repository=tx)
    result = []
    for item in tx.list("agents", project_id):
        if (
            not _allowed(item)
            or (agent_name and item["name"] != agent_name)
            or (agent_id and item["id"] != agent_id)
        ):
            continue
        agent = tx.get("agent_versions", f"{item['id']}:{item['current_version']}")
        if not agent or agent["project_id"] != project_id:
            continue
        try:
            validate_frozen(agent, tx)
        except ValueError:
            continue
        result.extend(v for v in _skills(agent) if not skill_name or skill_name in (v.name, v.skill_id))
    return result


def draft(tx, body, user):
    s.project_access(body.project_id, user, True, tx)
    options = catalog(tx, body.project_id, user, agent_id=body.agent_id)
    if not options:
        s.fail("no_skill", "没有匹配的已发布技能", 422)
    # Local dictionary-based draft: descriptions never leave the project.
    options.sort(key=lambda v: (not v.agent_id.endswith("-text_analysis"), v.agent_id))
    unique = {}
    for item in options:
        unique.setdefault(item.skill_id, item)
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
        order = [unique.get("evidence-analysis", options[0])]
    parallel = bool(re.search("并行|同时|分别|parallel", words)) and len(order) > 1
    if parallel:
        order.append(unique.get("evidence-analysis", order[-1]))
    nodes, links = [], []
    for i, item in enumerate(order):
        last = i == len(order) - 1
        key = f"n{i + 1}"
        nodes.append(
            Step(
                id=key,
                label=("汇总复核" if last and parallel else item.name)[:100],
                agent_id=item.agent_id,
                agent_version=item.agent_version,
                skill_id=item.skill_id,
                skill_version=item.version,
                instructions=body.description,
            )
        )
        sources = (
            [n.id for n in nodes[:-1]]
            if parallel and last
            else ["input"]
            if parallel or not i
            else [nodes[-2].id]
        )
        for source in sources:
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
        delivery_node=nodes[-1].id,
    )


def _bind(tx, project_id, node):
    current = tx.get("agents", node.agent_id)
    if not current or current["project_id"] != project_id or not _allowed(current):
        s.fail("skill_denied", f"节点 {node.id} 未绑定本项目可用的已发布智能体", 403)
    version = tx.get("agent_versions", f"{node.agent_id}:{node.agent_version}")
    if not version or version["project_id"] != project_id or not _allowed(version):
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
        (nodes[item["id"]], incoming[item["id"]], *_bind(tx, graph.project_id, nodes[item["id"]]))
        for item in plan["steps"]
    ]


def save(tx, body, user, workflow_id=None):
    s.project_access(body.project_id, user, True, tx)
    if workflow_id:
        old = fetch(tx, workflow_id, user)
        if old.project_id != body.project_id:
            s.fail("immutable_project", "不能跨项目更改流程", 403)
        if old.version != body.version:
            s.fail("revision_conflict", "流程已有更新版本，请重新读取", 409)
        version = old.version + 1
    else:
        version = 1
    items = validate(tx, body)
    spec = body.model_dump(by_alias=True, exclude={"version"})
    data = {
        "source": "downstream_v1",
        "project_id": body.project_id,
        "name": body.name,
        "status": "published",
        "description": "按技能编排的下游任务模板",
        "task_type": "autonomous_analysis",
        "current_version": version,
        "template": spec,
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
    if workflow_id:
        data.update(id=workflow_id, created_at=tx.get("workflows", workflow_id)["created_at"])
    row = tx.put("workflows", data)
    wid = row["id"]
    tx.put(
        "workflow_versions",
        {
            **row,
            "id": f"{wid}:{version}",
            "definition_id": wid,
            "workflow_id": wid,
            "version": version,
            "checksum": s.digest(spec),
        },
    )
    s.audit(tx, body.project_id, "workflow.v1.published", wid, user, {"version": version})
    return Saved(**spec, id=wid, version=version, saved=True)


def fetch(tx, workflow_id, user, version=None, with_skills=False):
    definition = s.required("workflows", workflow_id, user, repository=tx)
    if definition.get("source") != "downstream_v1":
        s.fail("not_found", "未找到此技能流程", 404)
    v = version or definition["current_version"]
    row = tx.get("workflow_versions", f"{workflow_id}:{v}")
    if not row or row["definition_id"] != workflow_id or row["project_id"] != definition["project_id"]:
        s.fail("not_found", "流程版本不存在", 404)
    if row["checksum"] != s.digest(row["template"]) or definition["status"] != "published":
        s.fail("version_unavailable", "流程版本已失效", 409)
    skills = sorted({item.name for item in catalog(tx, row["project_id"], user)}) if with_skills else None
    return Saved(**row["template"], id=workflow_id, version=v, saved=True, skills=skills)


def compile_plan(tx, graph, assets):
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
        steps.append(
            {
                "id": node.id,
                "depends_on": before,
                "label": node.label,
                "instructions": node.instructions,
                "input_description": "冻结来源与前驱产物",
                "output_description": "包含证据引用的分析",
                "success_criteria": [node.review],
                "tool_ids": tools,
                "skill_ids": [node.skill_id],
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
