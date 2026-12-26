"""Bounded computation and optional read-only consultation through the platform gateway."""

import asyncio
import inspect
import json
import time
from copy import deepcopy

from ...config import MAX_REASONING_TOKENS
from ...model_gateway import ModelOutputTruncated
from ..service import DomainError, digest
from .actions import PublicSources, ToolError, build_registry
from .computation import PLAN_CONTRACT, Computation, _unique_object
from .disclosure import Disclosure, summary
from .state import Workspace, planning_record

DEFAULT_COMPUTATIONS, MAX_COMPUTATIONS = 4, 6
DEFAULT_REQUESTS, MAX_REQUESTS = 8, 12
DEFAULT_SECONDS, MAX_SECONDS = 900, 1800
SESSION_TOKENS = 400_000
COMPUTED_SYSTEM_PROMPT = """You design a complete multi-agent execution plan before business execution.
Choose the work, processing methods, capability assignments, input and output bindings, dependencies, and deliveries.
Choose when to inspect public materials, query capabilities, consult, and check the draft. None of those actions is mandatory.
To construct or revise the graph, call compute_plan with your public JSON design and a Python program.
The design may describe task-specific work, alternatives, compatible inputs and outputs, and constraints.
Use Python's standard library. Read /input/payload.json for task, catalog, observations, design, and plan_contract.
Derive the graph's decisions at runtime from these inputs. You may encode the task semantics and construction rules in the
program. Do not embed a complete fixed graph for this task. Print one JSON object with a complete plan under "plan" and,
optionally, a JSON "decision_trace" explaining the decisions the program actually made.
When choices interact, model alternative assignments and handoffs, derive conflicts from public inputs, and
compare arrangements in code. Report explored alternatives and rejection reasons in decision_trace if useful.
Do not invent cost, capacity limits or alternatives. Use the stated objective and respect hard constraints.
Follow the plan and execution contracts in the payload. NODE bindings name a producer and declared output key.
PUBLIC bindings use a registered source ID and output="". Declare future artifacts and their purpose.
Use only public materials and declared capabilities. Leave business work and business answers to the planned agents.
The program output becomes the draft and receives the public interface checks. Read it with read_plan.
When ready, submit the current computed revision, or explicitly set submit=true in compute_plan.
Every graph passing public checks is retained by run, even if a later draft fails. Public checks do not prove
business correctness. Use read_candidates to inspect a saved graph or submit_candidate(run, expected_revision)
to select one. expected_revision always refers to the CURRENT workspace, even for an older candidate.
Reserve a turn to submit. No automatic fallback. Continue exploring only for a concrete improvement.
Return exactly one JSON object per turn: {"tool":"registered_name","arguments":{...}}. Do not put prose outside JSON.
Recent history is bounded. Use read_history for earlier observations and advice.
"""
CONSULT_PROMPT = """You are a read-only planning consultant, NOT a business execution agent.
Help address the supplied design question using the goal, materials and capability declarations.
You may suggest a local arrangement or an overall redesign, state uncertainty, or request more information.
Do not manufacture business answers. You cannot edit or submit the main plan or call another consultant.
Each reply consumes one call. When calls_remaining is 1, give your best answer now and state uncertainties.
Return exactly one JSON object: {"tool":"read_tool_name","arguments":{...}} to inspect,
or {"answer": ...} with your advice, alternatives/plan fragment if useful, and unresolved conditions.
"""


def request_estimate(system, messages):
    """Conservative UTF-8 size with room for gateway framing and the maximum output."""
    body = {
        "messages": [{"role": "system", "content": system}, *messages],
        "max_tokens": MAX_REASONING_TOKENS,
    }
    return len(json.dumps(body, ensure_ascii=False).encode()) + 4096 + MAX_REASONING_TOKENS


def parse_action(content):
    if not isinstance(content, str):
        raise ToolError("Response content must be text")
    value = content.strip()
    if value.startswith("```"):
        lines = value.splitlines()
        if len(lines) < 3 or lines[-1].strip() != "```":
            raise ToolError("Unclosed JSON fence")
        if lines[0].strip().lower() not in ("```", "```json"):
            raise ToolError("Unsupported response fence")
        value = "\n".join(lines[1:-1])
    try:
        result = json.loads(value, object_pairs_hook=_unique_object)
        digest(result)
    except ValueError as error:
        raise ToolError("INVALID_JSON: no automatic bracket completion") from error
    if not isinstance(result, dict):
        raise ToolError("Action must be a JSON object")
    return result


class PlanningSession(Computation, Disclosure):
    """A single writer owns this session under the caller's task lease."""

    def __init__(
        self,
        task,
        catalog,
        adapter,
        runtime_id,
        *,
        complete,
        purpose,
        system="",
        inputs=(),
        journal=None,
        save=None,
        checkpoint=None,
        max_turns=MAX_REQUESTS,
        max_requests=DEFAULT_REQUESTS,
        max_seconds=DEFAULT_SECONDS,
        max_tokens=SESSION_TOKENS,
        candidate_policy="explicit",
        progressive=True,
        max_compute_runs=DEFAULT_COMPUTATIONS,
        adaptive=False,
    ):
        self.max_compute_runs, self.max_turns = max_compute_runs, max_turns
        self.adaptive = adaptive
        self.progressive = progressive
        self.max_seconds, self.max_tokens = max_seconds, max_tokens
        self.runtime_id, self.adapter = runtime_id, adapter
        self.complete, self.purpose = complete, purpose
        self._checkpoint = checkpoint or (lambda: None)
        self._store = save
        self.task, self.catalog = deepcopy(task), deepcopy(catalog)
        self.sources = PublicSources(self.task["public_sources"], inputs)
        self.task.pop("materials", None)
        for source in self.task["public_sources"].values():
            source.pop("text", None)
            source.pop("path", None)
        restored = deepcopy(journal) if journal else None
        self.workspace = Workspace(self.task, self.catalog, restored["workspace"] if restored else {})
        self.catalog_view = summary(self.catalog) if self.progressive else self.catalog
        self.registry = build_registry(self)
        self.candidate_policy = candidate_policy
        notices = {
            "first_valid": "The first graph passing all public checks is submitted immediately.",
            "first_on_limit": "At the request limit the host tries the earliest retained graph if you have not submitted.",
            "explicit": "No automatic fallback.",
        }
        self.system = (
            COMPUTED_SYSTEM_PROMPT.replace("No automatic fallback.", notices[candidate_policy]) + system
        )
        if self.progressive:
            self.system += (
                "\nYou decide what to inspect. Catalog queries return summaries. Use inspect_capability(id) for details. "
                "After computing or submitting a graph that uses a new capability, inspect the returned details. "
                "If the draft is ready, use submit with the CURRENT revision in your next turn. "
                "Otherwise use compute_plan to revise it. You may select a different capability. "
                "A consultant's inspection alone never authorizes your selection."
            )
        self.identity = digest(
            {
                "task": task,
                "catalog": catalog,
                "runtime": runtime_id,
                "system": self.system,
                "actions": self.registry.descriptions(),
                "policy": candidate_policy,
                "turns": max_turns,
                "tokens": max_tokens,
                "seconds": max_seconds,
                "max_compute_runs": max_compute_runs,
                "progressive": self.progressive,
                "catalog_view": self.catalog_view,
                "pinned_sources": sorted(self.sources.inputs),
                "purpose": purpose,
                "version": 3,
            }
        )
        self.journal = (
            restored
            if restored
            else {
                "identity": self.identity,
                "turn": 0,
                "calls": 0,
                "tokens": 0,
                "messages": [],
                "events": [],
                "started_at": time.time(),
                "pending": None,
                "workspace": self.workspace._state,
                "max_requests": min(DEFAULT_REQUESTS, max_requests) if adaptive else max_requests,
                "request_ceiling": max_requests,
            }
        )
        if self.journal["identity"] != self.identity:
            raise ToolError("PLANNING_CONTEXT_CHANGED")
        if self.journal.get("expanded"):
            self.max_compute_runs, self.max_seconds = MAX_COMPUTATIONS, MAX_SECONDS
        self._started = time.monotonic() - max(0, time.time() - self.journal["started_at"])

    def _record_progress(self, action, observation):
        """Repeated identical reads or unchanged computed graphs do not buy more attempts."""
        computed = observation.get("computation", {}).get("plan_hash")
        signature = digest(
            ["graph", computed] if computed else [action, observation.get("error") or observation]
        )
        journal = self.journal
        repeats = journal.get("repeats", 0) + 1 if signature == journal.get("last_action") else 1
        journal.update(last_action=signature, repeats=repeats)
        if repeats >= 2:
            observation["instruction"] = (
                "No new information. Change inputs or strategy, or submit a checked graph now."
            )
            return repeats >= 3
        if not self.adaptive or journal.get("expanded") or observation.get("error"):
            return False
        # Reading a new source, resolving capabilities, or improving a graph
        # may require a longer session. History/focus changes alone never do.
        useful = (
            computed
            or action.get("tool")
            in {
                "inspect_source",
                "inspect_table",
                "search_sources",
                "list_project",
                "read_project_file",
                "search_project",
                "inspect_capability",
                "query_capabilities",
            }
            or observation.get("status") == "ADVICE"
        )
        if useful and signature not in journal.setdefault("progress", []):
            journal["progress"].append(signature)
            if (
                self._remaining() <= 2
                or len(journal.get("compute_runs", {})) >= DEFAULT_COMPUTATIONS
                or time.monotonic() - self._started >= DEFAULT_SECONDS * 0.75
            ):
                journal.update(expanded=True, max_requests=journal["request_ceiling"])
                self.max_compute_runs, self.max_seconds = MAX_COMPUTATIONS, MAX_SECONDS
        return False

    def _save(self, stage):
        if self._store:
            self._store(stage, self.journal)

    def _remaining(self):
        return max(0, self.journal["max_requests"] - self.journal["calls"])

    def _remaining_tokens(self):
        return self.max_tokens - self.journal["tokens"]

    def _completion_reserve(self, messages=None):
        estimate = request_estimate(self.system, messages or self._messages(include_budget=False))
        return {"requests": 2, "tokens": 2 * (estimate + 4096)}

    async def _call_tool(self, action, *, readonly=False):
        name, args = action["tool"], action["arguments"]
        if name in (
            "inspect_source",
            "inspect_table",
            "search_sources",
            "list_project",
            "read_project_file",
            "search_project",
        ):
            # File parsing must not stall the other active tasks or the worker heartbeat.
            from ...casework.control import guarded

            with guarded(self._checkpoint):
                result = await asyncio.to_thread(self.registry.call, name, args, readonly=True)
            if not readonly:
                self.workspace.observe(result)
            return result
        result = self.registry.call(name, args, readonly=readonly)
        return await result if inspect.isawaitable(result) else result

    def _check(self):
        return {
            "revision": self.workspace.revision,
            "checks": self.adapter.validate(self.workspace.plan, self.task, self.catalog),
        }

    def _read_history(self, start=0, limit=2):
        messages = self.journal["messages"]
        return {
            "start": start,
            "messages": deepcopy(messages[start : start + limit]),
            "total_messages": len(messages),
            "next_start": min(len(messages), start + limit),
        }

    def _brief(self, focus=None):
        support = self.workspace.context(focus=focus)
        support["observations"] = self._public_observations(support["observations"])
        support["source_read_index"] = [
            ref for ref in support["source_read_index"] if self._public_source_reference(ref)
        ]
        return {
            "task": self.task,
            "catalog": self.catalog_view,
            **(self._details_in_context() if self.progressive else {}),
            "plan_contract": PLAN_CONTRACT,
            "planning_support": support,
        }

    def _messages(self, *, include_budget=True):
        messages = self.journal["messages"]
        history = messages[-4:]
        while len(history) > 2 and len(json.dumps(history, ensure_ascii=False)) > 60000:
            history = history[2:]
        payload = {
            **self._brief(),
            "revision": self.workspace.revision,
            "tools": self.registry.descriptions(),
            "remaining_physical_requests": self._remaining(),
            "main_turns_remaining": min(self._remaining(), self.max_turns - self.journal["turn"]),
            "remaining_compute_runs": self.max_compute_runs - len(self.journal.get("compute_runs", {})),
            "public_candidates": self._read_candidates()["candidates"],
            "budget_note": "All calls share one budget. Keep room to finish and submit.",
        }

        def packet():
            if len(messages) > len(history):
                payload["history_notice"] = {
                    "omitted_messages": len(messages) - len(history),
                    "recovery": "Use read_history to inspect omitted messages, read_plan for the full graph or inspect_source to reread a window.",
                }
            return [
                {"role": "user", "content": json.dumps(payload, ensure_ascii=False, separators=(",", ":"))},
                *history,
            ]

        # Keep the current draft, goal and last tool result when recent history grows.
        allowance = min(200_000, self._remaining_tokens() - 4096)
        support = payload["planning_support"]
        while request_estimate(self.system, packet()) > allowance:
            if len(history) > 2:
                history = history[2:]
            elif support["observations"]:
                support["observations"].pop(0)
                support["truncated"] = True
                support["omitted"]["observations"] = support["omitted"].get("observations", 0) + 1
            elif payload.get("inspected_capability_details"):
                payload["inspected_capability_details"].pop()
                payload["inspection_notice"] = (
                    "Older unselected details omitted. Use inspect_capability for the full record."
                )
            else:
                break
        if include_budget:
            reserve = self._completion_reserve(packet())
            tight = (
                min(self._remaining(), payload["main_turns_remaining"]) <= reserve["requests"]
                or self._remaining_tokens() < reserve["tokens"] * 3 // 2
            )
            payload["budget"] = {
                "remaining_tokens": self._remaining_tokens(),
                "remaining_seconds": max(0, int(self.max_seconds - (time.monotonic() - self._started))),
                "completion_reserve": reserve,
                "completion_recommended": tight,
                "instruction": "Submit a ready graph or correct a specific remaining issue now."
                if tight
                else "Choose useful planning actions. Keep room to finish and submit.",
            }
        return packet()

    async def _ask(self, slot, system, messages, purpose):
        if slot.get("reply") is not None:
            return slot["reply"]["text"]
        if not self._remaining() or time.monotonic() - self._started >= self.max_seconds:
            raise TimeoutError("PLANNING_LIMIT")
        estimate = request_estimate(system, messages)
        if estimate > self._remaining_tokens():
            raise ToolError("PLANNING_TOKEN_LIMIT")
        self._checkpoint()
        self.journal["calls"] += 1
        try:
            async with asyncio.timeout(self.max_seconds - (time.monotonic() - self._started)):
                reply = await self.complete(
                    messages, system=system, purpose=purpose, max_tokens=MAX_REASONING_TOKENS
                )
        except ModelOutputTruncated as error:
            reply = {**error.metadata, "text": "", "finish_reason": "length"}
        usage = reply.get("usage") or {}
        self.journal["tokens"] += sum(usage.get(k, 0) for k in ("prompt_tokens", "completion_tokens"))
        slot["reply"] = {k: reply.get(k) for k in ("text", "model", "request_id", "finish_reason")}
        self.journal["last_call"] = {"purpose": purpose, "request_id": reply.get("request_id")}
        self._save("answered")
        return slot["reply"]["text"]

    async def _consult(self, question, refs=None, context="", allowance=2, effort="low"):
        pending = self.journal["pending"]
        count = min(allowance, 2, max(0, self._remaining() - 2))
        if not count and "consult" not in pending:
            return {
                "status": "NOT_CALLED",
                "reason": "Reserve two main-model calls to update/submit",
                "based_on_revision": self.workspace.revision,
            }
        saved = pending.setdefault("consult", {"count": count, "index": 0, "history": [], "pending": {}})
        focus = {"question": question, "refs": refs or []}
        revision = self.workspace.revision
        packet = {
            **self._brief(focus),
            **focus,
            "provided_context": context,
            "calls_remaining": saved["count"],
            "based_on_revision": revision,
            "tools": self.registry.descriptions(readonly=True),
        }
        while saved["index"] < saved["count"]:
            messages = [
                {"role": "user", "content": json.dumps(packet, ensure_ascii=False)},
                *saved["history"],
            ]
            if "reply" not in saved["pending"]:
                reserve = self._completion_reserve()
                if (
                    self._remaining() <= reserve["requests"]
                    or self._remaining_tokens()
                    < request_estimate(CONSULT_PROMPT, messages) + reserve["tokens"]
                ):
                    return {
                        "status": "INCOMPLETE" if saved["index"] else "NOT_CALLED",
                        "reason": "Completion request/token allowance retained",
                        "calls": saved["index"],
                        "based_on_revision": revision,
                    }
            purpose = "planning_consultation_complex" if effort == "high" else "planning_consultation"
            raw = await self._ask(saved["pending"], CONSULT_PROMPT, messages, purpose)
            try:
                action = parse_action(raw)
                if set(action) == {"answer"}:
                    return {
                        "status": "ADVICE",
                        "answer": action["answer"],
                        "based_on_revision": revision,
                        "calls": saved["index"] + 1,
                        "kind": "model_suggestion",
                    }
                self._check_action_fields(action)
                observation = await self._call_tool(action, readonly=True)
            except (ValueError, TypeError, KeyError, RecursionError) as error:
                observation = {"error": str(error)[:1000]}
            saved["index"] += 1
            saved["pending"] = {}
            saved["history"].extend(
                [
                    {"role": "assistant", "content": raw},
                    {
                        "role": "user",
                        "content": json.dumps(
                            {"observation": observation, "calls_remaining": saved["count"] - saved["index"]},
                            ensure_ascii=False,
                        ),
                    },
                ]
            )
            self._save("consulted")
        return {
            "status": "INCOMPLETE",
            "reason": "Consultation allowance exhausted",
            "based_on_revision": revision,
            "calls": saved["count"],
        }

    def _result(self, submission, origin):
        proof = self._committed_proof(submission)
        pending = self.journal["pending"]
        reply = (pending or {}).get("reply") or self.journal.get("last_response") or {}
        return {
            **submission,
            "computation": proof,
            "submission_origin": origin,
            "model": reply.get("model"),
            "request_id": reply.get("request_id"),
            **planning_record(self.journal, submission["plan_hash"]),
            "tokens": self.journal["tokens"],
            "actions": [e["tool"] for e in self.journal["events"] if e["tool"] in self.registry],
            "capability_reviews": {
                k: v["details"]["evidence_sha256"]
                for k, v in self.journal.get("capability_disclosures", {}).items()
            },
            "events": self.journal["events"],
        }

    async def run(self):
        if self.workspace.state["status"] == "COMMITTED":
            saved = self.workspace.state["submission"]
            # The stored executable must still be the export of this checked graph.
            try:
                restored = self.adapter.export(saved["plan"], self.task, self.catalog)
            except (ValueError, TypeError, KeyError) as error:
                raise ToolError("COMPUTED_COMMIT_MISMATCH") from error
            if digest(restored) != saved["execution_hash"]:
                raise ToolError("COMPUTED_COMMIT_MISMATCH")
            return self._result(saved, self.journal["origin"])
        while (
            not self.journal.get("stop_reason")
            and self.journal["turn"] < self.max_turns
            and (self._remaining() or self.journal["pending"])
        ):
            self._checkpoint()
            if time.monotonic() - self._started >= self.max_seconds:
                raise TimeoutError("PLANNING_LIMIT")
            turn = self.journal["turn"]
            if not self.journal["pending"]:
                self.journal["pending"] = {"logical_id": f"main/{turn}"}
            pending = self.journal["pending"]
            purpose = self.purpose
            if self.purpose.startswith("task_case_") and self.journal["events"]:
                last = self.journal["events"][-1]
                if last.get("error") or any(c["severity"] == "ERROR" for c in last.get("checks", [])):
                    purpose = "task_case_plan_correction"
                elif last["status"] == "DETAILS_AVAILABLE_REVIEW_BEFORE_COMMIT":
                    purpose = "task_case_capability_review"
            raw = await self._ask(pending, self.system, self._messages(), purpose)
            tool = "invalid_action"
            action = {}
            try:
                if pending["reply"]["finish_reason"] not in (None, "stop"):
                    raise ToolError("MODEL_FINISH_" + str(pending["reply"]["finish_reason"]))
                action = parse_action(raw)
                self._check_action_fields(action)
                tool = action["tool"]
                observation = await self._call_tool(action)
            except DomainError:
                raise
            except (ValueError, TypeError, KeyError, RecursionError) as error:
                observation = {
                    "error": str(error)[:1000],
                    "instruction": "Correct the action. If using compute_plan, write arguments.code first as a complete Python string, then design and expected_revision. The draft was not implicitly repaired.",
                }
            metadata = {k: v for k, v in pending["reply"].items() if k != "text"}
            self.journal["last_response"] = metadata
            event = {
                "turn": turn + 1,
                "tool": tool if isinstance(tool, str) and tool in self.registry else "invalid_action",
                "revision": self.workspace.revision,
                "status": observation.get("status", "observed"),
                **metadata,
            }
            if "checks" in observation:
                event["checks"] = observation["checks"]
            if tool == "read_project_file" and observation.get("kind") == "source_observation":
                event["file_read"] = {
                    **{k: observation[k] for k in ("source", "path", "start", "line", "source_start")},
                    "characters": len(observation["text"]),
                }
            if any(c["severity"] == "ERROR" for c in event.get("checks", [])) and tool in (
                "compute_plan",
                "submit",
            ):
                event["proposal"] = self.workspace.plan
            if observation.get("error"):
                event["error"] = observation["error"]
            self.journal["events"].append(event)
            if (
                tool in ("submit", "compute_plan", "submit_candidate")
                and observation.get("status") == "COMMITTED"
            ):
                origin = (
                    "host_first_valid"
                    if (tool == "compute_plan" and not action["arguments"].get("submit"))
                    else "explicit"
                )
                return self._commit(observation, origin)
            stalled = self._record_progress(action, observation)
            if raw:
                self.journal["messages"].append({"role": "assistant", "content": raw})
            self.journal["messages"].append(
                {"role": "user", "content": json.dumps({"observation": observation}, ensure_ascii=False)}
            )
            self.journal["turn"] += 1
            self.journal["pending"] = None
            if stalled:
                self.journal["stop_reason"] = "no_progress"
            self._save("observed")
            if stalled:
                break
            if len(
                self.journal.get("compute_runs", {})
            ) >= self.max_compute_runs and not self.workspace.state.get("candidates"):
                break
        candidates = self.workspace.state.get("candidates")
        if (
            self.candidate_policy == "first_on_limit"
            and candidates
            and time.monotonic() - self._started < self.max_seconds
        ):
            submission = self._submit_candidate(min(map(int, candidates)), self.workspace.revision)
            if submission["status"] == "COMMITTED":
                return self._commit(submission, "host_first_on_limit")
        return {
            "status": "INCOMPLETE",
            "reason": self.journal.get("stop_reason", "REQUEST_LIMIT"),
            "events": self.journal["events"],
            "calls": self.journal["calls"],
            "plan": self.workspace.plan,
        }

    def _commit(self, submission, origin):
        self.journal["origin"] = origin
        result = self._result(submission, origin)
        # A committed run replays its verified receipts, never another model turn.
        # Drop the transient prompt/reply buffer (including any malformed programs).
        self.journal["pending"] = None
        self.journal["messages"].clear()
        self._save("submitted")
        return result
