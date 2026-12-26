"""Attach tool calls directly to the node instance just allocated by the leased worker."""

from .domain_session import DomainToolSession
from .tool_registry import digest
from .tool_runtime import ToolSession


class TaskToolTrace:
    def __init__(self, execution, revision, instance_id):
        if not instance_id or not execution.active_node_id:
            raise ValueError("missing_tool_node_instance")
        self.execution = execution
        self.node_id = execution.active_node_id
        self.revision = revision
        self.instance_id = instance_id

    def check_record(self, record):
        if (
            record["task_id"] != self.execution.task["id"]
            or record["node_id"] != self.node_id
            or record["revision"] != self.revision
            or record["instance_id"] != self.instance_id
        ):
            raise ValueError("tool_node_instance_mismatch")

    def save(self, record, event_type, arguments=None, result=None):
        self.check_record(record)
        # Reuse the versioned writer: its transaction checks the worker's lease token
        # before appending the call, event and optional private result checkpoint.
        ToolSession.save(self, record, event_type, arguments=arguments, result=result)


class NodeDomainToolSession(DomainToolSession):
    """Budgeted Agno tools share the known node identity and original authorization rules."""

    def __init__(self, execution, agent, revision, permissions, instance_id):
        self.trace = TaskToolTrace(execution, revision, instance_id)
        super().__init__(execution, agent, revision, permissions, instance_id=instance_id)

    async def invoke(self, name, schema, arguments, handler, *, skill_id=None, project=None):
        if self.execution.task.get("request", {}).get("task_type") == "autonomous_analysis" and not skill_id:
            calls = [
                c
                for c in self.execution.task.get("tool_calls", [])
                if c["node_id"] == self.trace.node_id and c["revision"] == self.revision
            ]
            if (
                len(calls) >= 2
                and self.tools[name].get("read_only")
                and calls[-2].get("result_checksum") == calls[-1].get("result_checksum")
                and all(
                    c.get("capability_id") == self.tools[name]["id"]
                    and c["status"] == "completed"
                    and c.get("arguments_checksum") == digest(arguments)
                    for c in calls[-2:]
                )
            ):
                self.execution.check()
                return {
                    "data": {
                        "error_code": "repeated_read",
                        "message": "相同请求已连续返回相同结果，请使用已有证据、调整参数或结束本步。",
                    },
                    "evidence": [],
                }
        return await super().invoke(name, schema, arguments, handler, skill_id=skill_id, project=project)

    def save(self, record, event_type, arguments=None, result=None):
        self.trace.check_record(record)
        super().save(record, event_type, arguments=arguments, result=result)
