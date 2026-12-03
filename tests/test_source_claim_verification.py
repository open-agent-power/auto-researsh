"""Byte, identity and scope controls through a native saved text extraction."""

import base64
import copy
from hashlib import sha256
import json
import unittest

import test_local_evidence as evidence_fixtures
import test_local_workbench_http as http_fixtures
from autoresearch.contracts import fingerprint
from autoresearch.project_workbench import _projection
from autoresearch.source_claim_verification import verify_saved_source_claim


class SavedSourceClaimTests(unittest.TestCase):
    serve = http_fixtures.LocalWorkbenchHTTPTests.serve
    request = http_fixtures.LocalWorkbenchHTTPTests.request
    session = http_fixtures.LocalWorkbenchHTTPTests.session

    def setUp(self):
        evidence_fixtures.LocalEvidenceTests.setUp(self)
        self.text = (
            "例 Fixture evidence\r\n"
            "When overtime is required, a worker who clocks 40 hours may use eight (8) hours of paid leave.\r\n"
            "When an employee arrives late, one hour counts. When an employee leaves early, one hour counts.\r\n"
            "For a fractional schedule, paid leave is 1.5 hours. For a range schedule, paid leave is 3–5 hours.\r\n"
            "For a mismatched schedule, paid leave is five (6) hours.\r\n"
            "The facility period includes 1 hour, 2 hours, 3 hours, 4 hours, 5 hours, 6 hours, 7 hours, 8 hours and 9 hours.\r\n"
            "For a split condition\r\n"
            "paid leave is 8 hours.\r\n"
            "On a written request, confirmation is due within five business days, absent severe weather.\r\n"
            "On an oral request, written confirmation uses the next cycle, unless the next cycle starts less than one week after the request, in which case confirmation is due on the subsequent cycle.\r\n"
            "After an outage, archives are retained for no greater than 12 months.\r\n"
            "For restoration, a reviewer retains reports for no fewer than 6 weeks.\r\n"
            "For a review, an auditor cannot assume it is more than two months.\r\n"
        )
        self.original = self.text.encode()
        body = evidence_fixtures.LocalEvidenceTests.body(self)
        body["sources"][0]["bytes_base64"] = base64.b64encode(self.original).decode()
        locators = {"overtime": "2", "ambiguous": "3", "fraction": "4", "mismatch": "5", "overflow": "6", "split": "7-8",
                    "absence": "9", "exception": "10", "comparisons": "11-13"}
        body["selections"] = [{**body["selections"][0], "id": name, "locator": {"kind": "text_lines", "value": line}}
                              for name, line in locators.items()]
        registered = self.manager.register_evidence(body)
        self.receipt_hash = registered["registration"]["receipt_snapshot_sha256"]
        action = self.project.read_evidence(request_id="read-source", receipt_snapshot_sha256=self.receipt_hash,
                                           expected_state_version=self.project.status()["state_version"])
        self.state = self.project.status()
        self.artifact = json.loads((self.project.root / action["artifact"]).read_bytes())
        self.receipt = json.loads((self.project.root / action["input_receipt"]).read_bytes())
        self.action_id = action["id"]
        self.locators = locators
        self.claim = {"proposal": [8, "hour"], "conditions": ["when overtime is required"],
                      "claim_anchors": ["may use"], "after_quantity": "of paid leave"}

    def binding(self, selection_id="overtime"):
        locator = self.locators[selection_id]
        return {"project_id": self.state["id"], "snapshot_ref": self.state["snapshot_ref"], "action_id": self.action_id,
                "receipt_snapshot_sha256": self.receipt_hash, "source_id": "notes", "source_sha256": sha256(self.original).hexdigest(),
                "selection_id": selection_id, "locator": {"kind": "text_lines", "value": locator},
                "exact_text_sha256": sha256(self.selected(locator).encode()).hexdigest()}

    def selected(self, locator):
        start, _, stop = locator.partition("-")
        return "".join(self.text.splitlines(keepends=True)[int(start) - 1:int(stop or start)])

    def verify(self, selection_id="overtime", **changes):
        kwargs = {"project": self.state, "artifact": self.artifact, "receipt": self.receipt, "source_bytes": self.original,
                  "binding": self.binding(selection_id), "claim": self.claim, **changes}
        return verify_saved_source_claim(**kwargs)

    def test_native_saved_readback_and_positions_with_no_extra_actions(self):
        supported = self.verify()
        self.assertEqual((supported["status"], supported["raw"], supported["interpretation_status"]),
                         ("supported", "eight (8) hours", "literal_phrase_match_only"))
        start, end = supported["source_span"]
        low, high = supported["span"]
        self.assertEqual(self.text[start:end], supported["raw"])
        self.assertEqual(self.selected("2")[low:high], supported["raw"])
        wrong = self.verify(claim={**self.claim, "proposal": [40, "hour"]})
        self.assertEqual((wrong["status"], wrong["source_span"]), ("rejected", [start, end]))
        self.assertEqual(self.verify(project=_projection(self.project, self.state)), supported)
        rephrased = self.verify(claim={**self.claim, "conditions": ["whenever overtime is mandatory"]})
        self.assertEqual((rephrased["reason"], rephrased["span"]), ("no_scoped_occurrence", None))
        self.assertEqual(self.project.status(), self.state)
        self.assertEqual(self.state["budget"]["evidence_reads_used"], 1)
        self.assertEqual(supported["new_source_actions"], 0)

    def test_same_quantity_twice_waits_for_an_occurrence(self):
        claim = {"proposal": [1, "hour"], "conditions": ["when an employee"], "claim_anchors": ["counts"]}
        ambiguous = self.verify("ambiguous", claim=claim)
        self.assertEqual((ambiguous["status"], ambiguous["reason"], ambiguous["span"], ambiguous["quantity_matches_proposal"]),
                         ("waiting", "ambiguous_occurrence", None, True))
        self.assertEqual(len(ambiguous["eligible_candidate_ids"]), 2)
        precise = self.verify("ambiguous", claim={**claim, "conditions": ["arrives late"]})
        self.assertEqual((precise["status"], precise["raw"]), ("supported", "one hour"))
        self.assertEqual(precise["span"][0], self.selected("3").index("one hour"))

    def test_exception_conditions_do_not_lend_quantities_to_different_claims(self):
        absence = {"proposal": [5, "business day"], "conditions": ["severe weather"], "claim_anchors": ["confirmation is due"]}
        branch = {"proposal": [1, "week"], "conditions": ["the next cycle starts less than"],
                  "claim_anchors": ["confirmation is due on the subsequent cycle"]}
        for name, claim in (("absence", absence), ("exception", branch)):
            with self.subTest(selection=name):
                result = self.verify(name, claim=claim)
                self.assertEqual((result["status"], result["reason"], result["span"], result["new_source_actions"]),
                                 ("waiting", "exception_scope_unresolved", None, 0))
        first = self.verify("absence", claim={**absence, "conditions": ["absent severe weather"]})
        second = self.verify("exception", claim={"proposal": [1, "week"], "conditions": ["on an oral request"],
                             "claim_anchors": ["unless the next cycle starts less than"], "after_quantity": "after the request"})
        self.assertEqual((first["status"], first["raw"]), ("supported", "five business days"))
        self.assertEqual((second["status"], second["raw"]), ("supported", "one week"))
        self.assertEqual(self.project.status(), self.state)

    def test_explicit_relation_distinguishes_quantities_with_the_same_value(self):
        claim = {"proposal": [1, "week"], "conditions": ["on an oral request"],
                 "claim_anchors": ["unless the next cycle starts less than"], "after_quantity": "after the request"}
        right = self.verify("exception", claim={**claim, "relation": "lt"})
        wrong = self.verify("exception", claim={**claim, "relation": "gte"})
        unspecified = self.verify(claim={**self.claim, "relation": "lte"})
        self.assertEqual((right["status"], right["source_relation"], right["relation_phrase"]), ("supported", "lt", "less than"))
        start, end = right["relation_source_span"]
        self.assertEqual(self.text[start:end], "less than one week")
        self.assertEqual(right["relation_text"], self.text[start:end])
        self.assertEqual((wrong["status"], wrong["reason"], wrong["quantity_matches_proposal"]),
                         ("rejected", "duration_relation_mismatch", True))
        self.assertFalse(wrong["relation_matches_proposal"])
        self.assertEqual((unspecified["status"], unspecified["reason"], unspecified["span"]), ("waiting", "duration_relation_unstated", None))
        self.assertNotIn("source_relation", self.verify("exception", claim=claim))
        self.assertEqual(self.project.status(), self.state)

    def test_relation_keeps_its_negation_and_waits_on_an_unknown_negated_form(self):
        for amount, unit, condition, anchor, relation, wrong, quote in (
            (12, "month", "after an outage", "archives are retained", "lte", "gt", "no greater than 12 months"),
            (6, "week", "for restoration", "a reviewer retains reports", "gte", "lt", "no fewer than 6 weeks"),
        ):
            with self.subTest(claim=quote):
                claim = {"proposal": [amount, unit], "conditions": [condition], "claim_anchors": [anchor]}
                accepted = self.verify("comparisons", claim={**claim, "relation": relation})
                rejected = self.verify("comparisons", claim={**claim, "relation": wrong})
                self.assertEqual((accepted["status"], accepted["relation_text"]), ("supported", quote))
                self.assertEqual((rejected["status"], rejected["reason"]), ("rejected", "duration_relation_mismatch"))
        unknown = self.verify("comparisons", claim={"proposal": [2, "month"], "conditions": ["for a review"],
                              "claim_anchors": ["an auditor"], "relation": "gt"})
        self.assertEqual((unknown["status"], unknown["reason"], unknown["span"]), ("waiting", "duration_relation_unstated", None))

    def test_tamper_or_unknown_action_never_yields_a_citation(self):
        rewrites = {"locator": {"kind": "text_lines", "value": "3"},
                    **{key: "0" * 64 for key in ("snapshot_ref", "receipt_snapshot_sha256", "source_sha256", "exact_text_sha256")},
                    **{key: "different" for key in ("project_id", "action_id", "selection_id", "source_id")}}
        for key, wrong in rewrites.items():
            with self.subTest(field=key):
                self.assert_refused(self.verify(binding={**self.binding(), key: wrong}), key)
        self.assert_refused(self.verify(source_bytes=self.original + b"unconfirmed"), "source_bytes")
        altered_receipt = {**self.receipt, "remaining_questions": ["changed"]}
        self.assert_refused(self.verify(receipt=altered_receipt), "receipt")
        changed_artifact = copy.deepcopy(self.artifact)
        changed_artifact["tool_result"]["observations"][0]["exact_text"] = "Changed text."
        changed_artifact["sha256"] = fingerprint({k: v for k, v in changed_artifact.items() if k != "sha256"})
        self.assert_refused(self.verify(artifact=changed_artifact), "artifact")
        unknown = copy.deepcopy(self.state)
        unknown["evidence_actions"][0]["status"] = "unknown"
        self.assert_refused(self.verify(project=unknown), "action")
        missing = self.verify(receipt=None)
        self.assertEqual((missing["reason"], missing["span"]), ("invalid_readback", None))

    def test_out_of_scope_forms_overflow_and_malformed_claims_wait(self):
        claim = {"proposal": [5, "hour"], "conditions": ["for a fractional schedule"], "claim_anchors": ["paid leave is"]}
        for selection_id, condition in (("fraction", "fractional schedule"), ("fraction", "range schedule"),
                                        ("mismatch", "mismatched schedule")):
            with self.subTest(condition=condition):
                result = self.verify(selection_id, claim={**claim, "conditions": [condition]})
                self.assertEqual((result["reason"], result["span"]), ("unsupported_quantity_form", None))
        overflow = self.verify("overflow", claim={**claim, "conditions": ["facility period"], "claim_anchors": ["includes"]})
        self.assertEqual((overflow["reason"], overflow["candidate_limit"], overflow["span"]), ("candidate_budget_exceeded", 8, None))
        split = self.verify("split", claim={**claim, "conditions": ["split condition"]})
        self.assertEqual((split["reason"], split["span"]), ("no_scoped_occurrence", None))
        for modification in ({"proposal": [True, "hour"]}, {"conditions": []}, {"claim_anchors": [123]}, {"expected": "supported"}):
            with self.subTest(claim=modification):
                rejected = self.verify(claim={**claim, **modification})
                self.assertEqual((rejected["reason"], rejected["span"]), ("invalid_claim", None))

    def test_http_verifies_only_the_bound_active_saved_selection(self):
        server = self.serve(local_workspace=self.manager, allow_local_actions=True)
        route, headers = "/api/local-workbench/verify-source-claim", self.session(server)
        binding = self.binding()
        body = {key: binding[key] for key in ("project_id", "snapshot_ref", "action_id", "selection_id")}
        body["claim"] = self.claim
        code, verified = self.request(server, route, "POST", body, headers)
        self.assertEqual((code, verified), (200, self.verify()))
        for change, expected in (({"snapshot_ref": "0" * 64}, "STALE_STATE"), ({"selection_id": "missing"}, "INVALID_SOURCE_SELECTION"),
                                 ({"source_id": "notes"}, "INVALID_REQUEST")):
            code, rejected = self.request(server, route, "POST", {**body, **change}, headers)
            self.assertGreaterEqual(code, 400)
            self.assertEqual(rejected["code"], expected)
        self.assertEqual(self.request(server, route, "POST", body, {})[0], 403)
        self.assertEqual(self.project.status(), self.state)

    def assert_refused(self, result, field):
        self.assertEqual((result["status"], result["reason"], result.get("field"), result["span"]),
                         ("waiting", "identity_unconfirmed", field, None))
