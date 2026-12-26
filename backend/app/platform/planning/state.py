"""Editable computed plans. A task lease persists the draft, receipts and candidates together."""

import json
from copy import deepcopy

from ..service import digest
from .graph import has_errors

RETAINED_CONTEXT_CHARS = 96000


def candidate_summaries(state, *, keep_alternatives=False, selected_hash=None):
    """Keep each distinct graph once. The selected one is already in the plan version."""
    saved = {selected_hash}
    candidates = []
    for row in state.get("candidates", {}).values():
        item = {k: row[k] for k in ("run", "revision", "plan_hash")}
        item["nodes"] = len(row["plan"]["nodes"])
        if keep_alternatives and row["plan_hash"] not in saved:
            item["graph"] = row["plan"]
            saved.add(row["plan_hash"])
        candidates.append(item)
    return candidates


def planning_record(journal, selected_hash=None):
    """Durable history for the task page, independent of the model's temporary context."""
    state = journal["workspace"]
    executions = journal.get("compute_runs", {})
    activity = []
    for event in journal["events"]:
        step = {k: event[k] for k in ("turn", "tool", "revision", "status")}
        if "file_read" in event:
            step["file_read"] = event["file_read"]
        if run := executions.get(f"main/{event['turn'] - 1}"):
            step["run"] = run["run"]
        issues = [e["code"] for e in event.get("checks", []) if e["severity"] == "ERROR"]
        if event.get("error") or issues:
            step["issues"] = issues or ["construction_rejected"]
        activity.append(step)
    # Cancellation may happen after a computation has started but before the
    # planner has recorded a new observation. Preserve that step too.
    pending = journal.get("pending") or {}
    last = executions.get(pending.get("logical_id"))
    if len(activity) == journal["turn"] and (last or pending.get("consult")):
        activity.append(
            {
                "turn": journal["turn"] + 1,
                "tool": "compute_plan" if last else "consult",
                "revision": state["revision"],
                "status": "INTERRUPTED",
                **({"run": last["run"]} if last else {}),
            }
        )
    return {
        "calls": journal["calls"],
        "expanded": journal.get("expanded", False),
        "stop_reason": journal.get("stop_reason"),
        "runs": len(executions),
        "source_reads": len(state["observations"]),
        "advice_received": sum(e["tool"] == "consult" and e["status"] == "ADVICE" for e in activity),
        "activity": activity,
        "candidates": candidate_summaries(state, keep_alternatives=True, selected_hash=selected_hash),
    }


def finish_unsubmitted(task):
    """An unsuccessful or cancelled run can have checked drafts but no frozen plan."""
    checkpoint = task.pop("planning_checkpoint", None) or {}
    if checkpoint.get("journal") and not checkpoint.get("recorded"):
        task["unfinished_planning"] = planning_record(checkpoint["journal"])


def retained_observations(records):
    """Keep one model-facing copy of each selected observation and index source reads."""
    unique = {}
    index = {}
    for record in records:
        if not record.get("selected", True):
            continue
        row = {key: value for key, value in record.items() if key not in ("id", "selected")}
        if isinstance(row.get("source"), str) and isinstance(row.get("sha256"), str):
            row.pop("basis_revision", None)
            content = row.get("text", row.get("rows", []))
            ref = {
                "source": row["source"],
                "sha256": row["sha256"],
                "start": row.get("start", 0),
                "length": len(content) if isinstance(content, (str, list)) else 0,
                "unit": "characters" if "text" in row else "rows",
            }
            for field in ("table", "path", "directory", "source_start", "query"):
                if field in row:
                    ref[field] = row[field]
            for field in ("entries", "matches"):
                if field in row:
                    ref.update(length=len(row[field]), unit=field)
            index.setdefault(digest(ref), ref)
        key = digest(row)
        unique.pop(key, None)
        unique[key] = row
    refs = sorted(
        index.values(),
        key=lambda ref: (ref["source"], ref.get("table", ""), ref["start"], ref["length"], ref["sha256"]),
    )
    return {"observations": list(unique.values()), "source_read_index": refs}


def fit_context(result, max_chars, trim_order):
    def size():
        return len(json.dumps(result, ensure_ascii=False, separators=(",", ":")))

    for key in trim_order:
        while size() > max_chars and result[key]:
            if key == "observations":
                result[key].pop(0)
            else:
                result[key].pop()
            result["truncated"] = True
            result["omitted"][key] = result["omitted"].get(key, 0) + 1
    if size() > max_chars:
        raise ValueError(
            "GLOBAL_CONTEXT_EXCEEDS_LIMIT: increase limit; original goal is never silently truncated"
        )
    return result


class Workspace:
    def __init__(self, task, catalog, state):
        self.task, self.catalog = task, catalog
        self._state = state
        if not state:
            plan = {
                "goal": task.get("goal", ""),
                "deliverables": deepcopy(task.get("deliverables", [])),
                "resources": deepcopy(task.get("resources", {})),
                "nodes": [],
                "deliveries": [],
            }
            state.update(
                revision=0,
                status="ACTIVE",
                plan=plan,
                focus={"question": "", "refs": []},
                observations=[],
                events=[],
                history=[{"revision": 0, "plan": deepcopy(plan), "plan_hash": digest(plan)}],
            )
            self._event("created", {"task_id": task.get("id")})

    def _event(self, kind, payload):
        self._state["events"].append({"kind": kind, "payload": deepcopy(payload), "revision": self.revision})

    @property
    def state(self):
        return deepcopy(self._state)

    @property
    def revision(self):
        return self._state["revision"]

    @property
    def plan(self):
        return deepcopy(self._state["plan"])

    def read(self, scope=None):
        state = self._state
        if scope is None or scope == "all":
            return {"revision": state["revision"], "plan": self.plan}
        refs = [scope] if isinstance(scope, str) else scope
        if not isinstance(refs, list) or any(not isinstance(r, str) for r in refs):
            raise ValueError("READ_SCOPE_REQUIRES_NODE_IDS")
        selected = [n for n in state["plan"].get("nodes", []) if n["id"] in refs]
        return {
            "revision": state["revision"],
            "plan": deepcopy({**state["plan"], "nodes": selected}),
            "partial": True,
            "unknown_refs": [r for r in refs if r not in {n["id"] for n in selected}],
        }

    @staticmethod
    def _draft_valid(plan):
        if not isinstance(plan, dict) or not isinstance(plan.get("nodes"), list):
            raise TypeError("DRAFT_REQUIRES_OBJECT_WITH_NODES_LIST")
        ids = []
        for node in plan["nodes"]:
            if not isinstance(node, dict) or not isinstance(node.get("id"), str) or not node["id"].strip():
                raise ValueError("DRAFT_NODE_ID_REQUIRED")
            ids.append(node["id"])
        if len(ids) != len(set(ids)):
            raise ValueError("DUPLICATE_DRAFT_NODE_ID")

    def _active(self):
        if self._state["status"] != "ACTIVE":
            raise ValueError("WORKSPACE_NOT_ACTIVE:" + self._state["status"])

    def _retain_candidate(self, receipt, checks):
        """Called with the update lock held. Save evidence in the same atomic snapshot."""
        if receipt is None or has_errors(checks):
            return
        plan = self._state["plan"]
        row = {
            **receipt,
            "revision": self._state["revision"],
            "plan_hash": digest(plan),
            "plan": deepcopy(plan),
            "checks": deepcopy(checks),
        }
        key = str(row["run"])
        records = self._state.setdefault("candidates", {})
        if key in records:
            if digest(records[key]) != digest(row):
                raise ValueError("CANDIDATE_CONFLICT")
            return
        records[key] = row
        self._event("candidate_retained", {"run": row["run"], "candidate_hash": digest(row)})

    def update(self, expected_revision, replacement, *, operation_id, receipt, validator):
        for event in reversed(self._state["events"]):
            if (
                event["kind"] in ("update", "update_noop")
                and event["payload"]["operation_id"] == operation_id
            ):
                revision = event["revision"]
                plan = self._state["history"][revision]["plan"]
                return {
                    "revision": revision,
                    "plan": deepcopy(plan),
                    "checks": validator.validate(plan, self.task, self.catalog),
                }
        self._active()
        if type(expected_revision) is not int or expected_revision != self.revision:
            raise ValueError("REVISION_CONFLICT")
        candidate = deepcopy(replacement)
        self._draft_valid(candidate)
        checks = validator.validate(candidate, self.task, self.catalog)
        plan_hash = digest(candidate)
        payload = {"plan_hash": plan_hash, "operation_id": operation_id}
        if plan_hash == digest(self._state["plan"]):
            self._event("update_noop", payload)
        else:
            self._state["revision"] += 1
            self._state["plan"] = candidate
            self._state["history"].append(
                {"revision": self.revision, "plan": deepcopy(candidate), "plan_hash": plan_hash}
            )
            self._event("update", payload)
        self._retain_candidate(receipt, checks)
        return {"revision": self.revision, "plan": deepcopy(candidate), "checks": checks}

    def focus(self, question, refs=None):
        if not isinstance(question, str) or not question.strip():
            raise ValueError("FOCUS_QUESTION_REQUIRED")
        refs = [] if refs is None else refs
        if not isinstance(refs, list) or any(not isinstance(r, str) for r in refs):
            raise ValueError("FOCUS_REFS_SHAPE")
        self._active()
        self._state["focus"] = {"question": question, "refs": list(dict.fromkeys(refs))}
        self._event("focus", self._state["focus"])

        return deepcopy(self._state["focus"])

    def observe(self, record):
        record = deepcopy(record)
        self._active()
        record.setdefault("id", "observation_" + str(len(self._state["observations"])))
        record.setdefault("kind", "tool_observation")
        record.setdefault("basis_revision", self._state["revision"])
        record.setdefault("selected", True)
        if any(o["id"] == record["id"] for o in self._state["observations"]):
            raise ValueError("OBSERVATION_ID_CONFLICT")
        self._state["observations"].append(record)
        self._event("observe", {"observation_id": record["id"], "kind": record["kind"]})

        return deepcopy(record)

    def context(self, focus=None, max_chars=RETAINED_CONTEXT_CHARS):
        """No search or model inference is hidden inside context assembly."""
        if type(max_chars) is not int or max_chars < 1024:
            raise ValueError("CONTEXT_LIMIT_TOO_SMALL")
        state = self._state
        focus = deepcopy(focus or state["focus"])
        if isinstance(focus, str):
            focus = {"question": focus, "refs": []}
        if (
            not isinstance(focus, dict)
            or not isinstance(focus.get("question", ""), str)
            or not isinstance(focus.get("refs", []), list)
            or any(not isinstance(r, str) for r in focus.get("refs", []))
        ):
            raise ValueError("CONTEXT_FOCUS_SHAPE")
        refs = set(focus.get("refs", []))
        plan = state["plan"]
        nodes = plan.get("nodes", [])
        by = {n["id"]: n for n in nodes}
        selected = refs & by.keys()
        boundary = set()
        for node in nodes:
            deps = node.get("depends_on", [])
            if not isinstance(deps, list):
                deps = []
            deps = {d for d in deps if isinstance(d, str)}
            inputs = node.get("inputs", [])
            if not isinstance(inputs, list):
                inputs = []
            deps.update(
                b.get("source")
                for b in inputs
                if isinstance(b, dict) and b.get("kind") == "NODE" and isinstance(b.get("source"), str)
            )
            if node["id"] in selected:
                boundary.update(deps & by.keys())
            if deps & selected:
                boundary.add(node["id"])
        # A short plan can be shown whole. Large plans require explicit focus.
        visible = selected | boundary if selected else set(by) if len(nodes) <= 8 else set()
        capabilities = self.catalog["capabilities"]
        known_refs = set(by) | set(self.task.get("public_sources", {})) | {c.get("id") for c in capabilities}
        result = {
            "revision": state["revision"],
            "status": state["status"],
            "focus": focus,
            "overview": [
                {
                    "id": n["id"],
                    "description": n.get("description"),
                    "capability_id": n.get("capability_id"),
                    "depends_on": n.get("depends_on", []),
                    "outputs": list(n.get("outputs", {})) if isinstance(n.get("outputs"), dict) else [],
                }
                for n in nodes
            ],
            "plan_declarations": {
                "deliverables": plan.get("deliverables", []),
                "deliveries": plan.get("deliveries", []),
                "resources": plan.get("resources", {}),
            },
            "focused_nodes": [deepcopy(n) for n in nodes if n["id"] in visible],
            "boundary_node_ids": sorted(boundary - selected),
            **retained_observations(state["observations"]),
            "unknown_refs": sorted(refs - known_refs),
            "relationship_status": "Explicit plan declarations only; requirement-to-node suitability is not inferred.",
            "truncated": False,
            "omitted": {},
            "access": "Use read_plan for any other nodes/full plan; source inspection and capability queries remain available.",
        }
        return fit_context(
            result, max_chars, ("observations", "focused_nodes", "overview", "source_read_index")
        )

    def submit(self, expected_revision, adapter, *, candidate=None):
        if self._state["status"] == "COMMITTED" and expected_revision == self._state["revision"]:
            return deepcopy(self._state["submission"])
        self._active()
        if type(expected_revision) is not int or expected_revision != self._state["revision"]:
            raise ValueError("REVISION_CONFLICT")
        if candidate is not None:
            stored = self._state.get("candidates", {}).get(str(candidate["run"]))
            if stored is None or digest(stored) != digest(candidate):
                raise ValueError("CANDIDATE_CONFLICT")
            plan = deepcopy(stored["plan"])
        else:
            plan = deepcopy(self._state["plan"])
        checks = adapter.validate(deepcopy(plan), deepcopy(self.task), deepcopy(self.catalog))
        if has_errors(checks):
            self._event("submit_rejected", {"checks": checks})

            return {"status": "ACTIVE", "revision": self._state["revision"], "checks": checks}
        exported = adapter.export(deepcopy(plan), deepcopy(self.task), deepcopy(self.catalog))
        if candidate is not None:
            # Only promote after validation and export succeed. Never rewind revision numbers.
            if digest(plan) != digest(self._state["plan"]):
                self._state["revision"] += 1
                self._state["plan"] = deepcopy(plan)
                self._state["history"].append(
                    {"revision": self._state["revision"], "plan": deepcopy(plan), "plan_hash": digest(plan)}
                )
            self._event("candidate_selected", {"run": candidate["run"], "candidate_hash": digest(candidate)})
        result = {
            "status": "COMMITTED",
            "revision": self._state["revision"],
            "checks": checks,
            "plan": plan,
            "execution_plan": exported,
            "plan_hash": digest(plan),
            "execution_hash": digest(exported),
        }
        if candidate is not None:
            result.update(candidate_run=candidate["run"], candidate_revision=candidate["revision"])
        self._state["status"] = "COMMITTED"
        self._state["submission"] = result
        self._event(
            "submitted", {"plan_hash": result["plan_hash"], "execution_hash": result["execution_hash"]}
        )

        return deepcopy(result)
