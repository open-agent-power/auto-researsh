"""Verify private CSV intake, role binding and owner-bound recovery over the local HTTP API."""
import base64
from contextlib import closing
from hashlib import sha256
from http.client import HTTPConnection
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from autoresearch import workbench_private_csv as private_csv, workbench_prediction_experiment as experiment
from autoresearch import project_private_csv_oks
from autoresearch.contracts import canonical
from autoresearch.local_workbench import LocalWorkbench
import test_local_research_start as fixtures


class PrivateCSVTests(unittest.TestCase):
    serve = fixtures.LocalResearchStartTests.serve
    request = fixtures.LocalResearchStartTests.request
    session = fixtures.LocalResearchStartTests.session
    post = fixtures.LocalResearchStartTests.post

    def setUp(self):
        self.manager = LocalWorkbench(Path(self.enterContext(tempfile.TemporaryDirectory())) / "manager")
        self.server = self.serve(local_workspace=self.manager, allow_local_actions=True)
        self.headers = self.session(self.server)

    def study(self, question, *, name="private-engineering", chinese=False, group=True):
        cols = ["重量", "排量", "油耗", "年份", "编号"] if chinese else ["weight", "displacement", "mpg", "model_year", "serial"]
        lines = [",".join(cols)] + [f"{i+10},{i%9 + 1},{2*i + 4},Y{i % 5},owner-row-{i}" for i in range(36)]
        raw = ("\ufeff" + "\r\n".join(lines) + "\r\n").encode()
        entry = {"encoding": private_csv.ENCODING, "sha256": sha256(raw).hexdigest(), "bytes_base64": base64.b64encode(raw).decode(),
                 "file_name": "measurements.csv"}
        methods = list(experiment.METHODS.values()) if group else [experiment.METHODS["random_cv"], experiment.METHODS["negative_control"]]
        body = {"request_id": name, "source": entry, "question": question, "evidence": None, "knowledge_scope": None,
                "authorization": {"max_actions": 6, "max_tool_calls": 5, "max_evidence_reads": 0, "max_fit_attempts": 20,
                                  "budget_ref": "new-local-fixture", "allowed_methods": ["data.tabular-quality-audit", *methods]}}
        return body, raw

    def test_pearson_pair_uses_only_named_columns_and_counts_complete_pairs(self):
        raw = b"temperature,usage,other\n-1,8,2\n2,3,6\n4,1,8\n5,,9\n"
        body, _ = self.study("What is the Pearson r between temperature and usage in this table?", name="correlation")
        body["source"].update(bytes_base64=base64.b64encode(raw).decode(), sha256=sha256(raw).hexdigest())
        body["authorization"].update(max_fit_attempts=0, max_tool_calls=2,
                                     allowed_methods=["data.tabular-quality-audit", "data.numeric-association"])
        result = self.post("research-start", body)
        batch = result["batch"]
        self.assertEqual(batch["stop"]["code"], "RESEARCH_OBJECTIVE_MET")
        pair, = batch["outcome"]["findings"]["pearson"]["overall"]
        self.assertEqual((pair["predictor"], pair["n"], pair["excluded"]), ("temperature", 3, 1))
        self.assertLess(pair["pearson_r"], 0)
        self.assertEqual(batch["budget"]["fit_attempts_used"], 0)
        self.assertEqual(batch["outcome"]["action_ids"], [step["parent"]["result"]["child"]["id"] for step in batch["steps"]])

    def test_ranked_recipe_is_frozen_and_missing_card_only_allows_the_audit(self):
        from autoresearch import oks_source_entry as oks
        cards = project_private_csv_oks
        body, _ = self.study("What is the Pearson r between weight and mpg in this table?", name="ranked")
        body["authorization"]["allowed_methods"].append("data.numeric-association")
        launcher = SimpleNamespace(executable="trusted-local-test", _check_executable=lambda: None)
        self.server = self.serve(local_workspace=self.manager, allow_local_actions=True, private_oks_launcher=launcher)
        self.headers = self.session(self.server)

        def recall(args, root, *, byte_limit):
            self.assertEqual(args[1], "recall")
            self.assertFalse(any(card in args[-1] for card in (cards.RECIPE_ID, cards.PEARSON_RECIPE, cards.RIDGE_DESIGN)))
            self.assertTrue((root / cards._card_path(cards.PEARSON_RECIPE)).exists())
            source = (root / cards.RAW).read_text().lower()
            audit = (root / cards._card_path(cards.RECIPE_ID)).read_text().split("---\n", 2)[2].strip()
            return canonical({"schema_version": "recall-response/v1", "query": args[-1], "limit": oks.RECALL_LIMIT,
                "goal": {"mode": "none"}, "episodic": [{"schema_version": "recall-hit/v1", "channel": "episodic",
                    "rank": 1, "uri": "oks://" + cards.RAW, "source_path": cards.RAW, "snippet": source, "type": "raw"}],
                "knowledge": [{"schema_version": "recall-hit/v1", "channel": "knowledge", "rank": 2,
                    "uri": "oks://" + cards._card_path(cards.RECIPE_ID), "slug": cards.RECIPE_ID, "body_preview": audit,
                    "type": "strategy"}]}).encode()

        with patch.object(oks, "_bounded_command", side_effect=recall) as lookup:
            started = self.post("research-start", body)
            self.assertEqual(lookup.call_count, 1)
        receipt = started["private_csv_oks"]
        self.assertEqual(receipt["selection"]["selected"], cards.RECIPE_ID)
        self.assertEqual([(row["id"], row["rank"]) for row in receipt["candidates"]], [(cards.RECIPE_ID, 2)])
        self.assertEqual(started["batch"]["stop"]["code"], "PRIVATE_CSV_RECIPE_REQUIRED")
        self.assertEqual(started["batch"]["outcome"]["status"], "checkpoint")
        self.assertEqual([step["method_id"] for step in started["batch"]["steps"]], ["data.tabular-quality-audit"])
        self.assertEqual(started["batch"]["budget"]["fit_attempts_used"], 0)
        self.server = self.serve(local_workspace=LocalWorkbench(self.manager.root), allow_local_actions=True)
        self.headers = self.session(self.server)
        with patch.object(oks, "_bounded_command", side_effect=AssertionError("Replayed a private lookup")):
            replay = self.post("research-start-resume", {"request_id": body["request_id"]})
            self.assertEqual(replay["private_csv_oks"], receipt)
            self.assertEqual(replay["batch"], started["batch"])
            path, = self.manager.root.glob(f"inputs/*/{cards.FOLDER}/{cards._card_path(cards.RECIPE_ID)}")
            path.write_bytes(b"different saved card")
            status, changed = self.request(self.server, "/api/local-workbench/research-start/ranked.json")
            self.assertNotEqual(status, 200)
            self.assertEqual(changed["code"], "EVIDENCE_CHANGED")

    def test_raw_csv_english_runs_group_validation_and_preserves_original_bytes(self):
        body, raw = self.study("Using weight and displacement to predict mpg, cross-validate a model; group by model_year.")
        started = self.post("research-start", body)
        self.assertEqual(started["batch"]["stop"]["code"], "EXPERIMENT_CHECKS_COMPLETE", started["batch"]["stop"])
        self.assertEqual(started["private_csv_oks"], project_private_csv_oks.unavailable())
        project, _ = self.manager.binding()
        state = project.status()
        profile = started["selection"]["project_private_csv"]
        self.assertEqual(profile["roles"], {"target": "mpg", "features": ["weight", "displacement"], "groups": ["model_year"]})
        self.assertEqual(state["budget"]["fit_attempts_used"], 20)
        self.assertEqual(base64.b64decode(project._source(state)["source"]["bytes_base64"]), raw)
        self.assertNotIn("owner-row-", canonical(profile))
        self.assertIsNone(started["batch"]["comparison_sha256"])
        self.assertEqual(self.post("research-start-resume", {"request_id": body["request_id"]})["batch"], started["batch"])
        self.assertEqual(project.status(), state)
        status, response = self.request(self.server, "/api/local-workbench/research-start-compare", "POST",
            {"adaptive_request_id": body["request_id"], "request_id": "copy-private"}, self.headers)
        self.assertNotEqual(status, 200)
        self.assertEqual(response["code"], "PROJECT_PRIVATE_SCOPE")
        self.assertEqual(len(self.manager.describe()["projects"]), 1)

    def test_chinese_question_with_no_group_runs_only_random_and_saved_control(self):
        body, _ = self.study("用重量和排量预测油耗，做交叉验证。", chinese=True)
        res = self.post("research-start", body)
        self.assertEqual(res["batch"]["stop"]["code"], "EXPERIMENT_CHECKS_COMPLETE", res["batch"]["stop"])
        self.assertEqual(res["selection"]["project_private_csv"]["roles"], {"target":"油耗", "features":["重量","排量"], "groups":[]})
        project, _ = self.manager.binding()
        self.assertEqual(project.status()["budget"]["fit_attempts_used"], 10)
        self.assertEqual([a["command"] for a in project.status()["actions"]],
                         ["data.tabular-quality-audit", experiment.METHODS["random_cv"], experiment.METHODS["negative_control"]])

    def test_unknown_target_saves_audit_and_is_inaccessible_after_project_switch(self):
        body, raw = self.study("Use the table to predict unknown_target.")
        result = self.post("research-start", body)
        self.assertEqual(result["batch"]["stop"]["code"], "PRIVATE_CSV_INPUT_REQUIRED")
        self.assertTrue(result["batch"]["stop"]["missing_evidence"])
        project, _ = self.manager.binding()
        self.assertEqual((len(project.status()["actions"]), project.status()["budget"]["fit_attempts_used"]), (1,0))
        original_route = "/api/local-workbench/research-start/private-engineering/private-csv-original"
        with closing(HTTPConnection("127.0.0.1", self.server.server_port, timeout=5)) as connection:
            connection.request("GET", original_route)
            original = connection.getresponse()
            self.assertEqual((original.status, original.read()), (200, raw))
        other, _ = self.study("Audit numeric columns.", name="other-owner")
        self.post("research-start", other)
        status, response = self.request(self.server, "/api/local-workbench/research-start/private-engineering.json")
        self.assertEqual((status,response["code"]), (404,"ARTIFACT_NOT_FOUND"))
        self.assertNotIn("unknown_target", canonical(response))
        status, response = self.request(self.server, original_route)
        self.assertEqual((status, response["code"]), (404, "ARTIFACT_NOT_FOUND"))

    def test_role_supplement_preserves_original_project_and_uses_only_remaining_steps(self):
        body, raw = self.study("Use weight to predict an unknown target; do cross-validation.")
        original = self.post("research-start", body)
        self.assertEqual(original["batch"]["stop"]["code"], "PRIVATE_CSV_INPUT_REQUIRED")
        project, _ = self.manager.binding()
        old = project.status()
        event = {"request_id":"same-project-roles", "adaptive_request_id":body["request_id"],
                 "source_sha256":sha256(raw).hexdigest(),
                 "roles":{"target":"mpg", "features":["weight"], "groups":["model_year"]}}
        response = self.post("research-start-roles", event)
        self.assertEqual(response["project_id"], original["project_id"])
        self.assertEqual(response["batch"]["stop"]["code"], "EXPERIMENT_CHECKS_COMPLETE", response["batch"]["stop"])
        state = project.status()
        self.assertEqual(state["budget"]["fit_attempts_used"], 20)
        self.assertEqual(state["actions"][0], old["actions"][0])
        self.assertEqual(state["source_scope"], old["source_scope"])
        self.assertEqual(project._source(state), project._source(old))
        self.assertEqual(state["design_revisions"][-1]["private_csv_roles"], {**event["roles"],"source_sha256":event["source_sha256"]})
        self.assertEqual(response["batch"]["grant"]["max_actions"],body["authorization"]["max_actions"] - 1)
        self.assertEqual(self.post("research-start-roles-resume", {"request_id":event["request_id"]})["batch"], response["batch"])
        self.assertEqual(project.status(),state)
        self.assertEqual(self.request(self.server,"/api/local-workbench/research-start/" + body["request_id"] + ".json")[1]["role_supply_request_id"],event["request_id"])
        with self.subTest("cannot bypass owner or add budget"):
            self.assertNotEqual(self.request(self.server,"/api/local-workbench/research-start-roles","POST",
                {**event,"request_id":"another-supplement","max_fit_attempts":40},self.headers)[0],200)
            self.assertNotEqual(self.request(self.server,"/api/local-workbench/research-start-roles","POST",
                {**event,"request_id":"another-supplement"},self.headers)[0],200)

    def test_resume_after_role_binding_only_uses_remaining_action_and_fit_budget(self):
        from unittest.mock import patch
        body, raw = self.study("Predict mpg with an unnamed feature.")
        body["authorization"].update(max_actions=2, max_tool_calls=2, max_fit_attempts=10)
        self.assertEqual(self.post("research-start", body)["batch"]["stop"]["code"], "PRIVATE_CSV_INPUT_REQUIRED")
        project, _ = self.manager.binding()
        event = {"request_id": "resume-roles", "adaptive_request_id": body["request_id"], "source_sha256": sha256(raw).hexdigest(),
                 "roles": {"target": "mpg", "features": ["weight"], "groups": []}}
        with patch.object(self.manager, "_run_batch", side_effect=RuntimeError("Interruption after binding")):
            self.post("research-start-roles", event, code=500)
        self.assertEqual(project.status()["budget"]["fit_attempts_used"], 0)
        self.server = self.serve(local_workspace=LocalWorkbench(self.manager.root), allow_local_actions=True)
        self.headers = self.session(self.server)
        completed = self.post("research-start-roles-resume", {"request_id": event["request_id"]})
        self.assertEqual(completed["batch"]["stop"]["code"], "ACTION_LIMIT")
        state = project.status()
        self.assertEqual((len(state["actions"]), len(state["design_revisions"]), state["budget"]["fit_attempts_used"]), (2,1,10))
        self.assertEqual(self.post("research-start-roles", event)["batch"], completed["batch"])
        self.assertEqual(project.status(), state)

    def test_wrong_table_role_or_amount_is_rejected_before_consuming_supplement_slot(self):
        body, raw = self.study("Predict mpg using something.")
        self.post("research-start", body)
        project, _ = self.manager.binding()
        state = project.status()
        event = {"request_id": "valid", "adaptive_request_id": body["request_id"], "source_sha256": sha256(raw).hexdigest(),
                 "roles": {"target": "mpg", "features": ["weight"], "groups": []}}
        for changed in ({"source_sha256":"0"*64}, {"roles": {**event["roles"],"groups":["customer"]}},
                        {"roles": {**event["roles"],"target":"weight"}}, {"max_actions":8}):
            code, _ = self.request(self.server,"/api/local-workbench/research-start-roles","POST",{**event, **changed},self.headers)
            self.assertNotEqual(code,200)
            self.assertEqual(project.status(),state)
        self.assertEqual(self.post("research-start-roles", event)["batch"]["stop"]["code"],"EXPERIMENT_CHECKS_COMPLETE")

    def test_role_supplement_reads_the_original_attached_before_the_wait(self):
        body, raw = self.study("Predict mpg using an unrecognized input. Read the original target note.")
        note = b"MPG is the city-cycle target.\n"
        body["authorization"]["max_evidence_reads"] = 1
        body["authorization"]["allowed_methods"].append("research.source-selection")
        body["knowledge_scope"] = {"document_id": None, "source_sha256": sha256(note).hexdigest()}
        body["evidence"] = {"sources": [{"id": "note", "file_name": "target.txt", "bytes_base64": base64.b64encode(note).decode(),
                             "url": "urn:private:test", "media_type": "text/plain", "license_note": "Owner supplied fixture"}],
                            "selections": [{"id": "target", "source_id": "note", "locator": {"kind": "text_lines", "value": "1"},
                                            "claim": "Original endpoint note"}], "remaining_questions": []}
        self.assertEqual(self.post("research-start", body)["batch"]["stop"]["code"], "PRIVATE_CSV_INPUT_REQUIRED")
        event = {"request_id": "roles-with-original", "adaptive_request_id": body["request_id"], "source_sha256": sha256(raw).hexdigest(),
                 "roles": {"target": "mpg", "features": ["weight"], "groups": []}}
        answer = self.post("research-start-roles", event)
        self.assertEqual(answer["batch"]["stop"]["code"], "EXPERIMENT_CHECKS_COMPLETE")
        self.assertEqual(answer["batch"]["usage"]["evidence_reads"], 1)
        ref = self.manager.binding()[0].status()["evidence_actions"][0]["observations"][0]["evidence_refs"][0]
        self.assertEqual(ref["source_sha256"], sha256(note).hexdigest())

    def test_pearson_wait_names_missing_column_without_substituting_another(self):
        body, _ = self.study("What is the Pearson r between `weight` and `flow_rate_ml_min` in this table?",
                             name="missing-pearson-column")
        body["authorization"].update(max_fit_attempts=0, max_tool_calls=2,
                                     allowed_methods=["data.tabular-quality-audit", "data.numeric-association"])
        batch = self.post("research-start", body)["batch"]
        self.assertEqual(batch["stop"]["code"], "PRIVATE_CSV_INPUT_REQUIRED")
        self.assertEqual(batch["stop"]["missing_evidence"], ["The requested CSV column 'flow_rate_ml_min' is missing."])
        self.assertEqual([step["method_id"] for step in batch["steps"]], ["data.tabular-quality-audit"])
        self.assertEqual(batch["budget"]["fit_attempts_used"], 0)
        self.assertNotIn("pearson", (batch.get("outcome") or {}).get("findings", {}))
