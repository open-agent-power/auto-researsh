import unittest

from autoresearch import fairlearn_hmda_adapter as adapter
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


if __name__ == "__main__":
    unittest.main()
