"""Scope selection and output ceilings for the approved local OKS bridge."""

from hashlib import sha256
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from autoresearch.contracts import ResearchError
from autoresearch.oks_source_entry import GovInfoEntry, LocalOKSSourceCatalog, RecipeCard, _bounded_command, _check_scope, _matbench_scope


class OKSApprovedSourceTests(unittest.TestCase):
    def test_scope_rejects_neighbors_subsections_and_conflicting_coordinates(self):
        entry = GovInfoEntry(2025, 17, 1, "19.01", "archive.xml", "", "raw/source.md", "", "packet.json", "", ())
        self.assertTrue(_check_scope("Is 17 C.F.R. § 19.01 reserved in the 2025 annual Title 17 Volume 1 archive?", entry))
        self.assertTrue(_check_scope("Does section 19.01 carry a reserved heading?", entry))
        for question in ("What is the heading?", "Is § 19.02 reserved?", "Does § 19.01(a) apply?",
                         "Do §§ 19.01–19.02 apply?", "When did § 19.01 change between 2024 and 2025?",
                         "Does 47 CFR § 19.01 apply?", "What is § 19.01 of Volume 2?", "Is § 19.01 in Part 18?"):
            with self.subTest(question=question):
                self.assertFalse(_check_scope(question, entry))

    def test_matbench_scope_requires_dynamic_largest_steels_error(self):
        self.assertTrue(_matbench_scope("What original describes the greatest Matbench steels error?"))
        self.assertTrue(_matbench_scope("Matbench 钢材最大误差对应的原件是什么？"))
        self.assertFalse(_matbench_scope("What original describes the greatest Matbench glass error?"))
        self.assertFalse(_matbench_scope("Find the greatest Matbench steels error for mb-steels-101."))
        self.assertFalse(_matbench_scope("Find the average Matbench steels error."))
        self.assertTrue(_matbench_scope("Matbench 钢材留出折中，屈服强度预测与实测相差最大的是哪个试样？"))
        self.assertFalse(_matbench_scope("不要查 Matbench 钢材的最大误差。请找误差最小的试样。"))

    @unittest.skipUnless(os.name == "posix", "Local OKS runs on the reviewed POSIX host.")
    def test_automatic_selection_requires_one_matching_raw_and_recipe_set(self):
        cards = tuple(RecipeCard(key, f"wiki/{key}.md", "a" * 64)
                      for key in ("tabular-quality-audit", "cited-document-source-review"))
        entry = GovInfoEntry(2025, 17, 1, "19.01", "archive.xml", "", "raw/section.md", "", "packet.json", "", cards)
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        launcher = root / "oks"
        launcher.write_bytes(b"fixture")
        with patch("autoresearch.oks_source_entry._bounded_command", return_value=b"oks 0.6.23"):
            catalog = LocalOKSSourceCatalog(kb_root=root, executable=launcher, executable_sha256=sha256(b"fixture").hexdigest(),
                                            entries={"original": entry, "alias": entry})
        raw = {"schema_version": "recall-hit/v1", "channel": "episodic", "rank": 1, "uri": "oks://raw/section.md", "type": "raw"}
        knowledge = [{"schema_version": "recall-hit/v1", "channel": "knowledge", "rank": i,
                      "uri": "oks://" + card.wiki_path, "slug": card.recipe_id} for i, card in enumerate(cards, 1)]
        question = "Is § 19.01 reserved?"
        with patch.object(catalog, "_recall") as recall:
            denied = catalog.resolve(question=question, allowed_entry_ids=set())
            self.assertEqual((denied.receipt["code"], denied.receipt["lookup_count"]), ("METHOD_NOT_AUTHORIZED", 0))
            recall.assert_not_called()
        with patch.object(catalog, "_recall", return_value={"episodic": [raw], "knowledge": knowledge}) as recall:
            result = catalog.resolve(question=question)
            self.assertEqual((result.receipt["code"], result.receipt["lookup_count"]), ("OKS_ENTRY_AMBIGUOUS", 1))
            recall.assert_called_once_with(question)
        with patch.object(catalog, "_recall", return_value={"episodic": [raw], "knowledge": knowledge[:1]}):
            result = catalog.resolve(question=question)
            self.assertEqual(result.receipt["code"], "OKS_NO_MATCH")
            self.assertIsNone(result.materials)

    @unittest.skipUnless(os.name == "posix", "Local OKS runs on the reviewed POSIX host.")
    def test_process_stdout_boundary_and_timeout(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        with self.assertRaises(ResearchError) as overflow:
            _bounded_command([sys.executable, "-c", "import os; os.write(1, b'x' * 1024)"], folder, byte_limit=32)
        self.assertEqual(overflow.exception.code, "OKS_RESPONSE_TOO_LARGE")
        with patch("autoresearch.oks_source_entry.TIMEOUT_SECONDS", 0.05), self.assertRaises(ResearchError) as timeout:
            _bounded_command([sys.executable, "-c", "import time; time.sleep(10)"], folder, byte_limit=32)
        self.assertEqual(timeout.exception.code, "OKS_TIMEOUT")
