"""The selected original and observed zero rate jointly determine the conditional research check."""

from hashlib import sha256
import unittest

from autoresearch import workbench_source_protocol as protocol


class PrivateProtocolTests(unittest.TestCase):
    def run_rule(self, passage, *, percent_field="paragraph_count", selected=True, rows=757, zeros=44):
        sha = sha256(passage.encode()).hexdigest()
        locator = {"kind": "text_lines", "value": "1"}
        question = "Is § 19.01 marked Reserved? Apply the attached zero-rate protocol."
        base, rule = protocol.request(question, {"sha256": "a" * 64, "locator": locator, "selection_sha256": sha})
        self.assertEqual(base, "Is § 19.01 marked Reserved")
        audit = {"profile": {"rows": rows, "numeric_columns": [{"name": percent_field, "counts": {"zero": zeros}}]}}
        observed = {"kind": "source_observed", "selection_id": protocol.project_private_oks.SOURCE_ID,
                    "exact_text": passage, "evidence_refs": [{"source_sha256": ("a" if selected else "b") * 64, "locator": locator}]}
        return protocol.evaluate(rule, [{"id": "read-one", "observations": [observed]}], audit)

    def test_threshold_is_read_from_the_recalled_selection(self):
        for threshold, expected in [(5, True), (10, False)]:
            line = f"If the zero rate for paragraph_count exceeds {threshold}% of all rows, count zeros by recorded group."
            result = self.run_rule(line)
            self.assertEqual(result["group_check_required"], expected)
            self.assertEqual((result["source_action_id"], result["zero_count"], result["rows"]), ("read-one", 44, 757))
        self.assertFalse(self.run_rule("如果 paragraph_count 的零值数超过全部记录的 5.8%，则按原表分组统计零值。",
                                       rows=1000, zeros=58)["group_check_required"])

    def test_unsupported_or_unverified_passage_cannot_change_the_plan(self):
        passage = "If the zero rate for unrelated_field exceeds 5% of all rows, count zeros by recorded group."
        self.assertEqual(self.run_rule(passage)["status"], "unsupported")
        self.assertEqual(self.run_rule(passage, selected=False)["status"], "awaiting_source")
        self.assertEqual(protocol.request("Summarize the attached original.", None)[1], None)
