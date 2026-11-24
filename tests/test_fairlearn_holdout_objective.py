"""Bounded questions register a new comparison; broad historical requests stay open."""
from unittest import TestCase

from autoresearch import fairlearn_holdout_objective as bounded
from autoresearch import fairlearn_hmda_catalog as catalog
from autoresearch.contracts import ResearchError


EN = "On the frozen 2019 Delaware HMDA and historical Taiwan UCI credit holdouts, "
ZH = "仅比较冻结的2019年特拉华HMDA留出汇总与历史台湾UCI信用卡汇总，"
ARMS = "comparing the validation-selected arm with the unmitigated baseline, "
RATES = "did the maximum group error gap decrease in both and did female FNR also improve in both?"


class FairlearnHoldoutObjectiveTests(TestCase):
    def test_question_forms_bind_the_arms_originals_and_requested_metrics(self):
        for question, metrics in [
                (EN + ARMS + RATES, [bounded.GAP, bounded.FEMALE]),
                ("Compared with the unmitigated baseline, did the validation-selected arm reduce the largest group error gap and improve female FNR "
                 "on both the archived 2019 Delaware HMDA and historical Taiwan UCI credit holdouts?", [bounded.GAP, bounded.FEMALE]),
                ("相对未缓解基线，验证集所选方案是否降低了组间最大误差率差距，并改善了女性漏判率，只看冻结的2019年特拉华HMDA与历史台湾UCI信用卡汇总？",
                 [bounded.GAP, bounded.FEMALE]),
                (EN + ARMS + "was the equalized odds gap lower on both holdouts?", [bounded.GAP]),
                (EN + "did the selected arm lower women's false negative rate compared to the unmitigated baseline?", [bounded.FEMALE]),
                (ZH + "验证集选定的方案相对未缓解基线，两边组间最大误差率差距是否都下降？女性漏判率也都改善了吗？", [bounded.GAP, bounded.FEMALE]),
                (ZH + "相对未缓解基线，验证集所选方案是否在两份汇总中都降低了组间最大误差率差距，并同时改善了女性漏判率？", [bounded.GAP, bounded.FEMALE]),
                ("For the historical Taiwan UCI credit and frozen 2019 Delaware HMDA results, " + ARMS + "did female FNR drop in both?", [bounded.FEMALE])]:
            with self.subTest(question=question):
                self.assertEqual(bounded.objective(question)["metrics"], metrics)
                self.assertTrue(catalog.matches(question))

    def test_partial_scope_unasked_outcomes_and_unknown_comparison_do_not_complete(self):
        for question in [
                EN + RATES, EN + ARMS + "was the average group error gap smaller?",
                EN + ARMS + RATES + " Why?", EN + ARMS + RATES[:-1] + " and should this applicant get a loan?",
                ("Compared with the unmitigated baseline, did the selected arm lower female FNR on the frozen "
                 "2019 Delaware HMDA and historical Taiwan UCI credit holdouts, and in 2021?"),
                EN.replace("2019", "2020") + ARMS + RATES, EN.replace("Delaware", "California") + ARMS + RATES,
                EN.replace("Taiwan", "Indonesia") + ARMS + RATES,
                EN + ARMS + "did female FNR never improve in both?", EN + ARMS + "did male FNR fall in both?",
                ZH + "验证集选定的方案相对未缓解基线，女性漏判率下降了吗？能否判断个人信用？",
                EN + ARMS.replace("validation-selected", "threshold optimizer") + RATES]:
            with self.subTest(question=question):
                self.assertIsNone(bounded.objective(question))
        self.assertFalse(catalog.matches(ZH + "下一步请把结果外推到2020年。"))

    def test_forged_reordered_or_missing_original_cannot_supply_an_answer(self):
        goal = bounded.objective(EN + ARMS + RATES)
        self.assertIsNone(bounded.compare(goal, {}, [], {}, catalog.PRIOR_SHA))
        observed = {"kind": "source_observed", "selection_id": "uci-baseline-summary", "exact_text": "altered rate",
                    "evidence_refs": [{"source_id": "uci-credit-historical", "source_sha256": catalog.PRIOR_SHA,
                                       "selection_id": "uci-baseline-summary", "locator": {"value": "60-89"}}]}
        with self.assertRaises(ResearchError) as raised:
            bounded.compare(goal, {}, [{"observations": [observed]}], {}, catalog.PRIOR_SHA)
        self.assertEqual(raised.exception.code, "EVIDENCE_CHANGED")
        observed["evidence_refs"][0]["locator"]["value"] = "9-33"
        self.assertIsNone(bounded.compare(goal, {}, [{"observations": [observed]}], {}, catalog.PRIOR_SHA))
