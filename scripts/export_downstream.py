"""Export the downstream reference and machine contract from the production FastAPI router."""

import json
from pathlib import Path

from fastapi.openapi.utils import get_openapi
from pydantic import TypeAdapter

from backend.app.platform.v1 import contracts as c
from backend.app.platform.v1 import pool, runs
from backend.app.platform.v1 import workflows as w
from backend.app.platform.v1.api import router
from scripts.v1_examples import ALTERNATES, EXAMPLES, TEXT

ROOT = Path(__file__).resolve().parents[1] / "docs"
IDS = ["E1", "E2", "E3", "R1", "R2", "R3", "R4", "G1", "G2"]
HINTS = [
    "区域与事件综述都返回非空 areas。pending 可为空数组。",
    "按起始日升序提交 2 至 32 期，允许三期及以上。区间须有效且不重复。",
    "可提交包含多项陈述的问题。智能体根据证据决定拆分方式，并区分同源转述和独立印证。",
    "tracking 给出跟踪对象，recommendations 给出下一步建议。",
    "首次必须传 topic。无基线时 previous、change、revision 可为 null。首次无复测时 replication 也为 null。更新可以继承原主题与时段。",
    '纯文本保留 records 空数组。若有统计结果，记录形如 `{"scheme":"甲","total":10,"matched":8,"rate":"80%"}`。核对比例与计数，禁止零分母。',
    "至少两个方案，每个方案与指标组合恰好一条，总数不超过 64。百分比 80% 的 value 为 80。非百分比 rate 为 null。缺测时 value、rate、meets_target 均为 null。",
    "首次必须传 topic 和 period。question 和 report 必须且只能选一个。追问可继承主题和时段。",
    "首次必须传 topic 和至少两期 periods。问答与 G1 同格式。报告按 report.topic 和 report.sections 的原始顺序交付。",
]
PROJECT = "demo-project"
SOURCE = "demo-library"
COMMON = {"project_id": PROJECT, "source_ids": [SOURCE], "public_egress_authorized": True}
SKILL = {
    "agent_id": "demo-text_analysis",
    "agent_name": "文本分析",
    "agent_version": 1,
    "skill_id": "evidence-analysis",
    "name": "证据分析",
    "version": "1.1.0",
    "description": "根据项目资料回答问题、提取事实和撰写摘要，逐项定位证据并标明信息缺口。",
    "input_types": ["text", "structured"],
    "output_type": "analysis",
    "tools": ["data.list_sources", "data.search_sources", "data.read_source", "data.locate_evidence"],
}
DRAFT = {"project_id": PROJECT, "description": "核对原文证据并回答问题"}
NODE = {
    "id": "n1",
    "label": SKILL["name"],
    "agent_id": SKILL["agent_id"],
    "agent_version": 1,
    "skill_id": SKILL["skill_id"],
    "skill_version": SKILL["version"],
    "instructions": DRAFT["description"],
    "when": "always",
    "min_citations": 1,
    "review": "结论可由资料支持",
}
GRAPH = {
    "project_id": PROJECT,
    "name": DRAFT["description"],
    "nodes": [NODE],
    "links": [{"from": "input", "to": "n1", "data_type": "sources"}],
    "delivery_node": "n1",
}
SAVED = {**GRAPH, "id": "17", "version": 1, "saved": True, "skills": None}
UPDATED = {
    **GRAPH,
    "nodes": [NODE, {**NODE, "id": "n2", "label": "汇总", "instructions": "根据前一步引用汇总。"}],
    "links": [*GRAPH["links"], {"from": "n1", "to": "n2", "data_type": "analysis"}],
    "delivery_node": "n2",
}
PROGRESS = {
    "run_id": "run-R3",
    "status": "succeeded",
    "operation": "research/qa",
    "parent_run_id": None,
    "result_type": "Answer",
    "step": "证据分析",
    "reason_code": None,
    "missing": [],
    "steps": [{"name": "证据分析", "status": "succeeded", "elapsed_ms": 850, "revision": 0}],
    "citations": [
        {
            "source_id": SOURCE,
            "version": "1",
            "location": "字符 7–25",
            "excerpt": TEXT[7:25],
            "source_url": "/api/v2/task-cases/run-R3/sources/asset-1/download",
        }
    ],
}
QUERIES = {
    "pool": "固定 shared，默认 shared。仅管理员。",
    "run_id": "业务提交返回的运行编号。仅提交者或有权限的管理员可读。",
    "detail": "默认 false。传 true 取真实步骤和成功结果的引用。",
    "agent_name": "智能体名称，精确匹配。省略查询全部可编排智能体。",
    "skill_name": "技能名称或技能 ID，精确匹配。省略查询全部。",
    "workflow_id": "POST /v1/workflows 返回的流程编号。",
    "version": "整数，最小为 1。省略取最新已发布版本。",
    "include": "可传 skills，以名称数组列出当前可选技能。省略时 skills 为 null。",
}


def common_routes():
    yield (
        "get",
        "/runs/{run_id}",
        "/runs/run-R3?detail=true",
        None,
        None,
        runs.Progress,
        PROGRESS,
        (
            "用 operation 区分业务，用 parent_run_id 关联追问，用 result_type 选择结果结构。"
            "终态为 succeeded、partial、failed、cancelled。只有 succeeded 可取结果。"
            "不传 detail 也能读到任务关联字段和 missing。"
        ),
    )
    yield (
        "get",
        "/runs/{run_id}/result",
        "/runs/run-R3/result",
        None,
        None,
        c.Answer,
        EXAMPLES["research/qa"][1],
        "以下为 R3 示例。200 直接返回本次业务对象，所有其他格式见各业务小节。尚在执行返回 202。失败、部分交付、取消、资料失效或产物校验异常返回 409。",
    )
    yield (
        "get",
        "/runtime",
        "/runtime?pool=shared",
        None,
        None,
        pool.Capacity,
        {"capacity": 4, "batch": 3, "interactive": 1, "revision": "1"},
        "管理员读取实际任务槽位。初始 revision 为字符串 0，两个上限为 null，沿用共享调度。",
    )
    yield (
        "put",
        "/runtime",
        "/runtime",
        pool.Allocation,
        {"pool": "shared", "revision": "1", "batch": 2, "interactive": 2},
        pool.Capacity,
        {"capacity": 4, "batch": 2, "interactive": 2, "revision": "2"},
        "管理员全量修改。上限之和不超过 capacity。0 暂停该类新领取。在途任务继续运行。过期版本返回 409。",
    )
    yield (
        "get",
        "/skills",
        "/skills?project_id=demo-project&agent_name=文本分析&skill_name=evidence-analysis",
        None,
        None,
        list[w.Skill],
        [SKILL],
        "返回对象数组，未命中返回 []。只列可用于此编排的已发布、授权且依赖有效的系统技能。",
    )
    yield (
        "post",
        "/workflows/draft",
        "/workflows/draft",
        w.Draft,
        DRAFT,
        w.Graph,
        GRAPH,
        (
            "管理员或项目操作员生成可编辑草稿。草稿返回请求中的 project_id。默认按技能名和关键词本地匹配。"
            "传 public_egress_authorized=true 时由模型设计，在随系统安装的本机内存环境中生成并检查流程。默认最多请求一次，"
            "一次生成时提供可选技能。将 max_planning_requests 设为 2 至 8 时可按需查看技能详情、咨询和修订，须在总次数内确认方案。整次草稿限 1 元，失败返回错误。"
            "两种方式都只返回图，不建任务、不执行、不发布。"
        ),
    )
    yield (
        "post",
        "/workflows",
        "/workflows",
        w.Graph,
        GRAPH,
        w.Saved,
        SAVED,
        (
            "管理员或项目操作员保存首版。流程可跨工作空间复用，返回的 project_id 为首次保存时登记的项目编号。"
            "在项目 B 执行项目 A 登记的流程时，业务请求的 project_id 填 B，workflow_id 填返回的 id，workflow_version 填返回的 version。"
            "input 代表同一批冻结来源。连线传递前驱结果。"
            "执行时保留指定版本智能体的指令，追加本节点要求，按绑定的技能和授权工具运行。"
        ),
    )
    yield (
        "get",
        "/workflows/{workflow_id}",
        "/workflows/17?version=1&include=skills",
        None,
        None,
        w.Saved,
        {**SAVED, "skills": ["表格分析", "证据分析"]},
        (
            "按版本读取流程，返回原登记项目编号。未登记项目或原项目已删除时，读取会返回 409 workflow_project_required。"
            "请加上 project_id 查询参数重试。创建流程的操作员或管理员可通过 PUT 提交新版补登记。"
            "修改前保留 version，提交时剔除只读的 id、saved、skills。"
        ),
    )
    yield (
        "put",
        "/workflows/{workflow_id}",
        "/workflows/17",
        w.Revision,
        {**UPDATED, "version": 1},
        w.Saved,
        {**UPDATED, "id": "17", "version": 2, "saved": True, "skills": None},
        (
            "创建流程的操作员或管理员提交完整图与当前版本。已有有效登记项目时须沿用原 project_id，改填其他项目返回 403。"
            "旧流程未记录创建人时，原登记项目的操作员或管理员可修改。若也没有有效登记项目，仅管理员可重新登记。"
            "版本冲突先重读后合并。旧版仍可指定使用。节点和连线错误见 detail.message。"
        ),
    )


def block(obj):
    return "\n```json\n" + json.dumps(obj, ensure_ascii=False, indent=2) + "\n```\n"


def describe(schema):
    if "anyOf" in schema:
        return " / ".join(describe(x) for x in schema["anyOf"])
    if "$ref" in schema:
        return "object"
    if "enum" in schema:
        return " / ".join(schema["enum"])
    if "const" in schema:
        return str(schema["const"])
    if schema.get("type") == "array":
        return "array(" + describe(schema["items"]) + ")"
    return schema.get("type", "object")


def fields(model):
    schema = TypeAdapter(model).json_schema()
    defs = schema.get("$defs", {})

    def resolve(obj):
        return defs[obj["$ref"].split("/")[-1]] if "$ref" in obj else obj

    def walk(obj, prefix=""):
        obj = resolve(obj)
        if "items" in obj:
            yield from walk(obj["items"], prefix + "[].")
        for k, v in obj.get("properties", {}).items():
            key = prefix + k
            base = v.get("anyOf", [v])[0]
            desc = v.get("description", "")
            for data in [base, base.get("items", {})]:
                attrs = {
                    "minLength": "最少字符",
                    "maxLength": "最多字符",
                    "minItems": "最少项",
                    "maxItems": "最多项",
                    "minimum": "最小值",
                    "maximum": "最大值",
                    "exclusiveMinimum": "大于",
                }
                for attr, label in attrs.items():
                    if attr in data:
                        desc += f"。{label} {data[attr]}"
            if k in ("period", "periods"):
                desc += "。每项为 YYYY-MM-DD/YYYY-MM-DD"
            if "default" in v:
                desc += "。默认 `" + json.dumps(v["default"], ensure_ascii=False) + "`"
            yield f"| `{key}` | {describe(v)} | {'是' if k in obj.get('required', []) else '否'} | {desc} |"
            yield from walk(base, key + ".") if "items" not in base else walk(base["items"], key + "[].")

    return "\n".join(
        ["\n| 字段 | 类型或可选值 | 必传或必返 | 含义与限制 |", "|---|---|---|---|", *walk(schema), ""]
    )


def checked(model, data):
    TypeAdapter(model).validate_python(data)
    return block(data)


def build():
    spec = get_openapi(
        title="航智下游接口",
        version="1.1.0",
        routes=router.routes,
        description="先 POST /api/auth/login 建立 workbench_session 会话。示例数据仅用于联调。",
    )
    spec["components"]["securitySchemes"] = {
        "projectSession": {"type": "apiKey", "in": "cookie", "name": "workbench_session"}
    }
    spec["security"] = [{"projectSession": []}]
    lines = [
        f"# 航智下游接口字段手册 V{spec['info']['version']}",
        "[联调步骤与错误处理](DOWNSTREAM_V1.md) · [OpenAPI 3.1](contracts/downstream-v1.openapi.json) · [离线样例清单](examples/downstream-v1/manifest.json)",
        "所有编号均为字符串。文中的名称、编号、耗时和结果均为合成示例。请换成现场项目与目录中的实际值。表中“必返”表示必须存在该键，类型含 null 时可传空值。严格校验 JSON 类型和未知字段。",
    ]
    samples = {}
    paths = set()
    for index, (key, (label, request, _)) in enumerate(c.OPERATIONS.items()):
        code = IDS[index]
        path = "/v1/" + key
        action = spec["paths"][path]["post"]
        paths.add((path, "post"))
        action["description"] = HINTS[index]
        lines.extend(
            [
                f"## {code}　{label}",
                "`POST " + path + "`",
                HINTS[index],
                "### 请求字段",
                fields(request),
                "### 受理响应字段 · HTTP 202",
                fields(runs.Accepted),
            ]
        )
        for j, (params, delivery) in enumerate(
            [EXAMPLES[key]] + ([ALTERNATES[key]] if key in ALTERNATES else [])
        ):
            tag = code + ("-2" if j else "")
            data = {**COMMON, "idempotency_key": "sample-" + tag, **params}
            accepted = {"run_id": "run-" + tag, "status": "accepted"}
            kind = c.result_type(key, params)
            c.validate_result(key, params, delivery)
            samples[tag] = {"summary": label + ("（另一种模式）" if j else ""), "value": delivery}
            lines.extend(
                [
                    "### 完整请求"
                    + (" · 报告" if "report" in params else " · 问答" if key.startswith("geo/") else ""),
                    checked(request, data),
                    "提交成功 · HTTP 202",
                    checked(runs.Accepted, accepted),
                    f"### 结果字段 · HTTP 200 · `result_type={kind.__name__}`",
                    f"`GET /v1/runs/run-{tag}/result`",
                    fields(kind),
                    "完整业务结果",
                    checked(kind, delivery),
                ]
            )
            action["requestBody"]["content"]["application/json"].setdefault("examples", {})[tag] = {
                "value": data
            }
            action["responses"]["202"]["content"]["application/json"].setdefault("examples", {})[tag] = {
                "value": accepted
            }
    for method, path, example, req, data, resp, output, hint in common_routes():
        paths.add(("/v1" + path, method))
        action = spec["paths"]["/v1" + path][method]
        action["description"] = hint
        verb = method.upper()
        status = "201" if path == "/workflows" else "200"
        lines.extend(["## " + action["summary"], f"`{verb} /v1{path}`", hint, "### 请求参数"])
        if action.get("parameters"):
            lines.extend(["| 参数 | 位置 | 类型 | 必传 | 含义 |", "|---|---|---|---|---|"])
            for p in action["parameters"]:
                name = p["name"]
                p["description"] = p.get("description") or QUERIES[name]
                lines.append(
                    f"| `{name}` | {p['in']} | {describe(p['schema'])} | {'是' if p['required'] else '否'} | {p['description']} |"
                )
            lines.append("")
        if req:
            lines.append(fields(req))
            action["requestBody"]["content"]["application/json"]["example"] = data
        lines.append(f"完整请求　`{verb} /v1{example}`")
        lines.append(checked(req, data) if req else "无请求体。查询参数放在 URL 中，中文按 UTF-8 编码。")
        if path == "/workflows/draft":
            authorized = {**data, "public_egress_authorized": True}
            lines.extend(["授权模型规划时的完整请求", checked(req, authorized)])
            request = action["requestBody"]["content"]["application/json"]
            request["examples"] = {
                "local": {"summary": "本地规则", "value": request.pop("example")},
                "model": {"summary": "授权模型规划", "value": authorized},
            }
        lines.extend(["### 返回字段 · HTTP " + status, fields(resp), "完整响应", checked(resp, output)])
        media = action["responses"][status]["content"]["application/json"]
        if path.endswith("/result"):
            media["examples"] = samples
            waiting = {"run_id": "run-R3", "status": "running"}
            action["responses"]["202"]["content"]["application/json"]["example"] = waiting
            lines.extend(["尚在运行 · HTTP 202", fields(runs.Accepted), checked(runs.Accepted, waiting)])
        else:
            media["example"] = output
    assert paths == {(path, m) for path, entry in spec["paths"].items() for m in entry}
    return spec, "\n\n".join(x.strip() for x in lines).replace("|\n\n|", "|\n|") + "\n"


def export():
    from scripts.export_downstream_examples import export as export_examples

    spec, reference = build()
    (ROOT / "contracts" / "downstream-v1.openapi.json").write_text(
        json.dumps(spec, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    (ROOT / "DOWNSTREAM_REFERENCE.md").write_text(reference, encoding="utf-8", newline="\n")
    export_examples(spec)


if __name__ == "__main__":
    export()
