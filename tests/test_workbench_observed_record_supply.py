"""Resolving an ambiguous post-experiment lookup may only read one of its retained eligible hits."""
from copy import deepcopy
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from autoresearch import method_registry as registry, project_private_oks as notes
from autoresearch import workbench_observed_record as observed, workbench_observed_record_supply as supplement
from autoresearch.contracts import ResearchError, canonical, fingerprint


class ObservedOriginalContinuationTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        docs = [notes.Attachment(name + ".txt", ("Instrument record. lot: " + group + ". " + name + ".\r\n").encode(), None, None)
                for name, group in (("early", "East"), ("late", "East"), ("other", "West"))]
        candidates = notes.collections._candidates(docs)
        native = {"hits": [{"uri": "oks://" + path, "rank": rank, "selection_sha256": sha256(raw).hexdigest(), **span}
                           for rank, (path, (raw, span)) in enumerate(candidates.items(), 1)]}
        resolved = observed._resolve(native, candidates, "lot", "East")
        self.accepted = [hit for hit in resolved["hits"] if hit["matches_observed_group"]]
        self.other = next(hit for hit in resolved["hits"] if not hit["matches_observed_group"])
        manifest, group = "a" * 64, "East"
        query, basis = "instrument record lot East", {"action_id": "measured-group"}
        binding = {"query": query, "basis_sha256": fingerprint(basis), "manifest_sha256": manifest, "group_label": group}
        raw = canonical({"binding": binding, "native": native, "error": None}).encode()
        lookup = sha256(raw).hexdigest()
        self.spool = self.root / notes.FOLDER / ("lookup-" + "7" * 64 + ".json")
        self.spool.parent.mkdir()
        self.spool.write_bytes(raw)
        detail = dict(resolved, status=resolved["code"], basis=basis, group_label=group, query=query, lookup_count=1,
                      result_sha256=lookup, manifest_sha256=manifest)
        outcome = {"scope": observed.SCOPE, "findings": {"group_record": detail, "zero_threshold": {"group_column": "lot"}}}
        self.parent = {"batch_request_id": "held-batch", "status": "waiting", "authorization": {
            "max_actions": 4, "max_evidence_reads": 2, "max_private_followup_lookups": 1, "effective_methods": [registry.SOURCE]},
            "batch": {"outcome": outcome, "stop": {"code": supplement.STOP}, "steps": [{"status": "completed"}] * 3,
                      "usage": {"evidence_reads": 1, "local_tool_calls": 2}}}
        self.record = {"status": "completed", "intent": {"mode": "adaptive"}, "result": self.parent}
        self.manager, self.project = Mock(), Mock()
        self.manager._read_batch_record.return_value = {"intent": {"request_sha256": "7" * 64},
            "research_plan": {"observed_record": {}}, "observed_lookup": {"status": "returned", "result_sha256": lookup, "binding": binding},
            "outcome": outcome, "result": {"batch": self.parent["batch"]}}
        self.body = {"source_sha256": manifest, "lookup_result_sha256": lookup, "document_sha256": self.accepted[1]["document_sha256"],
                     "locator": self.accepted[1]["locator"]}
        for name, value in (("_basis", (basis, group)), ("_corpus", (self.root, docs, candidates))):
            replacement = patch.object(observed, name, return_value=value)
            replacement.start()
            self.addCleanup(replacement.stop)

    def test_manifest_and_retained_candidate_determine_source_id_and_exact_excerpt(self):
        self.assertEqual(supplement.parent_inputs(self.record), (self.parent, self.body["source_sha256"]))
        attached, evidence, declaration = supplement.select(self.manager, self.parent, self.body, self.project)
        self.assertEqual(attached.summary()["selection_sha256"], self.accepted[1]["selection_sha256"])
        self.assertEqual(evidence["sources"][0]["id"], observed.SOURCE)
        self.assertEqual(evidence["selections"][0]["source_id"], observed.SOURCE)
        self.assertEqual(declaration["candidate"], self.accepted[1])
        self.assertEqual(declaration["lookup_result_sha256"], self.body["lookup_result_sha256"])

    def test_wrong_lookup_unqualified_document_and_unreturned_lines_are_rejected(self):
        for change in ({"lookup_result_sha256": "b" * 64}, {"document_sha256": self.other["document_sha256"]},
                       {"locator": {"kind": "text_lines", "value": "1-2"}}, {"source_sha256": "b" * 64}):
            with self.subTest(change=change), self.assertRaises(ResearchError):
                supplement.select(self.manager, self.parent, {**self.body, **change}, self.project)
        self.spool.write_bytes(self.spool.read_bytes() + b" ")
        with self.assertRaises(ResearchError):
            supplement.select(self.manager, self.parent, self.body, self.project)

    def test_ambiguous_stop_with_grant_exhausted_or_lookup_never_dispatched_cannot_be_supplied(self):
        for key, value in (("max_actions", 3), ("max_evidence_reads", 1), ("effective_methods", []), ("max_private_followup_lookups", 0)):
            changed = deepcopy(self.record)
            changed["result"]["authorization"][key] = value
            with self.subTest(key=key), self.assertRaises(ResearchError):
                supplement.parent_inputs(changed)
        changed = deepcopy(self.record)
        changed["result"]["batch"]["outcome"]["findings"]["group_record"]["lookup_count"] = 0
        with self.assertRaises(ResearchError):
            supplement.parent_inputs(changed)
