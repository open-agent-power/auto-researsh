"""The ordinary CSV upload ranks only cards actually found in its private index."""
from base64 import b64encode
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from autoresearch import oks_source_entry as oks, project_private_csv_oks as cards
from autoresearch import workbench_private_csv as private_csv
from autoresearch.contracts import canonical
from autoresearch.local_workbench import LocalWorkbench
import test_local_research_start as fixtures


QUESTION = "Are flow and temperature related in this table? Check whether missing values cluster by batch before estimating the relationship."
METHODS = ["data.tabular-quality-audit", "data.grouped-quality-profile", "data.numeric-association"]


def csv_bytes(missing):
    return ("batch,flow,temperature\n" + "\n".join(
        f"shift-{index % 2},{index + 1},{'' if index < missing else (index * 3 + 10)}" for index in range(12)) + "\n").encode()


def body(missing, request_id, methods=METHODS):
    raw = csv_bytes(missing)
    return {"request_id": request_id, "question": QUESTION, "evidence": None, "knowledge_scope": None,
            "source": {"encoding": private_csv.ENCODING, "sha256": sha256(raw).hexdigest(), "bytes_base64": b64encode(raw).decode(),
                       "file_name": "measurements.csv"},
            "authorization": {"max_actions": 3, "max_tool_calls": 3, "max_evidence_reads": 0, "budget_ref": "local:private-adaptive-choice",
                              "allowed_methods": methods}}


def recall_without(*absent):
    def lookup(args, root, *, byte_limit):
        raw = (root / cards.RAW).read_text().lower()
        recipe_hits = []
        ids = [name for name in (cards.GROUP_RECIPE, cards.RECIPE_ID, cards.PEARSON_RECIPE) if name not in absent]
        for rank, recipe in enumerate(ids, start=1):
            path = cards._card_path(recipe)
            actual = (root / path).read_text().split("---\n", 2)[2].strip()
            recipe_hits.append({"schema_version": "recall-hit/v1", "channel": "knowledge", "rank": rank,
                                "uri": "oks://" + path, "slug": recipe, "body_preview": actual, "type": "strategy"})
        return canonical({"schema_version": "recall-response/v1", "query": args[-1], "limit": oks.RECALL_LIMIT,
            "goal": {"mode": "none"}, "episodic": [{"schema_version": "recall-hit/v1", "channel": "episodic", "rank": 1,
                "uri": "oks://" + cards.RAW, "source_path": cards.RAW, "snippet": raw, "type": "raw"}], "knowledge": recipe_hits}).encode()
    return lookup


class PrivateAdaptiveChoiceTests(unittest.TestCase):
    serve = fixtures.LocalResearchStartTests.serve
    session = fixtures.LocalResearchStartTests.session
    request = fixtures.LocalResearchStartTests.request
    post = fixtures.LocalResearchStartTests.post

    def setUp(self):
        self.manager = LocalWorkbench(Path(self.enterContext(TemporaryDirectory())) / "manager")
        launcher = SimpleNamespace(executable="trusted-local-test", _check_executable=lambda: None)
        self.server = self.serve(local_workspace=self.manager, allow_local_actions=True, private_oks_launcher=launcher)
        self.headers = self.session(self.server)

    def test_named_observations_and_group_are_taken_from_natural_question(self):
        header = ["batch", "flow", "temperature"]
        self.assertEqual(private_csv.adaptive_association_roles(QUESTION, header),
                         {"target": "temperature", "features": ["flow"], "groups": ["batch"]})
        chi = "流量和温度是否相关？如果缺失会影响比较，按批次分组查看缺失值。"
        self.assertEqual(private_csv.adaptive_association_roles(chi, ["批次", "流量", "温度"])["groups"], ["批次"])
        self.assertIsNone(private_csv.adaptive_association_roles(QUESTION, ["flow", "temperature", "shift"]))

    def test_both_private_cards_are_exactly_recalled_and_choice_depends_on_audit(self):
        with patch.object(oks, "_bounded_command", side_effect=recall_without()) as recall:
            high, low = (self.post("research-start", body(missing, f"normal-{missing}")) for missing in (7, 1))
        self.assertEqual(recall.call_count, 2)
        self.assertEqual([row["method_id"] for row in high["batch"]["steps"]], METHODS)
        self.assertEqual([row["method_id"] for row in low["batch"]["steps"]], METHODS[::2])
        for result in (high, low):
            receipt = result["private_csv_oks"]
            self.assertEqual(receipt["schema_version"], "project-private-csv-oks-v3")
            choice = result["batch"]["steps"][1]["plan_update"]["method_selection"]
            self.assertEqual(choice["private_oks_receipt_sha256"], receipt["receipt_sha256"])
            self.assertEqual(choice["card_lookup"], "project_private_oks")
            self.assertTrue(all(item["private_oks_hit"]["verdict"] == "applicable" for item in choice["candidates"]))
            self.assertEqual(result["batch"]["budget"]["fit_attempts_used"], 0)
            self.assertEqual(result["delivery"]["status"], "available")

    def test_missing_or_ungranted_cards_cannot_dispatch_and_no_followups_wait(self):
        cases = (("group-missing", (cards.GROUP_RECIPE,), METHODS, METHODS[::2], "PRIVATE_OKS_CARD_NOT_RECALLED"),
                 ("group-ungranted", (), METHODS[::2], METHODS[::2], "METHOD_NOT_AUTHORIZED"),
                 ("both-missing", (cards.GROUP_RECIPE, cards.PEARSON_RECIPE), METHODS, METHODS[:1], None),
                 ("audit-missing", (cards.RECIPE_ID,), METHODS, [], None))
        for request_id, absent, grant, expected, reason in cases:
            with self.subTest(request_id=request_id), patch.object(oks, "_bounded_command", side_effect=recall_without(*absent)):
                result = self.post("research-start", body(7, request_id, grant))
                steps = result["batch"]["steps"]
                self.assertEqual([row["method_id"] for row in steps], expected)
                if reason:
                    choices = steps[1]["plan_update"]["method_selection"]["candidates"]
                    self.assertIn(reason, choices[0]["reasons"])
                else:
                    code = "METHOD_SELECTION_WAITING" if steps else "PRIVATE_CSV_RECIPE_REQUIRED"
                    self.assertEqual(result["batch"]["stop"]["code"], code)
