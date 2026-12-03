from base64 import b64encode
from copy import deepcopy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from autoresearch import private_document_collection as collection
from autoresearch import project_private_oks as notes
from autoresearch.contracts import ResearchError


def document(name, data):
    return {"file_name": name, "bytes_base64": b64encode(data).decode()}


class DocumentCollectionTests(unittest.TestCase):
    def setUp(self):
        self.wire = {"documents": [document("operator.md", b"GovInfo CFR section 19.01 reserved per author A.\r\n"),
                                   document("reviewer.txt", b"GovInfo CFR section 19.01 reserved per author B.\r\n")]}
        self.question = "Is GovInfo CFR section 19.01 reserved?"

    def test_reject_duplicate_identity_and_aggregate_size(self):
        first = self.wire["documents"][0]
        for second in (document("OPERATOR.md", b"other text"), {**first, "file_name": "copy.md"},
                       document("large.txt", b"x" * notes.MAX_BYTES),
                       {**self.wire["documents"][1], "locator": {"kind": "text_lines", "value": "1"}}):
            with self.subTest(second=second["file_name"]), self.assertRaises(ResearchError):
                collection.parse({"documents": [first, second]})

    def test_one_recall_and_same_line_in_different_documents_waits_in_owner_store(self):
        parsed = collection.parse(self.wire)
        candidates = collection._candidates(parsed.documents)
        self.assertEqual(len(candidates), 2)
        # Both documents have a line 1. Each OKS URI is frozen to its own byte identity.
        expected = [row["sha256"] for row in parsed.manifest()]
        self.assertEqual([span["document_sha256"] for _, span in candidates.values()], expected)

        def run(command, root, *, byte_limit):
            self.assertEqual(command[-1], self.question)
            rows = [{"schema_version": "recall-hit/v1", "rank": rank, "channel": "episodic", "type": "raw",
                     "uri": "oks://" + path, "source_path": path, "snippet": "govinfo cfr", "relevance": 1.0}
                    for rank, path in enumerate(candidates, 1)]
            return json.dumps({"schema_version": "recall-response/v1", "query": self.question, "limit": 4,
                               "goal": {"mode": "none"}, "episodic": rows, "knowledge": []}).encode()
        catalog = SimpleNamespace(executable="oks", _check_executable=lambda: None)
        with patch.object(collection.passages.oks, "_bounded_command", side_effect=run) as engine:
            result = collection.capture(catalog, parsed, self.question)
        engine.assert_called_once()
        self.assertEqual(result.receipt["automatic_selection"]["code"], "PROJECT_PRIVATE_AMBIGUOUS")
        self.assertIsNone(result.selected)
        with TemporaryDirectory() as folder:
            root = Path(folder)
            receipt = notes.persist(root, result)
            self.assertEqual(collection.verify(root, receipt, self.question), self.wire)
            with self.assertRaises(ResearchError):
                collection.original(root, receipt, "0" * 64)
            foreign = deepcopy(receipt)
            foreign["documents"][0], foreign["documents"][1] = foreign["documents"][1], foreign["documents"][0]
            self.assertFalse(collection.valid(foreign))
            retained = root / notes.FOLDER / collection._original(expected[1])
            retained.write_bytes(parsed.documents[0].raw)
            with self.assertRaises(ResearchError):
                collection.verify(root, receipt, self.question)
