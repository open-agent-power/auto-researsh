"""Verify a native archived Matbench source claim and refusal boundaries."""

from copy import deepcopy
from hashlib import sha256
import json
import os
from pathlib import Path
import unittest

from autoresearch import matbench_original_locator as locator
from autoresearch.contracts import ResearchError
from autoresearch.local_workbench import LocalWorkbench
from autoresearch.matbench_field_verification import verify_saved_matbench_fields
from autoresearch.oks_source_entry import _matbench_scope
from autoresearch.workbench_matbench_objective import requested_archive_fields, requested_fields
from autoresearch.project_workbench import _artifact, _projection, _registered_receipt


class MatbenchFieldVerificationTests(unittest.TestCase):
    def test_literal_question_requires_a_complete_scoped_archive_field_request(self):
        tail = "in the original Citrine record for the largest held-out Matbench steels prediction error?"
        scoped_en = ("For Matbench steels, use the largest held-out absolute error "
                     "to find the matching Citrine v3 original record. ")
        scoped_zh = "对 Matbench 钢材，用最大留出绝对误差找到对应的 Citrine v3 原档。"
        both_and_line = ["temperature", "yield_strength", "locator"]
        for question, expected in (
            (f"What temperature and yield strength values and units are recorded {tail}", ["temperature", "yield_strength"]),
            (f"What original line range is recorded {tail}", ["locator"]),
            ("Matbench 钢材最大留出绝对误差匹配的 Citrine v3 原档中温度和屈服强度的数值和单位是什么？", ["temperature", "yield_strength"]),
            (scoped_en + "What temperature and yield strength appear there, including units and original record line?", both_and_line),
            (scoped_zh + "记录中的温度和屈服强度是多少，包括单位和原档行号？", both_and_line),
            (scoped_en + "What temperature appears there, including units?", ["temperature"]),
            (scoped_en + "What temperature appears there at line 100?", []),
            (scoped_en + "What temperature appears there, and why?", []),
            (scoped_zh + "原档第100行的温度是多少？", []),
            (scoped_zh + "原档的温度是多少，以及误差原因是什么？", []),
            (f"What testing temperature is recorded {tail}", []),
            (f"What temperature and cause of the error are recorded {tail}", []),
            (f"What temperature is recorded {tail[:-1]} at archive line 100?", []),
        ):
            with self.subTest(question=question):
                self.assertEqual(requested_fields(question), expected)

    def test_unbound_inputs_yield_no_citation(self):
        result = verify_saved_matbench_fields({}, {}, {}, b"", binding={}, locator_receipt={})
        self.assertEqual((result["status"], result["reason"], result["fields"], result["citation"]),
                         ("waiting", "identity_unconfirmed", {}, None))

    def test_directional_question_binds_one_signed_extremum_and_exact_fields(self):
        cases = (
            ("What original line range is recorded in the Citrine v3 archive for the largest held-out Matbench steels overprediction?",
             locator.OVERPREDICTION, ["locator"], None),
            ("Matbench 钢材最大留出低估误差对应的 Citrine v3 原档中温度和屈服强度是多少？",
             locator.UNDERPREDICTION, ["temperature", "yield_strength"], None),
            ("What original line range is recorded in the Citrine v3 archive for the largest held-out Matbench steels underprediction in fold 2?",
             locator.UNDERPREDICTION, ["locator"], "fold_2"),
            ("Matbench 钢材第 3 折最大留出高估误差对应的 Citrine v3 原档中屈服强度是多少？",
             locator.OVERPREDICTION, ["yield_strength"], "fold_3"),
        )
        for question, basis, fields, fold in cases:
            with self.subTest(question=question):
                self.assertTrue(_matbench_scope(question))
                self.assertEqual(requested_archive_fields(question), (basis, fields, fold))
        for question in (
            "What fields in the Citrine record match the largest held-out Matbench steels overprediction and underprediction error?",
            "Matbench 钢材最大留出低估误差对应的 Citrine v3 原档中温度为什么是这个值？",
            "What temperature from the original Citrine record for the largest held-out Matbench steels underprediction at line 83?",
            "What temperature is recorded in the Citrine archive for the largest held-out Matbench steels negative prediction error?",
            "What temperature is recorded in the Citrine archive for the largest held-out Matbench steels signed residual error?",
            "What temperature is recorded in the Citrine archive for the largest held-out Matbench steels prediction error where the prediction is below the actual value?",
            "What temperature is recorded in the Citrine archive for the largest held-out Matbench steels overprediction in fold 5?",
            "What temperature is recorded in the Citrine archive for the largest held-out Matbench steels overprediction in fold 2 or fold 3?",
            "What temperature is recorded in the Citrine archive for the largest held-out Matbench steels error in fold 3?",
            "What temperature is recorded in the Citrine archive for the largest held-out Matbench steels error in the first fold?",
            "Matbench 钢材第 2 折最大留出绝对误差匹配的 Citrine v3 原档中温度是多少？",
            "Matbench 钢材训练折最大绝对误差对应的 Citrine v3 原档中温度是多少？",
            "Matbench 钢材最大留出绝对低估误差对应的 Citrine v3 原档中温度是多少？",
        ):
            with self.subTest(question=question):
                self.assertFalse(_matbench_scope(question))
                self.assertEqual(requested_archive_fields(question), (None, [], None))

    def test_pending_source_resolution_checks_its_sealed_fold_before_use(self):
        question = "Matbench 钢材第 2 折最大留出高估误差对应的 Citrine v3 原档中屈服强度是多少？"
        saved = {"selection_basis": locator.OVERPREDICTION, "requested_fold": "fold_2"}
        record = {"body": {"question": question}, "original_resolution": saved}
        self.assertIs(LocalWorkbench._locate_recipe_matbench_original(None, None, None, record), saved)
        record["original_resolution"] = {**saved, "requested_fold": "fold_3"}
        with self.assertRaisesRegex(ResearchError, "requested error direction and fold"):
            LocalWorkbench._locate_recipe_matbench_original(None, None, None, record)


@unittest.skipUnless(os.environ.get("MATBENCH_FIELD_VERIFICATION_INPUTS"), "use a retained native read with a locator")
class SavedMatbenchFieldVerificationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        root = Path(os.environ["MATBENCH_FIELD_VERIFICATION_INPUTS"])
        cls.located = json.loads((root / "preview-stock.json").read_bytes())
        manager = LocalWorkbench.open_readonly(root / "manager")
        with manager._connect(readonly=True) as connection:
            _, cls.project = manager._project(connection, cls.located["project_id"], active=True)
        cls.state = cls.project.status()
        cls.saved_score = _artifact(cls.project, cls.state, cls.state["actions"][0]["id"])
        action, = cls.state["evidence_actions"]
        cls.artifact = json.loads(_artifact(cls.project, cls.state, action["id"]))
        digest = action["receipt_snapshot_sha256"]
        cls.receipt, assets = _registered_receipt(cls.project, cls.state, digest)
        selection, = cls.artifact["tool_result"]["result"]["selections"]
        source = selection["source"]
        cls.original = assets[source["id"]]
        cls.binding = {"project_id": cls.state["id"], "snapshot_ref": cls.state["snapshot_ref"], "action_id": action["id"],
                       "receipt_snapshot_sha256": digest, "selection_id": selection["id"], "source_id": source["id"],
                       "source_sha256": source["sha256"], "locator": selection["locator"],
                       "exact_text_sha256": sha256(selection["extraction"]["text"].encode()).hexdigest()}

    def verify(self, **changes):
        parameters = {"project": self.state, "artifact": self.artifact, "receipt": self.receipt, "source_bytes": self.original,
                      "binding": self.binding, "locator_receipt": self.located, **changes}
        return verify_saved_matbench_fields(**parameters)

    def test_archived_literal_values_have_exact_field_pointers_and_one_citation(self):
        result = self.verify()
        self.assertEqual((result["status"], result["reason"]), ("supported", "archive_fields_verified"))
        self.assertEqual(result["citation"]["record_json_pointer"], "/542")
        self.assertEqual(result["citation"]["locator"]["value"], "51047-51141")
        self.assertEqual(result["citation"]["source_sha256"], sha256(self.original).hexdigest())
        self.assertEqual(result["citation"]["score_action_id"], self.state["actions"][0]["id"])
        temperature, strength = (result["fields"][key] for key in ("temperature", "yield_strength"))
        self.assertEqual((temperature["value"], temperature["unit"], temperature["stage"]), ("816", "°C", None))
        self.assertEqual((strength["value"], strength["unit"]), ("1233.3", "MPa"))
        identity = result["interpretation"]["specimen_identity"]
        stage = result["interpretation"]["temperature_stage"]
        self.assertEqual((identity["status"], identity["missing_evidence"]), ("waiting", locator.MISSING_SPECIMEN))
        self.assertEqual((stage["status"], stage["missing_evidence"]), ("waiting", locator.MISSING_STAGE))
        self.assertEqual(identity["requested_original"]["kind"], "dataset_row_to_primary_source_crosswalk")
        self.assertIn("Citrine v3 /542", identity["requested_original"]["description"])
        self.assertEqual(stage["requested_original"]["kind"], "row_bound_processing_or_test_record")
        self.assertIn("816 °C", stage["requested_original"]["description"])
        self.assertEqual(result["dataset_records"]["url"], "https://citrination.com/datasets/153092/show_files/")
        self.assertNotEqual(result["dataset_records"]["url"], result["citation"]["source_url"])
        record = json.loads(self.original)
        for field in (temperature, strength):
            node = record
            for segment in field["json_pointer"][1:].split("/"):
                node = node[int(segment)] if isinstance(node, list) else node[segment]
            self.assertEqual(node, field["value"])
        self.assertEqual(self.project.status(), self.state)
        self.assertEqual(self.verify(project=_projection(self.project, self.state)), result)
        self.assertEqual(self.verify(locator_receipt=None, score_artifact=self.saved_score), result)
        self.assertIsNone(self.verify(locator_receipt=None, score_artifact=b"{}")["citation"])
        self.assertEqual((result["new_tool_calls"], result["new_source_actions"]), (0, 0))
        self.assertFalse(result["scientific_validation"])

    def test_correct_literal_value_still_waits_for_stage_or_specimen_identity(self):
        claim = {"field": "temperature", "value": "816", "unit": "°C", "scope": "archive_field"}
        self.assertEqual(self.verify(claim=claim)["status"], "supported")
        for scope in ("test_stage", "processing_stage", "specimen_identity"):
            with self.subTest(scope=scope):
                result = self.verify(claim={**claim, "scope": scope})
                self.assertEqual(result["status"], "waiting")
                self.assertEqual(result["interpretation"]["temperature_stage"]["status"], "waiting")
                self.assertEqual(result["interpretation"]["specimen_identity"]["status"], "waiting")

    def test_native_locator_projection_and_saved_score_must_both_agree(self):
        located = deepcopy(self.located)
        located["candidates"] = [{key: candidate[key] for key in ("json_pointer", "locator")} for candidate in located["candidates"]]
        self.assertEqual(self.verify(locator_receipt=located, score_artifact=self.saved_score), self.verify())
        located["score"]["artifact_sha256"] = "0" * 64
        unbound = self.verify(locator_receipt=located, score_artifact=self.saved_score)
        self.assertEqual((unbound["status"], unbound["fields"], unbound["citation"]), ("waiting", {}, None))

    def test_incorrect_value_or_units_do_not_claim_scientific_support(self):
        claim = {"field": "yield_strength", "value": "1233.3", "unit": "MPa", "scope": "archive_field"}
        self.assertEqual(self.verify(claim=claim)["status"], "supported")
        for replacement, reason in [({"unit": "GPa"}, "unit_mismatch"), ({"value": "1233.4"}, "value_mismatch")]:
            with self.subTest(reason=reason):
                result = self.verify(claim={**claim, **replacement})
                self.assertEqual((result["status"], result["reason"]), ("rejected", reason))
                self.assertEqual(result["fields"]["yield_strength"]["value"], "1233.3")

    def test_wrong_record_scope_digest_or_binding_does_not_create_a_citation(self):
        wrong_record = deepcopy(self.located)
        wrong_record["candidates"][0]["json_pointer"] = "/83"
        wrong_score = deepcopy(self.located)
        wrong_score["score"]["action_id"] = self.binding["action_id"]
        wrong_source = deepcopy(self.located)
        wrong_source["original"]["sha256"] = "0" * 64
        false_stage = deepcopy(self.located)
        false_stage["candidates"][0]["temperature_conditions"][0]["stage"] = "testing"
        for parameters in [{"locator_receipt": value} for value in (wrong_record, wrong_score, wrong_source, false_stage)] + [
                {"binding": {**self.binding, "locator": {"kind": "text_lines", "value": "51045-51141"}}},
                {"source_bytes": b"X" + self.original[1:]}]:
            with self.subTest(fields=tuple(parameters)):
                result = self.verify(**parameters)
                self.assertEqual((result["status"], result["reason"], result["fields"], result["citation"]),
                                 ("waiting", "identity_unconfirmed", {}, None))
                self.assertIsNone(result["interpretation"])
                self.assertNotIn("dataset_records", result)
