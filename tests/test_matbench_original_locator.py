"""Check the default choice and ambiguity controls against pinned local originals."""

import json
import os
from pathlib import Path
import unittest

from autoresearch.contracts import ResearchError, canonical, fingerprint
from autoresearch import matbench_original_locator as locator
from autoresearch.matbench_original_locator import MISSING_STAGE, locate


class MatbenchOriginalLocatorTests(unittest.TestCase):
    def test_rejects_non_artifact(self):
        with self.assertRaisesRegex(ResearchError, "artifact envelope"):
            locate(b"{}", b"", b"")

    def test_directional_extremum_requires_a_unique_error_with_the_requested_sign(self):
        positive = {"published_prediction_mpa": 12, "yield_strength_mpa": 10}
        neutral = {"published_prediction_mpa": 10, "yield_strength_mpa": 10}
        negative = {"published_prediction_mpa": 6, "yield_strength_mpa": 10}
        rows = {"a": positive, "b": neutral, "c": negative}
        self.assertIs(locator._selected_row(rows, negative, locator.OVERPREDICTION), positive)
        self.assertIs(locator._selected_row(rows, negative, locator.UNDERPREDICTION), negative)
        with self.assertRaisesRegex(ResearchError, "no error in the requested direction"):
            locator._selected_row({"a": positive, "b": neutral}, positive, locator.UNDERPREDICTION)
        with self.assertRaisesRegex(ResearchError, "Multiple rows"):
            locator._selected_row({"a": negative, "b": dict(negative)}, negative, locator.UNDERPREDICTION)


@unittest.skipUnless(os.environ.get("MATBENCH_ORIGINAL_LOCATOR_INPUTS"), "the original archives and native score are local")
class SavedMatbenchOriginalLocatorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        root = Path(os.environ["MATBENCH_ORIGINAL_LOCATOR_INPUTS"])
        cls.artifact = (root / "score-artifact.json").read_bytes()
        cls.original = (root / "steeldata_final-autopif_new.json").read_bytes()
        cls.companion = (root / "steel_strength.json.gz").read_bytes()

    def locate(self, **kwargs):
        return locate(self.artifact, self.original, self.companion, **kwargs)

    def test_saved_maximum_error_selects_exact_record_and_preserves_unknown_stage(self):
        result = self.locate()
        self.assertEqual(result["selection_basis"], "maximum_held_out_absolute_error")
        self.assertEqual(result["row_id"], "mb-steels-101")
        self.assertEqual(result["status"], "selection_ready")
        match, = result["candidates"]
        self.assertEqual(match["json_pointer"], "/542")
        self.assertEqual(match["locator"], {"kind": "text_lines", "value": "51047-51141"})
        self.assertEqual(match["yield_strength"]["scalars"], "1233.3")
        temperature, = match["temperature_conditions"]
        self.assertEqual((temperature["value"], temperature["unit"], temperature["stage"]), ("816", "°C", None))
        self.assertEqual(result["selection"]["locator"], match["locator"])
        self.assertIn(MISSING_STAGE, result["remaining_questions"])
        self.assertFalse(result["scientific_validation"])

    def test_diagnostic_control_has_different_real_original_and_temperature(self):
        result = self.locate(diagnostic_row="mb-steels-050")
        self.assertEqual(result["largest_error_row_id"], "mb-steels-101")
        self.assertEqual(result["selection_basis"], "diagnostic_held_out_row")
        match, = result["candidates"]
        self.assertEqual(match["json_pointer"], "/561")
        self.assertEqual(match["yield_strength"]["scalars"], "1288.4")
        self.assertEqual(match["temperature_conditions"][0]["value"], "982")

    def test_both_directional_extrema_follow_saved_predictions(self):
        high = self.locate(error_basis=locator.OVERPREDICTION)
        low = self.locate(error_basis=locator.UNDERPREDICTION)
        self.assertEqual((high["selection_basis"], low["selection_basis"]), (locator.OVERPREDICTION, locator.UNDERPREDICTION))
        self.assertEqual(high["row_id"], high["largest_error_row_id"])
        self.assertNotEqual(low["row_id"], high["row_id"])
        self.assertGreater(locator.signed_error(high["row"]), 0)
        self.assertLess(locator.signed_error(low["row"]), 0)
        self.assertNotEqual(low["selection"]["locator"], high["selection"]["locator"])

    def test_optional_fold_filters_the_verified_predictions_before_ranking(self):
        result = self.locate(error_basis=locator.UNDERPREDICTION, held_out_fold="fold_3")
        _, saved = locator._score_result(self.artifact)
        expected = min((row for row in saved["held_out_predictions"] if row["fold"] == "fold_3"),
                       key=lambda row: row["published_prediction_mpa"] - row["yield_strength_mpa"])
        self.assertEqual((result["requested_fold"], result["row"]), ("fold_3", expected))
        self.assertEqual(result["largest_error_row_id"], self.locate()["largest_error_row_id"])
        for knobs in ({"held_out_fold": "fold_3"}, {"error_basis": locator.OVERPREDICTION, "held_out_fold": "fold_5"}):
            with self.subTest(knobs=knobs), self.assertRaisesRegex(ResearchError, "score-derived error objective"):
                self.locate(**knobs)

    def test_different_exact_records_with_same_temperature_remain_ambiguous(self):
        result = self.locate(diagnostic_row="mb-steels-058")
        self.assertEqual(result["status"], "waiting")
        self.assertEqual(result["code"], "MULTIPLE_EXACT_CITRINE_MATCHES")
        self.assertIsNone(result["selection"])
        self.assertEqual([row["json_pointer"] for row in result["candidates"]], ["/248", "/257"])
        self.assertEqual([row["temperature_conditions"][0]["value"] for row in result["candidates"]], ["1038", "1038"])

    def test_absent_exact_record_waits_without_an_inferred_locator(self):
        result = self.locate(diagnostic_row="mb-steels-139")
        self.assertEqual(result["status"], "waiting")
        self.assertEqual(result["code"], "NO_EXACT_CITRINE_MATCH")
        self.assertIsNone(result["selection"])
        self.assertEqual(result["candidates"], [])

    def test_rejects_changed_input_archives_and_forged_prediction(self):
        for original, companion in [(self.original + b" ", self.companion), (self.original, self.companion[:-1])]:
            with self.subTest(original_len=len(original), companion_len=len(companion)):
                with self.assertRaisesRegex(ResearchError, "fixed Citrine original or companion"):
                    locate(self.artifact, original, companion)
        envelope = json.loads(self.artifact)
        result = envelope["tool_result"]["result"]
        row = result["held_out_predictions"][0]
        row["published_prediction_mpa"] += 3000
        row["absolute_error_mpa"] = abs(row["published_prediction_mpa"] - row["yield_strength_mpa"])
        result["summary"]["worst_rows"] = sorted(result["held_out_predictions"], key=lambda item: -item["absolute_error_mpa"])[:5]
        envelope["sha256"] = fingerprint({key: value for key, value in envelope.items() if key != "sha256"})
        with self.assertRaisesRegex(ResearchError, "pinned archive"):
            locate(canonical(envelope).encode(), self.original, self.companion)
