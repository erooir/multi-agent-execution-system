"""Summary-first access to frozen platform capabilities, with separate consultant evidence."""

from copy import deepcopy

from ..service import digest
from .actions import ToolError

PROGRESSIVE_DISCLOSURE = "progressive-v1"
_FIELDS = (
    "id",
    "agent_id",
    "agent_version",
    "name",
    "input_types",
    "output_type",
    "description",
    "domain",
    "tags",
    "available",
    "unavailable_reason",
    "specialist",
    "limited_method",
    "capacity",
    "required_input_names",
    "physical_output_port",
    "input_kinds",
    "output_kinds",
    "outputs",
)


def summary(catalog):
    view = {key: deepcopy(value) for key, value in catalog.items() if key != "capabilities"}
    view["disclosure_version"] = PROGRESSIVE_DISCLOSURE
    view["capabilities"] = []
    for item in catalog["capabilities"]:
        row = {key: deepcopy(item[key]) for key in _FIELDS if key in item}
        row.setdefault("available", True)
        row["details_status"] = "AVAILABLE_ON_INSPECTION"
        if "agent_id" in item:
            row["description"] = item["description"][:140]
        if required := item.get("input_schema", {}).get("required"):
            row["required_input_fields"] = list(required)
        view["capabilities"].append(row)
    return view


class Disclosure:
    """An assistant may look up a role, but cannot confirm it for the main planner."""

    def _selected(self, plan):
        chosen = set()
        for n in plan.get("nodes", ()):
            if isinstance(n.get("capability_id"), str):
                chosen.add(n["capability_id"])
            for field in ("tool_ids", "skill_ids"):
                if isinstance(n.get(field), list):
                    chosen.update(
                        self.adapter.canonical_id(k) if field == "tool_ids" else k
                        for k in n[field]
                        if isinstance(k, str)
                    )
        return [key for key in self.adapter.options if key in chosen]

    def _read_capability(self, id):
        item = self.adapter.options.get(id)
        if item is None:
            return {"id": id, "status": "UNKNOWN", "reason": "ID not present in the planning catalog."}
        value = self.adapter.details(item)
        return {**value, "evidence_sha256": digest(value)}

    def _inspect_consult_capability(self, id):
        details = self._read_capability(id)
        if "evidence_sha256" in details:
            self.journal.setdefault("consult_evidence", {})[id] = details["evidence_sha256"]
        return details

    def _inspect_capability(self, id):
        if id not in self.adapter.options:
            return self._read_capability(id)
        disclosures = self.journal.setdefault("capability_disclosures", {})
        if id not in disclosures:
            details = self._read_capability(id)
            pending = self.journal.get("pending")
            disclosures[id] = {"details": details, "logical_id": pending["logical_id"] if pending else None}
        return deepcopy(disclosures[id]["details"])

    def _review_new_capabilities(self, plan, revision):
        if not self.progressive:
            return None
        pending = self.journal.get("pending")
        disclosures = self.journal.get("capability_disclosures", {})
        last_request = pending["logical_id"] if pending else "main/" + str(self.journal["turn"] - 1)
        fresh = [
            cid
            for cid in self._selected(plan)
            if cid not in disclosures or disclosures[cid]["logical_id"] in (None, last_request)
        ]
        details = [self._inspect_capability(cid) for cid in fresh]
        if any(detail["status"] != "UNKNOWN" for detail in details):
            return {
                "status": "DETAILS_AVAILABLE_REVIEW_BEFORE_COMMIT",
                "revision": revision,
                "new_capabilities": [v["id"] for v in details],
                "instruction": "Review selected_capability_details in the current context, then correct any issues or explicitly submit the ready revision.",
            }
        return None

    def _details_in_context(self):
        known = self.journal.get("capability_disclosures", {})
        selected = set(self._selected(self.workspace.plan))
        context = {
            "selected_capability_details": [row["details"] for k, row in known.items() if k in selected],
            "inspected_capability_details": [row["details"] for k, row in known.items() if k not in selected],
        }
        # Agent assignments commonly share the same schema. Reference its first occurrence
        # in this packet only. Stored evidence and explicit inspections stay complete.
        if not self.adapter.draft:
            owners = {}
            for items in context.values():
                for index, item in enumerate(items):
                    compact = dict(item)
                    for kind in ("tool_details", "skills"):
                        definitions = []
                        for spec in item.get(kind, []):
                            key = kind, digest(spec)
                            if key in owners:
                                definitions.append(
                                    {
                                        "id": spec["id"],
                                        "version": spec.get("version"),
                                        "same_definition_as": owners[key],
                                    }
                                )
                            else:
                                owners[key] = item["id"]
                                definitions.append(spec)
                        if definitions:
                            compact[kind] = definitions
                    items[index] = compact
        return context

    def _check_disclosures(self, plan):
        if not self.progressive:
            return
        known = self.journal.get("capability_disclosures", {})
        if any(
            k not in known or self._read_capability(k) != known[k]["details"] for k in self._selected(plan)
        ):
            raise ToolError("CAPABILITY_REVIEW_MISMATCH")
