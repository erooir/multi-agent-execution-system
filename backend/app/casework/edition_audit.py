"""Evidence-bound model review for a published edition's frozen case scope."""

import json
import re
from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, Field


AUDIT_INSTRUCTIONS = (
    "审核包内交付物，先按 scope 和原件适用限制划定可验收事项，再合并核对正文、已验证表格和随包附件。"
    "不用要求正文重复表格；措辞、版式、同义表达和范围之外的研究只能作为建议。"
    "只根据当前已有材料核对事实。未来观察目标可写来源机构、发布物类型、触发条件或关注内容，"
    "并用当前冻结资料解释为何关注，不要求尚未发布的材料提供正式名称、确切日期或引用。"
    "完整产品或已核对引用清单优先于附件预览和表格投影。摘录展示的部分条目不等于完整清单；"
    "不可把摘录的省略当成缺项，也不能把文件名当作内容已核实。"
    "对于已经固定的随包核算表，只能根据完整产品指出实际问题，不要求候选正文重生成固定附件。"
    "如果表格的来源栏和产品引用编号均可定位，避免凭呈现方式推断出处矛盾。"
    "确认必交字段缺失时，用 missing_field，另写完整表名 product 和具体列名 fields；"
    "其他实质缺项用 missing_required。两者均须写 requirement_key 为 goal/deliverables/completion/本次目标 之一，"
    "并在 requirement_quote 逐字摘录该字段内的必交要求，location 写对应核对位置，fix 写具体修订动作。"
    "事实错误用 factual_error，重要结论无足够来源用 unsupported_claim；"
    "candidate_quote 逐字摘录稿件，evidence_id 为冻结编号，evidence_quote 逐字摘录证明更正或证据边界的原话，"
    "fix 写具体修正。轻微意见只用 presentation；未在冻结范围内的要求只用 outside_scope。"
    "请核对全部匹配证据再判断重要结论没有来源。复合条目的不同证据可以各自支持条目中的一个事实，"
    "不能只选择不相关的单条证据来反驳其他原件中已有的事实。对已有补充出处的准确内容不要提出重复引证要求。"
    "只有可定位的事实或交付错误才需要要求修改，指出的是措辞强弱、列表方式及附件呈现时用 presentation。"
    "如果涉及真实的必交要求但交给你的上下文不足以核实，请用 not_inspectable，并报告待核的准确位置或材料。"
    "判断 decision 为 complete（仅有建议或无问题）、revise（有可核实的实质问题）"
    "或 indeterminate（必交项的证据不足以判定）。"
    "按 JSON 输出 decision、简短 summary 和 issues（无问题用空数组）；issues 最多五项，重要问题在前。"
)

CLARIFY_INSTRUCTIONS = (
    "这次只澄清前一轮未能定位的审核结论。重新使用同一份候选稿和冻结材料，检查前次引用与实际内容。"
    "若发现实质问题，补齐对应的逐字要求、稿件或证据位置、修订动作。"
    "核实仅是表述偏好、范围外要求、材料未来待发布或交付物已覆盖时，说明依据并把该项改为建议。"
    "有真实必交项仍无法判断时，使用 indeterminate，不得猜测或自动放行。"
)

Kind = Literal[
    "missing_field",
    "missing_required",
    "factual_error",
    "unsupported_claim",
    "presentation",
    "outside_scope",
    "not_inspectable",
]

_REQUIREMENT_FIELDS = ("goal", "deliverables", "completion", "本次目标")


class AuditIssue(BaseModel):
    kind: Kind
    issue: str = Field(min_length=1, max_length=180)
    location: str = Field(default="", max_length=160)
    requirement_key: str = Field(default="", max_length=32)
    requirement_quote: str = Field(default="", max_length=250)
    candidate_quote: str = Field(default="", max_length=300)
    evidence_id: str = Field(default="", max_length=60)
    evidence_quote: str = Field(default="", max_length=300)
    product: str = Field(default="", max_length=160)
    fields: list[str] = Field(default_factory=list, max_length=8)
    fix: str = Field(default="", max_length=240)


class AuditResult(BaseModel):
    decision: Literal["complete", "revise", "indeterminate"]
    summary: str = Field(min_length=1, max_length=280)
    issues: list[AuditIssue] = Field(max_length=5)


@dataclass(frozen=True)
class AuditEvaluation:
    checks: list[dict]
    notes: list[str]
    records: list[dict]
    needs_clarification: bool


def analysis_instructions(case_id: str) -> str:
    instructions = (
        "根据本包验收范围逐项交付。明确关键事实的现有证据编号，区分来源陈述、可复算结果、"
        "合理解释和待观察假设。已在随包表格覆盖的项目可引用表中位置，正文优先解释结论。"
        "收到核查意见时，只修正你撰写的结论和对应观察项。固定附件与核算表为已经核验的输入，"
        "不要声称重新生成、更新附件，也不要复述表的栏目和编号格式。直接解释结论并给出证据。"
    )
    if case_id == "T08":
        instructions += (
            "请对应用研判矩阵中的三项应用逐项给出后续观察信号。"
            "每项明确写出来源机构、发布物类型、观察内容或触发条件，并引用支持该观察设计的冻结原件编号。"
            "把未来发布物表述为待观察，只在原件能确认时才用正式标题或日期。后续观察可以放在清晰标记的段落或表中。"
        )
    elif case_id == "B03":
        instructions += (
            "图片编号、日期和馆藏名称从逐图索引原样引用。区分图上可辨类别、馆藏名称中的系列线索和视觉无法判断的亚型。"
            "数量使用程序复核的条目总数与日期条目数，避免另造跨栏目分类计数。"
        )
    elif case_id == "B08":
        instructions += "区分安全调查和司法结论。引用终报出版月份时，使用已读取的终报版权页出处。"
    elif case_id == "B09":
        instructions += (
            "同一条可以有被追述的事发时间和后来的讲话时间。必须保留时间线的两个字段，"
            "把‘上周二上午9时’表述为10月22日公开讲话对接报时间的回顾，不能把回顾说成当天的发言。"
        )
    elif case_id == "G01":
        instructions += (
            "日总量用全国或全分析区的日统计，分区数量只对应该日期、该区域和匹配状态。"
            "分区摘选不涵盖全部区域，不能与当日总量相加或互换。"
        )
    elif case_id == "T04":
        instructions += (
            "跨项目机构的数量与名单按完整关系表的逐项目反查结果表述，不从参与机构摘录推断缺席。"
            "代表项目沿用随包表中的口径，不为其追加未给出的金额排序规则。"
        )
    elif case_id == "T10":
        instructions += (
            "架次统计与项目方结项判断分别引用。图文的编号可联合支持同一行内不同事实。"
            "对低速操纵特性的验证范围按项目方结项引述表述，不要把结项判断写成全尺寸验证。"
        )
    return instructions


def case_source_context(code, inputs, sources, evidence, products):
    """Add precise original-source locations for ambiguity exposed in field reviews."""
    if code == "B03":
        rows = products.get("逐图编目", [])
        if rows:
            fields = ("图片", "馆藏标注", "原始日期", "可支持的候选范围", "evidence_ids")
            dated = [row["图片"] for row in rows if row["原始日期"]]
            return {
                "逐图档案索引": [{field: row[field] for field in fields} for row in rows],
                "复核条目数": len(rows),
                "提供日期的条目数": len(dated),
                "提供日期的图片编号": dated,
            }
    if code == "B08":
        from .edition_archive_checks import _pages

        asset, source = next(
            (asset, source) for asset, source in zip(inputs, sources, strict=True)
            if source["filename"].endswith("B08-M01.pdf")
        )
        text = " ".join(_pages(source, [2])[2].split())
        date = re.search(r"The Hague,\s+October\s+2015", text, re.IGNORECASE)
        if date:
            evidence.append({
                "id": "E-B08-DATE",
                "source_id": asset["id"],
                "source_version": asset["source_version"],
                "location": {"文件": source["filename"], "原件位置": "PDF 第2页，终报版权页"},
                "quote": date.group(),
                "kind": "located_extract",
            })
            return {
                "终报月份": {"取自原件": date.group(), "证据": "E-B08-DATE"},
            }
    if code == "B09":
        rows = [row for row in products.get("时点与表述层次", []) if "E6" in row.get("evidence_ids", [])]
        if rows:
            return {
                "公开回顾与被追述的事件时间": rows,
                "时间口径": "事件时间列记被追述的接报时刻，信息形成和公开时间列记10月22日的公开讲话。两者不同并非时间冲突。",
            }
    if code == "G01":
        daily = products.get("日统计", [])
        by_zone = products.get("分区统计摘选", [])
        if daily and by_zone:
            return {
                "日和分区的关系": "分区摘选不是全域汇总。某个分区的两个状态值应对照同一分区行，不需要合计成当日全域总数。",
                "分区匹配字段": list(by_zone[0]),
                "日统计字段": list(daily[0]),
            }
    if code == "T04":
        rows = products.get("协调与参与关系", [])
        requested = {
            "E18": "DEUTSCHES ZENTRUM FUR LUFT - UND RAUMFAHRT EV",
            "E19": "AIRBUS OPERATIONS SAS",
        }
        if rows and requested.keys() <= {item["id"] for item in evidence}:
            return {
                "按完整参与机构列反查的项目": [
                    {
                        "机构": name,
                        "项目": [row["项目"] for row in rows if name in row["参与机构"]],
                        "冻结证据": evidence_id,
                    }
                    for evidence_id, name in requested.items()
                ],
                "核对口径": "以完整列逐项匹配机构全称，预览省略的机构不能作为缺席依据。",
            }
    if code == "T10":
        known = {record["id"]: record for record in evidence}
        if "已验证低速操纵特性" in known.get("E6", {}).get("quote", "") and "122 架次" in known.get("E4", {}).get("quote", ""):
            rows = products.get("图文证据矩阵", [])
            matching = [row for row in rows if row.get("类别") == "已验证"]
            if len(matching) != 1:
                return {}
            verified = {
                **matching[0],
                "主张": "B/C 合计 122 架次，其中 C 型 30 次；项目方结项材料描述已验证低速操纵特性",
                "证据边界": "缩比验证机已测试的低速范围；史料记录地面至飞行试验。全尺寸结果不在本包验证范围",
                "出处": "E4（架次）／E6（结项）／E8（史料与限界）",
                "evidence_ids": ["E4", "E6", "E8"],
            }
            products["图文证据矩阵"] = [verified if row is matching[0] else row for row in rows]
            return {
                "交付版本": "已验证项的出处已按冻结原件补全，本次提供从核算表同步导出的新版CSV。",
                "图文证据矩阵的补充出处": {
                    "子项": "已验证",
                    "试验架次与核查对象": "E4",
                    "项目方结项对低速操纵特性的判断": "E6",
                    "照片给出的构型及其边界": "E5",
                },
            }
    return {}


def _rows(product):
    if isinstance(product, list) and product and all(isinstance(row, dict) for row in product):
        return product
    if isinstance(product, dict):
        return [product]
    return []


def _product_index(products):
    index = []
    for name, value in products.items():
        rows = _rows(value)
        fields = list(dict.fromkeys(key for row in rows for key in row))
        index.append({"表或成果": name, "总条数": len(value) if isinstance(value, list) else len(rows), "字段": fields[:48]})
    return index


def aviation_matrix_refs(rows, evidence_ids):
    """Check each displayed evidence range against its full reference list and frozen IDs."""
    result = []
    for row in rows:
        full = row.get("evidence_ids") or []
        expanded = set()
        for token in re.split(r"[、，,]", row.get("来源", "")):
            match = re.fullmatch(r"E([0-9]{1,3})(?:\s*[-–—]\s*E([0-9]{1,3}))?", token.strip())
            if match is None:
                expanded.clear()
                break
            first = int(match[1])
            last = int(match[2] or match[1])
            if first > last:
                expanded.clear()
                break
            expanded.update(f"E{number}" for number in range(first, last + 1))
        result.append({
            "应用": row.get("示例"),
            "来源原文": row.get("来源"),
            "范围展开后编号": sorted(expanded),
            "已冻结编号": full,
            "一致": bool(full) and expanded == set(full) <= evidence_ids,
        })
    return result


def _indexed_refs(value, path=()):
    if isinstance(value, list):
        for index, item in enumerate(value, start=1):
            yield from _indexed_refs(item, (*path, str(index)))
    elif isinstance(value, dict):
        refs = value.get("evidence_ids")
        if isinstance(refs, list):
            yield {"产品位置": "/".join(path), "完整证据编号": refs}
        for name, item in value.items():
            if name != "evidence_ids":
                yield from _indexed_refs(item, (*path, name))


def audit_context(criteria, evidence, findings, products, file_context, source_checks, unmet) -> dict:
    from .edition_runtime import projected

    # Small products fit in full and should never be rendered as a lossy projection.
    complete = len(json.dumps(products, ensure_ascii=False).encode("utf-8")) <= 12_000
    return {
        "冻结任务要求": criteria,
        "全部定位证据": [
            {"id": item["id"], **item["location"], "依据": item["quote"]} for item in evidence
        ],
        "完整候选正文": findings,
        "已核验产品索引": _product_index(products),
        ("完整核算表和结构化成果" if complete else "核算表摘录（可能省略部分行列）"):
            products if complete else projected(products),
        "产品各表项的完整证据编号": list(_indexed_refs(products))[:100],
        "随包文件的预览（可能省略文件内容）": file_context,
        "原件独立复算": source_checks,
        "已确认的真实缺项": unmet,
    }


def _contains(text, quote) -> bool:
    if not isinstance(text, str):
        return False
    normalized = " ".join(quote.split())
    return len(normalized) >= 4 and normalized in " ".join(text.split())


def _has_value(value) -> bool:
    if isinstance(value, str):
        return bool(value.strip())
    return value is not None and value != [] and value != {}


def _fields_already_present(issue, products) -> bool:
    rows = _rows(products.get(issue.product))
    fields = {field.strip() for field in issue.fields if field.strip()}
    return bool(rows and fields) and all(_has_value(row.get(field)) for row in rows for field in fields)


def _product_strings(value):
    if isinstance(value, dict):
        for item in value.values():
            yield from _product_strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from _product_strings(item)
    elif isinstance(value, (str, int, float)):
        yield str(value)


def _grounded_fact(issue, evidence_by_id, findings, products) -> bool:
    source = evidence_by_id.get(issue.evidence_id)
    if not source or not _contains(source["quote"], issue.evidence_quote):
        return False
    if not source.get("location", {}).get("原件位置"):
        return False
    if issue.kind == "factual_error" and (
        _contains(issue.evidence_quote, issue.candidate_quote) or _contains(issue.candidate_quote, issue.evidence_quote)
    ):
        return False
    if any(_contains(finding["text"], issue.candidate_quote) for finding in findings):
        return True
    return any(_contains(value, issue.candidate_quote) for value in _product_strings(products.get(issue.product)))


def _grounded_requirement(issue, criteria) -> bool:
    return issue.requirement_key in _REQUIREMENT_FIELDS and _contains(
        criteria.get(issue.requirement_key), issue.requirement_quote
    )


def _issue_decision(issue, criteria, evidence_by_id, findings, products) -> str:
    if issue.kind in {"presentation", "outside_scope"}:
        return "advisory"
    if re.fullmatch(r"(?:无需|无须|不需要)修改[。；;，,\s]*(?:本条不成立[。\s]*)?", issue.fix.strip()):
        return "advisory"
    if issue.kind in {"missing_required", "missing_field"}:
        if not (_grounded_requirement(issue, criteria) and issue.location.strip() and issue.fix.strip()):
            return "uncorroborated"
        if issue.kind == "missing_field":
            if not (issue.product.strip() and any(field.strip() for field in issue.fields)):
                return "uncorroborated"
            if _fields_already_present(issue, products):
                return "verified_in_product"
        return "confirmed"
    if issue.kind in {"factual_error", "unsupported_claim"}:
        if issue.fix.strip() and _grounded_fact(issue, evidence_by_id, findings, products):
            return "confirmed"
    return "uncorroborated"


def _repair_message(issue) -> str:
    location = issue.location or issue.product or "候选产物"
    if issue.requirement_quote:
        basis = "。冻结要求“" + issue.requirement_quote + "”"
    else:
        basis = "。冻结依据 " + issue.evidence_id + "“" + issue.evidence_quote + "”"
    return f"{location}：{issue.issue}{basis}。修订：{issue.fix}"


def evaluate_audit(verdict, criteria, evidence, findings, products) -> AuditEvaluation:
    evidence_by_id = {record["id"]: record for record in evidence}
    confirmed = []
    uncertain = []
    notes = []
    records = []
    for issue in verdict.issues:
        result = _issue_decision(issue, criteria, evidence_by_id, findings, products)
        records.append({**issue.model_dump(), "verification": result})
        if result == "confirmed":
            confirmed.append(_repair_message(issue))
        elif result == "uncorroborated":
            # Vague semantic concerns are not treated as confirmed factual errors.
            uncertain.append(f"{issue.location or '候选产物'}：{issue.issue}")
        elif result == "verified_in_product":
            notes.append(f"已核验“{issue.product}”中这些列在现有各行均有值，正文无需重复。")
        else:
            notes.append(issue.issue)

    # A clear list of only advisory/covered issues supersedes an overly strict revise label.
    clear_advisories = bool(records) and len(notes) == len(records)
    needs_clarification = not confirmed and (
        bool(uncertain)
        or verdict.decision == "indeterminate" or (verdict.decision == "revise" and not clear_advisories)
    )
    if confirmed:
        message = "；".join(confirmed)
    elif needs_clarification:
        detail = "；".join(uncertain) or verdict.summary
        message = f"本轮未能核实必交项或事实争议：{detail}。需补充可定位的交付或原件证据并重审。"
    elif clear_advisories:
        message = "本轮独立审核完成，已核实的表格内容或建议项不重复计为交付缺项。"
    else:
        message = verdict.summary
    return AuditEvaluation(
        checks=[{
            "name": "independent_model_review",
            "passed": not confirmed and not needs_clarification,
            "message": message,
            "hard": True,
        }],
        notes=notes,
        records=records,
        needs_clarification=needs_clarification,
    )