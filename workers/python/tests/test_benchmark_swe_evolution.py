from __future__ import annotations

import json
import pathlib
import subprocess
import sys
import tempfile
import unittest

WORKERS_PY_DIR = pathlib.Path(__file__).resolve().parents[1]
REPO_ROOT = WORKERS_PY_DIR.parent.parent
if str(WORKERS_PY_DIR) not in sys.path:
    sys.path.insert(0, str(WORKERS_PY_DIR))

import benchmark_swe_evolution  # noqa: E402


class TestBenchmarkSWEEvolution(unittest.TestCase):
    def test_exp1_and_exp3_pass_deterministically_with_zero_paid_api(self) -> None:
        r1 = benchmark_swe_evolution.run_all_benchmarks(REPO_ROOT, bootstrap_samples=1000, seed=42)
        r2 = benchmark_swe_evolution.run_all_benchmarks(REPO_ROOT, bootstrap_samples=1000, seed=42)

        self.assertEqual(r1["paid_api_calls"], 0)
        self.assertEqual(r1["cost_usd"], 0.0)
        self.assertTrue(r1["deterministic"])
        self.assertTrue(r1["summary"]["all_passed"])

        exp1 = r1["exp1"]
        self.assertGreaterEqual(exp1["n_tasks"], 20)
        self.assertEqual(exp1["candidate_interception_rate"], 1.0)
        self.assertLess(exp1["mcnemar_exact_p_value"], 0.001)
        self.assertTrue(exp1["significant_at_alpha_0_05"])
        self.assertGreater(exp1["pass_rate_delta_bootstrap_ci"]["ci_low"], 0.6)

        exp3 = r1["exp3"]
        self.assertGreaterEqual(exp3["total_queries"], 36)
        self.assertLessEqual(exp3["false_recall_rate"], 0.05)
        self.assertEqual(exp3["broken_anchor_detection_rate"], 1.0)
        self.assertEqual(exp3["broken_anchor_demotion_rate"], 1.0)
        self.assertEqual(exp3["blamed_demotion_rate"], 1.0)
        self.assertEqual(exp3["post_blame_pollution_rate"], 0.0)
        self.assertGreater(exp3["approval_utility_boost_delta"], 0.0)

        # Deterministic reproducibility across runs (excluding timestamp)
        r1_cmp = dict(r1)
        r2_cmp = dict(r2)
        r1_cmp.pop("generated_at", None)
        r2_cmp.pop("generated_at", None)
        self.assertEqual(r1_cmp, r2_cmp)

    def test_cli_writes_output_json_cleanly(self) -> None:
        script = WORKERS_PY_DIR / "benchmark_swe_evolution.py"
        with tempfile.TemporaryDirectory() as tmp:
            out_file = pathlib.Path(tmp) / "bench_out.json"
            proc = subprocess.run(
                [sys.executable, str(script), "--output", str(out_file), "--bootstrap-samples", "500"],
                text=True,
                capture_output=True,
                check=True,
            )
            self.assertIn("PASSED", proc.stdout)
            loaded = json.loads(out_file.read_text(encoding="utf-8"))
            self.assertTrue(loaded["ready"])
            self.assertTrue(loaded["summary"]["all_passed"])
