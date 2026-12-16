"""Export synthetic, offline JSON exchanges. No server, account or model call is required."""

import json
from pathlib import Path

from backend.app.platform.v1 import contracts as c
from scripts.v1_examples import TEXT

ROOT = Path(__file__).resolve().parents[1] / "docs" / "examples" / "downstream-v1"
PROGRESS_PATH = "/v1/runs/{run_id}"


def _json(body):
    return body["content"]["application/json"]


def _citation(template, case, run_id):
    split = TEXT.index("馆内试验")
    start, end = TEXT.index("南园图书馆"), split
    if case in ("R1", "R2", "R4"):
        start, end = split, len(TEXT)
    elif case == "R3":
        end = TEXT.index("2026")
    ref = template["citations"][0]
    return {
        **ref,
        "location": f"字符 {start}–{end}",
        "excerpt": TEXT[start:end],
        "source_url": ref["source_url"].replace(template["run_id"], run_id),
    }


def build_examples(spec):
    """Use the same requests, accepted runs and successful deliveries as the API reference."""
    paths = spec["paths"]
    template = _json(paths[PROGRESS_PATH]["get"]["responses"]["200"])["example"]
    results = paths[PROGRESS_PATH + "/result"]["get"]["responses"]
    deliveries = _json(results["200"])["examples"]
    ref = template["citations"][0]
    source = {"source_id": ref["source_id"], "version": ref["version"], "file": "sources/demo-library.txt"}
    cases = []
    files = {source["file"]: TEXT}

    def add(case, operation, request, accepted, result, label):
        run_id = accepted["run_id"]
        context = {
            "operation": operation,
            "run_id": run_id,
            "parent_run_id": request.get("parent_run_id"),
            "result_type": c.result_type(operation, request).__name__,
        }
        outcome = "failed" if result is None else "succeeded"
        cases.append({"id": case, "label": label, **context, "outcome": outcome})
        files[f"{case}/request.json"] = request
        files[f"{case}/accepted.json"] = accepted
        progress = {**template, **context, "citations": []}
        if result is None:
            planning = {**progress, "status": "planning", "step": None, "steps": []}
            files[f"{case}/planning.json"] = planning
            files[f"{case}/failed.json"] = {
                **planning,
                "status": "failed",
                "reason_code": "insufficient_data",
                "missing": ["缺少 2026 年 4 月的开放记录"],
            }
            files[f"{case}/result-error.json"] = {
                "detail": {"code": "result_unavailable", "message": "任务未成功交付或产物校验失败"}
            }
            return
        files[f"{case}/running.json"] = {
            **progress,
            "status": "running",
            "steps": [{**template["steps"][0], "status": "running", "elapsed_ms": 300}],
        }
        files[f"{case}/succeeded.json"] = {
            **progress,
            "citations": [_citation(template, case, run_id)],
            "missing": ["缺少相同样本和照明条件下的复测记录"] if case == "R2" else [],
        }
        files[f"{case}/result.json"] = result

    for operation in c.OPERATIONS:
        submit = paths["/v1/" + operation]["post"]
        receipts = _json(submit["responses"]["202"])["examples"]
        for case, sample in _json(submit["requestBody"])["examples"].items():
            delivery = deliveries[case]
            add(
                case,
                operation,
                sample["value"],
                receipts[case]["value"],
                delivery["value"],
                delivery["summary"],
            )

    question = files["R3/request.json"]
    parent = files["R3/accepted.json"]
    files["R3/result-pending.json"] = _json(results["202"])["example"]
    files["R3/replayed.json"] = {**parent, "status": "succeeded"}
    base = {k: v for k, v in question.items() if k != "reference"}
    add(
        "R3-follow",
        "research/qa",
        {
            **base,
            "idempotency_key": "sample-R3-follow",
            "source_ids": [],
            "parent_run_id": parent["run_id"],
            "question": "其中西区在哪个月开放？",
        },
        {**parent, "run_id": "run-R3-follow"},
        {
            "answer": "在一至三月各月前 28 天的记录中，西区仅三月开放。",
            "method_source": None,
            "data_source": "南园开放记录",
            "records": [],
        },
        "接着 R3 追问，沿用原资料，使用新的提交键和运行编号",
    )
    add(
        "R3-failed",
        "research/qa",
        {**base, "idempotency_key": "sample-R3-failed", "question": "2026 年 4 月西区是否开放？"},
        {**parent, "run_id": "run-R3-failed"},
        None,
        "缺少四月记录，规划时发现资料不足",
    )
    cases.append(
        {
            "id": "R3-conflict",
            "label": "改了问题却沿用 R3 的提交键",
            "operation": "research/qa",
            "outcome": "rejected",
        }
    )
    files["R3-conflict/request.json"] = {**question, "question": "东区何时开放？"}
    files["R3-conflict/submit-error.json"] = {
        "detail": {"code": "idempotency_conflict", "message": "提交标识已使用，请核对请求或更换标识"}
    }
    files["manifest.json"] = {
        "api_version": spec["info"]["version"],
        "synthetic": True,
        "usage": [
            "全为合成示例，未调用模型。按 cases 中的 id 打开同名目录，各 JSON 文件都是单次请求体或响应体。",
            "先看 task_mapping_example。下游任务 D-42 先提问、再追问，保存两条运行记录。下游任务号只在下游保存，请勿写入请求体。",
            "R3 的 result-pending.json 是提前查询结果时的 202，replayed.json 是完成后原样重发请求时的 202。",
            "R2 已完成首次梳理，但还没有复测记录。展示 result.json 时一并提示 succeeded.json 的 missing。",
            "离线查看证据时，用 source_id 和 version 在 sources 找到原文。字符区间从 0 开始，右端不包含。无需访问 source_url。",
        ],
        "task_mapping_example": {
            "downstream_task_id": "D-42",
            "runs": [
                {
                    "case_id": case,
                    "operation": files[f"{case}/succeeded.json"]["operation"],
                    "idempotency_key": files[f"{case}/request.json"]["idempotency_key"],
                    "run_id": files[f"{case}/accepted.json"]["run_id"],
                    "parent_run_id": files[f"{case}/request.json"].get("parent_run_id"),
                }
                for case in ("R3", "R3-follow")
            ],
        },
        "requests": {
            "submit": "POST /v1/{operation}",
            "progress": "GET " + PROGRESS_PATH + "?detail=true",
            "result": "GET " + PROGRESS_PATH + "/result",
        },
        "flows": {
            "succeeded": ["request.json", "accepted.json", "running.json", "succeeded.json", "result.json"],
            "failed": ["request.json", "accepted.json", "planning.json", "failed.json", "result-error.json"],
            "rejected": ["request.json", "submit-error.json"],
        },
        "http_status": {
            "accepted.json": 202,
            "replayed.json": 202,
            "submit-error.json": 409,
            "planning.json": 200,
            "running.json": 200,
            "succeeded.json": 200,
            "failed.json": 200,
            "result-pending.json": 202,
            "result.json": 200,
            "result-error.json": 409,
        },
        "sources": [source],
        "cases": cases,
    }
    return files


def export(spec=None):
    if spec is None:
        from scripts.export_downstream import build

        spec, _ = build()
    for name, value in build_examples(spec).items():
        path = ROOT / name
        path.parent.mkdir(parents=True, exist_ok=True)
        text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, indent=2) + "\n"
        path.write_text(text, encoding="utf-8", newline="\n")


if __name__ == "__main__":
    export()
