"""Public graph checks and conversion to the platform's versioned step contract."""

import copy
from graphlib import CycleError, TopologicalSorter

from pydantic import ValidationError

from .. import service as s
from ..task_case_contracts import ExecutionPlan


def _text(value):
    return isinstance(value, str) and bool(value.strip())


def _strings(value):
    return isinstance(value, list) and all(_text(v) for v in value)


def has_errors(checks):
    return any(c.get("severity") == "ERROR" for c in checks)


class PlanAdapter:
    """Generic final admission, deliberately more strict than workspace editing."""

    def validate(self, plan, task, catalog):
        checks = []

        def add(code, message, node=None, severity="ERROR"):
            row = {"code": code, "message": message, "severity": severity}
            if node is not None:
                row["node"] = node
            checks.append(row)

        if not isinstance(plan, dict):
            add("PLAN_SHAPE", "Plan must be an object")
            return checks
        try:
            s.digest(plan)
        except (ValueError, TypeError):
            add("PLAN_JSON", "Plan must contain finite JSON values")
            return checks
        if not _text(plan.get("goal")):
            add("GOAL_REQUIRED", "A nonempty goal is required")
        if not _strings(plan.get("deliverables")) or not plan.get("deliverables"):
            add("DELIVERABLES_REQUIRED", "Declare the deliverables as nonempty strings")
        elif len(set(plan["deliverables"])) != len(plan["deliverables"]):
            add("DUPLICATE_DELIVERABLE", "Deliverable names must be unambiguous")
        if not isinstance(plan.get("resources"), dict):
            add("RESOURCES_SHAPE", "resources must be an object; an empty object is allowed")
        elif "workers" in plan["resources"] and (
            type(plan["resources"]["workers"]) is not int or plan["resources"]["workers"] < 1
        ):
            add("WORKERS_INVALID", "Declared worker count must be a positive integer")
        else:
            requested = plan["resources"].get("workers")
            for owner, limits in (
                ("task", task.get("resources", {})),
                ("catalog", catalog.get("limits", {})),
            ):
                if isinstance(limits, dict) and "max_workers" in limits:
                    maximum = limits["max_workers"]
                    if type(maximum) is not int or maximum < 1:
                        add("RESOURCE_CONFIG", f"{owner}.max_workers must be a positive integer")
                    elif requested is not None and requested > maximum:
                        add("RESOURCE_LIMIT", f"Requested workers exceeds {owner}.max_workers")
        nodes = plan.get("nodes")
        if not isinstance(nodes, list) or not nodes:
            add("NODES_REQUIRED", "A final plan must contain nodes")
            return checks
        if any(not isinstance(n, dict) or not _text(n.get("id")) for n in nodes):
            add("NODE_ID", "Each node must be an object with a nonempty ID")
            return checks
        by = {n["id"]: n for n in nodes}
        if len(by) != len(nodes):
            add("DUPLICATE_NODE_ID", "Node IDs must be unique")
            return checks
        ceiling = (catalog.get("limits") or {}).get("max_nodes", task.get("max_nodes"))
        if ceiling is not None and (type(ceiling) is not int or ceiling < 1 or len(nodes) > ceiling):
            add("NODE_LIMIT", "Plan exceeds declared node limit or limit is invalid")
        capabilities = catalog.get("capabilities", [])
        if not isinstance(capabilities, list) or any(
            not isinstance(c, dict) or not _text(c.get("id")) for c in capabilities
        ):
            add("CATALOG_SHAPE", "Catalog requires capabilities with unique IDs")
            return checks
        caps = {c["id"]: c for c in capabilities}
        if len(caps) != len(capabilities):
            add("CATALOG_DUPLICATE", "Capability IDs must be unique")
        sources = task.get("public_sources", {})
        if not isinstance(sources, dict):
            add("SOURCES_SHAPE", "Public source registry must be an object")
            sources = {}
        predecessors = {}
        for node in nodes:
            nid = node["id"]
            for key in ("description", "method", "capability_id"):
                if not _text(node.get(key)):
                    add("NODE_FIELD", f"Nonempty {key} required", nid)
            cap = caps.get(node.get("capability_id")) if isinstance(node.get("capability_id"), str) else None
            if cap is None:
                add("UNKNOWN_CAPABILITY", "Selected capability is not in this catalog", nid)
            elif not cap.get("available", True):
                add("UNAVAILABLE_CAPABILITY", "Selected capability is unavailable", nid)
            elif "capacity" in cap and (type(cap["capacity"]) is not int or cap["capacity"] < 1):
                add("CAPACITY_UNAVAILABLE", "Selected capability has no positive declared capacity", nid)
            if cap is not None:
                for identity in ("agent_id", "agent_version"):
                    if identity in node and (identity not in cap or node[identity] != cap[identity]):
                        add(
                            "AGENT_SELECTION_MISMATCH",
                            f"Node {identity} disagrees with selected capability option",
                            nid,
                        )
            outputs = node.get("outputs")
            if (
                not isinstance(outputs, dict)
                or not outputs
                or any(not _text(k) or not _text(v) for k, v in outputs.items())
            ):
                add("OUTPUTS_SHAPE", "Declare output keys and their meaning", nid)
            deps = node.get("depends_on")
            if not _strings(deps):
                add("DEPENDENCIES_SHAPE", "depends_on must be a list of node IDs", nid)
                deps = []
            predecessors[nid] = set(deps)
            if any(d not in by or d == nid for d in deps):
                add("DEPENDENCY_REFERENCE", "Unknown producer or self-dependency", nid)
            inputs = node.get("inputs")
            if not isinstance(inputs, list):
                add("INPUTS_SHAPE", "inputs must be a list (possibly empty)", nid)
                continue
            aliases = set()
            for binding in inputs:
                if not isinstance(binding, dict) or not all(
                    isinstance(binding.get(k), str) for k in ("name", "kind", "source", "output")
                ):
                    add("INPUT_SHAPE", "Each input requires name/kind/source/output strings", nid)
                    continue
                name, kind, source, output = (binding[k] for k in ("name", "kind", "source", "output"))
                if not _text(name) or name in aliases:
                    add("INPUT_ALIAS", "Input aliases must be nonempty and unique", nid)
                aliases.add(name)
                if kind == "PUBLIC":
                    if source not in sources or output != "":
                        add(
                            "PUBLIC_REFERENCE",
                            "PUBLIC must name a registered source with an empty output key",
                            nid,
                        )
                    permissions = (cap or {}).get("permissions", {})
                    if (
                        isinstance(permissions, dict)
                        and "public_sources" in permissions
                        and source not in permissions["public_sources"]
                    ):
                        add("SOURCE_PERMISSION", "Capability cannot directly read this public source", nid)
                elif kind == "NODE":
                    producer = by.get(source)
                    if source == nid or not producer:
                        add("NODE_REFERENCE", "Unknown producer or self-consumption", nid)
                    elif not isinstance(producer.get("outputs"), dict) or output not in producer["outputs"]:
                        add("OUTPUT_REFERENCE", "Producer does not declare the requested output key", nid)
                    predecessors[nid].add(source)
                    permissions = (cap or {}).get("permissions", {})
                    if isinstance(permissions, dict) and permissions.get("can_consume_node_outputs") is False:
                        add("NODE_PERMISSION", "Capability cannot consume node outputs", nid)
                    if source not in deps:
                        add(
                            "DERIVED_DEPENDENCY",
                            f"Scheduling dependency on {source} follows declared consumption",
                            nid,
                            "INFO",
                        )
                else:
                    add("INPUT_KIND", "Only PUBLIC and NODE inputs are supported", nid)
            required = (cap or {}).get("required_input_names", [])
            if isinstance(required, list) and not set(required).issubset(aliases):
                add("REQUIRED_INPUT", "Capability's declared required input names are missing", nid)
        try:
            tuple(TopologicalSorter(predecessors).static_order())
        except CycleError:
            add("CYCLE", "The combined scheduling and data-consumption graph has a cycle")
        deliveries = plan.get("deliveries")
        names = set()
        if not isinstance(deliveries, list) or not deliveries:
            add("DELIVERIES_REQUIRED", "Declare final delivery locations")
        else:
            for item in deliveries:
                if not isinstance(item, dict) or not all(
                    _text(item.get(k)) for k in ("name", "node", "output")
                ):
                    add("DELIVERY_SHAPE", "Delivery requires name/node/output strings")
                    continue
                if item["name"] in names:
                    add("DUPLICATE_DELIVERY", "Delivery names must be unique")
                names.add(item["name"])
                producer = by.get(item["node"])
                if (
                    not producer
                    or not isinstance(producer.get("outputs"), dict)
                    or item["output"] not in producer["outputs"]
                ):
                    add("DELIVERY_REFERENCE", "Final delivery must reference a declared node output")
            if _strings(plan.get("deliverables")) and names != set(plan["deliverables"]):
                add("DELIVERY_COVERAGE", "Each declared deliverable requires one explicit delivery location")
        add(
            "SEMANTIC_CORRECTNESS",
            "Interface validity does not establish task quality, semantic coverage or success",
            severity="UNKNOWN",
        )
        return checks


def review_graph(plan):
    steps = plan["steps"]
    if not any(step.get("id") or step.get("depends_on") is not None for step in steps):
        # Existing saved plans and publications used an implicit sequential contract.
        for index, step in enumerate(steps):
            step.update(id=f"step{index + 1}", depends_on=[f"step{index}"] if index else [])
        plan["delivery_node"] = steps[-1]["id"]
    if any(not step.get("id") or step.get("depends_on") is None for step in steps):
        return [{"code": "incomplete_graph", "message": "每步都必须声明 id 和 depends_on"}]
    ordered, errors = s.order_workflow_nodes(steps)
    if errors:
        return errors
    ids = {step["id"] for step in steps}
    delivery = plan.get("delivery_node")
    needed = {delivery} if delivery in ids else set()
    for step in reversed(ordered):
        if step["id"] in needed:
            needed.update(step["depends_on"])
    if needed != ids:
        return [
            {
                "code": "incomplete_delivery",
                "message": "交付节点必须直接或间接依赖全部处理节点",
                "nodes": sorted(ids - needed),
            }
        ]
    plan["steps"] = ordered
    return []


def normalize_plan(model_plan, tools, skills, reusable):
    """Resolve exact catalog aliases and close dependencies within the granted catalog."""
    plan = copy.deepcopy(model_plan)
    tool_map = {t["id"]: t for t in tools}
    aliases = {t["name"]: t["id"] for t in tools}
    aliases.update({key: key for key in tool_map})
    skill_map = {k["id"]: k for k in skills}
    reusable_map = {a["id"]: a for a in reusable}
    changes, errors = [], []
    for index, step in enumerate(plan["steps"]):
        chosen = []
        for value in step["tool_ids"]:
            tool_id = aliases.get(value)
            if not tool_id:
                errors.append({"step": index + 1, "code": "unknown_tool", "id": value})
                continue
            if value != tool_id:
                changes.append(
                    {"step": index + 1, "action": "canonical_tool_id", "from": value, "to": tool_id}
                )
            if tool_id not in chosen:
                chosen.append(tool_id)
        step["skill_ids"] = list(dict.fromkeys(step["skill_ids"]))
        for skill_id in step["skill_ids"]:
            skill = skill_map.get(skill_id)
            if not skill:
                errors.append({"step": index + 1, "code": "unknown_skill", "id": skill_id})
                continue
            for dependency in skill["required_tools"]:
                tool_id = aliases.get(dependency)
                if not tool_id:
                    errors.append(
                        {
                            "step": index + 1,
                            "code": "skill_dependency_unavailable",
                            "skill_id": skill_id,
                            "id": dependency,
                        }
                    )
                elif tool_id not in chosen:
                    chosen.append(tool_id)
                    changes.append(
                        {
                            "step": index + 1,
                            "action": "skill_dependency_added",
                            "skill_id": skill_id,
                            "tool_id": tool_id,
                        }
                    )
        step["tool_ids"] = chosen
        if len(chosen) > 16:
            errors.append(
                {"step": index + 1, "code": "tool_limit_exceeded", "count": len(chosen), "limit": 16}
            )
        if step.get("reuse_agent_id"):
            agent = reusable_map.get(step["reuse_agent_id"])
            if not agent:
                errors.append(
                    {"step": index + 1, "code": "unavailable_reusable_agent", "id": step["reuse_agent_id"]}
                )
            elif set(chosen) != {t["tool_id"] for t in agent.get("tool_refs", [])} or set(
                step["skill_ids"]
            ) != {k["skill_id"] for k in agent.get("skill_refs", [])}:
                errors.append({"step": index + 1, "code": "reuse_binding_mismatch", "id": agent["id"]})
    explicit_graph = any(step.get("id") or step.get("depends_on") is not None for step in plan["steps"])
    if explicit_graph:
        for step in plan["steps"]:
            if not step["input_description"].strip() or not step["output_description"].strip():
                errors.append(
                    {"code": "missing_io_contract", "node": step["id"], "message": "请补齐步骤输入和输出"}
                )
    return plan, changes, errors + review_graph(plan)


def capability_catalog(tools, skills, reusable, *, draft=False):
    """A capability is an actual assignable skill, tool, or evaluated agent."""
    entries = []
    if not draft:
        entries.append(
            {
                "id": "model.reason",
                "description": "依据任务说明或上游产物进行推理、创作、整合，不自动获得任何工具。",
            }
        )
        for item in tools:
            entries.append(
                {
                    "id": item["id"],
                    "tool_ids": [item["id"]],
                    "input_schema": item.get("input_schema", {}),
                    "version": item.get("version"),
                    "description": item.get("label") or item.get("name") or item["id"],
                }
            )
        for agent in reusable:
            entries.append(
                {
                    "id": "agent." + agent["id"],
                    "agent_id": agent["id"],
                    "agent_version": agent["current_version"],
                    "name": agent["name"],
                    "description": agent["name"] + " " + agent.get("instructions", ""),
                    "tool_ids": [t["tool_id"] for t in agent.get("tool_refs", [])],
                    "skill_ids": [k["skill_id"] for k in agent.get("skill_refs", [])],
                }
            )
    for item in skills:
        entries.append(
            {
                "id": item["id"],
                "description": item["description"],
                "skill_ids": [item["id"]],
                "required_tools": item["required_tools"],
                **{
                    key: item[key]
                    for key in (
                        "name",
                        "version",
                        "checksum",
                        "input_types",
                        "output_type",
                        "agent_id",
                        "agent_version",
                    )
                    if key in item
                },
            }
        )
    return {
        "capabilities": entries,
        "limits": {"max_nodes": 16},
        "execution_contract": {
            "node_id": "ASCII letter first, followed by letters, digits, _ or -, at most 40 characters. input is reserved.",
            "description": "Short Chinese step label, at most 100 characters.",
            "method": "Chinese instructions for the selected agent. Include evidence and acceptance requirements.",
            "assignment": "Choose one capability_id from the catalog. The host binds its agent, tools and skills.",
            "handoff": "Use inputs of kind NODE with source=node id, output=its declared key. Each alias is unique in the receiving node.",
            "delivery": "One final node must collect every branch. All deliveries come from this node.",
            "optional_fields": "plan.rationale (string), plan.missing_data (array of missing facts), node.success_criteria (list of strings).",
        },
    }


class TaskAdapter(PlanAdapter):
    """Public checks precede publication. The executor still owns evidence and quality review."""

    def __init__(self, tools, skills, reusable, *, draft=False, remaining=None):
        self.tools, self.skills, self.reusable = tools, skills, reusable
        self.draft, self.remaining = draft, remaining
        self.catalog = capability_catalog(tools, skills, reusable, draft=draft)
        self.options = {c["id"]: c for c in self.catalog["capabilities"]}

    def canonical_id(self, key):
        if key in self.options:
            return key
        return next((t["id"] for t in self.tools if t.get("name") == key), key)

    def details(self, option):
        """Publish contracts and granted dependencies. Internal code, file paths and credentials stay out."""
        selected = set(option.get("tool_ids", [])) | set(option.get("required_tools", []))
        skills = [
            {
                k: skill[k]
                for k in (
                    "id",
                    "name",
                    "version",
                    "description",
                    "required_tools",
                    "checksum",
                    "input_types",
                    "output_type",
                )
                if k in skill
            }
            for skill in self.skills
            if skill["id"] in option.get("skill_ids", [])
        ]
        selected.update(key for skill in skills for key in skill["required_tools"])
        tools = [
            {
                k: t[k]
                for k in (
                    "id",
                    "name",
                    "label",
                    "version",
                    "input_schema",
                    "output_schema",
                    "kind",
                    "read_only",
                    "checksum",
                )
                if k in t
            }
            for t in self.tools
            if t["id"] in selected or t.get("name") in selected
        ]
        bound = self.draft or "agent_id" in option
        return {
            **{
                k: option[k]
                for k in ("id", "agent_id", "agent_version", "version", "description")
                if k in option
            },
            "status": "AVAILABLE",
            "effective_runtime": "published_skill"
            if self.draft
            else "evaluated_agent"
            if bound
            else "task_agent",
            "tool_details": tools,
            "skills": skills,
            "permissions": {
                "external_tools": False,
                "fixed_binding": bound,
                "inputs": "authorized_task_sources_and_prior_outputs",
            },
        }

    def _step(self, node):
        option = self.options[node["capability_id"]]
        incoming = [item["source"] for item in node["inputs"] if item["kind"] == "NODE"]
        inputs = [
            f"{item['name']} ← {item['source']}" + (f".{item['output']}" if item["output"] else "")
            for item in node["inputs"]
        ]
        outputs = [f"{key}：{desc}" for key, desc in node["outputs"].items()]
        return {
            "id": node["id"],
            "depends_on": list(dict.fromkeys([*node["depends_on"], *incoming])),
            "label": node["description"],
            "instructions": node["method"],
            "input_description": "；".join(inputs) or "任务目标和交付要求",
            "output_description": "；".join(outputs),
            "tool_ids": [*option.get("tool_ids", []), *node.get("tool_ids", [])],
            "skill_ids": [*option.get("skill_ids", []), *node.get("skill_ids", [])],
            "reuse_agent_id": None if self.draft else option.get("agent_id"),
            "success_criteria": node.get("success_criteria", ["本步产出与约定的输出及资料依据一致"]),
        }

    def _translate(self, plan):
        delivery = plan["deliveries"][0]["node"]
        raw = ExecutionPlan.model_validate(
            {
                "steps": [self._step(node) for node in plan["nodes"]],
                "rationale": plan.get("rationale") or "按照任务的资料依赖和交付要求安排步骤。",
                "delivery_node": delivery,
                "missing_data": plan.get("missing_data", []),
            }
        ).model_dump()
        executable, changes, errors = normalize_plan(raw, self.tools, self.skills, self.reusable)
        if any(d["node"] != delivery for d in plan["deliveries"]):
            errors.append({"code": "multiple_delivery_nodes", "message": "平台需要一个汇总节点交付所有成果"})
        if self.draft and executable["missing_data"]:
            errors.append({"code": "draft_inputs", "message": "草稿的资料由执行时提供"})
        if self.remaining is not None and len(executable["steps"]) + 1 > self.remaining():
            errors.append(
                {"code": "plan_request_limit", "message": "请合并可合并的步骤，保留独立审核所需的请求次数"}
            )
        for node, step in zip(plan["nodes"], raw["steps"], strict=True):
            if "reuse_agent_id" in node and node["reuse_agent_id"] != step["reuse_agent_id"]:
                errors.append({"code": "AGENT_SELECTION_MISMATCH", "message": "不可指定目录之外的智能体"})
            if node["id"] == "input":
                errors.append({"code": "reserved_id", "message": "input 是资料入口，不能作为步骤编号"})
            for key in ("tool_ids", "skill_ids"):
                if key in node and not _strings(node[key]):
                    errors.append({"code": "invalid_grants", "message": f"{key} 必须为编号列表"})
            if self.draft and (
                len(step["instructions"]) > 1200 or len("；".join(step["success_criteria"])) > 300
            ):
                errors.append(
                    {"code": "draft_length", "message": "草稿处理要求最多1200字，验收要求最多300字"}
                )
            option = self.options[node["capability_id"]]
            if (self.draft or "agent_id" in option) and (
                set(step["skill_ids"]) != set(option.get("skill_ids", []))
                or set(step["tool_ids"]) - set(option.get("tool_ids", []) + option.get("required_tools", []))
            ):
                errors.append({"code": "extra_capability", "message": "指定智能体只可使用已绑定技能和工具"})
        return {"raw": raw, "plan": executable, "normalizations": changes}, errors

    def validate(self, plan, task, catalog):
        checks = super().validate(plan, task, catalog)
        if has_errors(checks):
            return checks
        try:
            translated, errors = self._translate(plan)
            if (
                task.get("revision")
                and (task.get("previous_plan") or {}).get("steps") == translated["plan"]["steps"]
            ):
                errors.append(
                    {"code": "repair_no_change", "message": "请针对审核中发现的问题修改处理方法或步骤"}
                )
        except ValidationError as exc:
            errors = [
                {"code": "invalid_plan_contract", "location": list(err["loc"]), "message": err["msg"]}
                for err in exc.errors(include_input=False, include_context=False, include_url=False)
            ]
        except (KeyError, TypeError, ValueError):
            errors = [{"code": "invalid_plan_contract", "message": "检查节点、输入、输出及能力编号的类型"}]
        return [*checks, *[{**error, "severity": "ERROR"} for error in errors]]

    def export(self, plan, task, catalog):
        result, errors = self._translate(plan)
        if errors:
            raise ValueError("PLAN_RECHECK_FAILED")
        return result
