import unittest

from autoresearch import private_zero_objective as objective, workbench_observed_record as observed
from autoresearch.workbench_research_start import validate_grant
from autoresearch.contracts import ResearchError


class ObservedGroupRecordTests(unittest.TestCase):
    def test_question_is_a_distinct_conditional_goal(self):
        for question in (
            "If the zero rate of defects exceeds the threshold in the attached protocol, find the lot with the most zeros and read its instrument record.",
            "若 defects 的零值比例超过附件阈值，找出零值最多的 lot 并核对其原始仪器记录。",
        ):
            self.assertTrue(objective.followup(question))
            self.assertEqual(objective.terms(question), {"field": "defects", "group": "lot"})
            self.assertIsNone(objective.terms(question + " Explain the cause."))

    def test_record_coordinate_is_case_sensitive_and_not_a_narrative_mention(self):
        self.assertTrue(observed._anchor("Instrument record. Lot: NORTH-07. Calibrated at 09:12.", "lot", "NORTH-07"))
        self.assertTrue(observed._anchor("Instrument record for lot NORTH-07. Cleaned.", "lot", "NORTH-07"))
        self.assertTrue(observed._anchor("仪器记录\n批次：甲楼\n更换了传感器。", "批次", "甲楼"))
        for document in ("Instrument record. Lot: NORTH-070.", "Instrument record. Lot: north-07.",
                         "Instrument record. Lot: NORTH-07.2.", "Instrument record. Lot: SOUTH-11. Mentioned lot NORTH-07.",
                         "Instrument record. Lot: NORTH-07. Lot: SOUTH-11.", "Operator note. Lot: NORTH-07.",
                         "No instrument record. Lot: NORTH-07.", "Instrument record missing. Lot: NORTH-07."):
            with self.subTest(document=document):
                self.assertFalse(observed._anchor(document, "lot", "NORTH-07"))

    def test_matching_record_must_be_natively_recalled_and_unique_in_entire_corpus(self):
        path = "raw/doc-A.md"
        candidates = {path: (b"Instrument record. Lot: Z19. Checked.", {})}
        hit = {"uri": "oks://" + path, "rank": 2}
        self.assertEqual(observed._resolve({"hits": []}, candidates, "lot", "Z19")["code"], "PRIVATE_RECORD_NOT_FOUND")
        self.assertEqual(observed._resolve({"hits": [hit]}, candidates, "lot", "Z19")["selected"]["rank"], 2)
        candidates["raw/doc-B.md"] = (b"Instrument log. Lot: Z19. Adjustment.", {})
        self.assertEqual(observed._resolve({"hits": [hit]}, candidates, "lot", "Z19")["code"], "PRIVATE_RECORD_AMBIGUOUS")

    def test_extra_lookup_is_limited_and_absent_by_default(self):
        grant = {"budget_ref": "local:test", "max_actions": 4, "max_tool_calls": 2, "max_evidence_reads": 2,
                 "allowed_methods": ["data.tabular-quality-audit"]}
        validate_grant(grant)
        for value in (2, -1, True, "1"):
            with self.subTest(value=value), self.assertRaises(ResearchError):
                validate_grant({**grant, "max_private_followup_lookups": value})
