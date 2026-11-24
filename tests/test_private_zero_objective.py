import unittest

from autoresearch import private_zero_objective as goal
from autoresearch import workbench_source_protocol as protocol
from autoresearch.project_private_csv_oks import _requested, RECIPE_ID


class PrivateZeroObjectiveTests(unittest.TestCase):
    english = "In this table, does the zero rate of defects exceed the threshold in the attached protocol? If so, count zeros by lot."
    chinese = "这份表中，defects 的零值比例是否超过附件阈值？若超过，按 lot 分组统计零值。"

    def test_exact_two_part_question_binds_only_named_table_fields(self):
        for question in (self.english, self.chinese):
            with self.subTest(question=question):
                self.assertEqual(goal.fields(question, ["defects", "lot"]), {"field": "defects", "group": "lot"})
                self.assertEqual(goal.fields(question, ["defects", "location"])["group"], None)
                self.assertEqual(protocol.request(question, None)[1], {"kind": "zero_share_threshold_by_group", "source": None})
        self.assertIsNone(goal.fields(self.english + " Explain production quality.", ["defects", "lot"]))
        self.assertIsNone(goal.terms(self.english.split("?")[0] + "?"))
        self.assertEqual(goal.fields(self.english.replace("defects", "row count"), ["row_count", "Row Count", "lot"])["field"], None)

    def test_scientific_terms_in_column_names_do_not_authorize_a_model(self):
        for technical_name in ("training", "pearson", "correlation"):
            self.assertEqual(_requested(self.english.replace("defects", technical_name), {}), RECIPE_ID)

    def test_answer_rejects_wrong_csv_and_preserves_exact_equality_without_grouping(self):
        state = {"source_scope": {"source_sha256": "csv", "numeric_columns": ["defects"], "group_columns": ["lot"]}}
        contract = {"csv_sha256": "csv", "group_column": "lot", "field": "defects"}
        rule = {"status": "evaluated", "field": "defects", "rows": 16, "zero_count": 1,
                "threshold_percent": 6.25, "group_check_required": False, "source_sha256": "method",
                "source_action_id": "read", "locator": {"kind": "text_lines", "value": "3"}}
        audit = {"profile": {"rows": 16, "numeric_columns": [{"name": "defects", "counts": {"zero": 1}}]},
                 "evidence_refs": [{"source_sha256": "csv"}]}
        self.assertFalse(goal.answer(contract, rule, state, audit, {"id": "audit"}, None)["exceeds"])
        crossed = {**rule, "threshold_percent": 5.0, "group_check_required": True}
        plan = {**contract, "conditional_group_method": "data.grouped-quality-profile"}
        self.assertIsNone(goal.answer(plan, crossed, state, audit, {"id": "audit"}, None))
        partial = goal.answer(plan, crossed, state, audit, {"id": "audit"}, None, partial=True)
        self.assertEqual(partial["pending_method"], plan["conditional_group_method"])
        self.assertTrue(partial["exceeds"])
        self.assertFalse(partial["grouped"])
        absent = {"source_scope": {**state["source_scope"], "group_columns": []}}
        self.assertFalse(goal.answer(contract, rule, absent, audit, {"id": "audit"}, None)["group_column_present"])
        self.assertIsNone(goal.answer({**contract, "csv_sha256": "another"}, rule, state, audit, {"id": "audit"}, None))
        self.assertIsNone(goal.answer(contract, {**rule, "field": "temperature"}, state, audit, {"id": "audit"}, None))
