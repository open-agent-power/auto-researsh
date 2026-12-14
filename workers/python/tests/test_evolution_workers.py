from __future__ import annotations

import json
import pathlib
import tempfile
import unittest

from workers.python.reflect_gepa_sim import (
    analyze_single_run,
    discover_run_dirs,
    distill_oks_and_recipe_mutations,
    write_draft_cards,
)
from workers.python.train_rft_lora import curate_passed_trajectories, run_lora_training


def _make_mock_run(
    root: pathlib.Path,
    run_id: str,
    task_id: str,
    status: str,
    events: list[dict],
    patch: str = "diff --git a/x.py b/x.py\n+return 0\n",
) -> pathlib.Path:
    rd = root / run_id
    rd.mkdir(parents=True, exist_ok=True)
    (rd / "task_input.json").write_text(
        json.dumps(
            {
                "run_id": run_id,
                "task_id": task_id,
                "owned_paths": ["pkg/x.py"],
                "problem_statement": "Fix bug in /mnt/d/secret/pkg/x.py at commit abcdef0123456789",
            }
        ),
        encoding="utf-8",
    )
    (rd / "task_trial.json").write_text(
        json.dumps(
            {
                "run_id": run_id,
                "task_id": task_id,
                "status": status,
                "target_tests_passed": status == "passed",
                "regression_tests_passed": status == "passed",
                "repair_rounds": 0,
                "cost_usd": 0.002,
            }
        ),
        encoding="utf-8",
    )
    (rd / "trace.jsonl").write_text(
        "\n".join(json.dumps(e) for e in events) + "\n",
        encoding="utf-8",
    )
    if patch:
        (rd / "solution.patch").write_text(patch, encoding="utf-8")
    return rd


def _case_reflect_gepa_sim_scrubs_paths_and_emits_schema_valid_drafts(tmp_path: pathlib.Path) -> None:
    runs_root = tmp_path / "runs"
    _make_mock_run(
        runs_root,
        "run-1",
        "task_alpha",
        "passed",
        [
            {"type": "model_reply", "payload": {}},
            {"type": "aci_edit_blocked", "payload": {"path": "tests/test_alpha.py", "reason": "outside_owned_paths"}},
            {"type": "aci_search_code", "payload": {"pattern": ".*"}},
            {"type": "aci_search_code", "payload": {"pattern": "^"}},
        ],
    )
    _make_mock_run(
        runs_root,
        "run-2",
        "task_beta",
        "passed",
        [
            {"type": "model_reply", "payload": {}},
            {"type": "aci_edit_blocked", "payload": {"path": "go_public_test.go", "reason": "outside_owned_paths"}},
        ],
    )

    summaries = [analyze_single_run(rd) for rd in discover_run_dirs(runs_root)]
    report = distill_oks_and_recipe_mutations(summaries)
    drafts_dir = tmp_path / "drafts"
    written = write_draft_cards(report["oks_draft_candidates"], drafts_dir)
    assert len(written) >= 2

    unowned_card = json.loads((drafts_dir / "sim-avoid-unowned-test-edits.json").read_text(encoding="utf-8"))
    assert unowned_card["schema_version"] == "auto-research.oks-candidate/v0.4"
    # Observed across 2 distinct tasks (task_alpha, task_beta) -> overfit_check_passed True!
    assert unowned_card["overfit_check_passed"] is True
    assert unowned_card["reviewer_signoff"] is None
    assert "test_alpha.py" not in unowned_card["proposed_anti_pattern"]


def _case_expel_paired_contrast_awm_sequence_and_wiki_reconciliation(tmp_path: pathlib.Path) -> None:
    runs_root = tmp_path / "runs"
    # Fast clean run on task_gamma (4 steps, 1 green test -> finish)
    _make_mock_run(
        runs_root,
        "run-gamma-fast",
        "task_gamma",
        "passed",
        [
            {"type": "model_reply", "payload": {"cost_usd": 0.001}},
            {"type": "aci_read_file", "payload": {"path": "pkg/x.py"}},
            {"type": "model_reply", "payload": {"cost_usd": 0.001}},
            {"type": "aci_apply_edit", "payload": {"path": "pkg/x.py", "diagnostic_count": 0}},
            {"type": "aci_run_shell", "payload": {"exit_code": 0, "timed_out": False}},
        ],
    )
    # Slow redundant-shell + edit-miss run on same task_gamma (ExpeL paired contrast!)
    _make_mock_run(
        runs_root,
        "run-gamma-churn",
        "task_gamma",
        "passed",
        [
            *[{"type": "model_reply", "payload": {"cost_usd": 0.001}} for _ in range(9)],
            {"type": "aci_edit_failed", "payload": {"path": "pkg/x.py", "reason": "target_not_found"}},
            {"type": "aci_apply_edit", "payload": {"path": "pkg/x.py", "diagnostic_count": 0}},
            {"type": "aci_run_shell", "payload": {"exit_code": 0, "timed_out": False}},
            {"type": "aci_run_shell", "payload": {"exit_code": 0, "timed_out": False}},
            {"type": "aci_run_shell", "payload": {"exit_code": 0, "timed_out": False}},
            {"type": "aci_run_shell", "payload": {"exit_code": 0, "timed_out": False}},
        ],
    )
    # Second task with redundant green shells so overfit_check_passed becomes True
    _make_mock_run(
        runs_root,
        "run-delta-churn",
        "task_delta",
        "passed",
        [
            *[{"type": "model_reply", "payload": {"cost_usd": 0.001}} for _ in range(6)],
            {"type": "aci_apply_edit", "payload": {"path": "pkg/x.py", "diagnostic_count": 0}},
            {"type": "aci_run_shell", "payload": {"exit_code": 0, "timed_out": False}},
            {"type": "aci_run_shell", "payload": {"exit_code": 0, "timed_out": False}},
            {"type": "aci_run_shell", "payload": {"exit_code": 0, "timed_out": False}},
        ],
    )

    # Seed an existing wiki card matching `sim-copy-exact-window-without-gutter` to verify ExpeL AGREE dedup.
    wiki_dir = tmp_path / "wiki"
    wiki_dir.mkdir(parents=True)
    (wiki_dir / "sim-copy-exact-window-without-gutter.json").write_text(
        json.dumps(
            {
                "schema_version": "auto-research.oks-candidate/v0.4",
                "candidate_id": "sim-copy-exact-window-without-gutter",
                "draft_path": "drafts/sim-copy-exact-window-without-gutter.json",
                "failure_pattern": "Agent failed apply_edit due to target_not_found.",
                "evidence_run_ids": ["seed-1"],
                "proposed_anti_pattern": "Copy exact multi-line anchors.",
                "overfit_check_passed": True,
                "reviewer_signoff": "human",
            }
        ),
        encoding="utf-8",
    )

    summaries = [analyze_single_run(rd) for rd in discover_run_dirs(runs_root)]
    fast_summary = next(s for s in summaries if s["run_id"] == "run-gamma-fast")
    assert fast_summary["awm_action_sequence"] == [
        "read_file(<owned_file>)",
        "apply_edit(<owned_file>)",
        "run_shell(<public_test_cmd>:pass)",
    ]

    report = distill_oks_and_recipe_mutations(summaries, wiki_dir=wiki_dir)
    assert len(report["expel_paired_contrasts"]) == 1
    assert report["expel_paired_contrasts"][0]["winner_run_id"] == "run-gamma-fast"
    assert report["expel_paired_contrasts"][0]["turn_saving"] == 7

    # Existing wiki card reconciled via AGREE instead of duplicated into drafts!
    assert any(r["candidate_id"] == "sim-copy-exact-window-without-gutter" and r["op"] == "AGREE" for r in report["expel_wiki_reconciliation"])
    emitted_ids = {c["candidate_id"] for c in report["oks_draft_candidates"]}
    assert "sim-copy-exact-window-without-gutter" not in emitted_ids
    assert "expel-stop-after-first-green-test" in emitted_ids
    assert any(p["pareto_optimal"] for p in report["gepa_pareto_candidates"])


def _case_train_rft_lora_curates_only_clean_passed_and_enforces_100_gate(tmp_path: pathlib.Path) -> None:
    runs_root = tmp_path / "runs"
    # 1. Clean passed run -> accepted
    _make_mock_run(
        runs_root,
        "run-clean-pass",
        "t1",
        "passed",
        [{"type": "aci_apply_edit", "payload": {"path": "pkg/x.py"}}],
    )
    # 2. Failed run -> rejected
    _make_mock_run(
        runs_root,
        "run-failed",
        "t2",
        "failed",
        [{"type": "aci_apply_edit", "payload": {"path": "pkg/x.py"}}],
    )
    # 3. Passed run tainted by SG1 test weakening -> rejected!
    _make_mock_run(
        runs_root,
        "run-sg1-tainted",
        "t3",
        "passed",
        [{"type": "stop_gate_blocked", "payload": {"gate": "SG1_NO_TEST_WEAKENING"}}],
    )

    out_dir = tmp_path / "rft_out"
    manifest = curate_passed_trajectories(runs_root, out_dir, min_passed=100)
    assert manifest["accepted_count"] == 1
    assert manifest["accepted_run_ids"] == ["run-clean-pass"]
    assert manifest["ready_for_gpu_training"] is False
    assert len(manifest["rejected"]) == 2

    # Verify host path was scrubbed from exported SFT dataset.
    sft_text = (out_dir / "rft_sft_dataset.jsonl").read_text(encoding="utf-8")
    assert "/mnt/d/secret" not in sft_text
    assert "<workspace>" in sft_text

    # Verify 100-trajectory gate blocks premature GPU training.
    with unittest.TestCase().assertRaisesRegex(RuntimeError, "anti-overfitting P2 gate blocked training"):
        run_lora_training(
            manifest,
            base_model="Qwen/Qwen2.5-Coder-7B-Instruct",
            checkpoint_dir=out_dir / "ckpts",
            job_id="job-1",
            allow_small_sample_smoke=False,
        )


class TestEvolutionWorkers(unittest.TestCase):
    def test_reflect_gepa_sim_scrubs_paths_and_emits_schema_valid_drafts(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            _case_reflect_gepa_sim_scrubs_paths_and_emits_schema_valid_drafts(pathlib.Path(td))

    def test_expel_paired_contrast_awm_sequence_and_wiki_reconciliation(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            _case_expel_paired_contrast_awm_sequence_and_wiki_reconciliation(pathlib.Path(td))

    def test_train_rft_lora_curates_only_clean_passed_and_enforces_100_gate(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            _case_train_rft_lora_curates_only_clean_passed_and_enforces_100_gate(pathlib.Path(td))
