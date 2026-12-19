"""Synthetic model actions and sandbox receipts for worker tests. No generated code runs on the host."""

import json

from backend.app.platform import script_sandbox


def sandbox(monkeypatch):
    def receipt(code, payload, environment):
        assert code == "# synthetic computation"
        design = payload["design"]
        nodes = []
        for index, step in enumerate(design["steps"]):
            key = step.get("id", f"step{index + 1}")
            before = step.get("depends_on", [nodes[-1]["id"]] if nodes else [])
            skills = step.get("skill_ids", [])
            option = skills[0] if skills else "model.reason"
            nodes.append(
                {
                    "id": key,
                    "description": step["label"],
                    "method": step["instructions"],
                    "inputs": [{"kind": "NODE", "name": p, "source": p, "output": "answer"} for p in before],
                    "outputs": {"answer": step.get("output_description") or "结果"},
                    "depends_on": before,
                    "capability_id": option,
                    "tool_ids": step.get("tool_ids", []),
                    "skill_ids": skills[1:],
                    "success_criteria": step["success_criteria"],
                    **({"agent_id": step["reuse_agent_id"]} if step.get("reuse_agent_id") else {}),
                }
            )
        plan = {
            "goal": payload["task"]["goal"],
            "deliverables": ["最终结果"],
            "resources": {},
            "nodes": nodes,
            "deliveries": [
                {"name": "最终结果", "node": design.get("delivery_node", nodes[-1]["id"]), "output": "answer"}
            ],
            "missing_data": design.get("missing_data", []),
            "rationale": design["rationale"],
        }
        return {"returncode": 0, "stdout": json.dumps({"plan": plan}, ensure_ascii=False)}

    monkeypatch.setattr(script_sandbox, "planning_environment", lambda: {"image": "synthetic"})
    monkeypatch.setattr(script_sandbox, "run_planning_program", receipt)


def action(data, revision=0):
    return {
        "tool": "compute_plan",
        "arguments": {
            "code": "# synthetic computation",
            "design": data,
            "expected_revision": revision,
            "submit": True,
        },
    }


def reply(prompt, data):
    if isinstance(prompt, list):
        revision = json.loads(prompt[0]["content"])["revision"]
        if len(prompt) > 1:
            last = json.loads(prompt[-1]["content"])["observation"]
            if last.get("status") == "DETAILS_AVAILABLE_REVIEW_BEFORE_COMMIT" and not any(
                c["severity"] == "ERROR" for c in last.get("checks", [])
            ):
                return {"tool": "submit", "arguments": {"expected_revision": revision}}
        return action(data, revision)
    return data
