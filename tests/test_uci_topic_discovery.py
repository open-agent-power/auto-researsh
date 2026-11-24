import unittest
from types import SimpleNamespace

from unittest.mock import patch

from autoresearch import method_registry as registry, uci_topic_discovery as uci, workbench_study_plan as study


class UCITopicDiscoveryTests(unittest.TestCase):
    def test_infer_linear_sample_method_from_two_publisher_terms(self):
        columns = ["glazing_area", "cooling_load", "peak_load"]
        for question in (
            "How strong is the linear association between Glazing Area and Cooling Load in a public dataset?",
            "在公开数据集中，玻璃面积与制冷负荷的线性关联有多强？",
        ):
            with self.subTest(question=question):
                expected = {"method_id": "data.numeric-association", "statistic": "pearson_r",
                            "basis": "sample_linear_association", "terms": ["Glazing Area", "Cooling Load"]}
                self.assertEqual(uci.select_linear_method(question), expected)
                self.assertEqual(uci.question_pair(question, columns), columns[:2])
                self.assertIsNone(uci.question_pair(question, columns[1:]))

    def test_bilingual_publisher_terms_select_the_same_continuous_pair(self):
        cases = (
            ("公开数据里，墙面积与制冷负荷的线性关系有多强？", "Wall Area", "Cooling Load"),
            ("在公开数据的样本中，墙面积与制冷负荷的样本线性关联有多强？", "Wall Area", "Cooling Load"),
            ("In public data, how strong is the sample linear association between wall area and cooling load?", "Wall Area", "Cooling Load"),
            ("在公开数据中，屋顶面积与采暖负荷的线性关联有多强？", "Roof Area", "Heating Load"),
            ("建筑整体高度与供暖负荷的线性相关性是多少？", "Overall Height", "Heating Load"),
        )
        for question, predictor, target in cases:
            with self.subTest(question=question):
                columns = [predictor, target]
                candidate = SimpleNamespace(variables=(
                    uci.Variable("feature", predictor, "Feature", "Continuous", ""),
                    uci.Variable("target", target, "Target", "Continuous", ""),
                    uci.Variable("category", "Orientation", "Feature", "Integer", ""),
                ))
                self.assertEqual(uci.question_pair(question, columns), columns)
                self.assertEqual(tuple(col.name for col in uci._named_pair(candidate, question)), ("feature", "target"))
                encoded = f"How strong is the linear relationship between Orientation and {target}?"
                self.assertIsNone(uci._named_pair(candidate, encoded))

    def test_causal_nonlinear_and_multiple_objectives_are_not_linear_intents(self):
        for question in (
            "Does Glazing Area cause Cooling Load?",
            "How strong is the nonlinear association between Glazing Area and Cooling Load?",
            "How strong is the linear association between Glazing Area and Cooling Load and Peak Load?",
            "How strong is the linear association between Glazing Area and Glazing Area?",
            "玻璃面积与制冷负荷的非线性关系有多强？",
            "玻璃面积与制冷负荷及峰值负荷的线性关联有多强？请解释原因。",
        ):
            with self.subTest(question=question):
                self.assertFalse(uci.supports_question(question))

    def test_preserve_requested_pearson(self):
        question = "What is the Pearson r between Glazing Area and Cooling Load?"
        self.assertTrue(uci.supports_question(question))
        self.assertIsNone(uci.select_linear_method(question))
        with_scope = "In public data, what is the Pearson correlation between wall area and cooling load?"
        self.assertTrue(uci.supports_question(with_scope))
        self.assertEqual(uci.question_pair(with_scope, ["Wall Area", "Cooling Load"]), ["Wall Area", "Cooling Load"])

    def test_chinese_dataset_locative_does_not_request_grouping(self):
        question = "在公开数据集中，玻璃面积与制冷负荷的线性关联有多强？"
        body = {"question": question, "mode": "adaptive", "evidence": None, "knowledge_scope": None, "source_receipt_sha256s": []}
        state = {"source_snapshot_sha256": "a" * 64, "source_scope": {
            "numeric_columns": ["glazing_area", "cooling_load"], "target_column": "cooling_load"}}
        library = {"schema_version": uci.SCHEMA, "method_selection": uci.select_linear_method(question), "source": {}}
        with patch.object(study.registry, "primary_id", return_value=study.tabular.TOOL_ID), \
                patch.object(study.project_design, "current", return_value=None):
            plan = study.create(body, state, library)
        self.assertFalse(plan["group_requested"])
        self.assertEqual(plan["checks"], [study.tabular.TOOL_ID, registry.NUMERIC, registry.SOURCE])

    def test_confirmed_private_selection_is_bound_to_uci_continuation_plan(self):
        question = "How strong is the linear association between Glazing Area and Cooling Load?"
        body = {"question": question, "mode": "adaptive", "evidence": None, "knowledge_scope": None, "source_receipt_sha256s": []}
        state = {"source_snapshot_sha256": "a" * 64, "source_scope": {
            "numeric_columns": ["glazing_area", "cooling_load"], "target_column": "cooling_load"}}
        library = {"schema_version": uci.SCHEMA, "method_selection": uci.select_linear_method(question), "source": {}}
        selected = {"sha256": "b" * 64, "locator": {"kind": "text_lines", "value": "1"}, "selection_sha256": "c" * 64}
        with patch.object(study.registry, "primary_id", return_value=study.tabular.TOOL_ID), \
                patch.object(study.project_design, "current", return_value=None):
            plan = study.create(body, state, library, {**selected, "file_name": "methods.md", "bytes": 200})
        self.assertEqual(plan["uci_private_passage"], selected)
        self.assertTrue(plan["uci_public_originals"])
