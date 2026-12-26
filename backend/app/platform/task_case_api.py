"""Owner-scoped task portal and scoped customer ingestion API."""

import base64
import hashlib
import json
from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, Form, Header, UploadFile
from fastapi.responses import FileResponse, Response

from .. import auth
from . import service as s
from . import task_cases as cases
from .asset_originals import UPLOAD_MAX, upload_limit, valid_filename
from .db import repo
from .task_case_contracts import (
    CandidateEvaluationInput,
    IngestTokenInput,
    InlineSubmissionInput,
    TaskCaseInput,
    TaskRenameInput,
)

router = APIRouter(prefix="/task-cases", tags=["User tasks"])
candidate_router = APIRouter(prefix="/agent-candidates", tags=["Agent evaluations"])
signed_in = Depends(auth.get_current_user)
uploaded_file = File(...)


@router.post("/{case_id}/candidates", status_code=201)
def create_candidate(case_id: str, user: dict = signed_in):
    from .agent_candidates import create

    return create(case_id, user, repo)


@candidate_router.get("")
def candidate_history(project_id: str, user: dict = signed_in):
    from .agent_candidates import history

    return history(project_id, user, repo)


@candidate_router.get("/{candidate_id}")
def candidate_detail(candidate_id: str, user: dict = signed_in):
    from .agent_candidates import get

    return get(candidate_id, user, repo)


@candidate_router.post("/{candidate_id}/evaluate", status_code=202)
def evaluate_candidate(candidate_id: str, body: CandidateEvaluationInput, user: dict = signed_in):
    from .agent_candidates import evaluate

    return evaluate(candidate_id, body.task_case_ids, body.max_cost_cny, user, repo)


@candidate_router.post("/{candidate_id}/promote")
def promote_candidate(candidate_id: str, user: dict = signed_in):
    from .agent_candidates import promote

    return promote(candidate_id, user, repo)


@router.post("", status_code=201)
def create(body: TaskCaseInput, user: dict = signed_in):
    return cases.create(body, user, repo)


@router.get("")
def history(project_id: str, user: dict = signed_in, summary: bool = False):
    return cases.history(project_id, user, repo, compact=summary)


@router.get("/{case_id}")
def detail(case_id: str, user: dict = signed_in):
    return cases.get(case_id, user, repo)


@router.put("/{case_id}/title")
def rename(case_id: str, body: TaskRenameInput, user: dict = signed_in):
    return cases.rename(case_id, body.title, user, repo)


@router.delete("/{case_id}", status_code=204)
def delete(case_id: str, user: dict = signed_in):
    cases.delete(case_id, user, repo)


@router.get("/{case_id}/runs/{task_id}")
def task_run_detail(case_id: str, task_id: str, user: dict = signed_in):
    with repo.transaction() as tx:
        case = cases.required(tx, case_id, user)
        if task_id not in case["task_ids"]:
            s.fail("not_found", "执行记录不属于此任务", 404)
        task = tx.get("tasks", task_id)
        if not task or task.get("task_case_id") != case_id:
            s.fail("not_found", "执行记录不可用", 404)
        _, _, withheld = cases.case_source_context(tx, case)
        if withheld:
            s.fail("source_unavailable", "输入资料不可用，执行详情已屏蔽", 409)
        return {
            "id": task_id,
            "phase": task.get("task_case_phase", "execution"),
            "status": task["status"],
            "reason_code": task.get("reason_code"),
            "review": task.get("quality_verdict"),
            "nodes": tx.list("nodes", task["project_id"], task_id=task_id),
            "instances": tx.list("instances", task["project_id"], task_id=task_id),
            "tool_calls": task.get("tool_calls", []),
            "repair_history": task.get("repair_history", []),
            **({"planning": task["unfinished_planning"]} if task.get("unfinished_planning") else {}),
            "result": task.get("result"),
            "plans": tx.list("plan_versions", task["project_id"], task_id=task_id),
        }


@router.post("/{case_id}/authorize-cloud")
def authorize_cloud(case_id: str, user: dict = signed_in):
    with repo.transaction() as tx:
        row = cases.required(tx, case_id, user, write=True)
        cases._editable(tx, row)
        if row["mode"] != "cloud":
            s.fail("mode_mismatch", "任务使用本地模式", 409)
        if not row["public_egress_authorized"]:
            row["public_egress_authorized"] = True
            tx.put("task_cases", row)
            s.audit(tx, row["project_id"], "task_case.cloud_consent", case_id, user)
        return cases.start(case_id, user, tx)


@router.post("/{case_id}/start", status_code=202)
def start(case_id: str, user: dict = signed_in, retry_of: str | None = None):
    return cases.start(case_id, user, repo, retry_of=retry_of)


@router.post("/{case_id}/cancel")
def cancel(case_id: str, user: dict = signed_in):
    return cases.cancel(case_id, user, repo)


@router.post("/{case_id}/ingest-tokens", status_code=201)
def token(case_id: str, body: IngestTokenInput, user: dict = signed_in):
    return cases.create_ingest_token(case_id, body.expires_hours, user, repo)


@router.delete("/{case_id}/ingest-tokens/{token_id}", status_code=204)
def revoke_token(case_id: str, token_id: str, user: dict = signed_in):
    with repo.transaction() as tx:
        row = cases.required(tx, case_id, user, write=True)
        for entry in row.get("ingest_tokens", []):
            if entry["id"] == token_id:
                entry["revoked"] = True
        tx.put("task_cases", row)
        s.audit(tx, row["project_id"], "task_case.ingest_token_revoked", token_id, user)


@router.post("/{case_id}/ingest", status_code=201)
def ingest(case_id: str, body: InlineSubmissionInput, authorization: str = Header("")):
    token = authorization.removeprefix("Bearer ") if authorization.startswith("Bearer ") else ""
    with repo.transaction() as tx:
        tx.get("task_cases", case_id, for_update=True)
        user = cases.ingest_identity(case_id, token, tx)
        result = cases.ingest_inline(case_id, body, user, tx)
    # Customer credentials grant submission only, never a read into task answers.
    return {"task_case_id": case_id, "status": result["status"], "submission_accepted": True}


@router.post("/{case_id}/materials", status_code=201)
def add_materials(
    case_id: str,
    idempotency_key: Annotated[str, Form(min_length=1, max_length=120)],
    files: Annotated[list[UploadFile] | None, File()] = None,
    input_refs: Annotated[list[str] | None, Form()] = None,
    public_confirmed: bool = Form(False),
    requirement_id: str = Form(""),
    user: dict = signed_in,
):
    """Attach authorized files as one owner submission. Integration tokens do not grant UI access."""
    row = cases.required(repo, case_id, user)
    cases._principal(user)
    if not 1 <= len(files or []) + len(input_refs or []) <= 50:
        s.fail("invalid_submission", "请选择 1 至 50 份资料", 422)
    if files and row["mode"] == "cloud" and not public_confirmed:
        s.fail("public_required", "请确认文件为获准使用的公开资料", 422)
    uploads = []
    remaining = UPLOAD_MAX
    for upload in files or []:
        data = upload.file.read(min(remaining, upload_limit(upload.filename or "")) + 1)
        remaining -= len(data)
        if remaining < 0:
            s.fail("input_too_large", "单次上传合计最多 128 MB", 413)
        uploads.append((upload.filename or "upload", data))
    return cases.attach_materials(
        case_id, uploads, input_refs or [], requirement_id, idempotency_key, user, repo
    )


@router.post("/{case_id}/ingest/upload", status_code=201)
async def ingest_upload(
    case_id: str,
    file: UploadFile = uploaded_file,
    classification: str = Form("local"),
    requirement_id: str = Form(""),
    source_id: str | None = Form(None, min_length=1, max_length=200),
    source_version: str | None = Form(None, min_length=1, max_length=100),
    provenance: str | None = Form(None, min_length=1, max_length=1000),
    idempotency_key: str = Form(...),
    authorization: str = Header(""),
):
    token = authorization.removeprefix("Bearer ") if authorization.startswith("Bearer ") else ""
    cases.ingest_identity(case_id, token, repo)
    if classification not in {"local", "public"} or not 1 <= len(idempotency_key) <= 130:
        s.fail("invalid_submission", "分类或提交标识无效", 422)
    content = await file.read(upload_limit(file.filename or "") + 1)
    with repo.transaction() as tx:
        tx.get("task_cases", case_id, for_update=True)
        user = cases.ingest_identity(case_id, token, tx)
        result = cases.upload(
            case_id,
            file.filename or "upload",
            content,
            classification,
            requirement_id or None,
            idempotency_key,
            user,
            tx,
            source_id=source_id,
            source_version=source_version,
            provenance=provenance,
        )
    return {"task_case_id": case_id, "status": result["status"], "submission_accepted": True}


@router.get("/{case_id}/outcome")
def outcome(case_id: str, user: dict = signed_in):
    """Upper applications receive delivery, provenance and gaps without management traces."""
    detail = cases.get(case_id, user, repo)
    return {k: detail.get(k) for k in ("id", "status", "result", "missing", "content_withheld")}


@router.get("/{case_id}/result/download")
def download(case_id: str, user: dict = signed_in):
    result = cases.get(case_id, user, repo)
    if result.get("content_withheld") or not result.get("result"):
        s.fail("result_unavailable", "结果尚未形成或来源已不可用", 409)
    return Response(
        json.dumps(
            {
                k: result.get(k)
                for k in ("title", "goal", "status", "result", "review", "trace", "plans", "usage")
            },
            ensure_ascii=False,
            indent=2,
        ),
        media_type="application/json",
        headers={"Content-Disposition": f'attachment; filename="task-{case_id[:12]}.json"'},
    )


@router.get("/{case_id}/sources/{asset_id}/download")
def source_download(case_id: str, asset_id: str, user: dict = signed_in):

    with repo.transaction() as tx:
        case = cases.required(tx, case_id, user)
        if asset_id not in case.get("input_refs", []):
            s.fail("not_found", "资料不属于此任务的输入", 404)
        asset = tx.get("data_assets", asset_id, for_update=True)
        if not s.library.source_allowed(asset, case["project_id"], case.get("edition_case_id")) or asset.get(
            "task_case_id"
        ) not in {None, case_id}:
            s.fail("not_found", "来源不可用", 404)
        s.usable_asset(asset)
        frozen = None
        if case.get("task_id"):
            task = tx.get("tasks", case["task_id"])
            frozen = next((a for a in task["snapshot"]["inputs"] if a["id"] == asset_id), None)
            if not frozen:
                s.fail("not_found", "资料不属于当前执行的冻结输入", 404)
        s.verify_frozen_asset(frozen or asset, asset)
        media = str(asset["media_type"]).partition(";")[0].lower()
        inline = media in {"application/pdf", "image/png", "image/jpeg"}
        safe_media = (
            media
            if inline or media in {"text/plain", "text/csv", "application/json"}
            else "application/octet-stream"
        )
        safety_headers = {
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "sandbox; default-src 'none'",
        }
        if asset.get("content_ref"):
            return FileResponse(
                s.asset_file(asset),
                media_type=safe_media,
                filename=asset["name"],
                content_disposition_type="inline" if inline else "attachment",
                headers=safety_headers,
            )
        content = asset["content"]
        if not isinstance(content, str):
            content = json.dumps(content, ensure_ascii=False, indent=2)
        return Response(
            content, media_type=safe_media, headers={**safety_headers, "Content-Disposition": "attachment"}
        )


@router.get("/{case_id}/artifacts/{artifact_id}/download")
def artifact_download(case_id: str, artifact_id: str, user: dict = signed_in):
    result = cases.get(case_id, user, repo)
    allowed = {a["id"] for a in (result.get("result") or {}).get("artifacts", [])}
    if result.get("content_withheld") or artifact_id not in allowed:
        s.fail("not_found", "产物不可用或不属于当前任务", 404)
    artifact = repo.get("artifacts", artifact_id)
    content = artifact["content"]
    if not isinstance(content, str):
        content = json.dumps(content, ensure_ascii=False, indent=2)
    disposition = f'attachment; filename="artifact-{artifact_id[:12]}.json"'
    if result["result"].get("deliveries") and artifact.get("delivery_ref"):
        title = artifact["delivery_ref"]["name"].strip()[:55]
        number = artifact["delivery_index"] + 1
        filename = f"{number:02d}-{title if valid_filename(title) else '任务成果'}.json"
        disposition = "attachment; filename*=utf-8''" + quote(filename, safe="")
    return Response(
        content,
        media_type=artifact["media_type"],
        headers={"Content-Disposition": disposition},
    )


@router.get("/{case_id}/sandbox-runs/{run_id}/outputs/{index}")
def script_output(case_id: str, run_id: str, index: int, user: dict = signed_in):
    detail = cases.get(case_id, user, repo)
    if detail.get("content_withheld"):
        s.fail("source_unavailable", "来源不可用，派生产物已屏蔽", 409)
    run = repo.get("sandbox_runs", run_id)
    if not run or run["task_id"] != detail.get("task_id") or run["project_id"] != detail["project_id"]:
        s.fail("not_found", "未找到当前任务的脚本产物", 404)
    outputs = run.get("outputs", [])
    if run["status"] != "succeeded" or not 0 <= index < len(outputs):
        s.fail("not_found", "脚本执行未生成此产物", 404)
    output = outputs[index]
    try:
        content = base64.b64decode(output["base64"], validate=True)
    except (KeyError, ValueError):
        s.fail("artifact_corrupt", "脚本产物内容无效", 409)
    if len(content) != output["bytes"] or hashlib.sha256(content).hexdigest() != output["checksum"]:
        s.fail("artifact_corrupt", "脚本产物完整性核验失败", 409)
    return Response(
        content,
        media_type=output["media_type"],
        headers={
            "Content-Disposition": "attachment; filename*=utf-8''" + quote(output["name"]),
            "X-Content-Type-Options": "nosniff",
        },
    )
