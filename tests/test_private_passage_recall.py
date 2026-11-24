from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from autoresearch import private_passage_recall as recall
from autoresearch.contracts import ResearchError


class PrivatePassageTests(unittest.TestCase):
    question = "Is the 2025 GovInfo CFR section 19.01 reserved?"
    raw = b"\xef\xbb\xbfShipping desk.\r\n\r\n# GovInfo CFR section 19.01\r\nReserved in 2025.\r\n\r\nCafeteria.\r"

    def search(self, hits):
        def run(command, root, *, byte_limit):
            self.assertEqual(command[-1], self.question)
            self.assertEqual((root / "raw/passage-3-4.md").read_bytes(), self.raw[21:69])
            return json.dumps({"schema_version": "recall-response/v1", "query": self.question, "episodic": hits,
                               "knowledge": [], "goal": {"mode": "none"}, "limit": 4}).encode()

        candidates = recall.passages(self.raw)
        with TemporaryDirectory() as root, patch.object(recall.oks, "_bounded_command", side_effect=run):
            return recall.rank_candidates(SimpleNamespace(executable="oks"), Path(root), candidates,
                                          sha256(self.raw).hexdigest(), self.question)

    @staticmethod
    def hit(path, snippet):
        return {"schema_version": "recall-hit/v1", "source_path": path, "uri": "oks://" + path, "channel": "episodic",
                "rank": 1, "type": "raw", "snippet": snippet, "relevance": 1.0}

    def test_exact_selected_bytes_replay_and_tamper_detection(self):
        choice, proof = self.search([self.hit("raw/passage-3-4.md", "section 19.01\nreserved")])
        self.assertEqual(choice["locator"], {"kind": "text_lines", "value": "3-4"})
        saved = {"automatic_selection": proof, "bytes": len(self.raw), "sha256": proof["source_sha256"],
                 **{k: choice[k] for k in ("uri", "locator", "selection_sha256")}}
        recall.verify(self.raw, saved, self.question)
        for changed in ("start_byte", "matching_terms", "selection_sha256"):
            receipt = deepcopy(saved)
            receipt["automatic_selection"]["hits"][0][changed] = 0
            with self.subTest(changed=changed), self.assertRaises(ResearchError):
                recall.verify(self.raw, receipt, self.question)

    def test_wrong_file_or_unbound_snippet_is_rejected(self):
        for hit in (self.hit("raw/other.md", "section 19.01"), self.hit("raw/passage-3-4.md", "unsupported")):
            with self.subTest(hit=hit), self.assertRaises(ResearchError):
                self.search([hit])

    def test_native_hit_without_distinctive_terms_remains_unresolved(self):
        choice, proof = self.search([self.hit("raw/passage-1-1.md", "shipping")])
        self.assertIsNone(choice)
        self.assertEqual(proof["code"], "PROJECT_PRIVATE_NO_MATCH")

    def test_wrong_number_in_an_otherwise_relevant_article_is_rejected(self):
        self.raw = self.raw.replace(b"19.01", b"19.02")
        choice, proof = self.search([self.hit("raw/passage-3-4.md", "section 19.02")])
        self.assertIsNone(choice)
        self.assertFalse(proof["hits"][0]["scope_match"])

    def test_equally_specific_unranked_candidate_cannot_be_silently_dropped(self):
        self.raw += b"\n\r\n2025 GovInfo CFR section 19.01 reserved.\n"
        choice, proof = self.search([self.hit("raw/passage-3-4.md", "section 19.01")])
        self.assertIsNone(choice)
        self.assertEqual(proof["code"], "PROJECT_PRIVATE_AMBIGUOUS")

    def test_physical_lines_preserve_unicode_separators_and_bom_offsets(self):
        raw = "\ufeff原文\u2028后半句\r下一行\r\n\r\n末段".encode()
        sections = recall.passages(raw)
        content, span = sections["raw/passage-1-2.md"]
        self.assertEqual(span["start_byte"], 3)
        self.assertEqual(content, "原文\u2028后半句\r下一行\r\n".encode())
        self.assertEqual(raw[span["start_byte"]:span["end_byte"]], content)
        self.assertEqual(sections["raw/passage-4-4.md"][0], "末段".encode())
