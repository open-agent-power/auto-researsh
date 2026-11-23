"""Keep published prediction bytes and the exact projected folds bound together."""

import base64
from copy import deepcopy
from hashlib import sha256
import unittest
from unittest.mock import patch

from autoresearch import matbench_steels_adapter as adapter
from autoresearch.contracts import ResearchError, canonical, fingerprint


def seal(packet):
    return canonical({**packet, "snapshot_sha256": fingerprint(packet)}).encode()


class MatbenchSteelsAdapterTests(unittest.TestCase):
    def test_resealed_packet_cannot_replace_the_predictions_or_fold_projection(self):
        archive = b"official-fixture"
        folds = {"fold_0": {"train": ["mb-steels-001"], "test": ["mb-steels-002"]}}
        origins = deepcopy(adapter.ORIGINS)
        origins["published"].update(bytes=len(archive), sha256=sha256(archive).hexdigest())
        packet = {"schema_version": adapter.SOURCE_SCHEMA, "scope": adapter.SCOPE, "origins": origins,
                  "steel_folds": folds, "published_base64": base64.b64encode(archive).decode()}
        with patch.object(adapter, "ORIGINS", origins), patch.object(adapter, "_FOLD_SHA256", fingerprint(folds)):
            self.assertEqual(adapter.load_source(seal(packet))["steel_folds"], folds)
            for changed in ({**packet, "steel_folds": {"fold_0": {"train": [], "test": []}}},
                            {**packet, "published_base64": base64.b64encode(b"changed--fixture").decode()}):
                with self.subTest(), self.assertRaises(ResearchError) as captured:
                    adapter.load_source(seal(changed))
                self.assertEqual(captured.exception.code, "EVIDENCE_CHANGED")

    def test_actual_highest_error_becomes_the_requested_original(self):
        worst = {"row_id": "mb-steels-192", "absolute_error_mpa": 427.125}
        result = {"result": {"summary": {"worst_rows": [worst]}}}
        decision = adapter.next_decision(result)
        self.assertEqual(decision["next_action"]["method_id"], "research.source-selection")
        self.assertIn(worst["row_id"], decision["next_action"]["required_evidence"][0])
        self.assertIn("427.125 MPa", decision["reason"])
