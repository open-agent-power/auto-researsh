import unittest

from autoresearch import fairlearn_hmda_adapter as adapter
from autoresearch import method_registry as methods, workbench_research_start as start
from autoresearch.contracts import ResearchError, canonical, fingerprint


class FairlearnHmdaAdapterTests(unittest.TestCase):
    def test_independent_confusion_counts_and_tradeoff(self):
        rows = [
            (0, 0, "female", [0, 0, 0]),
            (1, 1, "female", [0, 1, 1]),
            (2, 0, "male", [1, 0, 0]),
            (3, 1, "male", [1, 1, 1]),
        ]
        scores = adapter._score(rows)
        original = scores["unmitigated"]
        candidate = scores["exponentiated_gradient"]
        self.assertEqual({"tn": 1, "fp": 0, "fn": 1, "tp": 0}, original["by_group"]["female"]["counts"])
        self.assertEqual({"tn": 1, "fp": 1, "fn": 1, "tp": 1}, original["overall"]["counts"])
        self.assertEqual(1, original[adapter.EO])
        self.assertEqual(0.5, original["overall"][adapter.BA])
        self.assertEqual(0, candidate[adapter.EO])
        self.assertEqual(1, candidate["overall"][adapter.BA])
        change = adapter._contrast(scores, "exponentiated_gradient", 0.015)
        self.assertEqual(-1, change["group_rate_deltas"]["female"][adapter.FNR])
        self.assertTrue(change["lower_gap_within_tolerance"])

    def test_wrong_cohort_remains_invalid_after_rehash(self):
        packet = {"schema_version": adapter.SOURCE_SCHEMA,
                  "scope": {**adapter.SCOPE, "dataset": "UCI default of credit card clients"},
                  "origins": adapter.ORIGINS, "archive_base64": {}}
        packet["snapshot_sha256"] = fingerprint(packet)
        with self.assertRaises(ResearchError) as caught:
            adapter.load_source(canonical(packet).encode("utf-8"))
        self.assertEqual("INVALID_SOURCE", caught.exception.code)

    def test_separate_original_requires_direct_hmda_and_leaves_the_source_for_later(self):
        authorization = {"budget_ref": "fairlearn-archive", "allowed_methods": [adapter.TOOL_ID, methods.SOURCE],
                         "max_actions": 2, "max_tool_calls": 1, "max_evidence_reads": 1,
                         "require_separate_original": True}
        body = {"evidence": None, "knowledge_scope": None, "authorization": authorization}
        chosen = {"method_id": adapter.TOOL_ID}
        grant = start.authorize(body, chosen)
        resolved = start._hmda_followup(body, {}, grant)
        self.assertIsNone(resolved["evidence"])
        self.assertEqual(resolved["knowledge_scope"], {"document_id": None, "source_sha256": adapter.VALIDATION_SHA})
        self.assertEqual(grant["max_evidence_reads"], 1)
        with self.assertRaisesRegex(ResearchError, "exact fresh-project authorization fields"):
            start.validate_grant(authorization)
        with self.assertRaisesRegex(ResearchError, "authorized follow-up source read"):
            start._hmda_followup(body, {}, {**grant, "max_evidence_reads": 0})
        with self.assertRaisesRegex(ResearchError, "after the score"):
            start._hmda_followup({**body, "evidence": {}}, {}, grant)


if __name__ == "__main__":
    unittest.main()
