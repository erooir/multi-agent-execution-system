import json
import unittest

import httpx
import pytest

from backend.app import model_gateway
from backend.app.casework import editions
from backend.app.casework.edition_audit import AuditIssue, AuditResult, analysis_instructions, evaluate_audit
from backend.app.casework.edition_runtime import SourcePlan


async def test_deepseek_edition_prepare_sends_schema_with_length_guidance(monkeypatch, tmp_path):
    requests = []

    def complete(request):
        requests.append(json.loads(request.content))
        return httpx.Response(
            200,
            json={
                "id": "synthetic",
                "object": "chat.completion",
                "created": 123456,
                "model": "deepseek-v4.1-flash",
                "choices": [
                    {
                        "index": 0,
                        "finish_reason": "stop",
                        "message": {
                            "role": "assistant",
                            "content": '{"approach":"核查合成示例", "evidence_ids":["E1"]}',
                        },
                    }
                ],
                "usage": {"prompt_tokens": 20, "completion_tokens": 10, "total_tokens": 30},
            },
        )

    monkeypatch.setattr(httpx, "AsyncHTTPTransport", lambda **kwargs: httpx.MockTransport(complete))
    monkeypatch.setattr(model_gateway, "get_api_key", lambda: "synthetic-key")
    monkeypatch.setattr(model_gateway, "intranet_provider", lambda: None)
    monkeypatch.setattr(
        model_gateway, "get_settings", lambda: {"max_output_tokens": 8000, "budget_limit_cny": 300}
    )
    gateway = model_gateway.ModelGateway(model_gateway.BudgetLedger(tmp_path / "synthetic.sqlite3"))
    with model_gateway.request_scope("task", 1, True):
        result = await gateway.complete(
            "合成示例",
            purpose="edition_t08_prepare",
            system="核对示例",
            json_mode=True,
            output_schema=SourcePlan,
            max_tokens=900,
        )
    assert SourcePlan.model_validate_json(result["text"]).evidence_ids == ["E1"]
    (payload,) = requests
    system = payload["messages"][0]["content"]
    assert "approach" in system and "evidence_ids" in system and "100至150" in system
    assert payload["max_tokens"] == 900 and payload["response_format"]["type"] == "json_object"
    assert result["provider"] == "deepseek" and result["accounting_complete"]


@pytest.mark.parametrize(
    "case_id,original,field_update",
    [
        (
            "G01",
            "0fac778f0d6d72fd94971ccf2c560aa0142be911932d2092e0e7cac3a2a37dff",
            "2d85e7f1f49bd8ccc336ad52b18d0ead60a3e057aff5b5643e72fbaa83247f79",
        ),
        (
            "B01",
            "db82a70bfc66d0482660b37fb171a79c0fac2d0930e1541c4f5757db6d71240e",
            "ce411ac2e07a86dcd8811d02a6b9db688780bbffe9a11bdc853682810341d77d",
        ),
        (
            "T01",
            "44db9a9384ba3c4000795a81728c825b17f6bf49bcf454eb581cd3aeee09b964",
            "2c6ea4bf0dde65ebfafdb66643a8f4b743c0170fe5e435ea0fddecfa7788816b",
        ),
    ],
)
def test_frozen_1a369be_and_field_update_signatures(case_id, original, field_update):
    # Cases in the same family share the implementation digest.
    assert editions.implementation(case_id) == original
    assert editions.implementation(case_id, "edition-audit-v2") == field_update


class EditionAuditTests(unittest.TestCase):
    def setUp(self):
        self.criteria = {
            "deliverables": "列出每项观察的来源机构和发布物类型。",
            "scope": "仅基于冻结文件的已发表内容。",
        }
        self.evidence = [
            {
                "id": "E-A",
                "quote": "实测数值为十五件。",
                "location": {"文件": "source.pdf", "原件位置": "第2页"},
            }
        ]
        self.findings = [{"text": "实测数值为十六件。", "evidence_ids": ["E-A"]}]
        self.products = {
            "观察表": [
                {"来源机构": "甲机构", "发布物类型": "年度报告"},
                {"来源机构": "乙机构", "发布物类型": "公告"},
            ],
        }

    def evaluate(self, *issues, decision="revise"):
        assessment = AuditResult(decision=decision, summary="本次审核", issues=list(issues))
        return evaluate_audit(assessment, self.criteria, self.evidence, self.findings, self.products)

    def missing_type(self, **overrides):
        fields = {
            "kind": "missing_field",
            "issue": "发布物类型未交付",
            "location": "候选稿观察分析部分",
            "requirement_key": "deliverables",
            "requirement_quote": "列出每项观察的来源机构和发布物类型",
            "product": "观察表",
            "fields": ["发布物类型"],
            "fix": "为每行补充发布物类型",
        }
        return AuditIssue(**{**fields, **overrides})

    def test_positive_review_without_issues(self):
        evaluation = self.evaluate(decision="complete")
        self.assertTrue(evaluation.checks[0]["passed"])
        self.assertFalse(evaluation.needs_clarification)

    def test_style_and_scope_are_advice(self):
        evaluation = self.evaluate(
            AuditIssue(kind="presentation", issue="建议统一段落排版"),
            AuditIssue(kind="outside_scope", issue="未来发布文件尚无正式标题"),
        )
        self.assertTrue(evaluation.checks[0]["passed"])
        self.assertFalse(evaluation.needs_clarification)
        self.assertEqual([row["verification"] for row in evaluation.records], ["advisory", "advisory"])

    def test_existing_nonempty_field_is_verified_even_if_body_does_not_repeat_it(self):
        evaluation = self.evaluate(self.missing_type())
        self.assertTrue(evaluation.checks[0]["passed"])
        self.assertEqual(evaluation.records[0]["verification"], "verified_in_product")

    def test_any_empty_required_row_is_still_a_material_missing_field(self):
        self.products["观察表"][1]["发布物类型"] = " "
        evaluation = self.evaluate(self.missing_type(), decision="complete")
        self.assertFalse(evaluation.checks[0]["passed"])
        self.assertEqual(evaluation.records[0]["verification"], "confirmed")
        self.assertIn("为每行补充发布物类型", evaluation.checks[0]["message"])
        self.assertFalse(evaluation.needs_clarification)

    def test_grounded_factual_error_can_never_be_overruled_by_pass_label(self):
        evaluation = self.evaluate(
            AuditIssue(
                kind="factual_error",
                issue="数量有误",
                location="候选稿首段",
                candidate_quote="实测数值为十六件",
                evidence_id="E-A",
                evidence_quote="实测数值为十五件",
                fix="改为十五件",
            ),
            decision="complete",
        )
        self.assertFalse(evaluation.checks[0]["passed"])
        self.assertEqual(evaluation.records[0]["verification"], "confirmed")
        self.assertIn("改为十五件", evaluation.checks[0]["message"])

    def test_evidence_number_with_invented_quote_is_not_confirmation(self):
        evaluation = self.evaluate(
            AuditIssue(
                kind="factual_error",
                issue="原文不是这样的",
                location="候选稿首段",
                candidate_quote="实测数值为十六件",
                evidence_id="E-A",
                evidence_quote="实测数值为十二件",
                fix="改为十二件",
            )
        )
        self.assertFalse(evaluation.checks[0]["passed"])
        self.assertTrue(evaluation.needs_clarification)
        self.assertEqual(evaluation.records[0]["verification"], "uncorroborated")

    def test_ungrounded_complaint_does_not_erase_a_confirmed_blocker(self):
        self.products["观察表"][1]["发布物类型"] = None
        evaluation = self.evaluate(
            self.missing_type(), AuditIssue(kind="factual_error", issue="其他事实可能有误")
        )
        self.assertFalse(evaluation.checks[0]["passed"])
        self.assertFalse(evaluation.needs_clarification)
        self.assertEqual([row["verification"] for row in evaluation.records], ["confirmed", "uncorroborated"])

    def test_scope_cannot_be_manufactured_from_arbitrary_wording(self):
        evaluation = self.evaluate(self.missing_type(requirement_quote="所有材料必须已在上周发布"))
        self.assertFalse(evaluation.checks[0]["passed"])
        self.assertTrue(evaluation.needs_clarification)

    def test_indeterminate_with_a_style_note_never_equals_positive_review(self):
        evaluation = self.evaluate(
            AuditIssue(kind="presentation", issue="建议统一排版"),
            decision="indeterminate",
        )
        self.assertTrue(evaluation.needs_clarification)
        self.assertFalse(evaluation.checks[0]["passed"])

    def test_t08_observation_prompt_links_to_frozen_materials(self):
        text = analysis_instructions("T08")
        for detail in ("来源机构", "发布物类型", "原件编号", "待观察"):
            self.assertIn(detail, text)


if __name__ == "__main__":
    unittest.main()
