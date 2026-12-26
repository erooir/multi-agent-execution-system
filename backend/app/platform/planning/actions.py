"""Planner-only read, computation and submission actions. No business tool is registered here."""

import csv
import io
import json
import re
from copy import deepcopy
from dataclasses import dataclass
from zipfile import BadZipFile

import jsonschema
from docx.opc.exceptions import PackageNotFoundError
from openpyxl.utils.exceptions import InvalidFileException
from pypdf.errors import PdfReadError


class ToolError(ValueError):
    pass


def _validate(value, schema, path="arguments"):
    """Use the installed validator, including nested and composition keywords."""
    try:
        jsonschema.Draft202012Validator(schema).validate(value)
    except jsonschema.ValidationError as error:
        location = ".".join(str(part) for part in error.absolute_path)
        raise ToolError(path + ("." + location if location else "") + ": " + error.message) from error


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    input_schema: dict
    effect: str
    handler: object
    version: str = "1"
    consultant_handler: object = None


class ToolRegistry:
    """Host-registered planning plugins, not a sandbox for untrusted Python."""

    EFFECTS = frozenset(("planning_read", "planning_edit", "consultation"))

    def __init__(self):
        self._tools = {}

    def __contains__(self, name):
        return name in self._tools

    def register(self, spec):
        if not isinstance(spec, ToolSpec) or spec.effect not in self.EFFECTS:
            raise ToolError("Only declared planning tools may be registered")
        if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*", spec.name) or spec.name in self._tools:
            raise ToolError("Invalid or duplicate tool name")
        if not callable(spec.handler):
            raise ToolError("Tool handler must be callable")
        jsonschema.Draft202012Validator.check_schema(spec.input_schema)
        # Tool schemas are host configuration. Do not let validation fetch
        # external schemas while running a planning action.
        stack = [spec.input_schema]
        while stack:
            value = stack.pop()
            if isinstance(value, dict):
                if "$ref" in value and not str(value["$ref"]).startswith("#"):
                    raise ToolError("Tool schemas may only use local references")
                stack.extend(value.values())
            elif isinstance(value, list):
                stack.extend(value)
        self._tools[spec.name] = spec

    def descriptions(self, readonly=False):
        return [
            {
                "name": s.name,
                "version": s.version,
                "description": s.description,
                "input_schema": deepcopy(s.input_schema),
                "effect": s.effect,
            }
            for s in self._tools.values()
            if not readonly or s.effect == "planning_read"
        ]

    def call(self, name, arguments, readonly=False):
        if name not in self._tools:
            raise ToolError("Unknown planning tool: " + str(name))
        spec = self._tools[name]
        if readonly and spec.effect != "planning_read":
            raise ToolError("Consultants may only use planning_read tools")
        if not isinstance(arguments, dict):
            raise ToolError("Tool arguments must be an object")
        _validate(arguments, spec.input_schema)
        handler = spec.consultant_handler if readonly and spec.consultant_handler else spec.handler
        return handler(**deepcopy(arguments))


class PublicSources:
    """Model-visible handles are pinned task source IDs, never user-supplied paths."""

    def __init__(self, sources, inputs):
        self.sources = sources
        self.inputs = {a["id"]: a for a in inputs if a["id"] in sources}
        self.projects = {k for k in self.inputs if sources[k].get("profile", {}).get("project_directory")}
        for key, asset in self.inputs.items():
            if asset.get("classification") != "public" or asset["checksum"] != sources[key]["sha256"]:
                raise PermissionError("Unverified planning source")

    def _load(self, source):
        from ...casework.control import pulse
        from ...casework.records import MAX_TEXT, extract
        from ..runtime import _asset_bytes

        if source not in self.sources:
            raise ToolError("UNKNOWN_SOURCE")
        asset = self.inputs.get(source)
        meta = self.sources[source]
        # A draft has no original document. Video, image and audio decoding is business work.
        if not asset or asset.get("modality") in ("audio", "video", "image"):
            return json.dumps(meta, ensure_ascii=False), {}, "metadata only"

        mime = asset["media_type"].split(";")[0]
        raw = _asset_bytes(asset)
        tables = {}
        try:
            if mime in {
                "application/pdf",
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            }:
                if mime == "application/pdf":
                    from pypdf import PdfReader

                    # Text layer only: no OCR or media tools in the planner.
                    pdf = PdfReader(io.BytesIO(raw))
                    if pdf.is_encrypted or len(pdf.pages) > 800:
                        raise ToolError("PDF_TEXT_UNAVAILABLE")
                    parts = []
                    size = 0
                    for page in pdf.pages:
                        pulse()
                        part = page.extract_text() or ""
                        size += len(part)
                        if size > MAX_TEXT:
                            raise ToolError("PDF_TEXT_LIMIT")
                        parts.append(part)
                    text = "\n".join(parts)
                    if not text.strip():
                        return json.dumps(meta, ensure_ascii=False), {}, "metadata only; no PDF text layer"
                else:
                    rows, _ = extract([asset], lambda _: raw)
                    lines = []
                    for row in rows:
                        loc = row["location"]
                        name = loc.get("sheet") or (f"table-{loc['table']}" if "table" in loc else None)
                        if name is not None:
                            tables.setdefault(name, []).append(row["fields"])
                        lines.append(row["text"] or json.dumps(row["fields"], ensure_ascii=False))
                    text = "\n".join(lines)
            else:
                encoding = "cp1252" if "charset=windows-1252" in asset["media_type"] else "utf-8-sig"
                text = raw.decode(encoding)
                if mime == "text/csv":
                    tables["records"] = list(csv.DictReader(io.StringIO(text)))
                elif mime in {"application/json", "application/geo+json"}:
                    obj = json.loads(text)
                    if isinstance(obj, list):
                        tables["records"] = obj
                    elif isinstance(obj, dict):
                        tables = {k: v for k, v in obj.items() if isinstance(v, list)}
                elif mime in {"application/jsonl", "application/x-ndjson"}:
                    tables["records"] = [json.loads(line) for line in text.splitlines() if line.strip()]
        except (
            ValueError,
            TypeError,
            KeyError,
            OSError,
            csv.Error,
            PdfReadError,
            BadZipFile,
            PackageNotFoundError,
            InvalidFileException,
        ) as exc:
            raise ToolError(
                "Source parsing unavailable; use structure and leave processing to execution"
            ) from exc
        return text, tables, "authorized document"

    def _project(self, source):
        from ..asset_originals import project_index

        if source not in self.projects:
            raise ToolError("Select a project_directory from public_sources.")
        text, _, _ = self._load(source)
        return (
            text,
            project_index(text),
            {"kind": "source_observation", "source": source, "sha256": self.sources[source]["sha256"]},
        )

    def list_project(self, source, directory="", start=0, limit=80):
        _, index, record = self._project(source)
        prefix = directory.rstrip("/") + "/" if directory else ""
        found = {}
        for path, (offset, end) in index.items():
            if not path.startswith(prefix):
                continue
            first, sep, _ = path[len(prefix) :].partition("/")
            if sep:
                found[prefix + first + "/"] = {"type": "directory"}
            else:
                found[path] = {"type": "file", "source_start": offset, "characters": end - offset}
        if not found:
            raise ToolError("Unknown directory. Use a listed relative path.")
        paths = sorted(found)[start : start + limit]
        return {
            **record,
            "directory": directory,
            "start": start,
            "total": len(found),
            "entries": [{"path": k, **found[k]} for k in paths],
            "next_start": start + limit if start + limit < len(found) else None,
        }

    def read_project_file(self, source, path, start=0, max_chars=6000):
        text, index, record = self._project(source)
        # A name is a key into this exact frozen source. Never resolve it as a host path.
        if path not in index:
            raise ToolError("Unknown file. Use a listed relative path.")
        offset, end = index[path]
        if offset + start > end:
            raise ToolError("Start is past the end of the selected file.")
        stop = min(offset + start + max_chars, end)
        return {
            **record,
            "path": path,
            "start": start,
            "source_start": offset + start,
            "line": text.count("\n", offset, offset + start) + 1,
            "text": text[offset + start : stop],
            "total_chars": end - offset,
            "next_start": stop - offset if stop < end else None,
        }

    def search_project(self, source, query, directory="", limit=12):
        from ...casework.control import pulse

        if not query.strip():
            raise ToolError("A literal query is required.")
        text, index, record = self._project(source)
        prefix = directory.rstrip("/") + "/" if directory else ""
        hits = []
        for path, (offset, end) in index.items():
            pulse()
            if not path.startswith(prefix):
                continue
            at = text.find(query, offset, end)
            if at == -1 and query not in path:
                continue
            if len(hits) == limit:
                return {**record, "query": query, "directory": directory, "matches": hits, "truncated": True}
            if at == -1:
                hits.append({"path": path, "source_start": offset, "matched": "file name"})
            else:
                start = max(offset, at - 120)
                hits.append(
                    {
                        "path": path,
                        "line": text.count("\n", offset, at) + 1,
                        "start": start - offset,
                        "source_start": start,
                        "text": text[start : min(at + 300, end)],
                    }
                )
        return {**record, "query": query, "directory": directory, "matches": hits, "truncated": False}

    def inspect_table(self, source, table, start=0, limit=20):
        _, tables, _ = self._load(source)
        if table not in tables:
            raise ToolError("UNKNOWN_TABLE: inspect_source returns available table names")
        rows = tables[table]
        page = []
        size = 0
        for row in rows[start : start + limit]:
            size += len(json.dumps(row, ensure_ascii=False, allow_nan=False).encode())
            if size > 24_000:
                if not page:
                    raise ToolError("Row is too large. Use inspect_source with a character window.")
                break
            page.append(row)
        return {
            "kind": "table_rows_observation",
            "source": source,
            "sha256": self.sources[source]["sha256"],
            "table": table,
            "start": start,
            "rows": page,
            "total_rows": len(rows),
            "next_start": start + len(page) if start + len(page) < len(rows) else None,
            "truncated": start > 0 or len(page) < len(rows),
        }

    def inspect(self, source, start=0, max_chars=6000):
        text, tables, scope = self._load(source)
        meta = self.sources[source]
        return {
            "source": source,
            "sha256": meta["sha256"],
            "kind": "source_observation",
            "start": start,
            "text": text[start : start + max_chars],
            "total_chars": len(text),
            "truncated": start > 0 or start + max_chars < len(text),
            "next_start": start + max_chars if start + max_chars < len(text) else None,
            "structure": meta.get("profile", {}),
            "tables": [{"name": name, "rows": len(rows)} for name, rows in tables.items()],
            "scope": scope,
        }

    def search(self, query, limit=8, max_chars=1200):
        if not query.strip() or not 1 <= limit <= 20 or not 1 <= max_chars <= 4000:
            raise ToolError("Invalid search request")
        terms = set(re.findall(r"\w+", query.casefold()))
        hits = []
        total = 0
        unavailable = []
        for source_id in sorted(self.sources):
            try:
                text, _, _ = self._load(source_id)
            except ToolError:
                unavailable.append(source_id)
                continue
            hash_ = self.sources[source_id]["sha256"]
            offset = 0
            for line_number, line in enumerate(io.StringIO(text), 1):
                folded = line.casefold()
                score = sum(term in folded for term in terms)
                if score:
                    total += 1
                    if len(hits) < limit or score > hits[-1]["score"]:
                        hits.append(
                            {
                                "source": source_id,
                                "sha256": hash_,
                                "line": line_number,
                                "start": offset,
                                "text": line.rstrip()[:max_chars],
                                "score": score,
                                "truncated": len(line.rstrip()) > max_chars,
                            }
                        )
                        hits.sort(key=lambda row: -row["score"])
                        del hits[limit:]
                offset += len(line)
        while len(hits) > 1 and len(json.dumps(hits, ensure_ascii=False).encode()) > 24000:
            hits.pop()
        return {
            "kind": "lexical_search_candidates",
            "query": query,
            "matches": hits,
            "total_matches": total,
            "truncated": total > len(hits),
            "unreadable": unavailable,
            "note": "Lexical relevance is not semantic applicability; unmatched sources remain readable.",
        }


def query_capabilities(catalog, query="", ids=None, limit=20):
    if not 1 <= limit <= 100:
        raise ToolError("Invalid capability limit")
    entries = deepcopy(catalog.get("capabilities", []))
    requested = set(ids or [])
    terms = set(re.findall(r"\w+", query.casefold()))
    scored = []
    for item in entries:
        if requested and item["id"] not in requested:
            continue
        score = sum(term in json.dumps(item, ensure_ascii=False).casefold() for term in terms)
        if terms and not score and not requested:
            continue
        scored.append((score, item))
    scored.sort(key=lambda pair: (-pair[0], pair[1]["id"]))
    return {
        "kind": "catalog_declarations",
        "capabilities": [item for _, item in scored[:limit]],
        "total_matches": len(scored),
        "truncated": len(scored) > limit,
        "unknown_ids": sorted(requested - {item["id"] for item in entries}),
        "note": "Declared capabilities are not measured success guarantees.",
    }


def object_schema(properties=None, required=()):
    return {
        "type": "object",
        "properties": properties or {},
        "required": list(required),
        "additionalProperties": False,
    }


def build_registry(session):
    registry = ToolRegistry()
    string = {"type": "string"}
    strings = {"type": "array", "items": string}
    number = {"type": "integer", "minimum": 0}
    specs = [
        ToolSpec(
            "read_plan",
            "Read the whole current draft, or selected node IDs. Incomplete drafts are allowed.",
            object_schema({"scope": strings}),
            "planning_read",
            session.workspace.read,
        ),
        ToolSpec(
            "read_history",
            "Recover earlier planning messages, including observations and consultation advice omitted from recent context. start is a zero-based message index.",
            object_schema({"start": number, "limit": {"type": "integer", "minimum": 1, "maximum": 4}}),
            "planning_read",
            session._read_history,
        ),
        ToolSpec(
            "set_focus",
            "Choose a design question and optional node/source refs; works before any graph exists.",
            object_schema({"question": string, "refs": strings}, ["question"]),
            "planning_edit",
            session.workspace.focus,
        ),
        ToolSpec(
            "inspect_source",
            "Read an authorized source by ID. Offsets are characters. Returns structure, table names and text windows.",
            object_schema(
                {
                    "source": string,
                    "start": number,
                    "max_chars": {"type": "integer", "minimum": 1, "maximum": 24000},
                },
                ["source"],
            ),
            "planning_read",
            session.sources.inspect,
        ),
        ToolSpec(
            "inspect_table",
            "Read rows of one table returned by inspect_source. Use records for CSV or JSON arrays, sheet names for XLSX. No SQL.",
            object_schema(
                {
                    "source": string,
                    "table": string,
                    "start": number,
                    "limit": {"type": "integer", "minimum": 1, "maximum": 100},
                },
                ["source", "table"],
            ),
            "planning_read",
            session.sources.inspect_table,
        ),
        ToolSpec(
            "search_sources",
            "Lexically search authorized source text; no hidden answers or semantic guarantee.",
            object_schema(
                {
                    "query": string,
                    "limit": {"type": "integer", "minimum": 1, "maximum": 20},
                    "max_chars": {"type": "integer", "minimum": 1, "maximum": 4000},
                },
                ["query"],
            ),
            "planning_read",
            session.sources.search,
        ),
        ToolSpec(
            "query_capabilities",
            "Read execution capability declarations; does not execute any agent.",
            object_schema(
                {"query": string, "ids": strings, "limit": {"type": "integer", "minimum": 1, "maximum": 100}}
            ),
            "planning_read",
            lambda **kw: query_capabilities(session.catalog_view, **kw),
        ),
        ToolSpec(
            "check_plan",
            "Check the current draft's declared execution interface; UNKNOWN is not semantic proof.",
            object_schema(),
            "planning_read",
            session._check,
        ),
        ToolSpec(
            "consult",
            "Ask a planning design question. A read-only helper may suggest arrangements; you decide adoption.",
            object_schema(
                {
                    "question": string,
                    "refs": strings,
                    "context": string,
                    "allowance": {
                        "type": "integer",
                        "minimum": 1,
                        "maximum": 8,
                        "description": "At most two calls will be granted.",
                    },
                    "effort": {
                        "enum": ["low", "high"],
                        "description": "Use high for complex dependencies or conflicting choices.",
                    },
                },
                ["question"],
            ),
            "consultation",
            session._consult,
        ),
        ToolSpec(
            "submit",
            "Validate and freeze the current complete plan. Future outputs need declarations, not existing files.",
            object_schema({"expected_revision": number}, ["expected_revision"]),
            "planning_edit",
            session._submit,
        ),
    ]

    if session.sources.projects:
        for name, description, params, required in (
            (
                "list_project",
                "List a project folder. Omit directory for its root.",
                {
                    "directory": string,
                    "start": number,
                    "limit": {"type": "integer", "minimum": 1, "maximum": 100},
                },
                [],
            ),
            (
                "read_project_file",
                "Read a listed relative file. start is a character offset within it. source_start is the absolute offset for execution tools.",
                {
                    "path": string,
                    "start": number,
                    "max_chars": {"type": "integer", "minimum": 1, "maximum": 24000},
                },
                ["path"],
            ),
            (
                "search_project",
                "Find a literal name or first text occurrence per file under a relative folder.",
                {
                    "query": string,
                    "directory": string,
                    "limit": {"type": "integer", "minimum": 1, "maximum": 20},
                },
                ["query"],
            ),
        ):
            specs.append(
                ToolSpec(
                    name,
                    description,
                    object_schema({"source": string, **params}, ["source", *required]),
                    "planning_read",
                    getattr(session.sources, name),
                )
            )
    if session.progressive:
        specs.append(
            ToolSpec(
                "inspect_capability",
                "Read one capability's binding, permitted tools, skills, inputs and runtime by ID.",
                object_schema({"id": string}, ["id"]),
                "planning_read",
                session._inspect_capability,
                consultant_handler=session._inspect_consult_capability,
            )
        )
    for spec in specs:
        registry.register(spec)
    registry.register(
        ToolSpec(
            "compute_plan",
            "Write code first. It must be a complete Python program that reads /input/payload.json and prints one JSON object with plan. Include design (can be {}) and expected_revision. "
            "Set submit=true to submit the resulting revision if its public checks and capability review pass.",
            object_schema(
                {
                    "code": {"type": "string", "minLength": 1},
                    "design": {"type": "object"},
                    "expected_revision": {"type": "integer", "minimum": 0},
                    "submit": {"type": "boolean"},
                },
                ("code", "design", "expected_revision"),
            ),
            "planning_edit",
            session._compute_plan,
        )
    )
    run_schema = {"type": "integer", "minimum": 1}
    reader = ToolSpec(
        "read_candidates",
        "List publicly valid candidates or retrieve one by run.",
        object_schema({"run": run_schema}, ()),
        "planning_read",
        session._read_candidates,
    )
    registry.register(reader)
    registry.register(
        ToolSpec(
            "submit_candidate",
            "Recheck and submit a retained run. Supply the current workspace revision.",
            object_schema(
                {"run": run_schema, "expected_revision": {"type": "integer", "minimum": 0}},
                ("run", "expected_revision"),
            ),
            "planning_edit",
            session._submit_candidate,
        )
    )

    return registry
