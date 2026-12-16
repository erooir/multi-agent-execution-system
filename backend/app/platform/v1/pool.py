"""Shared pool policy. Immutable revisions use the existing indexed audit log."""

from typing import Literal

from pydantic import Field
from sqlalchemy import select

from ...resource_limits import task_slots
from .. import service as s
from ..db_schema import tables
from .contracts import Strict


class Allocation(Strict):
    pool: Literal["shared"] = Field(description="资源池，当前仅支持 shared")
    revision: str = Field(pattern=r"^[0-9]+$", description="上次查询获得的版本字符串")
    batch: int = Field(ge=0, description="批量任务最多同时运行数，0 表示暂停新领取")
    interactive: int = Field(ge=0, description="交互任务最多同时运行数，0 表示暂停新领取")


class Capacity(Strict):
    capacity: int = Field(description="服务端允许的总任务槽位数")
    batch: int | None = Field(description="批量上限，首次配置前为 null")
    interactive: int | None = Field(description="交互上限，首次配置前为 null")
    revision: str = Field(description="当前版本，未配置为 0")


def current(tx):
    table = tables["audits"]
    # Fixed-width monotonic id suffix avoids relying on synchronized API clocks.
    query = (
        select(table.c.payload).where(table.c.status == "shared_quota").order_by(table.c.id.desc()).limit(1)
    )
    row = tx.connection.scalar(query)
    rule = row["detail"] if row else {"revision": "0", "batch": None, "interactive": None}
    return {"capacity": task_slots(), **rule}


def update(body, user, repository):
    with repository.transaction() as tx:
        tx.lock_project_initialization()
        previous = current(tx)
        if body.revision != previous["revision"]:
            s.fail("revision_conflict", "配置已更新，请重新查询后再修改", 409)
        if body.batch + body.interactive > previous["capacity"]:
            s.fail("capacity_exceeded", "两类并发上限之和超过总容量", 422)
        revision = int(body.revision) + 1
        rule = {"revision": str(revision), "batch": body.batch, "interactive": body.interactive}
        tx.put(
            "audits",
            {
                "id": f"pool-shared-{revision:020d}",
                "project_id": None,
                "status": "shared_quota",
                "action": "runtime.configured",
                "entity_id": "shared",
                "actor": user["id"],
                "detail": rule,
            },
        )
        return current(tx)
