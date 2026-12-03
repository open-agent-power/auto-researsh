"""Verify same-project exact original continuation through the Workbench HTTP API."""

import unittest
from unittest.mock import patch

import test_local_research_start as fixtures
from autoresearch import workbench_research_supply as supply
from autoresearch.contracts import canonical, fingerprint
from autoresearch.local_workbench import LocalWorkbench


class LocalResearchSupplyTests(unittest.TestCase):
    setUp = fixtures.LocalResearchStartTests.setUp
    serve = fixtures.LocalResearchStartTests.serve
    request = fixtures.LocalResearchStartTests.request
    session = fixtures.LocalResearchStartTests.session
    capture = fixtures.LocalResearchStartTests.capture
    post = fixtures.LocalResearchStartTests.post
    start_body = fixtures.LocalResearchStartTests.body

    def waiting(self, **settings):
        original = self.start_body()
        evidence, original["evidence"] = original["evidence"], None
        original.update(settings)
        adaptive = self.post("research-start", original)
        self.assertEqual(adaptive["status"], "waiting")
        self.assertEqual(adaptive["batch"]["stop"]["code"], "MISSING_EVIDENCE")
        return adaptive, {"request_id": "supply-original", "adaptive_request_id": adaptive["request_id"], "evidence": evidence}

    def receipt(self, request_id, *, code=200, route="research-start-supply"):
        status, record = self.request(self.server, f"/api/local-workbench/{route}/{request_id}.json")
        self.assertEqual(status, code, record)
        return record

    def test_exact_original_continues_same_project_once_with_no_score_retry(self):
        adaptive, body = self.waiting()
        original = self.receipt(adaptive["request_id"], route="research-start")
        project, _ = self.manager.binding()
        before = project.status()
        result = self.post("research-start-supply", body)
        self.assertEqual(result["status"], "completed")
        self.assertEqual(result["project_id"], adaptive["project_id"])
        self.assertEqual(result["adaptive_request_id"], adaptive["request_id"])
        self.assertEqual(result["batch"]["usage"], {"local_tool_calls": 0, "evidence_reads": 1})
        self.assertEqual(result["batch"]["budget"]["local_tool_calls_used"], 1)
        self.assertEqual(result["batch"]["budget"]["evidence_reads_used"], 1)
        self.assertEqual(len(result["batch"]["steps"]), 1)
        self.assertEqual(result["batch"]["steps"][0]["method_id"], "research.source-selection")
        self.assertEqual(project.status()["actions"], before["actions"])
        self.assertEqual(len(project.status()["evidence_actions"]), 1)
        linked = self.receipt(adaptive["request_id"], route="research-start")
        self.assertEqual(linked, {**original, "supply_request_id": body["request_id"]})
        receipt = self.receipt(body["request_id"])
        self.assertEqual(receipt["result"], result)
        self.assertNotIn("bytes_base64", canonical(receipt))
        self.assertEqual(self.post("research-start-supply", body), {**result, "replayed": True})
        self.post("research-start-supply", {**body, "request_id": "different-supply"}, code=409, error="SUPPLY_ALREADY_ACCEPTED")
        self.receipt("different-supply", code=404)
        self.assertEqual(len(self.manager.describe()["projects"]), 1)

    def test_recovery_after_core_result_uses_the_original_read(self):
        adaptive, body = self.waiting()
        save = supply._save

        def interrupted(manager, connection, record):
            if record["status"] == "completed":
                raise RuntimeError("Stopped after the source action committed")
            save(manager, connection, record)

        with patch.object(supply, "_save", interrupted):
            self.post("research-start-supply", body, code=500, error="LOCAL_COMMAND_FAILED")
        project, _ = self.manager.binding()
        before = project.status()
        self.assertEqual(before["budget"]["evidence_reads_used"], 1)
        self.assertEqual(self.receipt(body["request_id"])["status"], "preparing")
        pending = self.request(self.server, "/api/local-workbench")[1]["pending_requests"]
        self.assertEqual(pending, [{"request_id": body["request_id"], "command": "research_supply", "status": "preparing",
                                    "project_id": adaptive["project_id"], "adaptive_request_id": adaptive["request_id"]}])
        self.post("research-start-supply", {**body, "request_id": "second-supply"}, code=409, error="SUPPLY_ALREADY_ACCEPTED")
        self.server = self.serve(local_workspace=LocalWorkbench(self.manager.root), allow_local_actions=True)
        self.headers = self.session(self.server)
        resumed = self.post("research-start-supply-resume", {"request_id": body["request_id"]})
        self.assertTrue(resumed["replayed"])
        self.assertEqual(resumed["status"], "completed")
        self.assertEqual(project.status(), before)
        self.assertEqual(self.receipt(body["request_id"])["status"], "completed")

    def test_recovery_before_batch_dispatch_reuses_only_the_frozen_source(self):
        adaptive, body = self.waiting()
        project, _ = self.manager.binding()
        before = project.status()
        with patch.object(self.manager, "_run_batch", side_effect=RuntimeError("Stopped before dispatch")):
            self.post("research-start-supply", body, code=500, error="LOCAL_COMMAND_FAILED")
        pending = self.receipt(body["request_id"])
        self.assertEqual(pending["status"], "preparing")
        self.assertEqual(self.receipt(adaptive["request_id"], route="research-start")["supply_request_id"], body["request_id"])
        self.assertEqual(project.status(), before)
        self.post("select", {"request_id": pending["intent"]["batch_request_id"], "project_id": adaptive["project_id"]},
                  code=409, error="IDEMPOTENCY_CONFLICT")
        changed_evidence = {**body["evidence"], "remaining_questions": ["A changed upload"]}
        self.post("research-start-supply", {**body, "evidence": changed_evidence}, code=409, error="IDEMPOTENCY_CONFLICT")
        result = self.post("research-start-supply-resume", {"request_id": body["request_id"]})
        self.assertTrue(result["replayed"])
        self.assertEqual(result["batch"]["usage"], {"local_tool_calls": 0, "evidence_reads": 1})
        self.assertEqual(project.status()["actions"], before["actions"])

    def test_existing_batch_identifier_collision_cannot_claim_the_waiting_study(self):
        adaptive, body = self.waiting()
        collision = "research-supply-batch-" + fingerprint(body)[:32]
        self.post("select", {"request_id": collision, "project_id": adaptive["project_id"]})
        error = self.post("research-start-supply", body, code=409, error="IDEMPOTENCY_CONFLICT")
        self.assertTrue(error["preflight_rejected"])
        self.receipt(body["request_id"], code=404)
        self.assertNotIn("supply_request_id", self.receipt(adaptive["request_id"], route="research-start"))
        result = self.post("research-start-supply", {**body, "request_id": "unused-supply"})
        self.assertEqual(result["batch"]["usage"], {"local_tool_calls": 0, "evidence_reads": 1})

    def test_wrong_original_has_no_intent_or_consumed_read(self):
        adaptive, body = self.waiting()
        project, _ = self.manager.binding()
        before = project.status()
        body["evidence"]["sources"][0]["bytes_base64"] = "bm90IHRoZSBvcmlnaW5hbCBmaWxlCg=="
        error = self.post("research-start-supply", body, code=400, error="INVALID_SOURCE_SELECTION")
        self.assertTrue(error["preflight_rejected"])
        self.receipt(body["request_id"], code=404)
        self.assertNotIn("supply_request_id", self.receipt(adaptive["request_id"], route="research-start"))
        self.assertEqual(project.status(), before)

    def test_stale_project_has_no_intent_or_consumed_read(self):
        _, body = self.waiting()
        project, _ = self.manager.binding()
        before = project.status()
        project.limit_evidence_budget(request_id="separate-budget-request", expected_limit=1, new_limit=0,
                                      expected_state_version=before["state_version"], reason="Deliberate state change in this test.")
        changed = project.status()
        error = self.post("research-start-supply", body, code=409, error="STALE_STATE")
        self.assertTrue(error["preflight_rejected"])
        self.receipt(body["request_id"], code=404)
        self.assertEqual(project.status(), changed)

    def test_an_unscoped_evidence_gap_cannot_accept_a_uploaded_original(self):
        _, body = self.waiting(knowledge_scope=None)
        error = self.post("research-start-supply", body, code=409, error="SUPPLY_NOT_AVAILABLE")
        self.assertTrue(error["preflight_rejected"])
        self.receipt(body["request_id"], code=404)

    def test_locator_preview_is_discoverable_and_reads_only_native_matbench(self):
        adaptive, _ = self.waiting()
        before = self.receipt(adaptive["request_id"], route="research-start")
        project, _ = self.manager.binding()
        snapshot = project.status()
        discovery = self.request(self.server, "/api/local-workbench")[1]["research_start"]
        self.assertTrue(discovery["matbench_locator_enabled"])
        body = {"adaptive_request_id": adaptive["request_id"], "original_base64": "", "companion_base64": ""}
        self.post("research-start-supply-preview", body, code=409, error="SUPPLY_NOT_AVAILABLE")
        self.post("research-start-supply-preview", {**body, "row_id": "mb-steels-101"}, code=400, error="INVALID_REQUEST")
        self.assertEqual(self.receipt(adaptive["request_id"], route="research-start"), before)
        self.assertEqual(project.status(), snapshot)

    def test_saved_matbench_fields_refuse_other_domains_and_unrelated_actions(self):
        adaptive, body = self.waiting()
        result = self.post("research-start-supply", body)
        source = result["batch"]["steps"][0]["parent"]["result"]["child"]["id"]
        score = adaptive["batch"]["steps"][0]["parent"]["result"]["child"]["id"]
        path = "/api/local-workbench/recipe-batch/" + result["batch_request_id"] + "/matbench-fields/"
        code, rejected = self.request(self.server, path + source + ".json")
        self.assertEqual(code, 200)
        self.assertEqual((rejected["status"], rejected["reason"], rejected["fields"], rejected["citation"]),
                         ("waiting", "unsupported_source_scope", {}, None))
        self.assertEqual(self.request(self.server, path + score + ".json")[0], 404)
