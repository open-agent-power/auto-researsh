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

    def test_resolved_bilingual_pair_requires_body_and_replays_with_original_fields(self):
        fields = (("Wall Area", "墙面积"), ("Cooling Load", "制冷负荷"))
        question = "墙面积和制冷负荷的样本线性关联有多强？"
        raw = ("# 墙面积和制冷负荷的样本线性关联\n\n"
               "For Wall Area and Cooling Load, report the sample Pearson correlation.\n").encode()
        candidates = recall.passages(raw)
        digest = sha256(raw).hexdigest()
        hits = [self.hit("raw/passage-1-1.md", "墙面积和制冷负荷"),
                {**self.hit("raw/passage-3-3.md", "wall area and cooling load"), "rank": 2}]

        def run(command, root, *, byte_limit):
            self.assertIn("Wall Area", command[-1])
            return json.dumps({"schema_version": "recall-response/v1", "query": command[-1], "episodic": hits,
                               "knowledge": [], "goal": {"mode": "none"}, "limit": 4}).encode()

        with TemporaryDirectory() as root, patch.object(recall.oks, "_bounded_command", side_effect=run) as native:
            choice, proof = recall.rank_candidates(SimpleNamespace(executable="oks"), Path(root), candidates, digest,
                                                   question, topic_fields=fields)
        native.assert_called_once()
        self.assertEqual(choice["locator"], {"kind": "text_lines", "value": "3"})
        self.assertFalse(proof["hits"][0]["scope_match"])
        receipt = {"automatic_selection": proof, "bytes": len(raw), "sha256": digest,
                   **{key: choice[key] for key in ("uri", "locator", "selection_sha256")}}
        recall.verify(raw, receipt, question, topic_fields=fields)
        with self.assertRaises(ResearchError):
            recall.verify(raw, receipt, question, topic_fields=(("Roof Area", "屋顶面积"), fields[1]))

    def test_scoped_method_rejects_a_heading_a_different_pair_and_explicit_rejection(self):
        fields = (("Wall Area", "墙面积"), ("Cooling Load", "制冷负荷"))
        for text in ("Pearson for Wall Area and Cooling Load\n===\nRecords only.",
                     "Wall Area and Cooling Load, report Pearson for Roof Area and Heating Load only.",
                     "The analyst rejected Pearson correlation between Wall Area and Cooling Load."):
            with self.subTest(text=text):
                self.assertFalse(recall._topic_matches(text, fields))

    def test_an_omitted_second_valid_passage_is_ambiguous(self):
        fields = (("Wall Area", "墙面积"), ("Cooling Load", "制冷负荷"))
        raw = ("Report the sample Pearson correlation between wall area and cooling load.\n\n"
               "Use Pearson correlation to quantify the same sample wall area and cooling load relationship.\n").encode()
        candidates = recall.passages(raw)
        choice, code = recall._decision([{"uri": "oks://raw/passage-1-1.md"}], candidates, "", set(), fields)
        self.assertIsNone(choice)
        self.assertEqual(code, "PROJECT_PRIVATE_AMBIGUOUS")

    def test_current_pair_rejects_transformed_fields_and_preserves_saved_v1_policy(self):
        fields = (("Wall Area", "墙面积"), ("Cooling Load", "制冷负荷"))
        for text in ("不建议使用皮尔逊相关系数衡量墙面积和制冷负荷。",
                     "Estimate Pearson correlation between Wall Area and Cooling Load residuals.",
                     "Use Pearson correlation between Wall Area and Cooling Load and a third variable."):
            with self.subTest(text=text):
                self.assertTrue(recall._topic_matches(text, fields, recall._TOPIC_LEGACY_BASIS))
                self.assertFalse(recall._topic_matches(text, fields))
        self.assertTrue(recall._topic_matches("Pearson's r for Wall Area versus Cooling Load on the recorded finite pairs.", fields))
