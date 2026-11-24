"""Run an authorized fitting experiment through the normal research-start transport."""

from base64 import b64encode
from hashlib import sha256
from pathlib import Path
import random
import tempfile
import unittest
from unittest.mock import patch

from autoresearch import method_registry as registry, project_design, workbench_prediction_experiment as experiment
from autoresearch.contracts import ResearchError, canonical
from autoresearch.local_workbench import LocalWorkbench
import test_local_research_start as fixtures


class WorkbenchPredictionExperimentTests(unittest.TestCase):
    serve = fixtures.LocalResearchStartTests.serve
    request = fixtures.LocalResearchStartTests.request
    session = fixtures.LocalResearchStartTests.session
    capture = fixtures.LocalResearchStartTests.capture
    body = fixtures.LocalResearchStartTests.body
    post = fixtures.LocalResearchStartTests.post

    def setUp(self):
        self.manager = LocalWorkbench(Path(self.enterContext(tempfile.TemporaryDirectory())) / "manager")
        self.server = self.serve(local_workspace=self.manager, allow_local_actions=True)
        self.headers = self.session(self.server)

    def request_body(self, limit, *, signal=True, with_evidence=False):
        rnd = random.Random(11)
        rows = [f"r{i},g{i % 5},{i},{i * 2 + rnd.random() if signal else rnd.random()}" for i in range(60)]
        packet, _ = self.capture("id,batch,x,y\n" + "\n".join(rows) + "\n")
        body = self.body(raw=canonical(packet).encode(), with_evidence=with_evidence)
        body.update(question="Cross-validate a Ridge model for the declared target on this table.")
        if not with_evidence:
            body["knowledge_scope"] = None
        body["authorization"].update(max_fit_attempts=limit, max_tool_calls=6, max_actions=6,
                                     allowed_methods=["data.tabular-quality-audit", *experiment.METHODS.values()])
        return body

    def study(self, limit, *, signal=True):
        body = self.request_body(limit, signal=signal)
        response = self.post("research-start", body)
        project, _ = self.manager.binding()
        return body, response, project

    def test_improvement_checks_group_transfer_and_shuffled_pairings_and_does_not_refit_on_replay(self):
        body, result, project = self.study(20)
        self.assertEqual(result["batch"]["stop"]["code"], "EXPERIMENT_CHECKS_COMPLETE", result["batch"]["stop"])
        state = project.status()
        self.assertEqual([row["command"] for row in state["actions"]],
                         ["data.tabular-quality-audit", *experiment.METHODS.values()])
        self.assertEqual((state["budget"]["fit_attempts_used"], state["budget"]["fits_reserved"]), (20, 0))
        reference = project_design.action_for_check(state, "group_cv")
        control = project_design.action_for_check(state, "negative_control")
        for check in ("random_cv", "group_cv"):
            action = project_design.action_for_check(state, check)
            self.assertEqual(result["batch"]["outcome"]["checks"][check]["split_provenance"],
                             action["observations"][0]["protocol"]["split_provenance"])
        self.assertEqual(control["observations"][0]["evidence_refs"][0]["generated_prediction_ref"],
                         {"action_id": reference["id"], "result_sha256": reference["result_sha256"]})
        self.assertEqual(result["selection"]["prediction_experiment"]["training"]["feature_columns"], ["x"])
        self.assertEqual(self.post("research-start", body)["batch"], result["batch"])
        self.assertEqual(project.status(), state)

    def test_adverse_random_result_skips_group_fits_and_checks_saved_pairings(self):
        _, result, project = self.study(20, signal=False)
        state = project.status()
        self.assertIs(project_design.action_for_check(state, "random_cv")["observations"][0]["summary"]["outperforms_reference"], False)
        self.assertEqual([a["command"] for a in state["actions"]],
                         ["data.tabular-quality-audit", experiment.METHODS["random_cv"], experiment.METHODS["negative_control"]])
        self.assertEqual(state["budget"]["fit_attempts_used"], 10)
        self.assertIn("skipped", result["batch"]["steps"][2]["reason"])

    def test_insufficient_fit_grant_stops_without_estimator_attempt(self):
        _, result, project = self.study(9)
        state = project.status()
        self.assertEqual(result["batch"]["stop"]["code"], "FIT_BUDGET_EXHAUSTED", result["batch"]["stop"])
        self.assertEqual((len(state["actions"]), state["budget"]["fit_attempts_used"], state["budget"]["fits_reserved"]), (1, 0, 0))

    def test_interrupted_fit_retains_allowance_and_original_request_on_cold_resume(self):
        body = self.request_body(20)

        def interrupt(payload, parameters, fit_observer):
            fit_observer({"index": 1, "estimator": "scaler", "fold": 1, "status": "started"})
            raise KeyboardInterrupt("Interrupted after attempt registration")

        with patch.object(registry.RIDGE[experiment.METHODS["random_cv"]], "execute", side_effect=interrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.manager.start_research(body)
        self.server = self.serve(local_workspace=LocalWorkbench(self.manager.root), allow_local_actions=True)
        self.headers = self.session(self.server)
        project, _ = self.manager.binding()
        for _ in range(2):
            receipt = self.post("research-start-resume", {"request_id": body["request_id"]})
            self.assertEqual(receipt["batch"]["stop"]["code"], "EXECUTION_UNKNOWN")
            state = project.status()
            self.assertEqual((state["budget"]["fit_attempts_used"], state["budget"]["fits_reserved"]), (1, 9))
            self.assertEqual(len(state["actions"]), 2)

    def test_only_explicitly_named_predictors_are_fitted_and_unavailable_roles_fail_preflight(self):
        packet, _ = self.capture("id,batch,x,post_result,y\n" +
                                 "\n".join(f"{i},g{i % 5},{i},20,{i * 2}" for i in range(20)) + "\n",
                                 numeric_columns=["x", "post_result", "y"])
        grant = {"effective_methods": list(experiment.METHODS.values()), "max_fit_attempts": 20}
        design = experiment.plan("Cross-validate a model using only x.", grant, packet)
        self.assertEqual(design["training"]["feature_columns"], ["x"])
        for question in ("Read the archived Ridge predictions.", "Do not train a model. Review cross-validation.",
                         "只复核已有的岭回归模型。"):
            self.assertIsNone(experiment.plan(question, grant, packet))
        for question in ("Cross-validate a model using x and missing_feature.",
                         "Fit a model using y.", "Cross-validate a 10-fold regression model."):
            with self.subTest(question=question), self.assertRaises(ResearchError) as caught:
                experiment.plan(question, grant, packet)
            self.assertEqual(caught.exception.code, "UNSUPPORTED_SCOPE")
        self.assertIsNone(experiment.plan("Cross-validate a Ridge model.", {**grant, "max_fit_attempts": 0}, packet))

    def test_only_granted_source_observations_satisfy_the_experiment(self):
        record = {"body": {"source_receipt_sha256s": ["receipt"], "knowledge_scope": {"source_sha256": "original"}}}
        action = {"command": registry.SOURCE, "status": "completed", "receipt_snapshot_sha256": "receipt",
                  "id": "source-action", "result_sha256": "source-result",
                  "observations": [{"evidence_refs": [{"source_sha256": "original"}]}]}
        self.assertTrue(experiment._read_requested_source({"evidence_actions": [action]}, record))
        for unrelated in ({**action, "receipt_snapshot_sha256": "other"},
                          {**action, "observations": [{"evidence_refs": [{"source_sha256": "other"}]}]}):
            self.assertFalse(experiment._read_requested_source({"evidence_actions": [unrelated]}, record))

    def test_unfunded_conditional_group_fit_still_checks_available_random_predictions(self):
        _, result, project = self.study(10)
        state = project.status()
        self.assertEqual(result["batch"]["stop"]["code"], "FIT_BUDGET_EXHAUSTED")
        self.assertEqual(state["budget"]["fit_attempts_used"], 10)
        self.assertIsNone(project_design.action_for_check(state, "group_cv"))
        random = project_design.action_for_check(state, "random_cv")
        control = project_design.action_for_check(state, "negative_control")
        self.assertEqual(control["observations"][0]["evidence_refs"][0]["generated_prediction_ref"]["action_id"], random["id"])
        self.assertEqual(experiment.outcome(state)["status"], "checks_incomplete")

    def test_frozen_table_objective_completes_a_negative_comparison_and_delivers(self):
        body = self.request_body(20, signal=False, with_evidence=True)
        body["question"] = "在这份表上，使用 x 的 Ridge 在随机五折、按 batch 留组时，MAE 是否优于训练折均值？"
        original = b"The frozen table's y column is the observed value to predict from x.\n"
        source_sha = sha256(original).hexdigest()
        body["evidence"]["sources"][0]["bytes_base64"] = b64encode(original).decode()
        body["evidence"]["remaining_questions"] = []
        body["knowledge_scope"]["source_sha256"] = source_sha
        body["authorization"]["allowed_methods"].append(registry.SOURCE)
        body["authorization"]["max_actions"] = 4
        result = self.post("research-start", body)
        batch = result["batch"]
        self.assertEqual(batch["stop"]["code"], "RESEARCH_OBJECTIVE_MET", batch)
        self.assertEqual([step["method_id"] for step in batch["steps"]], ["data.tabular-quality-audit", experiment.METHODS["random_cv"],
                         experiment.METHODS["group_cv"], registry.SOURCE])
        self.assertEqual(batch["budget"]["fit_attempts_used"], 20)
        objective = batch["outcome"]["objective"]
        self.assertEqual(objective["status"], "answered")
        self.assertEqual(batch["research_plan"]["objective"]["checks"], ["random_cv", "group_cv"])
        self.assertEqual((objective["target"], objective["features"], objective["split_groups"]), ("y", ["x"], ["batch"]))
        self.assertEqual(objective["answers"]["random_cv"]["result"], "higher")
        self.assertIn("group_cv", objective["answers"])
        self.assertEqual(objective["original_evidence"][0]["citation"]["source_sha256"], source_sha)
        for check, answer in objective["answers"].items():
            self.assertEqual(answer["result_sha256"], batch["outcome"]["checks"][check]["result_sha256"])
            self.assertEqual(answer["citation"]["source_snapshot_sha256"], objective["source_snapshot_sha256"])
        self.assertEqual(result["delivery"]["kind"], "completed")
        self.assertEqual(result["delivery"]["status"], "available")
        self.assertEqual(self.post("research-start-resume", {"request_id": body["request_id"]})["batch"], batch)

    def test_bounded_group_objective_without_group_grant_waits_with_an_answer_for_random(self):
        body = self.request_body(20)
        body["question"] = ("On this frozen table, does Ridge using x to predict y have lower MAE than the training-fold mean "
                            "under random five-fold and held-out batch groups?")
        body["authorization"]["allowed_methods"].remove(experiment.METHODS["group_cv"])
        result = self.post("research-start", body)
        batch = result["batch"]
        self.assertEqual((result["status"], batch["stop"]["code"]), ("waiting", "METHOD_NOT_AUTHORIZED"))
        objective = batch["outcome"]["objective"]
        self.assertEqual((objective["status"], objective["missing_checks"]), ("answers_pending", ["group_cv"]))
        self.assertEqual(objective["answers"]["random_cv"]["result"], "lower")
        self.assertEqual(batch["budget"]["fit_attempts_used"], 10)
        self.assertEqual(result["delivery"]["kind"], "partial_waiting")

    def test_bounded_objective_uses_exact_roles_and_excludes_external_generalization(self):
        packet, _ = self.capture("id,batch,x,y\n" + "\n".join(f"{i},g{i % 5},{i},{i * 2}" for i in range(20)))
        grant = {"max_fit_attempts": 20, "effective_methods": list(experiment.METHODS.values())}
        headline = "On this frozen table, does Ridge using x to predict y have lower MAE than the training-fold mean under random five-fold and held-out batch groups?"
        selected = experiment.plan(headline, grant, packet)
        self.assertEqual(selected["resource"]["version"], 2)
        self.assertEqual(selected["training"]["feature_columns"], ["x"])
        self.assertEqual(selected["resource"]["checks"], ["random_cv", "group_cv"])
        for incompatible in (headline.replace("predict y", "predict x"), headline.replace("held-out batch", "held-out region")):
            with self.subTest(incompatible=incompatible), self.assertRaises(ResearchError) as caught:
                experiment.plan(incompatible, grant, packet)
            self.assertEqual(caught.exception.code, "UNSUPPORTED_SCOPE")
        external = "Cross-validate a Ridge model using x. Will it generalize to an independent population?"
        self.assertEqual(experiment.plan(external, grant, packet)["resource"]["version"], 1)
