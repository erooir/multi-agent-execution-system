"""Computed drafts, retained candidates and verified promotion of the submitted run."""

import asyncio
import json
import time
from copy import deepcopy

from .. import script_sandbox
from ..service import digest
from .actions import ToolError
from .graph import has_errors

PLAN_CONTRACT = {
    "goal": "task goal",
    "deliverables": ["deliverable name"],
    "resources": {},
    "nodes": [
        {
            "id": "task_id",
            "description": "responsibility",
            "method": "how to perform this task",
            "capability_id": "catalog ID",
            "inputs": [{"name": "input_alias", "kind": "PUBLIC", "source": "public source ID", "output": ""}],
            "outputs": {"output_key": "content and purpose, not an already-computed answer"},
            "depends_on": [],
        }
    ],
    "deliveries": [{"name": "deliverable name", "node": "task_id", "output": "output_key"}],
}


def _unique_object(pairs):
    value = dict(pairs)
    if len(value) != len(pairs):
        raise ValueError("Duplicate JSON object key")
    return value


def _decode_result(result):
    if not isinstance(result, dict):
        raise TypeError("Expected an object as the computation receipt.")
    if result.get("infrastructure_error"):
        raise ValueError(result["infrastructure_error"])
    if result.get("timed_out"):
        raise ValueError("The planning program timed out.")
    if result.get("returncode") != 0:
        raise ValueError(f"The planning program exited with code {result.get('returncode')}.")
    if result.get("stdout_truncated"):
        raise ValueError("The planning program's stdout was truncated.")
    stdout = result.get("stdout")
    if not isinstance(stdout, str):
        raise TypeError("The planning program returned no stdout text.")
    try:
        value = json.loads(stdout, object_pairs_hook=_unique_object)
        digest(value)
    except ValueError as error:
        raise ValueError("Expected one complete JSON object on stdout: " + str(error)) from error
    if (
        not isinstance(value, dict)
        or set(value) - {"plan", "decision_trace"}
        or not isinstance(value.get("plan"), dict)
    ):
        raise ValueError("Expected a plan object and an optional decision_trace.")
    return value["plan"], value.get("decision_trace")


class Computation:
    """Only the main planner can create a run. Only a verified run can become a submitted graph."""

    def _request(self, slot):
        observations = self.workspace.state["observations"][: slot["observation_count"]]
        return {
            "code": slot["code"],
            "image": self.environment["image"],
            "payload": {
                "task": self.task,
                "catalog": self.catalog,
                "design": slot["design"],
                "observations": self._public_observations(observations),
                "plan_contract": {
                    "plan": PLAN_CONTRACT,
                    "execution_contract": self.catalog.get("execution_contract", {}),
                },
            },
        }

    def _read_candidates(self, run=None):
        state = self.workspace.state
        records = state.get("candidates", {})
        if run is not None:
            if str(run) not in records:
                raise ToolError("UNKNOWN_CANDIDATE")
            return {"revision": state["revision"], "candidate": records[str(run)]}
        return {
            "revision": state["revision"],
            "candidates": [
                {
                    "run": row["run"],
                    "revision": row["revision"],
                    "plan_hash": row["plan_hash"],
                    "nodes": len(row["plan"]["nodes"]),
                }
                for row in records.values()
            ],
        }

    def _check_action_fields(self, action):
        if set(action) != {"tool", "arguments"}:
            raise ToolError('Return exactly {"tool":"registered_name","arguments":{...}}.')

    def _public_source_reference(self, record):
        pin = self.task["public_sources"].get(record.get("source"))
        return pin is not None and pin["sha256"] == record.get("sha256")

    def _public_observations(self, records):
        observations = []
        for record in records:
            if not record.get("selected", True):
                continue
            if record.get("kind") in {"source_observation", "table_rows_observation"}:
                if self._public_source_reference(record):
                    observations.append(record)
            elif record.get("kind") == "lexical_search_candidates":
                matches = record.get("matches", [])
                if isinstance(matches, list) and all(
                    isinstance(match, dict) and self._public_source_reference(match) for match in matches
                ):
                    observations.append(record)
        return observations

    async def _compute_plan(self, code, design, expected_revision, submit=False):
        if not code.strip():
            raise ToolError("Expected a nonempty Python program.")
        pending = self.journal.get("pending")
        if not pending or pending.get("reply") is None:
            raise ToolError("COMPUTATION_REQUIRES_MAIN_TURN")
        logical_id = pending["logical_id"]
        arguments_hash = digest(
            {"code": code, "design": design, "expected_revision": expected_revision, "submit": submit}
        )
        runs = self.journal.setdefault("compute_runs", {})
        if logical_id in runs:
            slot = runs[logical_id]

            request = self._request(slot)
            if slot["arguments_hash"] != arguments_hash or digest(request) != slot["request_hash"]:
                raise ToolError("COMPUTATION_REQUEST_CHANGED")
        else:
            state = self.workspace.state
            if state["status"] != "ACTIVE" or expected_revision != state["revision"]:
                raise ToolError("REVISION_CONFLICT")
            if len(runs) >= self.max_compute_runs:
                raise ToolError("COMPUTATION_RUN_LIMIT")
            if time.monotonic() - self._started >= self.max_seconds:
                raise ToolError("SESSION_TIME_LIMIT")

            slot = {
                "run": len(runs) + 1,
                "arguments_hash": arguments_hash,
                "code": code,
                "design": deepcopy(design),
                "observation_count": len(state["observations"]),
            }
            request = self._request(slot)
            slot["request_hash"] = digest(request)
            runs[logical_id] = slot
            self._save("scheduled")
        if "receipt" not in slot:
            self._checkpoint()
            try:
                result = await asyncio.to_thread(
                    script_sandbox.run_planning_program, code, deepcopy(request["payload"]), self.environment
                )
            except (ValueError, SyntaxError) as error:
                result = {"returncode": 1, "stderr": str(error)}
            self._checkpoint()
            slot["receipt"] = {"request_hash": slot["request_hash"], **result}
            self._save("computed")
        result = slot["receipt"]
        if result.get("request_hash") != slot["request_hash"]:
            raise ToolError("COMPUTATION_REQUEST_CHANGED")
        details = {"run": slot["run"], "request_hash": slot["request_hash"]}
        try:
            plan, decision_trace = _decode_result(result)
            receipt = {**details, "receipt_hash": digest(result)}
            updated = self.workspace.update(
                expected_revision,
                replacement=plan,
                validator=self.adapter,
                receipt=receipt,
                operation_id=digest([logical_id, slot["request_hash"]]),
            )
        except (ValueError, TypeError, RecursionError) as error:
            return {
                "status": "COMPUTATION_REJECTED",
                "error": str(error),
                "computation": details,
                "stderr": result.get("stderr", "")[:2000],
                "revision": self.workspace.revision,
            }

        revision = updated["revision"]
        details.update(plan_hash=digest(plan), decision_trace=decision_trace)
        if digest(updated["plan"]) != details["plan_hash"]:
            raise ToolError("COMPUTATION_UPDATE_MISMATCH")
        slot["applied"] = {**details, "revision": revision, "receipt_hash": receipt["receipt_hash"]}

        self._save("checked")
        feedback = {
            "status": "ACTIVE",
            "revision": revision,
            "computation": details,
            "checks": updated["checks"],
        }
        if not has_errors(updated["checks"]):
            feedback["retained_run"] = slot["run"]
        if submit or (self.candidate_policy == "first_valid" and "retained_run" in feedback):
            return {**feedback, **self._submit(revision)}

        review = self._review_new_capabilities(plan, revision)
        return {**feedback, **(review or {})}

    @staticmethod
    def _verify_revision(state, revision, plan_hash):
        history = state["history"]
        if (
            type(revision) is not int
            or not 0 <= revision < len(history)
            or history[revision].get("revision") != revision
            or history[revision].get("plan_hash") != plan_hash
            or digest(history[revision].get("plan")) != plan_hash
        ):
            raise ToolError("COMPUTED_REVISION_MISMATCH")

    def _computed_proof(self, state, candidate=None):
        source = state if candidate is None else candidate
        revision, plan_hash = source["revision"], digest(source["plan"])
        self._verify_revision(state, revision, plan_hash)
        if candidate is not None:
            stamp = {"run": candidate["run"], "candidate_hash": digest(candidate)}
            if (
                candidate["plan_hash"] != plan_hash
                or has_errors(candidate["checks"])
                or not any(
                    e["kind"] == "candidate_retained" and e["revision"] == revision and e["payload"] == stamp
                    for e in state["events"]
                )
            ):
                raise ToolError("CANDIDATE_EVIDENCE_MISMATCH")
        operations = [
            event["payload"].get("operation_id")
            for event in state["events"]
            if event["kind"] in ("update", "update_noop")
            and event["revision"] == revision
            and event["payload"].get("plan_hash") == plan_hash
        ]
        # The current draft belongs to the most recent operation. An older
        # identical graph may only be selected explicitly by its run number.
        if candidate is None:
            operations = operations[-1:]
        for logical_id, slot in reversed(list(self.journal.get("compute_runs", {}).items())):
            applied = slot.get("applied")
            if not applied or applied["revision"] != revision or applied["plan_hash"] != plan_hash:
                continue
            if candidate is not None and (
                candidate["run"] != slot["run"]
                or candidate["request_hash"] != slot["request_hash"]
                or candidate["receipt_hash"] != applied["receipt_hash"]
            ):
                continue
            if digest([logical_id, slot["request_hash"]]) not in operations:
                continue

            try:
                if digest(self._request(slot)) != slot["request_hash"]:
                    continue
                result = slot["receipt"]
                generated, decision_trace = _decode_result(result)
            except (ValueError, TypeError, KeyError):
                continue
            if (
                result.get("request_hash") == slot["request_hash"]
                and digest(generated) == plan_hash
                and digest(result) == applied["receipt_hash"]
            ):
                return {
                    "run": slot["run"],
                    "request_hash": slot["request_hash"],
                    "plan_hash": plan_hash,
                    "revision": revision,
                    "decision_trace": decision_trace,
                }
        raise ToolError("COMPUTED_PLAN_REQUIRED: compute the current graph before submitting.")

    def _submit_candidate(self, run, expected_revision):
        state = self.workspace.state
        if expected_revision != state["revision"]:
            raise ToolError("REVISION_CONFLICT")
        candidate = state.get("candidates", {}).get(str(run))
        if not candidate:
            raise ToolError("UNKNOWN_CANDIDATE")
        if candidate.get("run") != run:
            raise ToolError("CANDIDATE_EVIDENCE_MISMATCH")
        self._computed_proof(state, candidate)
        review = self._review_new_capabilities(candidate["plan"], expected_revision)
        if review:
            return {**review, "candidate_run": run}
        return self.workspace.submit(expected_revision, self.adapter, candidate=candidate)

    def _submit(self, expected_revision):
        state = self.workspace.state
        if expected_revision != state["revision"]:
            raise ToolError("REVISION_CONFLICT")
        self._computed_proof(state)
        review = self._review_new_capabilities(state["plan"], expected_revision)
        if review:
            return review
        return self.workspace.submit(expected_revision, self.adapter)

    def _committed_proof(self, submission):
        state = self.workspace.state
        if (
            state["status"] != "COMMITTED"
            or submission.get("revision") != state["revision"]
            or submission.get("plan_hash") != digest(state["plan"])
            or submission.get("plan") != state["plan"]
        ):
            raise ToolError("COMPUTED_COMMIT_MISMATCH")
        saved = state["submission"]
        self._verify_revision(state, state["revision"], submission["plan_hash"])
        self._check_disclosures(state["plan"])
        if any(
            submission.get(key) != saved.get(key)
            for key in (
                "revision",
                "plan_hash",
                "plan",
                "candidate_run",
                "candidate_revision",
                "execution_hash",
                "execution_plan",
                "checks",
            )
        ):
            raise ToolError("COMPUTED_COMMIT_MISMATCH")
        if digest(submission["execution_plan"]) != submission["execution_hash"]:
            raise ToolError("COMPUTED_COMMIT_MISMATCH")
        if not any(
            event["kind"] == "submitted"
            and event["revision"] == state["revision"]
            and event["payload"]
            == {"plan_hash": saved["plan_hash"], "execution_hash": saved["execution_hash"]}
            for event in state["events"]
        ):
            raise ToolError("COMPUTED_COMMIT_MISMATCH")
        if "candidate_run" in saved:
            candidate = state.get("candidates", {}).get(str(saved["candidate_run"]))
            if (
                not candidate
                or candidate["run"] != saved["candidate_run"]
                or candidate["revision"] != saved["candidate_revision"]
                or candidate["plan_hash"] != saved["plan_hash"]
                or not any(
                    e["kind"] == "candidate_selected"
                    and e["revision"] == state["revision"]
                    and e["payload"] == {"run": saved["candidate_run"], "candidate_hash": digest(candidate)}
                    for e in state["events"]
                )
            ):
                raise ToolError("COMPUTED_COMMIT_MISMATCH")
            return self._computed_proof(state, candidate)
        return self._computed_proof(state)
