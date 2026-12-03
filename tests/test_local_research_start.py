"""Exercise fresh automatic recipe selection and interruption through the normal HTTP API."""

import base64
from concurrent.futures import ThreadPoolExecutor
import hashlib
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import test_local_workbench_http as fixtures
from autoresearch import matbench_steels_adapter as matbench, tabular_quality_adapter as tabular
from autoresearch import m4_transport
from autoresearch import workbench_research_start as intake
from autoresearch.contracts import canonical, fingerprint
from autoresearch.local_workbench import LocalWorkbench


class LocalResearchStartTests(unittest.TestCase):
    serve = fixtures.LocalWorkbenchHTTPTests.serve
    request = fixtures.LocalWorkbenchHTTPTests.request
    session = fixtures.LocalWorkbenchHTTPTests.session
    capture = fixtures.LocalWorkbenchHTTPTests.capture

    def setUp(self):
        self.manager = LocalWorkbench(Path(self.enterContext(tempfile.TemporaryDirectory())) / "manager")
        self.server = self.serve(local_workspace=self.manager, allow_local_actions=True)
        self.headers = self.session(self.server)

    def post(self, command, body, *, code=200, error=None):
        status, response = self.request(self.server, "/api/local-workbench/" + command, "POST", body, self.headers)
        self.assertEqual(status, code, response)
        if error is not None:
            self.assertEqual(response["code"], error)
        return response

    def body(self, request_id="start-study", raw=None, with_evidence=True):
        if raw is None:
            packet, _ = self.capture("id,batch,x,y\na,G,0,1\nb,G,2,0\n")
            raw = canonical(packet).encode("utf-8")
        data = b"The sampling record identifies the original temperature field.\n"
        return {"request_id": request_id, "question": "Which original sampling record explains the temperature field?",
                "source": {"sha256": hashlib.sha256(raw).hexdigest(), "packet_base64": base64.b64encode(raw).decode()},
                "authorization": {"max_actions": 2, "max_tool_calls": 1, "max_evidence_reads": 1, "budget_ref": "local:new-study-test",
                                  "allowed_methods": [matbench.TOOL_ID, tabular.TOOL_ID, "research.source-selection"]},
                "knowledge_scope": {"document_id": None, "source_sha256": hashlib.sha256(data).hexdigest()},
                "evidence": {"sources": [{"id": "record", "file_name": "record.txt", "bytes_base64": base64.b64encode(data).decode(),
                           "url": "urn:test:sampling-record", "media_type": "text/plain", "license_note": "Test publication"}],
                           "selections": [{"id": "exact-record", "source_id": "record", "locator": {"kind": "text_lines", "value": "1"},
                           "claim": "Original record text"}], "remaining_questions": ["Confirm the provenance information."]}
                           if with_evidence else None}

    def test_fresh_source_selects_one_recipe_and_persists_the_grant(self):
        before = self.request(self.server, "/api/local-workbench")[1]
        self.assertTrue(before["research_start"]["enabled"])
        self.assertIsNone(before["active_project_id"])
        body = self.body()
        result = self.post("research-start", body)
        self.assertEqual(result["status"], "completed", result["batch"]["stop"])
        self.assertEqual(result["selection"]["method_id"], tabular.TOOL_ID)
        self.assertEqual(result["selection"]["recipe_id"], "tabular-quality-audit")
        self.assertEqual(result["authorization"]["effective_methods"], [tabular.TOOL_ID, "research.source-selection"])
        self.assertEqual(result["batch"]["usage"], {"local_tool_calls": 1, "evidence_reads": 1})
        self.assertEqual(result["batch"]["budget"]["evidence_read_limit"], 1)
        self.assertIsNotNone(result["batch"]["comparison_sha256"])
        status, receipt = self.request(self.server, "/api/local-workbench/research-start/start-study.json")
        self.assertEqual(status, 200, receipt)
        self.assertEqual(receipt["result"], result)
        self.assertNotIn("packet_base64", canonical(receipt))
        self.assertNotIn("bytes_base64", canonical(receipt))
        self.assertEqual(self.post("research-start-resume", {"request_id": body["request_id"]}), {**result, "replayed": True})
        self.assertEqual(len(self.manager.describe()["projects"]), 1)
        self.post("research-start", {**body, "question": "A different question"}, code=409, error="IDEMPOTENCY_CONFLICT")

    def test_unknown_mixed_and_unauthorized_source_packets_fail_before_intake(self):
        malformed = [(b'{"schema_version":"not-reviewed"}', "UNREVIEWED_SOURCE"),
                     (b'{"schema_version":"tabular-quality-source-v1","schema_version":"matbench-steels-published-source-v1"}', "INVALID_SOURCE")]
        packet, _ = self.capture("id,batch,x,y\na,G,0,1\nb,G,2,0\n")
        malformed.append((canonical({**packet, "steel_folds": {}}).encode(), "EVIDENCE_CHANGED"))
        for raw, expected in malformed:
            with self.subTest(expected):
                rejected = self.post("research-start", self.body(raw=raw), code=400, error=expected)
                self.assertIs(rejected.get("preflight_rejected"), True)
        body = self.body()
        body["authorization"]["allowed_methods"].remove(tabular.TOOL_ID)
        self.post("research-start", body, code=400, error="METHOD_NOT_AUTHORIZED")
        body = self.body()
        body["source"]["sha256"] = "0" * 64
        self.post("research-start", body, code=400, error="EVIDENCE_CHANGED")
        self.assertEqual(self.request(self.server, "/api/local-workbench/research-start/start-study.json")[0], 404)
        self.assertEqual(self.manager.describe()["projects"], [])
        self.assertFalse((self.manager.root / "inputs").exists())

    def test_m4_transport_rejects_unreviewed_or_excessive_data_before_intake(self):
        body = self.body(with_evidence=False)
        raw = base64.b64decode(body["source"]["packet_base64"], validate=True)
        compressed = m4_transport._gzip(raw)
        envelope = {"encoding": m4_transport.ENCODING, "sha256": hashlib.sha256(raw).hexdigest(),
                    "gzip_sha256": hashlib.sha256(compressed).hexdigest(),
                    "packet_base64": base64.b64encode(compressed).decode("ascii")}
        bad_scope = self.post("research-start", {**body, "source": envelope}, code=400, error="UNREVIEWED_SOURCE")
        self.assertIs(bad_scope["preflight_rejected"], True)

        oversized = m4_transport._gzip(b"0" * (m4_transport.MAX_EXPANDED_BYTES + 1))
        envelope.update(sha256=next(iter(m4_transport.REVIEWED)), gzip_sha256=hashlib.sha256(oversized).hexdigest(),
                        packet_base64=base64.b64encode(oversized).decode("ascii"))
        overrun = self.post("research-start", {**body, "source": envelope}, code=413, error="SOURCE_TOO_LARGE")
        self.assertIs(overrun["preflight_rejected"], True)
        self.assertEqual(self.manager.describe()["projects"], [])
        self.assertFalse((self.manager.root / "inputs").exists())
        self.assertEqual(self.request(self.server, "/api/local-workbench/research-start/start-study.json")[0], 404)

    def test_original_intent_is_readable_and_resumes_before_project_publication(self):
        existing = self.post("research-start", self.body("existing-study"))
        body = self.body()
        with patch.object(intake, "_project_for_intent", side_effect=RuntimeError("Interrupted before publication")):
            self.post("research-start", body, code=500, error="LOCAL_COMMAND_FAILED")
        _, receipt = self.request(self.server, "/api/local-workbench/research-start/start-study.json")
        self.assertEqual(receipt["status"], "preparing")
        self.assertIsNone(receipt["intent"]["project_id"])
        pending = self.request(self.server, "/api/local-workbench")[1]["pending_requests"]
        self.assertEqual(pending, [{"command": "research_start", "request_id": "start-study", "status": "preparing", "project_id": None}])
        self.post("select", {"request_id": receipt["intent"]["batch_request_id"], "project_id": existing["project_id"]},
                  code=409, error="IDEMPOTENCY_CONFLICT")
        result = self.post("research-start-resume", {"request_id": body["request_id"]})
        self.assertTrue(result["replayed"])
        self.assertEqual(result["status"], "completed")
        self.assertEqual(len(self.manager.describe()["projects"]), 2)

    def test_occupied_start_batch_identifier_does_not_accept_the_study(self):
        existing = self.post("research-start", self.body("existing-study"))
        body = self.body()
        digest = fingerprint(body)
        self.post("select", {"request_id": "research-start-batch-" + digest[:32], "project_id": existing["project_id"]})
        error = self.post("research-start", body, code=409, error="IDEMPOTENCY_CONFLICT")
        self.assertTrue(error["preflight_rejected"])
        self.assertEqual(self.request(self.server, "/api/local-workbench/research-start/start-study.json")[0], 404)
        self.assertFalse((self.manager.root / "inputs" / digest).exists())
        self.post("research-start", {**body, "request_id": "available-study"})

    def test_inner_result_recovery_does_not_duplicate_actions(self):
        native_save = intake._save

        def interrupted(manager, con, record):
            if record["status"] == "completed":
                raise RuntimeError("Inner command already committed")
            native_save(manager, con, record)

        body = self.body()
        with patch.object(intake, "_save", interrupted):
            self.post("research-start", body, code=500, error="LOCAL_COMMAND_FAILED")
        _, receipt = self.request(self.server, "/api/local-workbench/research-start/start-study.json")
        self.assertEqual(receipt["status"], "incomplete")
        project, _ = self.manager.binding()
        original = project.status()
        self.assertEqual(len(original["actions"]), 1)
        self.assertEqual(len(original["evidence_actions"]), 1)
        root = self.manager.root
        new = self.serve(local_workspace=LocalWorkbench(root), allow_local_actions=True)
        self.server, self.headers = new, self.session(new)
        result = self.post("research-start-resume", {"request_id": body["request_id"]})
        self.assertTrue(result["replayed"])
        self.assertEqual(result["project_id"], original["id"])
        self.assertEqual(project.status(), original)
        self.assertEqual(len(self.manager.describe()["projects"]), 1)

    def test_explicit_companion_reuses_original_resources_and_cannot_be_duplicated(self):
        body = self.body()
        body["authorization"]["max_tool_calls"] = 2
        body["authorization"]["allowed_methods"].append("data.grouped-quality-profile")
        adaptive = self.post("research-start", body)
        self.assertEqual(len(self.manager.describe()["projects"]), 1)
        confirm = {"request_id": "fixed-study", "adaptive_request_id": adaptive["request_id"]}
        fixed = self.post("research-start-compare", confirm)
        self.assertEqual(fixed["adaptive_request_id"], adaptive["request_id"])
        self.assertNotEqual(adaptive["project_id"], fixed["project_id"])
        self.assertIsNotNone(adaptive["batch"]["comparison_sha256"])
        self.assertEqual(adaptive["batch"]["comparison_sha256"], fixed["batch"]["comparison_sha256"])
        self.assertEqual(adaptive["selection"], fixed["selection"])
        self.assertEqual(adaptive["authorization"], fixed["authorization"])
        self.assertEqual(fixed["batch"]["grant"]["mode"], "fixed")
        self.assertEqual(adaptive["batch"]["usage"], {"local_tool_calls": 1, "evidence_reads": 1})
        self.assertEqual(fixed["batch"]["usage"], {"local_tool_calls": 2, "evidence_reads": 0})
        _, original = self.request(self.server, "/api/local-workbench/research-start/start-study.json")
        self.assertEqual(original["comparison_request_id"], fixed["request_id"])
        self.assertEqual(original["result"], adaptive)
        _, companion = self.request(self.server, "/api/local-workbench/research-start/fixed-study.json")
        self.assertEqual(companion["intent"]["adaptive_request_id"], adaptive["request_id"])
        self.assertEqual(self.post("research-start-compare", confirm), {**fixed, "replayed": True})
        self.assertEqual(self.post("research-start-resume", {"request_id": fixed["request_id"]}), {**fixed, "replayed": True})
        self.post("research-start-compare", {**confirm, "request_id": "another-fixed"}, code=409, error="COMPARISON_ALREADY_ACCEPTED")
        self.post("research-start", {**body, "request_id": confirm["request_id"]}, code=409, error="IDEMPOTENCY_CONFLICT")
        self.assertEqual(len(self.manager.describe()["projects"]), 2)

    def test_extended_study_responds_to_actual_profile_and_preserves_the_source_goal(self):
        for label, csv, expected in [
            ("zeros", "id,batch,x,y\na,G,0,1\nb,G,2,0\n", ["data.tabular-quality-audit", "data.grouped-quality-profile", "research.source-selection"]),
            ("clean", "id,batch,x,y\na,G,1,1\nb,G,2,3\n", ["data.tabular-quality-audit", "research.source-selection"]),
        ]:
            with self.subTest(label):
                packet, _ = self.capture(csv)
                body = self.body("observe-" + label, raw=canonical(packet).encode())
                body["question"] = "Where do the zeros concentrate by batch, and what does the original record say?"
                body["authorization"].update(max_actions=5, max_tool_calls=3)
                body["authorization"]["allowed_methods"].append("data.grouped-quality-profile")
                result = self.post("research-start", body)
                batch = result["batch"]
                self.assertEqual([s["method_id"] for s in batch["steps"]], expected)
                self.assertEqual(batch["stop"]["code"], "RESEARCH_CHECKS_COMPLETE")
                self.assertEqual(batch["outcome"]["status"], "checkpoint")
                self.assertEqual(batch["usage"]["evidence_reads"], 1)
                for prior, step in zip(batch["steps"], batch["steps"][1:]):
                    self.assertEqual(step["plan_update"]["based_on_action_id"], prior["response"]["result"]["child"]["id"])
                replay = self.post("research-start-resume", {"request_id": body["request_id"]})
                self.assertEqual(replay, {**result, "replayed": True})

    def test_study_checks_only_the_metric_and_scope_asked_about(self):
        from autoresearch import workbench_study_plan as planner

        source = {"section": "19.01", "archive_url": "https://www.govinfo.gov/bulkdata/CFR/2025/title-17/CFR-2025-title17-vol1.xml"}
        for question, expected in (
                ("Is § 19.01 marked Reserved?", True),
                ("What is the official heading of § 19.01 in the 2025 GovInfo CFR Title 17 Volume 1?", True),
                ("What is the official heading of § 19.01 and does it waive any reporting obligations?", False),
                ("What is the official effect of § 19.01 in the 2025 GovInfo CFR Title 17 Volume 1?", False),
                ("In the 2025 GovInfo CFR Title 17 Volume 1, what heading does § 19.01 show and in which group are zero direct paragraph counts concentrated?", True),
                ("在2025年GovInfo CFR第17篇第1卷中，第19.01条是否标为保留？", True),
                ("第19.01条是否标为保留，并且直接段落计数为零的条目集中在哪些组别？", True),
                ("How many sections are marked reserved, including § 19.01?", False),
                ("Is § 19.01 marked Reserved, and how many other sections are reserved?", False),
                ("第19.01条是否标为保留，并且全卷还有多少个保留条目？", False)):
            with self.subTest(question=question):
                self.assertEqual(planner._structural_scope(question, source), expected)
        audit = {"profile": {"numeric_columns": [{"name": "paragraph_count", "counts": {"zero": 0, "empty": 2}},
                                                  {"name": "table_count", "counts": {"zero": 6}}]}}
        self.assertFalse(planner._has_group_event(audit, "Where do direct paragraph-count zeros concentrate?"))
        self.assertFalse(planner._has_group_event(audit, "直接段落计数为零的条目集中在哪些组别？"))
        self.assertTrue(planner._has_group_event(audit, "Where do table-count zeros concentrate?"))

    def test_unscoped_grouped_feedback_executes_and_preserves_open_questions(self):
        body = self.body("group-zeros", with_evidence=False)
        body["knowledge_scope"] = None
        body["question"] = "Which batches contain the observed zero values?"
        body["authorization"]["max_tool_calls"] = 2
        body["authorization"]["allowed_methods"].append("data.grouped-quality-profile")
        result = self.post("research-start", body)
        self.assertEqual(result["status"], "completed", result["batch"]["stop"])
        first, second = result["batch"]["steps"]
        self.assertEqual(second["method_id"], "data.grouped-quality-profile")
        self.assertEqual(second["based_on_action_id"], first["response"]["result"]["child"]["id"])
        self.assertEqual(result["batch"]["usage"], {"local_tool_calls": 2, "evidence_reads": 0})
        self.assertTrue(result["batch"]["remaining_questions"])
        replay = self.post("research-start-resume", {"request_id": body["request_id"]})
        self.assertEqual(replay, {**result, "replayed": True})

    def test_two_action_conditional_study_runs_only_the_audit_selected_method(self):
        packet, _ = self.capture("id,batch,x,y\na,G,NA,1\nb,G,1,2\nc,H,2,4\nd,H,3,6\n")
        raw = canonical(packet).encode()
        group = "data.grouped-quality-profile"
        association = "data.numeric-association"
        for condition, expected, counts in (
            ("x values are missing", group, {"empty": 0, "declared_missing": 1}),
            ("zero x values occur", association, {"zero": 0}),
        ):
            with self.subTest(condition=condition):
                body = self.body(f"conditional-{expected}", raw=raw, with_evidence=False)
                body.update(question=f"Are x and y associated in this captured table? If {condition}, "
                                     "profile groups. Otherwise estimate their Pearson correlation.",
                            knowledge_scope=None)
                body["authorization"].update(max_tool_calls=2, max_evidence_reads=0,
                                             allowed_methods=[tabular.TOOL_ID, group, association])
                result = self.post("research-start", body)
                batch = result["batch"]
                self.assertEqual([step["method_id"] for step in batch["steps"]], [tabular.TOOL_ID, expected])
                self.assertEqual(batch["usage"], {"local_tool_calls": 2, "evidence_reads": 0})
                self.assertEqual(batch["stop"]["code"], "RESEARCH_OBJECTIVE_MET")
                observed = batch["outcome"]["findings"]["conditional_quality"]
                self.assertEqual(observed["observed_counts"], counts)
                self.assertEqual(observed["selected_method_id"], expected)
                self.assertEqual(observed["action_id"], batch["steps"][1]["response"]["result"]["child"]["id"])
                self.assertEqual(self.post("research-start-resume", {"request_id": body["request_id"]}),
                                 {**result, "replayed": True})

    def test_conditional_study_does_not_certify_an_unbound_population(self):
        body = self.body("conditional-unbound", with_evidence=False)
        body.update(question="Are x and y associated in cases from Japan after weighting? "
                             "If zero x values occur, profile groups. Otherwise estimate their Pearson correlation.",
                    knowledge_scope=None)
        body["authorization"].update(max_tool_calls=2, max_evidence_reads=0, allowed_methods=[
            tabular.TOOL_ID, "data.grouped-quality-profile", "data.numeric-association"])
        batch = self.post("research-start", body)["batch"]
        self.assertNotIn("conditional_quality", batch.get("research_plan") or {})
        self.assertNotIn("conditional_quality", (batch.get("outcome") or {}).get("findings", {}))
        self.assertNotEqual(batch["stop"]["code"], "RESEARCH_OBJECTIVE_MET")

    def test_missing_evidence_stop_can_be_compared_with_one_fixed_companion(self):
        body = self.body("missing", with_evidence=False)
        body["authorization"]["max_tool_calls"] = 2
        body["authorization"]["allowed_methods"].append("data.grouped-quality-profile")
        waiting = self.post("research-start", body)
        self.assertEqual(waiting["status"], "waiting")
        self.assertEqual(waiting["batch"]["stop"]["code"], "MISSING_EVIDENCE")
        self.assertTrue(waiting["batch"]["stop"]["missing_evidence"])
        self.assertEqual(waiting["batch"]["usage"], {"local_tool_calls": 1, "evidence_reads": 0})
        confirm = {"request_id": "missing-fixed", "adaptive_request_id": waiting["request_id"]}
        fixed = self.post("research-start-compare", confirm)
        self.assertEqual(fixed["status"], "completed")
        self.assertEqual(fixed["batch"]["usage"], {"local_tool_calls": 2, "evidence_reads": 0})
        self.assertEqual(fixed["authorization"], waiting["authorization"])
        self.assertEqual(fixed["batch"]["comparison_sha256"], waiting["batch"]["comparison_sha256"])
        _, original = self.request(self.server, "/api/local-workbench/research-start/missing.json")
        self.assertEqual(original["status"], "completed")
        self.assertEqual(original["result"], waiting)
        self.assertEqual(original["comparison_request_id"], fixed["request_id"])
        self.assertEqual(self.post("research-start-compare", confirm), {**fixed, "replayed": True})
        self.post("research-start-compare", {**confirm, "request_id": "another-fixed"},
                  code=409, error="COMPARISON_ALREADY_ACCEPTED")
        self.assertEqual(self.request(self.server, "/api/local-workbench/research-start/another-fixed.json")[0], 404)
        self.assertEqual(len(self.manager.describe()["projects"]), 2)

    def test_comparison_links_distinguish_native_studies_with_identical_inputs(self):
        body = self.body()
        body["authorization"]["max_tool_calls"] = 2
        body["authorization"]["allowed_methods"].append("data.grouped-quality-profile")
        expected, fingerprints, paired = {}, set(), []
        for number in (1, 2):
            adaptive = self.post("research-start", {**body, "request_id": f"start-{number}"})
            fixed = self.post("research-start-compare", {"request_id": f"fixed-{number}", "adaptive_request_id": adaptive["request_id"]})
            first, second = adaptive["batch_request_id"], fixed["batch_request_id"]
            expected.update({first: second, second: first})
            fingerprints.update(result["batch"]["comparison_sha256"] for result in (adaptive, fixed))
            paired.append((adaptive, fixed))
        standalone = self.post("research-start", {**body, "request_id": "start-unpaired"})
        self.assertEqual(fingerprints, {standalone["batch"]["comparison_sha256"]})
        expected[standalone["batch_request_id"]] = None
        rows = self.manager.describe()["recipe_batches"]
        self.assertEqual({row["request_id"]: row["comparison_batch_request_id"] for row in rows}, expected)
        # Start unrelated work so both entries of the first pair fall outside the recent list.
        noise = self.body(with_evidence=False)
        noise["authorization"]["max_actions"] = 1
        for number in range(5):
            self.post("research-start", {**noise, "request_id": f"new-study-{number}"})
        old_adaptive, old_fixed = paired[0]
        old_ids = {result["batch_request_id"] for result in paired[0]}
        recent_ids = {row["request_id"] for row in self.manager.describe()["recipe_batches"]}
        self.assertFalse(old_ids & recent_ids)
        self.post("select", {"request_id": "open-old-comparison", "project_id": old_fixed["project_id"]})
        restored = {row["request_id"]: row["comparison_batch_request_id"] for row in self.manager.describe()["recipe_batches"]}
        self.assertEqual(restored[old_adaptive["batch_request_id"]], old_fixed["batch_request_id"])
        self.assertEqual(restored[old_fixed["batch_request_id"]], old_adaptive["batch_request_id"])

    def test_unapproved_second_action_cannot_be_compared(self):
        body = self.body("unapproved", with_evidence=False)
        body["authorization"]["allowed_methods"].remove("research.source-selection")
        result = self.post("research-start", body)
        self.assertEqual(result["status"], "not_authorized")
        self.post("research-start-compare", {"request_id": "unapproved-fixed", "adaptive_request_id": "unapproved"},
                  code=409, error="COMPARISON_NOT_AVAILABLE")
        self.assertEqual(self.request(self.server, "/api/local-workbench/research-start/unapproved-fixed.json")[0], 404)
        self.assertEqual(len(self.manager.describe()["projects"]), 1)

    def test_failed_action_cannot_be_compared(self):
        with patch.object(tabular, "execute", side_effect=RuntimeError("Deliberate local tool failure")):
            failed = self.post("research-start", self.body("failed", with_evidence=False))
        self.assertEqual(failed["status"], "failed")
        self.assertEqual(failed["batch"]["stop"]["code"], "TOOL_FAILED")
        self.post("research-start-compare", {"request_id": "failed-fixed", "adaptive_request_id": "failed"},
                  code=409, error="COMPARISON_NOT_AVAILABLE")
        self.assertEqual(self.request(self.server, "/api/local-workbench/research-start/failed-fixed.json")[0], 404)
        self.assertEqual(len(self.manager.describe()["projects"]), 1)

    def test_companion_preserves_accepted_owner_on_interruption(self):
        adaptive = self.post("research-start", self.body())
        confirm = {"request_id": "fixed-pending", "adaptive_request_id": adaptive["request_id"]}
        with patch.object(intake, "_project_for_intent", side_effect=RuntimeError("Interrupted before publication")):
            self.post("research-start-compare", confirm, code=500, error="LOCAL_COMMAND_FAILED")
        _, parent = self.request(self.server, "/api/local-workbench/research-start/start-study.json")
        _, pending = self.request(self.server, "/api/local-workbench/research-start/fixed-pending.json")
        self.assertEqual(parent["comparison_request_id"], "fixed-pending")
        self.assertEqual(pending["status"], "preparing")
        self.assertIsNone(pending["intent"]["project_id"])
        self.post("select", {"request_id": pending["intent"]["batch_request_id"], "project_id": adaptive["project_id"]},
                  code=409, error="IDEMPOTENCY_CONFLICT")
        self.post("research-start-compare", {**confirm, "request_id": "different-fixed"},
                  code=409, error="COMPARISON_ALREADY_ACCEPTED")
        fixed = self.post("research-start-resume", {"request_id": confirm["request_id"]})
        self.assertTrue(fixed["replayed"])
        self.assertEqual(adaptive["batch"]["comparison_sha256"], fixed["batch"]["comparison_sha256"])
        self.assertEqual(fixed["batch"]["grant"]["mode"], "fixed")
        self.assertEqual(len(self.manager.describe()["projects"]), 2)

    def test_concurrent_confirmations_share_one_fixed_owner(self):
        adaptive = self.post("research-start", self.body())
        base = {"adaptive_request_id": adaptive["request_id"]}

        def confirm(request_id):
            status, _ = self.request(self.server, "/api/local-workbench/research-start-compare", "POST",
                                     {**base, "request_id": request_id}, self.headers)
            return status, request_id

        with ThreadPoolExecutor(max_workers=2) as executor:
            res = list(executor.map(confirm, ("fixed-a", "fixed-b")))
        self.assertEqual(sorted(status for status, _ in res), [200, 409])
        failed = next(request_id for status, request_id in res if status == 409)
        self.post("research-start-compare", {**base, "request_id": failed}, code=409, error="COMPARISON_ALREADY_ACCEPTED")
        self.assertEqual(len(self.manager.describe()["projects"]), 2)

    def test_matbench_availability_is_checked_before_a_fresh_intent(self):
        packet = {"schema_version": matbench.SOURCE_SCHEMA, "scope": matbench.SCOPE,
                  "snapshot_sha256": "1" * 64, "steel_folds": {"test": []}}
        body = self.body(raw=canonical(packet).encode(), with_evidence=False)
        with patch.object(matbench, "load_source", return_value=packet), patch.object(
                matbench.scoring, "official_backend", side_effect=ImportError("missing")) as backend:
            error = self.post("research-start", body, code=400, error="MATBENCH_SCORER_UNAVAILABLE")
        backend.assert_called_once_with(packet["steel_folds"])
        self.assertTrue(error["preflight_rejected"])
        self.assertIn("pinned Matbench", error["message"])
        self.assertEqual(self.request(self.server, "/api/local-workbench/research-start/start-study.json")[0], 404)
        self.assertEqual(self.manager.describe()["projects"], [])
        self.assertEqual(self.manager.describe()["pending_requests"], [])
        self.assertFalse((self.manager.root / "inputs").exists())
        self.assertFalse((self.manager.root / "projects").exists())
