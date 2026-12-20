"""Synthetic model replies. The real isolated interpreter constructs the test plan."""

import json

PROGRAM = """
import json
with open('/input/payload.json') as source:
    payload = json.load(source)
design = payload['design']
nodes = []
for index, step in enumerate(design['steps']):
    key = step.get('id', f'step{index + 1}')
    before = step.get('depends_on', [nodes[-1]['id']] if nodes else [])
    skills = step.get('skill_ids', [])
    nodes.append(dict(
        id=key,
        description=step['label'],
        method=step['instructions'],
        inputs=[dict(kind='NODE', name=p, source=p, output='answer') for p in before],
        outputs={'answer': step.get('output_description') or '结果'},
        depends_on=before,
        capability_id=skills[0] if skills else 'model.reason',
        tool_ids=step.get('tool_ids', []),
        skill_ids=skills[1:],
        success_criteria=step['success_criteria'],
    ))
    if step.get('reuse_agent_id'):
        nodes[-1]['agent_id'] = step['reuse_agent_id']
plan = dict(
    goal=payload['task']['goal'], deliverables=payload['task']['deliverables'],
    resources={}, nodes=nodes, missing_data=design.get('missing_data', []),
    rationale=design['rationale'],
    deliveries=[dict(name=name, node=design.get('delivery_node', nodes[-1]['id']), output='answer')
                for name in payload['task']['deliverables']],
)
print(json.dumps({'plan':plan}, ensure_ascii=False))
"""


def action(data, revision=0):
    return {
        "tool": "compute_plan",
        "arguments": {
            "code": PROGRAM,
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
