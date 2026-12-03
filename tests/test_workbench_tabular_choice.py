"""Use the ordinary research-start route for a bound two-candidate choice."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from autoresearch import grouped_quality_adapter as grouped, method_registry as registry
from autoresearch import workbench_tabular_choice as policy
from autoresearch.contracts import canonical
from autoresearch.local_workbench import LocalWorkbench
import test_local_research_start as fixtures


QUESTION = ("Are the two measured values related in this captured table? Check data quality first and investigate missing values "
            "if they could limit the comparison.")
PRIMARY = "data.tabular-quality-audit"
METHODS = [PRIMARY, grouped.TOOL_ID, registry.NUMERIC]
GRANT = {"budget_ref": "local:tabular-observed-coverage", "max_tool_calls": 3, "max_evidence_reads": 0, "max_actions": 3,
         "allowed_methods": METHODS}


def csv_rows(gaps):
    data = [f"r{i},batch-{i % 2},{i + 1},{'' if i < gaps else 2 * i + 1}" for i in range(12)]
    return "id,batch,x,y\n" + "\n".join(data) + "\n"


class WorkbenchTabularChoiceTests(unittest.TestCase):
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

    def submit(self, gaps, request_id, authorization=None):
        packet, _ = self.capture(csv_rows(gaps))
        body = self.body(request_id, canonical(packet).encode(), with_evidence=False)
        body.update(question=QUESTION, authorization=authorization or GRANT, knowledge_scope=None)
        return body, self.post("research-start", body)

    def test_competing_reviewed_methods_switch_order_under_identical_question_and_grant(self):
        high_input, high_result = self.submit(7, "many-unusable-values")
        low_input, low_result = self.submit(1, "few-unusable-values")
        self.assertEqual(high_input["question"], low_input["question"])
        self.assertEqual(high_result["authorization"], low_result["authorization"])
        self.assertEqual([step["method_id"] for step in high_result["batch"]["steps"]], METHODS)
        self.assertEqual([step["method_id"] for step in low_result["batch"]["steps"]], [PRIMARY, registry.NUMERIC])
        for result, order, numerators in ((high_result, METHODS[1:], (7, 5)),
                                         (low_result, METHODS[:0:-1], (1, 11))):
            batch = result["batch"]
            primary, next_step = batch["steps"][:2]
            choice = next_step["plan_update"]["method_selection"]
            original = primary["parent"]["result"]["child"]
            self.assertEqual((choice["audit"]["action_id"], choice["audit"]["result_sha256"]), (original["id"], original["result_sha256"]))
            self.assertEqual(choice["chosen_method_id"], order[0])
            self.assertEqual(tuple(item["coverage"]["numerator"] for item in choice["candidates"]), numerators)
            self.assertTrue(all(item["card_status"] == "applicable" and len(item["host_candidate_ids"]) == 1
                                for item in choice["candidates"]))
            self.assertEqual([item["method_id"] for item in next_step["recipe_decision"]["recipe"]["ordered_methods"]], order)
            self.assertIn("not_selected", [item["status"] for item in choice["candidates"]])
            self.assertEqual((batch["budget"]["fit_attempts_used"], batch["budget"]["new_model_requests"]), (0, 0))
            self.assertEqual(result["delivery"]["status"], "available")
        summary = high_result["batch"]["outcome"]["findings"]
        self.assertEqual(summary["grouped_unusable_values"]["counts"]["y"]["empty"]["total"], 7)
        self.assertEqual(summary["pearson"]["overall"][0]["n"], 5)
        self.assertEqual(self.post("research-start", high_input)["batch"], high_result["batch"])

    def test_fixed_companion_answers_the_same_association_question_even_when_adaptive_waits(self):
        for gaps, adaptive_tools in [(1, 2), (6, 1), (7, 3)]:
            with self.subTest(gaps=gaps):
                request, adaptive = self.submit(gaps, f"paired-choice-{gaps}")
                fixed = self.post("research-start-compare", {"request_id": f"paired-fixed-{gaps}",
                                                              "adaptive_request_id": request["request_id"]})
                self.assertEqual(fixed["authorization"], adaptive["authorization"])
                self.assertEqual(fixed["batch"]["comparison_sha256"], adaptive["batch"]["comparison_sha256"])
                self.assertEqual([step["method_id"] for step in fixed["batch"]["steps"]], METHODS)
                counted = fixed["batch"]["outcome"]["findings"]["pearson"]["overall"][0]
                self.assertEqual(counted["n"], 12 - gaps)
                self.assertAlmostEqual(counted["pearson_r"], 1.0)
                self.assertEqual(adaptive["batch"]["usage"]["local_tool_calls"], adaptive_tools)
                self.assertEqual(fixed["batch"]["usage"], {"local_tool_calls": 3, "evidence_reads": 0})

    def test_equal_coverage_waits_and_rejects_both_candidates_without_dispatch(self):
        _, result = self.submit(6, "equal-observed-coverage")
        batch = result["batch"]
        self.assertEqual((result["status"], batch["stop"]["code"]), ("waiting", "METHOD_SELECTION_WAITING"))
        self.assertEqual(batch["usage"], {"local_tool_calls": 1, "evidence_reads": 0})
        choice = batch["outcome"]["findings"]["method_selection"]
        self.assertIsNone(choice["chosen_method_id"])
        self.assertTrue(all(item["reasons"] == ["EQUAL_OBSERVED_COVERAGE"] for item in choice["candidates"]))

    def test_unreviewed_or_ungranted_method_is_never_dispatched_even_when_its_score_is_higher(self):
        for kind, authorization, cards, reason in (
            ("ungranted", {**GRANT, "allowed_methods": [PRIMARY, registry.NUMERIC]}, policy._CARDS, "METHOD_NOT_AUTHORIZED"),
            ("unreviewed", GRANT, {registry.NUMERIC: policy._CARDS[registry.NUMERIC]}, "REVIEWED_CARD_MISSING"),
        ):
            with self.subTest(kind=kind), patch.object(policy, "_CARDS", cards):
                _, result = self.submit(7, kind, authorization)
                steps = result["batch"]["steps"]
                self.assertEqual([step["method_id"] for step in steps], [PRIMARY, registry.NUMERIC])
                choice = steps[1]["plan_update"]["method_selection"]
                denied = next(item for item in choice["candidates"] if item["method_id"] == grouped.TOOL_ID)
                self.assertIn(reason, denied["reasons"])
