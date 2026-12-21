"""Stable downstream routes. Business runs stay on the platform queue."""

from typing import Literal

from fastapi import APIRouter, Depends, Query
from fastapi.responses import JSONResponse

from ... import auth
from .. import service as s
from . import contracts as c
from . import pool, runs
from . import workflows as w

router = APIRouter(prefix="/v1", tags=["下游对接"])
signed_in = Depends(auth.get_current_user)
editor = Depends(auth.require_roles("operator", "admin"))
admin = Depends(auth.require_roles("admin"))
submitter = Depends(auth.require_roles("operator", "admin", "requester"))


def _operation(key, label, request):
    def submit(body: request, user=submitter):
        return runs.submit(key, body, user)

    router.add_api_route(
        "/" + key,
        submit,
        methods=["POST"],
        status_code=202,
        name=key.replace("/", "_"),
        summary=label,
        response_model=runs.Accepted,
    )


for key, (label, request, _) in c.OPERATIONS.items():
    _operation(key, label, request)


@router.get("/runs/{run_id}", summary="查询进度、步骤和依据")
def progress(run_id: str, detail: bool = False, user=signed_in) -> runs.Progress:
    return runs.progress(run_id, user, detail)


Delivery = (
    c.Summary
    | c.Changes
    | c.Verification
    | c.Discovery
    | c.Tracking
    | c.Answer
    | c.Comparison
    | c.GeoAnswer
    | c.GeoReport
)


@router.get(
    "/runs/{run_id}/result",
    summary="查询审核通过的业务结果",
    response_model=Delivery,
    responses={202: {"model": runs.Accepted, "description": "运行尚未结束"}},
)
def result(run_id: str, user=signed_in):
    data = runs.result(run_id, user)
    if isinstance(data, runs.Accepted):
        return JSONResponse(data.model_dump(), status_code=202)
    return data


@router.get("/runtime", summary="查询共享任务并发配额")
def capacity(resource: Literal["shared"] = Query("shared", alias="pool"), user=admin) -> pool.Capacity:
    with s.repo.transaction() as tx:
        return pool.current(tx)


@router.put("/runtime", summary="按版本更新并发配额")
def configure(body: pool.Allocation, user=admin) -> pool.Capacity:
    return pool.update(body, user, s.repo)


@router.get("/skills", summary="按智能体与技能查询系统目录")
def skills(
    project_id: str = Query(
        min_length=1,
        max_length=100,
        description="本人获授权的项目编号，用于校验访问权限。各项目共用同一技能目录。",
    ),
    agent_name: str | None = None,
    skill_name: str | None = None,
    user=signed_in,
) -> list[w.Skill]:
    with s.repo.transaction() as tx:
        s.project_access(project_id, user, repository=tx)
        return w.catalog(tx, user, agent_name, skill_name)


@router.post("/workflows/draft", summary="按描述生成可编辑草稿，不保存也不执行")
async def draft(body: w.Draft, user=editor) -> w.Graph:
    return await w.draft(body, user)


@router.post("/workflows", summary="校验并保存首版技能流程", status_code=201)
def create(body: w.Graph, user=editor) -> w.Saved:
    with s.repo.transaction() as tx:
        return w.save(tx, body, user)


@router.get("/workflows/{workflow_id}", summary="读取指定流程及可选技能")
def workflow(
    workflow_id: str,
    version: int | None = Query(None, ge=1),
    include: Literal["skills"] | None = None,
    project_id: str | None = Query(
        None,
        min_length=1,
        max_length=100,
        description="仅当流程缺少有效登记项目时，传入本人获授权的项目编号供本次读取使用，不修改登记信息。",
    ),
    user=signed_in,
) -> w.Saved:
    with s.repo.transaction() as tx:
        return w.fetch(tx, workflow_id, user, version, include == "skills", project_id)


@router.put("/workflows/{workflow_id}", summary="按当前版本号保存下一版流程")
def revise(workflow_id: str, body: w.Revision, user=editor) -> w.Saved:
    with s.repo.transaction() as tx:
        return w.save(tx, body, user, workflow_id)
