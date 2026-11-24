from base64 import b64encode
from copy import deepcopy
import unittest

from autoresearch import project_private_oks as notes, workbench_private_csv_methods as methods
from autoresearch.contracts import ResearchError


class CSVMethodNotesTests(unittest.TestCase):
    def setUp(self):
        self.note = {"file_name": "procedure.md", "bytes_base64": b64encode(b"Filing.\r\n\r\nRead the lot count.\r\n").decode()}
        self.body = {"source": {"encoding": methods.csv.ENCODING}, "project_private": self.note, "evidence": None,
                     "knowledge_scope": None, "authorization": {"max_actions": 2, "max_evidence_reads": 1, "allowed_methods": [methods.registry.SOURCE]}}
        self.locator = {"kind": "text_lines", "value": "3"}
        self.selected = notes.parse_attachment({**self.note, "locator": self.locator}, native_lines=True)

    def test_bind_exact_returned_method_with_no_origin_change(self):
        receipt = {**self.selected.summary(), "status": "selected", "automatic_selection": {}}
        evidence = methods.read_evidence(self.body, receipt)
        self.assertEqual(evidence["sources"], [self.selected.evidence()[0]])
        self.assertEqual(evidence["selections"][0]["locator"], self.locator)
        self.assertNotIn("locator", self.body["project_private"])
        for key, changed in (("locator", {"kind": "text_lines", "value": "1"}), ("sha256", "a" * 64), ("selection_sha256", "b" * 64)):
            with self.subTest(key=key), self.assertRaises(ResearchError):
                methods.read_evidence(self.body, {**receipt, key: changed})

    def test_missing_or_ambiguous_source_has_no_evidence_payload(self):
        self.assertIsNone(methods.read_evidence(self.body, {"status": "waiting"}))

    def test_grant_must_admit_read_and_another_action_after_audit(self):
        methods.authorize(self.body)
        for key, changed in (("max_actions", 1), ("max_evidence_reads", 0), ("allowed_methods", [])):
            with self.subTest(key=key), self.assertRaises(ResearchError):
                methods.authorize({**self.body, "authorization": {**self.body["authorization"], key: changed}})

    def test_reject_unrelated_transport_conflicting_scope_and_pdf(self):
        for key, value in (("source", {}), ("evidence", {}), ("knowledge_scope", {}), ("project_private", {**self.note, "file_name": "page.pdf"})):
            with self.subTest(key=key), self.assertRaises(ResearchError):
                methods.inputs({**deepcopy(self.body), key: value})
