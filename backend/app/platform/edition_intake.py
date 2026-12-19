"""Resolve a system scenario, preserving request and source authorization."""

import re
import unicodedata

from ..casework import editions
from . import service as s


def match(project, text, cases):
    normalized = unicodedata.normalize("NFKC", text).casefold()
    codes = set(re.findall(r"(?<![a-z0-9])([bgt][0-9]{2})(?![a-z0-9-])", normalized))
    unknown = {code.upper() for code in codes if code.upper() not in editions.catalog()}
    if unknown and re.search(r"运行|用例|场景|执行", normalized):
        s.fail("case_archived", "以下编号不在系统场景目录中：" + "、".join(sorted(unknown)), 422)
    matches = {code.upper() for code in codes if code.upper() in cases}
    matches.update(
        key
        for key, case in cases.items()
        if case.get("title") and unicodedata.normalize("NFKC", case["title"]).casefold() in normalized
    )
    if len(matches) > 1:
        s.fail("ambiguous_case", "同时指向多个用例，请选择一个当前目录中的编号或标题。", 422)
    return editions.with_sources(cases[next(iter(matches))], project) if matches else None


def sources(tx, project_id, case, *, declared=(), owner_case=None):
    refs = list(case.get("input_refs") or [])
    if not refs:
        s.fail(
            "insufficient_data",
            "系统还没有这个场景的配套资料。可在场景分析中选用任务目标并提供自己的资料。",
            422,
        )
    source_ids = set()
    for ref in refs:
        asset = tx.get("data_assets", ref)
        if not s.library.source_allowed(asset, project_id, case["id"]) or asset.get("task_case_id") not in {
            None,
            owner_case,
        }:
            s.fail("case_source_scope", "当前任务的资料权限不覆盖该用例的全部原件。", 403)
        s.usable_task_input(asset)
        if asset.get("classification") != "public" or asset.get("checksum") != case["checksums"].get(ref):
            s.fail("case_source_scope", "该用例配套原件的版本或公开授权发生了变化。", 409)
        source_ids.add(asset["source_id"])
    if declared and source_ids != set(declared):
        s.fail("case_source_scope", "指定来源与该用例登记的整套原件不一致。", 422)
    return refs


def requirement(case, refs):
    return [
        {
            "id": "edition-originals",
            "title": "用例配套公开原件",
            "description": "、".join(case["files"]),
            "required": True,
            "formats": list(dict.fromkeys(name.rsplit(".", 1)[-1].upper() for name in case["files"])),
            "fields": [],
            "status": "provided",
            "matched_asset_ids": list(refs),
            "provided_asset_ids": list(refs),
            "profiles": [],
            "validation": "执行时核对配套原件和每项证据。",
        }
    ]


def current(tx, project, row):
    case = editions.entry(tx, project, row["edition_case_id"])
    if not case or set(
        sources(tx, row["project_id"], case, declared=row["source_ids"], owner_case=row["id"])
    ) != set(row["input_refs"]):
        s.fail("case_source_scope", "用例资料清单已经变化，请重新创建任务。", 409)
    return case
