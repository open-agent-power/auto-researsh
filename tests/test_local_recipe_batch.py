"""Exercise one frozen authorization through the native workbench transport."""

import base64
import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.request import urlopen

import test_local_workbench_http as fixtures
from autoresearch import grouped_quality_adapter as grouped, tabular_quality_adapter as tabular
from autoresearch import workbench_recipe_batch as policy
from autoresearch.local_workbench import LocalWorkbench, recipe_batch_code_identity
from autoresearch.project_controller import ProjectController
from autoresearch.research_project import ResearchProject


class LocalRecipeBatchTests(unittest.TestCase):
    serve = fixtures.LocalWorkbenchHTTPTests.serve
    request = fixtures.LocalWorkbenchHTTPTests.request
    session = fixtures.LocalWorkbenchHTTPTests.session
    capture = fixtures.LocalWorkbenchHTTPTests.capture
    input_body = fixtures.LocalWorkbenchHTTPTests.input_body

    def setUp(self):
        self.manager = LocalWorkbench(Path(self.enterContext(tempfile.TemporaryDirectory())) / "manager")
        self.server = self.serve(local_workspace=self.manager, allow_local_actions=True)
        self.headers = self.session(self.server)

    def post(self, route, body):
        status, value = self.request(self.server, "/api/local-workbench/" + route, "POST", body, self.headers)
        self.assertEqual(status, 200, value)
        return value

    def grant(self, name, mode="adaptive", with_evidence=True):
        original = b"The original laboratory record describes the yield strength temperature.\n"
        self.post("create", {**self.input_body(), "request_id": "intake-" + name})
        project, _ = self.manager.binding()
        state = project.status()
        body = {"request_id": name, "project_id": state["id"], "expected_state_version": state["state_version"],
                "question": "How does the laboratory record describe the yield strength temperature?", "mode": mode,
                "max_actions": 2, "allowed_methods": [tabular.TOOL_ID, grouped.TOOL_ID, "research.source-selection"],
                "source_receipt_sha256s": [],
                "knowledge_scope": {"document_id": None, "source_sha256": hashlib.sha256(original).hexdigest()}}
        if with_evidence:
            body["evidence"] = {"sources": [{"id": "original", "file_name": "original.txt",
                "bytes_base64": base64.b64encode(original).decode(), "url": "urn:original:laboratory-record",
                "media_type": "text/plain", "license_note": "Test original"}], "selections": [{"id": "temperature",
                "source_id": "original", "locator": {"kind": "text_lines", "value": "1"}, "claim": "Record temperature wording"}],
                "remaining_questions": ["Which stage does the temperature apply to?"]}
        return project, body

    def test_pair_uses_same_grant_and_restores_original_sources(self):
        project, body = self.grant("adapt")
        result = self.post("recipe-batch", body)
        state = project.status()
        self.assertEqual(result["status"], "completed", result["batch"]["stop"])
        self.assertEqual(result["batch"]["usage"], {"local_tool_calls": 1, "evidence_reads": 1})
        first, second = result["batch"]["steps"]
        self.assertEqual(second["based_on_action_id"], first["response"]["result"]["child"]["id"])
        self.assertEqual(second["recipe_decision"]["recipe_id"], "cited-document-source-review")
        hit, = result["batch"]["knowledge"]["evidence"]
        self.assertEqual(hit["source"]["sha256"], body["knowledge_scope"]["source_sha256"])
        self.assertEqual(result["batch"]["remaining_questions"], body["evidence"]["remaining_questions"])
        self.assertEqual(len(state["evidence_registrations"]), 1)
        fixed_project, fixed = self.grant("fixed", mode="fixed")
        comparison = self.post("recipe-batch", fixed)
        self.assertEqual(comparison["status"], "completed", comparison["batch"]["stop"])
        self.assertEqual(comparison["batch"]["usage"], {"local_tool_calls": 2, "evidence_reads": 0})
        self.assertEqual(result["batch"]["comparison_sha256"], comparison["batch"]["comparison_sha256"])
        self.assertIsNotNone(result["batch"]["comparison_sha256"])
        self.assertEqual(len(fixed_project.status()["evidence_sources"]), 0)
        status, record = self.request(self.server, "/api/local-workbench/recipe-batch/adapt.json")
        self.assertEqual(status, 200, record)
        self.assertNotIn("evidence", record["body"])
        self.assertTrue(record["body"]["evidence_attached"])
        self.assertEqual(record["result"], result)
        source_action_id = second["response"]["result"]["child"]["id"]
        source_path = f"/api/local-workbench/recipe-batch/adapt/artifacts/{source_action_id}.json"
        status, artifact = self.request(self.server, source_path)
        self.assertEqual(status, 200, artifact)
        self.assertEqual(artifact["action_id"], source_action_id)
        self.assertEqual(artifact["sha256"], second["response"]["result"]["child"]["result_sha256"])
        self.assertEqual(self.request(self.server, source_path.replace("/adapt/", "/fixed/"))[0], 404)
        original_path = f"/api/local-workbench/recipe-batch/adapt/originals/{source_action_id}/original"
        with urlopen(f"http://127.0.0.1:{self.server.server_port}{original_path}", timeout=5) as downloaded:
            self.assertEqual(downloaded.headers.get_content_type(), "application/octet-stream")
            self.assertEqual(downloaded.read(), base64.b64decode(body["evidence"]["sources"][0]["bytes_base64"]))
        for wrong in (original_path.replace("/adapt/", "/fixed/"), original_path.replace(source_action_id, first["response"]["result"]["child"]["id"]),
                      original_path.removesuffix("original") + "another"):
            self.assertEqual(self.request(self.server, wrong)[0], 404)
        replay = self.post("recipe-batch-resume", {key: body[key] for key in ("request_id", "project_id")})
        self.assertEqual(replay, {**result, "replayed": True})
        self.assertEqual(project.status(), state)
        self.assertEqual(len(self.manager.describe()["recipe_batches"]), 2)
        self.assertEqual(self.manager.describe()["batches"], [])

    def test_missing_original_stops_without_read_or_group_fallback(self):
        project, body = self.grant("missing", with_evidence=False)
        result = self.post("recipe-batch", body)
        self.assertEqual(result["status"], "waiting", result["batch"]["stop"])
        self.assertEqual(result["batch"]["stop"]["code"], "MISSING_EVIDENCE")
        self.assertIn(body["knowledge_scope"]["source_sha256"], result["batch"]["stop"]["missing_evidence"][0])
        self.assertEqual(result["batch"]["usage"], {"local_tool_calls": 1, "evidence_reads": 0})
        state = project.status()
        self.assertEqual([row["command"] for row in state["actions"]], [tabular.TOOL_ID])
        self.assertEqual(state["evidence_actions"], [])

    def test_scope_selects_only_the_authorized_original_and_does_not_repeat_an_extraction(self):
        project, body = self.grant("scoped")
        self.post("recipe-batch", {**{key: value for key, value in body.items() if key != "evidence"}, "max_actions": 1})
        receipts = []
        for name, evidence in [("distractor", {**body["evidence"], "sources": [{**body["evidence"]["sources"][0],
                                "bytes_base64": base64.b64encode(b"An unrelated record.\n").decode()}]}),
                               ("exact", body["evidence"])]:
            state = project.status()
            registered = self.post("evidence", {"request_id": "intake-" + name, "project_id": state["id"],
                "expected_state_version": state["state_version"], "task_ref": state["evidence_task_ref"],
                "contributor": {"role": "teammate", "label": "Fixture"}, **evidence})
            receipts.append(registered["registration"]["receipt_snapshot_sha256"])
        del body["evidence"]
        body.update(request_id="scoped-read", expected_state_version=project.status()["state_version"], source_receipt_sha256s=receipts)
        result = self.post("recipe-batch", body)
        self.assertEqual(len(result["batch"]["steps"]), 1)
        self.assertEqual(result["batch"]["steps"][0]["parameters"]["receipt_snapshot_sha256"], receipts[1])
        self.assertIsNone(result["batch"]["comparison_sha256"])
        hit, = result["batch"]["knowledge"]["evidence"]
        doc = hit["source"]["metadata"]["action_id"] + ":temperature"
        exact = {**body, "request_id": "exact-document", "expected_state_version": project.status()["state_version"],
                 "knowledge_scope": {**body["knowledge_scope"], "document_id": doc}}
        result = self.post("recipe-batch", exact)
        self.assertEqual(result["batch"]["stop"]["code"], "SOURCE_ALREADY_EXTRACTED")
        self.assertEqual(result["batch"]["usage"]["evidence_reads"], 0)
        self.assertEqual(len(project.status()["evidence_actions"]), 1)

    def test_recovery_after_registration_commit_uses_same_request(self):
        project, body = self.grant("interrupted")
        original = ResearchProject.register_evidence

        def interruption(project, **kwargs):
            original(project, **kwargs)
            raise RuntimeError("Simulated process interruption after commit")

        with patch.object(ResearchProject, "register_evidence", interruption):
            stopped = self.post("recipe-batch", body)
        self.assertEqual(stopped["status"], "needs_review")
        self.assertEqual(len(project.status()["evidence_registrations"]), 1)
        resumed = self.post("recipe-batch-resume", {key: body[key] for key in ("request_id", "project_id")})
        self.assertEqual(resumed["status"], "completed", resumed["batch"]["stop"])
        self.assertEqual(resumed["batch"]["usage"], {"local_tool_calls": 1, "evidence_reads": 1})
        state = project.status()
        self.assertEqual((len(state["actions"]), len(state["evidence_registrations"]), len(state["evidence_actions"])), (1, 1, 1))

    def test_changed_recipe_policy_stops_replay_and_changes_new_pair_identity(self):
        project, body = self.grant("changed-policy")
        original = LocalWorkbench._plan_recipe_batch

        def stop_before_second(manager, project, controller, state, record):
            if record["steps"]:
                raise RuntimeError("Simulated interruption after the first result")
            return original(manager, project, controller, state, record)

        with patch.object(LocalWorkbench, "_plan_recipe_batch", stop_before_second):
            stopped = self.post("recipe-batch", body)
        self.assertEqual(stopped["status"], "needs_review")
        before = project.status()
        self.assertEqual(len(before["actions"]), 1)

        changed = self.manager.root.parent / "changed-policy.py"
        changed.write_bytes(Path(policy.__file__).read_bytes() + b"\n# Changed recipe policy\n")
        with patch.object(policy, "__file__", str(changed)):
            resumed = self.post("recipe-batch-resume", {key: body[key] for key in ("request_id", "project_id")})
            self.assertEqual((resumed["status"], resumed["batch"]["stop"]["code"]), ("needs_review", "CODE_CHANGED"))
            self.assertEqual(resumed["batch"]["usage"], {"local_tool_calls": 1, "evidence_reads": 0})
            self.assertEqual(project.status(), before)
            with patch("autoresearch.local_workbench._RECIPE_BATCH_BOOT_IDENTITY", recipe_batch_code_identity()):
                _, fixed = self.grant("changed-policy-new", mode="fixed")
                result = self.post("recipe-batch", fixed)
            self.assertEqual(result["status"], "completed")
            self.assertNotEqual(result["batch"]["comparison_sha256"], stopped["batch"]["comparison_sha256"])

    def test_interrupted_controller_finish_counts_child_once_before_and_after_resume(self):
        project, body = self.grant("controller-interrupted")
        original = ProjectController._finish

        def stop_after_child(controller, parent, **kwargs):
            if (kwargs.get("child") or {}).get("status") == "completed":
                raise RuntimeError("Simulated interruption after core action commit")
            return original(controller, parent, **kwargs)

        with patch.object(ProjectController, "_finish", stop_after_child):
            stopped = self.post("recipe-batch", body)
        self.assertEqual(stopped["status"], "needs_review")
        self.assertEqual(stopped["batch"]["usage"], {"local_tool_calls": 1, "evidence_reads": 0})
        before = project.status()
        self.assertEqual(len(before["actions"]), 1)

        resumed = self.post("recipe-batch-resume", {key: body[key] for key in ("request_id", "project_id")})
        self.assertEqual(resumed["status"], "completed", resumed["batch"]["stop"])
        self.assertEqual(resumed["batch"]["usage"], {"local_tool_calls": 1, "evidence_reads": 1})
        self.assertEqual(project.status()["actions"], before["actions"])
