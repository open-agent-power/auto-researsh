"""Scope selection and output ceilings for the approved local OKS bridge."""

import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from autoresearch.contracts import ResearchError
from autoresearch.oks_source_entry import GovInfoEntry, _bounded_command, _check_scope, _matbench_scope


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

    @unittest.skipUnless(os.name == "posix", "Local OKS runs on the reviewed POSIX host.")
    def test_process_stdout_boundary_and_timeout(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        with self.assertRaises(ResearchError) as overflow:
            _bounded_command([sys.executable, "-c", "import os; os.write(1, b'x' * 1024)"], folder, byte_limit=32)
        self.assertEqual(overflow.exception.code, "OKS_RESPONSE_TOO_LARGE")
        with patch("autoresearch.oks_source_entry.TIMEOUT_SECONDS", 0.05), self.assertRaises(ResearchError) as timeout:
            _bounded_command([sys.executable, "-c", "import time; time.sleep(10)"], folder, byte_limit=32)
        self.assertEqual(timeout.exception.code, "OKS_TIMEOUT")
