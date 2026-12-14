from __future__ import annotations

import json
import subprocess
import sys
import unittest
from pathlib import Path

from workers.python.eval_stats import evaluate_paired_trials, exact_mcnemar_two_sided_pvalue


class TestEvalStats(unittest.TestCase):
    def test_exact_mcnemar_and_positive_candidate_gain(self) -> None:
        # 16 unique tasks: candidate solves 10 tasks that baseline failed, with 0 regressions.
        pairs = []
        for idx in range(16):
            cand_ok = idx < 13
            base_ok = idx < 3
            pairs.append(
                {
                    "task_id": f"swe_task_{idx:02d}",
                    "baseline_passed": base_ok,
                    "candidate_passed": cand_ok,
                    "baseline_cost_usd": 0.20,
                    "candidate_cost_usd": 0.15,
                }
            )
        report = evaluate_paired_trials({"pairs": pairs, "bootstrap_samples": 2000, "seed": 7})
        self.assertEqual(report["n_unique_tasks"], 16)
        self.assertFalse(report["inconclusive_sample_size"])
        self.assertEqual(report["contingency"]["candidate_only_passed"], 10)
        self.assertEqual(report["contingency"]["baseline_only_passed"], 0)
        self.assertLess(report["mcnemar"]["exact_p_value_two_sided"], 0.01)
        self.assertTrue(report["mcnemar"]["significant_at_alpha"])
        self.assertGreater(report["pass_rate_delta_bootstrap_ci"]["ci_low"], 0.30)
        self.assertLess(report["cost_usd_delta_bootstrap_ci"]["ci_high"], 0.0)

    def test_small_sample_marked_inconclusive_and_cli_stdin_roundtrip(self) -> None:
        self.assertEqual(exact_mcnemar_two_sided_pvalue(0, 0), 1.0)

        script = Path(__file__).resolve().parents[1] / "eval_stats.py"
        payload = {
            "pairs": [
                {"task_id": "t1", "baseline_passed": True, "candidate_passed": True},
                {"task_id": "t2", "baseline_passed": False, "candidate_passed": True},
            ],
            "bootstrap_samples": 500,
        }
        proc = subprocess.run(
            [sys.executable, str(script), "--input", "-"],
            input=json.dumps(payload),
            text=True,
            capture_output=True,
            check=True,
        )
        out = json.loads(proc.stdout)
        self.assertEqual(out["n_unique_tasks"], 2)
        self.assertTrue(out["inconclusive_sample_size"])
