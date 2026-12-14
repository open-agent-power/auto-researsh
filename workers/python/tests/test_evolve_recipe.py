from __future__ import annotations

import io
import json
import os
import pathlib
import sys
import tempfile
import unittest
from unittest import mock

WORKERS_PY_DIR = pathlib.Path(__file__).resolve().parents[1]
REPO_ROOT = WORKERS_PY_DIR.parent.parent
if str(WORKERS_PY_DIR) not in sys.path:
    sys.path.insert(0, str(WORKERS_PY_DIR))

import evolve_recipe  # noqa: E402


def _load_base_recipe(name: str = "R-SWE-02-DEFECT-REPAIR-v1.1-gepa.json") -> dict:
    path = REPO_ROOT / "recipes" / "swe" / name
    return json.loads(path.read_text(encoding="utf-8"))


def _write_run_bundle(
    root: pathlib.Path,
    run_id: str,
    *,
    task_id: str,
    recipe: dict,
    status: str,
    target_passed: bool,
    reg_passed: bool = True,
    fallback_triggered: bool = False,
    failure_category: str = "",
    edit_miss: bool = False,
    clarify_questions: list[dict] | None = None,
) -> pathlib.Path:
    rd = root / run_id
    rd.mkdir(parents=True, exist_ok=True)
    r_sha = evolve_recipe.recipe_content_sha256(recipe)

    (rd / "task_input.json").write_text(
        json.dumps({"run_id": run_id, "task_id": task_id, "dataset_split": "smoke"}),
        encoding="utf-8",
    )
    resolved = dict(recipe)
    resolved["recipe_content_sha256"] = r_sha
    (rd / "resolved_recipe.json").write_text(json.dumps(resolved), encoding="utf-8")
    (rd / "lineage_receipt.json").write_text(
        json.dumps({"run_id": run_id, "fallback_triggered": fallback_triggered}),
        encoding="utf-8",
    )
    if failure_category:
        (rd / "attribution.json").write_text(
            json.dumps({"run_id": run_id, "category": failure_category}),
            encoding="utf-8",
        )
    if clarify_questions is not None:
        (rd / "clarification_questions.json").write_text(
            json.dumps(clarify_questions),
            encoding="utf-8",
        )

    events = [
        {"event_type": "model_call", "payload": {"tokens_in": 400, "tokens_out": 80, "cost_usd": 0.0002}},
        {"event_type": "aci_call", "payload": {"tool": "read_file", "path": "pkg/mod.py", "ok": True}},
    ]
    if edit_miss:
        events.append(
            {
                "event_type": "aci_call",
                "payload": {"tool": "apply_edit", "path": "pkg/mod.py", "ok": False, "reason": "target_not_found"},
            }
        )
    events.extend(
        [
            {"event_type": "aci_call", "payload": {"tool": "apply_edit", "path": "pkg/mod.py", "ok": True}},
            {"event_type": "aci_call", "payload": {"tool": "run_shell", "exit_code": 0, "ok": True}},
        ]
    )
    (rd / "trace.jsonl").write_text("\n".join(json.dumps(e) for e in events) + "\n", encoding="utf-8")

    (rd / "task_trial.json").write_text(
        json.dumps(
            {
                "schema_version": "auto-research.task-trial/v0.4",
                "trial_id": f"trial-{run_id}",
                "run_id": run_id,
                "task_id": task_id,
                "dataset_split": "smoke",
                "recipe_id": recipe["recipe_id"],
                "recipe_content_sha256": r_sha,
                "status": status,
                "isolation_mode": "rootless_docker",
                "patch_applied": True,
                "patch_sha256": "a" * 64,
                "target_tests_passed": target_passed,
                "regression_tests_passed": reg_passed,
                "tokens": {"prompt": 400, "completion": 80},
                "cost_usd": 0.0002,
                "wall_clock_s": 4.2,
                "repair_rounds": 0 if status == "passed" else 2,
                "fallback_triggered": fallback_triggered,
                "failure_category": failure_category or None,
                "valid_for_formal_comparison": not fallback_triggered and status != "infra_error",
            }
        ),
        encoding="utf-8",
    )
    return rd


def _case_filter_formal_trials_strips_fallback_and_infra_noise(tmp_path: pathlib.Path) -> None:
    recipe = _load_base_recipe()
    r1 = _write_run_bundle(tmp_path, "run-clean-pass", task_id="t1", recipe=recipe, status="passed", target_passed=True)
    r2 = _write_run_bundle(
        tmp_path,
        "run-fallback",
        task_id="t2",
        recipe=recipe,
        status="passed",
        target_passed=True,
        fallback_triggered=True,
    )
    r3 = _write_run_bundle(
        tmp_path,
        "run-infra-err",
        task_id="t3",
        recipe=recipe,
        status="infra_error",
        target_passed=False,
        failure_category="infra_noise",
    )
    r4 = _write_run_bundle(
        tmp_path,
        "run-intent-gap",
        task_id="t4",
        recipe=recipe,
        status="failed",
        target_passed=False,
        reg_passed=True,
    )

    records = [evolve_recipe.analyze_run_with_r1_signals(p) for p in (r1, r2, r3, r4)]
    formal, stats = evolve_recipe.filter_formal_trials(records)

    assert stats["total_runs"] == 4
    assert stats["formal_runs"] == 2
    assert stats["excluded_fallback_count"] == 1
    assert stats["excluded_infra_noise_count"] == 1
    formal_ids = {r["run_id"] for r in formal}
    assert formal_ids == {"run-clean-pass", "run-intent-gap"}

    by_id = {r["run_id"]: r for r in formal}
    assert by_id["run-intent-gap"]["failure_category"] == "intent_gap"


def _case_shinka_mad_sigmoid_scale_invariance_and_fertility_decay() -> None:
    entries_base = [
        {"entry_id": "a", "children_count": 0, "fitness": {"raw_fitness": 0.42}},
        {"entry_id": "b", "children_count": 0, "fitness": {"raw_fitness": 0.68}},
        {"entry_id": "c", "children_count": 0, "fitness": {"raw_fitness": 0.85}},
        {"entry_id": "d", "children_count": 0, "fitness": {"raw_fitness": 0.85}},
    ]
    entries_rescaled = [
        {"entry_id": e["entry_id"], "children_count": 0, "fitness": {"raw_fitness": e["fitness"]["raw_fitness"] * 100.0 + 500.0}}
        for e in entries_base
    ]

    probs_base = evolve_recipe.compute_shinka_sampling_weights(entries_base)
    probs_rescaled = evolve_recipe.compute_shinka_sampling_weights(entries_rescaled)
    for p1, p2 in zip(probs_base, probs_rescaled):
        assert abs(p1 - p2) <= 1e-9

    # Fertility decay 1/(1 + children_count): over-sampled parent 'c' yields priority to sibling 'd'
    entries_base[2]["children_count"] = 5
    probs_decayed = evolve_recipe.compute_shinka_sampling_weights(entries_base)
    assert probs_decayed[3] > probs_decayed[2] * 5.5


def _case_structural_fingerprint_ignores_cosmetic_metadata() -> None:
    r1 = _load_base_recipe("R-SWE-03-INTENT-DELTA-SPEC.json")
    r2 = json.loads(json.dumps(r1))
    r2["recipe_id"] = "R-SWE-03-COSMETIC-CLONE"
    r2["version"] = "9.9.9"
    r2["revision_history"] = [{"note": "cosmetic bump only"}]

    assert evolve_recipe.recipe_content_sha256(r1) != evolve_recipe.recipe_content_sha256(r2)
    assert evolve_recipe.canonical_recipe_fingerprint(r1) == evolve_recipe.canonical_recipe_fingerprint(r2)


def _case_occam_razor_prunes_unnecessary_crutches_under_equal_delivery(tmp_path: pathlib.Path) -> None:
    bloated = _load_base_recipe("R-SWE-03-INTENT-DELTA-SPEC.json")
    bloated["experimental_params"]["intent_clarify_mode"] = "enforce"
    bloated["experimental_params"]["recommended_branches_k"] = 3
    bloated["tunable_params"]["oks_recall_top_k"] = 6

    # All tasks already pass unambiguously with zero clarification needed
    r1 = _write_run_bundle(tmp_path, "r-clear-1", task_id="t1", recipe=bloated, status="passed", target_passed=True)
    r2 = _write_run_bundle(tmp_path, "r-clear-2", task_id="t2", recipe=bloated, status="passed", target_passed=True)
    records = [evolve_recipe.analyze_run_with_r1_signals(p) for p in (r1, r2)]
    formal, _ = evolve_recipe.filter_formal_trials(records)
    profile = evolve_recipe.summarize_attribution_profile(formal)
    assert profile["intent_gap_rate"] == 0.0

    import random

    pruned, _ = evolve_recipe.apply_mutation_operator(
        bloated,
        "op_occam_prune_crutches",
        profile,
        [],
        gen_idx=1,
        cand_idx=1,
        rng=random.Random(7),
    )
    evolve_recipe.validate_recipe_contract(pruned)

    fit_bloated = evolve_recipe.evaluate_recipe_fitness(bloated, formal, profile)
    fit_pruned = evolve_recipe.evaluate_recipe_fitness(pruned, formal, profile)

    assert pruned["experimental_params"]["recommended_branches_k"] == 1
    assert pruned["experimental_params"]["intent_clarify_mode"] in {"auto", "off"}
    assert fit_pruned["occam_bloat_penalty"] < fit_bloated["occam_bloat_penalty"]
    assert fit_pruned["raw_fitness"] > fit_bloated["raw_fitness"]


def _case_end_to_end_cli_persists_bandit_and_candidates(tmp_path: pathlib.Path) -> None:
    base_path = REPO_ROOT / "recipes" / "swe" / "R-SWE-02-DEFECT-REPAIR-v1.1-gepa.json"
    base_recipe = _load_base_recipe()
    runs_dir = tmp_path / "runs"
    out_dir = tmp_path / "evolved"

    _write_run_bundle(
        runs_dir,
        "run-ambig-1",
        task_id="ambig-py-1",
        recipe=base_recipe,
        status="failed",
        target_passed=False,
        reg_passed=True,
        edit_miss=True,
    )
    _write_run_bundle(
        runs_dir,
        "run-ambig-2",
        task_id="ambig-go-1",
        recipe=base_recipe,
        status="failed",
        target_passed=False,
        reg_passed=True,
    )
    _write_run_bundle(
        runs_dir,
        "run-fallback-ignored",
        task_id="ambig-py-2",
        recipe=base_recipe,
        status="passed",
        target_passed=True,
        fallback_triggered=True,
    )

    rc = evolve_recipe.main(
        [
            "--base-recipe",
            str(base_path),
            "--runs-dir",
            str(runs_dir),
            "--out-dir",
            str(out_dir),
            "--generations",
            "3",
            "--offspring-per-gen",
            "2",
            "--compare-random-wide",
            "--seed",
            "11",
            "--output",
            str(out_dir / "summary.json"),
        ]
    )
    assert rc == 0

    summary = json.loads((out_dir / "summary.json").read_text(encoding="utf-8"))
    assert summary["formal_trial_filter"]["excluded_fallback_count"] == 1
    assert summary["attribution_profile"]["intent_gap_rate"] >= 0.5
    assert summary["evolution_ledger"]["accepted_novel_candidates"] >= 1
    assert "equal_budget_ablation" in summary

    bandit_file = out_dir / "bandit_state.json"
    assert bandit_file.is_file()
    cand_files = list((out_dir / "candidates").glob("*.json"))
    assert len(cand_files) >= 2
    for cf in cand_files:
        evolve_recipe.validate_recipe_contract(json.loads(cf.read_text(encoding="utf-8")))

    # Verify seamless bandit resume across invocations
    out_dir_2 = tmp_path / "evolved_gen2"
    rc2 = evolve_recipe.main(
        [
            "--base-recipe",
            str(base_path),
            "--runs-dir",
            str(runs_dir),
            "--bandit-state",
            str(bandit_file),
            "--out-dir",
            str(out_dir_2),
            "--generations",
            "1",
            "--offspring-per-gen",
            "2",
            "--output",
            str(out_dir_2 / "summary2.json"),
        ]
    )
    assert rc2 == 0
    summary2 = json.loads((out_dir_2 / "summary2.json").read_text(encoding="utf-8"))
    assert summary2["bandit_state"]["total_pulls"] > summary["bandit_state"]["total_pulls"]


def _case_llm_novelty_check_accounts_cost_in_ledger(tmp_path: pathlib.Path) -> None:
    base_recipe = _load_base_recipe()
    r1 = _write_run_bundle(tmp_path, "r1", task_id="t1", recipe=base_recipe, status="failed", target_passed=False)
    records = [evolve_recipe.analyze_run_with_r1_signals(r1)]

    fake_resp_body = json.dumps(
        {
            "choices": [{"message": {"content": '{"novel": false, "reason": "semantically equivalent"}'}}],
            "usage": {"prompt_tokens": 250, "completion_tokens": 30},
        }
    ).encode("utf-8")

    class _FakeHTTPResp(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    with mock.patch.dict(os.environ, {"OPENAI_API_KEY": "test-dummy-key"}):
        with mock.patch("urllib.request.urlopen", side_effect=lambda *a, **kw: _FakeHTTPResp(fake_resp_body)):
            res = evolve_recipe.run_recipe_evolution(
                [base_recipe],
                records,
                generations=1,
                offspring_per_generation=2,
                llm_novelty_check=True,
                seed=5,
            )

    ledger = res["evolution_ledger"]
    assert ledger["novelty_llm_calls"] >= 1
    assert ledger["rejected_llm_duplicates"] >= 1
    assert ledger["novelty_llm_prompt_tokens"] >= 250
    assert ledger["novelty_llm_cost_usd"] > 0.0


class TestEvolveRecipe(unittest.TestCase):
    def test_filter_formal_trials_strips_fallback_and_infra_noise(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            _case_filter_formal_trials_strips_fallback_and_infra_noise(pathlib.Path(td))

    def test_shinka_mad_sigmoid_scale_invariance_and_fertility_decay(self) -> None:
        _case_shinka_mad_sigmoid_scale_invariance_and_fertility_decay()

    def test_structural_fingerprint_ignores_cosmetic_metadata(self) -> None:
        _case_structural_fingerprint_ignores_cosmetic_metadata()

    def test_occam_razor_prunes_unnecessary_crutches_under_equal_delivery(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            _case_occam_razor_prunes_unnecessary_crutches_under_equal_delivery(pathlib.Path(td))

    def test_end_to_end_cli_persists_bandit_and_candidates(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            _case_end_to_end_cli_persists_bandit_and_candidates(pathlib.Path(td))

    def test_llm_novelty_check_accounts_cost_in_ledger(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            _case_llm_novelty_check_accounts_cost_in_ledger(pathlib.Path(td))
