"""Private CSV screening through the existing native study and delivery entries."""
import base64
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from autoresearch import private_csv_screening as screening, project_private_csv_oks as cards
from autoresearch import numeric_association_adapter as association, tabular_quality_adapter as audit
from autoresearch import workbench_private_csv as private_csv
from autoresearch.contracts import fingerprint
from autoresearch.local_workbench import LocalWorkbench
import test_local_research_start as fixtures


QUESTION = "Which numeric column has the strongest sample linear association with flow in this table?"
METHODS = [audit.TOOL_ID, association.TOOL_ID]
TABLE = "flow,a,b,fixed,note\n1.5,3,1.5,7,text\n2.0,4,3.0,7,text\n3.5,7,7.1,7,text\n4.0,8,5.4,7,text\n5.5,11,2.2,7,text\n"


def request(request_id, *, table=TABLE, question=QUESTION, methods=METHODS, max_tools=2):
    raw = table.encode()
    return {"request_id": request_id, "question": question, "evidence": None, "knowledge_scope": None,
            "source": {"encoding": private_csv.ENCODING, "sha256": sha256(raw).hexdigest(),
                       "bytes_base64": base64.b64encode(raw).decode(), "file_name": "screening.csv"},
            "authorization": {"max_actions": max_tools, "max_tool_calls": max_tools, "max_evidence_reads": 0,
                              "budget_ref": "screening-test", "allowed_methods": methods}}


class PrivateScreeningTests(unittest.TestCase):
    serve = fixtures.LocalResearchStartTests.serve
    request = fixtures.LocalResearchStartTests.request
    session = fixtures.LocalResearchStartTests.session
    post = fixtures.LocalResearchStartTests.post

    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())) / "manager"
        self.manager = LocalWorkbench(self.root)
        self.launcher = SimpleNamespace(executable="approved-local-fixture", _check_executable=lambda: None)
        self.server = self.serve(local_workspace=self.manager, allow_local_actions=True, private_oks_launcher=self.launcher)
        self.headers = self.session(self.server)

    def recall(self, launcher, files, question, *, omit=()):
        header = {"schema_version": "recall-hit/v1", "channel": "episodic", "rank": 1,
                  "uri": "oks://" + cards.RAW, "source_path": cards.RAW, "snippet": files[cards.RAW].decode().lower(), "type": "raw"}
        ranked = []
        for rank, recipe in enumerate((screening.RECIPE, cards.RECIPE_ID), 1):
            if recipe in omit:
                continue
            path = cards._card_path(recipe)
            ranked.append({"schema_version": "recall-hit/v1", "channel": "knowledge", "rank": rank, "uri":"oks://" + path,
                           "slug": recipe, "type": "strategy", "body_preview": files[path].decode().split("---\n", 2)[2]})
        return {"episodic": [header], "knowledge": ranked}

    def start(self, body, *, omitted=()):
        with patch.object(cards, "_recall", side_effect=lambda *args: self.recall(*args, omit=omitted)) as mock:
            result = self.post("research-start", body)
        self.assertEqual(mock.call_count, 1)
        self.assertEqual(result["private_csv_oks"]["schema_version"], "project-private-csv-oks-v4")
        return result

    def test_target_only_uses_actual_results_and_cold_readback(self):
        body = request("winner-one")
        result = self.start(body)
        batch = result["batch"]
        self.assertEqual(batch["stop"]["code"], "RESEARCH_OBJECTIVE_MET")
        self.assertEqual([step["method_id"] for step in batch["steps"]], METHODS)
        self.assertEqual(batch["usage"], {"local_tool_calls": 2, "evidence_reads": 0})
        self.assertEqual(batch["budget"]["fit_attempts_used"], 0)
        self.assertEqual(batch["budget"]["new_model_requests"], 0)
        finding = batch["outcome"]["findings"]["pearson_screening"]
        self.assertEqual(finding["winners"], ["a"])
        self.assertEqual(finding["candidates"][0]["n"], 5)
        self.assertEqual(finding["candidates"][0]["measured_rank"], 1)
        self.assertEqual(finding["candidates"][-1]["reason"], "constant_predictor")
        self.assertEqual(len(result["delivery"]["downloads"]), 5)
        self.server = self.serve(local_workspace=LocalWorkbench(self.root), allow_local_actions=True)
        self.headers = self.session(self.server)
        with patch.object(cards, "_recall", side_effect=AssertionError("Replayed local lookup")):
            self.assertEqual(self.post("research-start-resume", {"request_id": body["request_id"]}), {**result, "replayed": True})
        original = next(self.root.glob(f"inputs/*/{cards.FOLDER}/{cards._card_path(screening.RECIPE)}"))
        original.write_bytes(b"changed reviewed card")
        status, changed = self.request(self.server, "/api/local-workbench/research-start/winner-one.json")
        self.assertEqual(status, 409)
        self.assertEqual(changed["code"], "EVIDENCE_CHANGED")

    def test_equal_sizes_different_rows_are_not_same_coverage(self):
        different = TABLE.replace("1.5,3,1.5", "1.5,,1.5").replace("2.0,4,3.0", "2.0,4,")
        ambiguous = self.start(request("unequal-coverage", table=different))["batch"]
        self.assertEqual(ambiguous["stop"]["code"], "PRIVATE_SCREENING_EVIDENCE_REQUIRED")
        found = ambiguous["outcome"]["findings"]["pearson_screening"]
        self.assertEqual(found["winners"], [])
        self.assertFalse(found["same_paired_rows"])
        a, b, _ = found["candidates"]
        self.assertEqual(a["n"], b["n"])
        self.assertNotEqual(a["pair_sample_sha256"], b["pair_sample_sha256"])
        explicitly_pairwise = QUESTION + " Rank using each column’s own complete pairs."
        qualified = self.start(request("individual-coverage", table=different, question=explicitly_pairwise))["batch"]
        self.assertEqual(qualified["stop"]["code"], "RESEARCH_OBJECTIVE_MET")
        self.assertEqual(qualified["outcome"]["findings"]["pearson_screening"]["winners"], ["a"])

    def test_common_rows_recompute_only_when_saved_row_sets_differ(self):
        question = QUESTION + " Recompute using the same rows complete across the target and all declared comparison fields."
        methods = [*METHODS, screening.COMMON_TOOL]
        # Equal marginal counts with differing coordinates require the third check.
        different = TABLE.replace("1.5,3,1.5", "1.5,,1.5").replace("2.0,4,3.0", "2.0,4,")
        matching = TABLE.replace("1.5,3,1.5,7", "1.5,,,").replace("2.0,4,3.0,7", "2.0,,,")
        for label, table, steps, mode in (("different", different, methods, "recomputed"),
                                          ("matching", matching, METHODS, "reused_identical_pairs")):
            with self.subTest(label=label):
                body = request("common-" + label, table=table, question=question, max_tools=3, methods=methods)
                batch = self.start(body)["batch"]
                result = batch["outcome"]["findings"]["pearson_screening"]
                self.assertEqual([step["method_id"] for step in batch["steps"]], steps)
                self.assertEqual(result["winners"], ["a"])
                self.assertEqual(result["common_sample"], {"status": mode, "n": 3, "excluded": 2,
                                                            "row_sha256": fingerprint([3, 4, 5])})
                if label == "different":
                    prior = result["pairwise"]
                    self.assertEqual(batch["steps"][2]["parameters"], {"based_on_action_id": prior["association_action_id"],
                                                                      "based_on_result_sha256": prior["association_result_sha256"]})
                    self.assertEqual(len({row["pair_sample_sha256"] for row in prior["candidates"]}), 3)

    def test_common_rows_budget_and_insufficient_pair_evidence(self):
        question = QUESTION + " Recompute using the same rows complete across all declared comparison fields."
        different = TABLE.replace("1.5,3,1.5", "1.5,,1.5").replace("2.0,4,3.0", "2.0,4,").replace("3.5,7,7.1", "3.5,,")
        methods = [*METHODS, screening.COMMON_TOOL]
        for label, limit, allowed, status in (("method-denied", 3, METHODS, "not_authorized"),
                                               ("action-cap", 2, methods, "not_authorized"),
                                               ("two-rows", 3, methods, "recomputed")):
            with self.subTest(label=label):
                body = request("common-" + label, table=different, question=question, max_tools=limit, methods=allowed)
                batch = self.start(body)["batch"]
                result = batch["outcome"]["findings"]["pearson_screening"]
                self.assertEqual(result["common_sample"]["status"], status)
                self.assertEqual(batch["usage"]["local_tool_calls"], 3 if label == "two-rows" else 2)
                self.assertEqual(result["winners"], [])
                self.assertTrue(result["pairwise"]["candidates"])
                if label == "two-rows":
                    self.assertEqual(result["common_sample"]["row_sha256"], fingerprint([4, 5]))
                    self.assertTrue(all(row["reason"] == "insufficient_pairs" for row in result["candidates"]))
                else:
                    self.assertEqual(result["candidates"], [])

    def test_missing_roles_card_or_tool_preserves_audit(self):
        cases = [(request("missing-field", question=QUESTION.replace("flow", "absent")), ()),
                 (request("one-authorized-tool", methods=METHODS[:1], max_tools=1), ()),
                 (request("only-audit-recalled"), (screening.RECIPE,))]
        for body, omitted in cases:
            with self.subTest(request_id=body["request_id"]):
                waiting = self.start(body, omitted=omitted)
                self.assertEqual(waiting["status"], "waiting")
                self.assertEqual([step["method_id"] for step in waiting["batch"]["steps"]], METHODS[:1])
                self.assertTrue(waiting["batch"]["stop"]["missing_evidence"])
                self.assertEqual(waiting["batch"]["outcome"]["findings"]["rows"], 5)

    def test_chinese_and_broader_objective_parser(self):
        for statement in ("哪一数值列和样本流量在这张表的样本线性关联最强？",
                          "本表中，哪个数值列与`样本流量`的样本相关最强？"):
            with self.subTest(statement=statement):
                self.assertEqual(screening.request(statement)["requested_target"], "样本流量")
        common = "哪一数值列和流量的样本线性关联最强？用同一批在所有已声明比较字段都完整的记录重新计算并决定赢家。"
        self.assertEqual(screening.request(common)["comparison_basis"], screening.COMMON_BASIS)
        self.assertFalse(screening.request(QUESTION + " Does it cause the target?")["bounded_question"])
        self.assertIsNone(screening.request("What is Pearson r between a and flow?"))
