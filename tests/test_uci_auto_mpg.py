from dataclasses import replace
from hashlib import sha256
from unittest import TestCase
from unittest.mock import patch

from autoresearch import tabular_quality_adapter as tabular, uci_auto_mpg as uci
from autoresearch import method_registry as registry, workbench_prediction_experiment as experiment
from autoresearch import workbench_study_plan as planner
from autoresearch.contracts import ResearchError
from autoresearch.oks_source_entry import LocalOKSSourceCatalog, RecipeCard


class UCIAutoMPGTests(TestCase):
    def test_catalog_pins_original_reference_and_each_reviewed_recipe(self):
        cards = tuple(RecipeCard(recipe, f"wiki/prediction/strategies/{recipe}.md", sha256(uci.card_bytes(recipe)).hexdigest())
                      for recipe in uci.RECIPES)
        exact = uci.Entry(uci.ARCHIVE_PATH, uci.ARCHIVE_SHA256, uci.RAW_REFERENCE_PATH, sha256(uci.RAW_REFERENCE).hexdigest(), cards)
        self.assertTrue(uci.configured(exact))
        self.assertFalse(uci.configured(replace(exact, archive_path="assets/substitute.zip")))
        self.assertFalse(uci.configured(replace(exact, recipe_cards=cards[::-1])))
        self.assertFalse(uci.configured(replace(exact, raw_reference_sha256="0" * 64)))
        with self.assertRaises(ResearchError) as caught:
            uci.capture(b"0" * uci.ARCHIVE_BYTES)
        self.assertEqual(caught.exception.code, "OKS_ASSET_CHANGED")

    def test_requires_a_request_to_fit_and_enough_authorized_actions(self):
        self.assertTrue(uci.requests_ridge_study("Cross-validate a Ridge model for UCI Auto MPG using displacement and weight."))
        for question in ("Read the UCI Auto MPG Ridge source only.", "Do not train a Ridge model for UCI Auto MPG.",
                         "Cross-validate a Ridge model for Matbench steels."):
            with self.subTest(question=question):
                self.assertFalse(uci.requests_ridge_study(question))
        grant = {"allowed_methods": [tabular.TOOL_ID, uci.RIDGE_RANDOM], "max_fit_attempts": 5,
                 "max_tool_calls": 2, "max_actions": 2}
        self.assertTrue(uci.authorize(grant))
        for key in ("max_fit_attempts", "max_tool_calls", "max_actions"):
            with self.subTest(key=key):
                self.assertFalse(uci.authorize({**grant, key: 0}))

    def test_rejects_a_named_target_outside_the_approved_mpg_study(self):
        self.assertTrue(uci.matches_target("Cross-validate a Ridge model for UCI Auto MPG using displacement and weight."))
        self.assertTrue(uci.matches_target("Ridge: predict city-cycle fuel economy on UCI Auto MPG."))
        self.assertTrue(uci.matches_target("在 UCI Auto MPG 用 Ridge 交叉验证，使用 displacement 和 weight 预测城市油耗。"))
        for question in ("Cross-validate a Ridge model to predict horsepower on UCI Auto MPG using displacement and weight.",
                         "Cross-validate a Ridge model for horsepower using UCI Auto MPG, displacement and weight.",
                         "对 UCI Auto MPG 用 Ridge 交叉验证，预测马力。"):
            with self.subTest(question=question):
                self.assertTrue(uci.requests_ridge_study(question))
                self.assertFalse(uci.matches_target(question))

    def test_training_fold_comparator_preserves_features_and_checks_later_targets(self):
        question = ("Cross-validate an Auto MPG Ridge model using displacement and weight, then compare it "
                    "with predicting the training-fold mean.")
        self.assertTrue(uci.matches_target(question))
        scope = {"target_column": "mpg", "numeric_columns": ["mpg", "displacement", "weight", "horsepower"],
                 "key_columns": [], "group_columns": []}
        self.assertEqual(experiment._features(question, scope), ["displacement", "weight"])
        report_column = {**scope, "numeric_columns": [*scope["numeric_columns"], "report"]}
        self.assertEqual(experiment._features("Train Ridge using displacement, report, and weight.", report_column),
                         ["displacement", "weight", "report"])
        for invalid in (question[:-1] + " and estimate horsepower.",
                        question.replace("training-fold mean", "training-fold mean of horsepower"),
                        "Cross-validate Ridge on Auto MPG to predict the training-fold mean."):
            with self.subTest(question=invalid):
                self.assertFalse(uci.matches_target(invalid))

    def test_topic_only_question_requires_named_predictors_target_and_held_out_unit(self):
        for question in ("用发动机排量和车重预测市区每加仑行驶里程，按车型年份验证。",
                         "Predict city-cycle miles per gallon using engine displacement and vehicle weight; validate across model years.",
                         "Can vehicle weight and engine displacement predict city MPG? Hold out entire model years."):
            self.assertEqual(uci.topic_roles(question), {"target": "mpg", "features": ["displacement", "weight"], "groups": ["model_year"]})
            self.assertTrue(uci.requests_ridge_study(question))
            self.assertTrue(uci.matches_target(question))
        for question in ("用发动机排量和车重预测碰撞评分，按车型年份验证。", "用车重预测市区每加仑行驶里程，按车型年份验证。",
                         "用发动机排量和车重预测市区每加仑行驶里程，按制造商验证。",
                         "Predict mpg using displacement and weight; validate across model years and estimate future resale price.",
                         "Predict fuel economy from available data.", "Do not predict MPG using displacement and weight; hold out model years."):
            self.assertIsNone(uci.topic_roles(question))
            self.assertFalse(uci.requests_ridge_study(question))

    def test_catalog_rejects_wrong_target_before_recall_or_materialization(self):
        catalog = object.__new__(LocalOKSSourceCatalog)
        catalog.entries = {uci.ENTRY_ID: uci.Entry(uci.ARCHIVE_PATH, uci.ARCHIVE_SHA256, uci.RAW_REFERENCE_PATH,
                                                    sha256(uci.RAW_REFERENCE).hexdigest(), ())}
        question = "Cross-validate a Ridge model to predict horsepower on UCI Auto MPG using displacement and weight."
        with patch.object(catalog, "_recall") as recall, patch.object(catalog, "_resolved_uci") as resolve:
            for requested in (None, uci.ENTRY_ID):
                resolution = catalog.resolve(question=question, entry_id=requested)
                self.assertEqual(resolution.receipt["code"], "OKS_QUESTION_SCOPE_MISMATCH")
                self.assertEqual((resolution.receipt["required_target"], resolution.receipt["lookup_count"]), ("mpg", 0))
                self.assertIsNone(resolution.materials)
        recall.assert_not_called()
        resolve.assert_not_called()

    def test_named_bounded_uci_question_admits_only_the_pinned_roles(self):
        english = ("On this frozen UCI Auto MPG table, does Ridge using engine displacement and vehicle weight have lower MAE "
                   "than the training-fold mean under random five-fold and held-out model year groups?")
        chinese = "在这份 UCI Auto MPG 表上，使用排量和车重的 Ridge 在随机五折、按车型年份留组时，MAE 是否优于训练折均值？"
        expected = {"target": "mpg", "features": ["displacement", "weight"], "groups": ["model_year"]}
        target_chinese = chinese.replace("Ridge 在随机", "Ridge 预测市区每加仑行驶里程在随机")
        for question in (english, chinese, target_chinese):
            with self.subTest(question=question):
                self.assertEqual(experiment.uci_objective_roles(question), expected)
                self.assertTrue(uci.requests_ridge_study(question))
                self.assertTrue(uci.matches_target(question))
        self.assertIsNone(experiment.uci_objective_roles(english.replace("model year", "manufacturer")))
        self.assertIsNone(experiment.uci_objective_roles(english.replace("vehicle weight", "horsepower")))
        self.assertIsNone(experiment.uci_objective_roles(english + " Will it generalize to the current fleet?"))
        grant = {"max_fit_attempts": 20, "effective_methods": list(experiment.METHODS.values())}
        with self.assertRaises(ResearchError) as wrong_packet:
            experiment.plan(english, grant, {"snapshot_sha256": "0" * 64, "scope": {}})
        self.assertEqual(wrong_packet.exception.code, "UNSUPPORTED_SCOPE")

    def test_missing_private_passage_keeps_numerical_result_and_prevents_uci_completion(self):
        question = ("On this frozen UCI Auto MPG table, does Ridge using engine displacement and vehicle weight have lower MAE "
                    "than the training-fold mean under random five-fold and held-out model year groups?")
        roles = experiment.uci_objective_roles(question)
        binding = {"request_id": "research-start-design-paired", "target_column": "mpg", "source_snapshot_sha256": uci.SOURCE_SNAPSHOT,
                   "training": {"feature_columns": roles["features"], "split_group_columns": roles["groups"]},
                   "resource": {"id": experiment.DESIGN, "version": 2, "question": question, "checks": ["random_cv", "group_cv"]}}
        actions = []
        for check in binding["resource"]["checks"]:
            group = check == "group_cv"
            summary = {"status": "computed", "reason": None, "n": 398, "excluded": 0, "candidate_mae": 3.5,
                       "reference_mae": 6.5, "outperforms_reference": True}
            protocol = {"splitter": "GroupKFold" if group else "KFold", "shuffle": not group, "reference": "training-fold target mean",
                        "feature_columns": roles["features"], "split_group_columns": roles["groups"], "n_splits": 5}
            actions.append({"id": check, "command": experiment.METHODS[check], "status": "completed", "design_binding": binding,
                            "result_sha256": check, "observations": [{"summary": summary, "protocol": protocol,
                             "evidence_refs": [{"source_snapshot_sha256": uci.SOURCE_SNAPSHOT}]}]})
        official = {"source_id": uci.NAMES_ID, "source_sha256": uci.NAMES_SHA256, "locator": uci.LOCATOR}
        state = {"design_revisions": [binding], "actions": actions, "source_snapshot_sha256": uci.SOURCE_SNAPSHOT,
                 "source_scope": {"target_unit": None, "target_status": "declared_unconfirmed"}, "budget": {"fit_attempts_used": 20},
                 "evidence_actions": [{"command": registry.SOURCE, "status": "completed", "receipt_snapshot_sha256": "official",
                                       "id": "read", "result_sha256": "read", "observations": [{"evidence_refs": [official]}]}]}
        body = {"mode": "adaptive", "question": question, "evidence": None, "knowledge_scope": {"source_sha256": uci.NAMES_SHA256},
                "source_receipt_sha256s": ["official"]}
        public = {"body": body, "research_plan": planner.create(body, state, {})}
        expected = experiment.outcome(state, public)
        self.assertEqual(experiment.choose_step(state, public, {"conditions": []})["code"], "RESEARCH_OBJECTIVE_MET")
        for code in ("PROJECT_PRIVATE_NO_MATCH", "PROJECT_PRIVATE_AMBIGUOUS"):
            with self.subTest(code=code):
                private = {"status": "waiting", "file_name": "methods.md", "sha256": "f" * 64, "automatic_selection": {"code": code}}
                study = {"body": body, "research_plan": planner.create(body, state, {}, private)}
                outcome = experiment.outcome(state, study)
                self.assertEqual(outcome["checks"], expected["checks"])
                self.assertEqual(outcome["objective"]["answers"], expected["objective"]["answers"])
                self.assertEqual(outcome["objective"]["original_evidence"], expected["objective"]["original_evidence"])
                self.assertEqual(outcome["objective"]["status"], "answers_pending")
                self.assertTrue(outcome["objective"]["private_evidence_pending"])
                stop = experiment.choose_step(state, study, {"conditions": []})
                self.assertEqual((stop["status"], stop["code"]), ("waiting", code))
                self.assertIn("methods.md", stop["missing_evidence"][0])

        private_text = "Explicit study protocol.\n"
        locator = {"kind": "text_lines", "value": "3"}
        private_digest = "f" * 64
        declaration = {"sha256": private_digest, "locator": locator, "selection_sha256": sha256(private_text.encode()).hexdigest(),
                       "prior_source_action_ids": ["read"]}
        child = {"body": {**body, "evidence": {}, "knowledge_scope": {"source_sha256": private_digest}, "source_receipt_sha256s": []},
                 "research_plan": {**public["research_plan"], "private_passage_declaration": declaration}}
        self.assertEqual(experiment.choose_step(state, child, {"conditions": []})[0], registry.SOURCE)
        self.assertEqual(experiment.outcome(state, child)["objective"]["status"], "answers_pending")
        ref = {"source_sha256": private_digest, "locator": locator}
        state["evidence_actions"].append({"command": registry.SOURCE, "status": "completed", "receipt_snapshot_sha256": "private",
            "id": "private-read", "result_sha256": "private-result", "observations": [{"kind": "source_observed",
                "selection_id": "project-private-note", "exact_text": private_text, "evidence_refs": [ref]}]})
        child["inline_evidence"] = {"receipt_sha256": "private"}
        completed = experiment.choose_step(state, child, {"conditions": []})
        self.assertEqual(completed["code"], "RESEARCH_OBJECTIVE_MET")
        self.assertEqual(completed["outcome"]["objective"]["original_evidence"], expected["objective"]["original_evidence"])
        self.assertEqual(completed["outcome"]["private_passage"]["observation"]["citation"], ref)
        self.assertEqual(completed["outcome"]["checks"], expected["checks"])
        declaration["prior_source_action_ids"] = []
        self.assertEqual(experiment.choose_step(state, child, {"conditions": []})["code"], "MISSING_EVIDENCE")

    def test_only_pinned_uci_original_observation_qualifies(self):
        expectation = {"source_id": uci.NAMES_ID, "source_sha256": uci.NAMES_SHA256, "locator": uci.LOCATOR}
        record = {"body": {"source_receipt_sha256s": ["receipt"], "knowledge_scope": {"source_sha256": uci.NAMES_SHA256}}}
        def evidence(reference, receipt="receipt"):
            return {"evidence_actions": [{"command": registry.SOURCE, "status": "completed", "receipt_snapshot_sha256": receipt,
                    "id": "action", "result_sha256": "result", "observations": [{"evidence_refs": [reference]}]}]}

        self.assertEqual(experiment._source_observations(evidence(expectation), record, expected=expectation),
                         [{"action_id": "action", "result_sha256": "result", "citation": expectation}])
        for reference in ({**expectation, "source_sha256": "0" * 64}, {**expectation, "locator": {"kind": "text_lines", "value": "23-25"}},
                          {**expectation, "source_id": "other"}):
            self.assertEqual(experiment._source_observations(evidence(reference), record, expected=expectation), [])
        self.assertEqual(experiment._source_observations(evidence(expectation, receipt="ungranted"), record, expected=expectation), [])
