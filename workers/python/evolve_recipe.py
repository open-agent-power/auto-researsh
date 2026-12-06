#!/usr/bin/env python3
"""R2 Small-Sample Recipe Evolution Engine (`evolve_recipe.py`).

Grounded in:
  - `OKS-RADAR-20261206-02` (`SakanaAI/ShinkaEvolve` @ `0f1ae6832551d8d0c8e74cdc6b019943cbcd0784`):
    1) Median + MAD scale-normalized sigmoid * 1/(1 + children_count) parent sampling;
    2) Low-cost canonical structural fingerprint novelty rejection before optional LLM novelty check
       (with all LLM tokens/USD strictly accounted into the evolution ledger);
    3) Pure-JSON persisted reliability + cost-aware mutation operator bandit;
    4) Occam's Razor anti-bloat complexity penalty + equal-budget wide random sampling ablation.
  - `OKS-RADAR-20261206-01`: Intent counter-example clarification & living `DeltaSpec` tuning
    kept dynamically adjustable in `Recipe.experimental_params` (Crutch, never a hardcoded Cage).
  - Integrates `reflect_gepa_sim.py` trajectory friction & OKS/SIM non-parametric distillation.

Safety & Governance Invariants:
  - Strips `fallback_triggered == True` and `failure_category == "infra_noise"` (`infra_error`)
    trials from formal fitness statistics (`filter_formal_trials`).
  - Emits schema-valid `auto-research.recipe/v0.4` candidates with `maturity.evidence = "experimental"`;
    never self-promotes recipes or writes to `kb/oks/wiki/` without Track B Mode-2 `ar gate`.
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import math
import os
import pathlib
import random
import statistics
import sys
import urllib.error
import urllib.request
from typing import Any

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
WORKERS_PY_DIR = pathlib.Path(__file__).resolve().parent
if str(WORKERS_PY_DIR) not in sys.path:
    sys.path.insert(0, str(WORKERS_PY_DIR))

import reflect_gepa_sim  # noqa: E402

SCHEMA_RECIPE = "auto-research.recipe/v0.4"
SCHEMA_EVOLUTION_ARCHIVE = "auto-research.recipe-evolution-archive/v1.0"
DEFAULT_RECIPE_SCHEMA_PATH = REPO_ROOT / "contracts" / "recipe.schema.json"

FAILURE_CATEGORIES = ("intent_gap", "tool_friction", "model_reasoning", "infra_noise")


def canonical_json_bytes(obj: Any) -> bytes:
    """Deterministic UTF-8 canonical JSON serialization matching Go `contracts` hashing."""
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def recipe_content_sha256(recipe: dict[str, Any]) -> str:
    """Compute full content SHA-256 of a recipe JSON object."""
    return sha256_hex(canonical_json_bytes(recipe))


def canonical_recipe_fingerprint(recipe: dict[str, Any]) -> str:
    """Compute structural novelty fingerprint over functional semantics only.

    Excludes cosmetic/lineage fields (`recipe_id`, `version`, `maturity`,
    `positive_evidence`, `negative_evidence`, `revision_history`, `method_references`)
    so duplicate parameter configurations are deterministically rejected at zero LLM cost.
    """
    functional_core = {
        "domain": recipe.get("domain", ""),
        "stages": list(recipe.get("stages") or []),
        "guardrails": recipe.get("guardrails") or {},
        "tunable_params": recipe.get("tunable_params") or {},
        "stage_skills": recipe.get("stage_skills") or {},
        "feedback_branches": recipe.get("feedback_branches") or [],
        "applicability_predicates": recipe.get("applicability_predicates"),
        "experimental_params": recipe.get("experimental_params") or {},
    }
    return sha256_hex(canonical_json_bytes(functional_core))


def validate_recipe_contract(
    recipe: dict[str, Any],
    schema_path: pathlib.Path = DEFAULT_RECIPE_SCHEMA_PATH,
) -> None:
    """Validate candidate recipe against `contracts/recipe.schema.json` (`auto-research.recipe/v0.4`)."""
    if recipe.get("schema_version") != SCHEMA_RECIPE:
        raise ValueError(f"Invalid recipe schema_version: {recipe.get('schema_version')!r}")
    if "promotion_thresholds" in recipe:
        raise ValueError("Recipe must not embed promotion_thresholds (governed by eval_packs/governance.yaml)")

    required = (
        "schema_version",
        "recipe_id",
        "version",
        "domain",
        "stages",
        "guardrails",
        "tunable_params",
        "stage_skills",
        "feedback_branches",
    )
    for key in required:
        if key not in recipe:
            raise ValueError(f"Recipe missing required field {key!r}")

    stages = recipe["stages"]
    if not isinstance(stages, list) or not stages or len(set(stages)) != len(stages):
        raise ValueError("Recipe stages must be a non-empty list of unique stage names")

    guardrails = recipe["guardrails"]
    for gk in ("max_budget_usd", "max_total_steps", "max_unverified_diff_lines"):
        if gk not in guardrails:
            raise ValueError(f"Recipe guardrails missing {gk!r}")
    if guardrails["max_budget_usd"] < 0 or guardrails["max_total_steps"] < 1 or guardrails["max_unverified_diff_lines"] < 0:
        raise ValueError("Recipe guardrails violate non-negative / minimum bounds")

    tp = recipe["tunable_params"]
    if tp.get("task_granularity") not in {"coarse", "medium", "fine"}:
        raise ValueError(f"Invalid tunable_params.task_granularity: {tp.get('task_granularity')!r}")
    if int(tp.get("oks_recall_top_k", -1)) < 0 or int(tp.get("reset_after_failed_repairs", 0)) < 1:
        raise ValueError("Invalid tunable_params numeric bounds")

    for stage_name, skills in (recipe.get("stage_skills") or {}).items():
        if not isinstance(skills, list) or len(skills) > 2 or len(set(skills)) != len(skills):
            raise ValueError(f"stage_skills[{stage_name!r}] must have <=2 unique skills")

    if schema_path.is_file():
        try:
            import jsonschema  # type: ignore

            schema = json.loads(schema_path.read_text(encoding="utf-8-sig"))
            jsonschema.validate(instance=recipe, schema=schema)
        except ImportError:
            pass


def _read_optional_json(path: pathlib.Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def _read_optional_json_any(path: pathlib.Path) -> Any:
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError):
        return None


def _read_optional_jsonl(path: pathlib.Path) -> list[dict[str, Any]]:
    if not path.is_file():
        return []
    items: list[dict[str, Any]] = []
    try:
        for raw_line in path.read_text(encoding="utf-8-sig").splitlines():
            line = raw_line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
                if isinstance(obj, dict):
                    items.append(obj)
            except json.JSONDecodeError:
                continue
    except OSError:
        return []
    return items


def analyze_run_with_r1_signals(run_dir: pathlib.Path) -> dict[str, Any]:
    """Combine `reflect_gepa_sim.analyze_single_run` with R1 attribution, friction, and fallback metadata."""
    base = reflect_gepa_sim.analyze_single_run(run_dir)
    trial = _read_optional_json(run_dir / "task_trial.json")
    lineage = _read_optional_json(run_dir / "lineage_receipt.json")
    attribution = _read_optional_json(run_dir / "attribution.json")
    friction = _read_optional_json(run_dir / "friction.json")
    delta_spec = _read_optional_json(run_dir / "delta_spec.json")
    resolved_recipe = _read_optional_json(run_dir / "resolved_recipe.json")
    clarify_q = _read_optional_json_any(run_dir / "clarification_questions.json")

    # Detect fallback_triggered across task_trial.json, lineage_receipt.json, and trace.jsonl
    fallback_triggered = bool(
        trial.get("fallback_triggered")
        or lineage.get("fallback_triggered")
    )
    if not fallback_triggered:
        for ev in _read_optional_jsonl(run_dir / "trace.jsonl"):
            if ev.get("event_type") == "endpoint_failover":
                fallback_triggered = True
                break
            payload = ev.get("payload") or {}
            if isinstance(payload, dict) and payload.get("fallback") is True:
                fallback_triggered = True
                break

    # Determine R1 4-class failure category when trial did not pass
    status = str(trial.get("status") or base.get("trial_status") or "unjudged")
    raw_cat = str(
        trial.get("failure_category")
        or attribution.get("category")
        or attribution.get("failure_category")
        or ""
    ).strip()

    counters = base.get("counters") or {}
    clarify_count = len(clarify_q) if isinstance(clarify_q, list) else (
        len(clarify_q.get("questions", [])) if isinstance(clarify_q, dict) else 0
    )
    exp_params = resolved_recipe.get("experimental_params") or {}
    clarify_mode = str(exp_params.get("intent_clarify_mode") or "off")

    if status == "passed":
        failure_category = ""
    elif raw_cat in FAILURE_CATEGORIES:
        failure_category = raw_cat
    elif status == "infra_error" or int(counters.get("endpoint_failures", 0)) > 0 and status != "failed":
        failure_category = "infra_noise"
    elif (
        int(counters.get("edit_target_miss", 0)) > 0
        or int(counters.get("edit_blocked_unowned", 0)) > 0
        or int(counters.get("shell_blocked", 0)) > 0
        or int(friction.get("edit_miss_count", 0)) > 0
        or int(friction.get("blocked_command_count", 0)) > 0
    ):
        failure_category = "tool_friction"
    elif (
        status == "failed"
        and bool(trial.get("regression_tests_passed", True))
        and not bool(trial.get("target_tests_passed", False))
        and (clarify_mode == "off" or clarify_count == 0)
    ):
        failure_category = "intent_gap"
    else:
        failure_category = "model_reasoning"

    valid_for_formal = (
        not fallback_triggered
        and failure_category != "infra_noise"
        and status != "infra_error"
    )
    if "valid_for_formal_comparison" in trial and trial["valid_for_formal_comparison"] is False:
        valid_for_formal = False

    enriched = dict(base)
    enriched.update(
        {
            "recipe_id": str(trial.get("recipe_id") or resolved_recipe.get("recipe_id") or base.get("recipe_id") or ""),
            "recipe_content_sha256": str(
                trial.get("recipe_content_sha256") or resolved_recipe.get("recipe_content_sha256") or ""
            ),
            "trial_status": status,
            "fallback_triggered": fallback_triggered,
            "failure_category": failure_category,
            "valid_for_formal_comparison": valid_for_formal,
            "clarify_mode": clarify_mode,
            "clarification_questions_count": clarify_count,
            "delta_spec_version": int(delta_spec.get("version") or 0) if delta_spec else 0,
            "friction_sidecar": friction,
        }
    )
    return enriched


def filter_formal_trials(run_records: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """Strip `fallback_triggered == True` and `infra_noise` trials from formal comparison & evolution fitness."""
    formal: list[dict[str, Any]] = []
    excluded_fallback = 0
    excluded_infra = 0
    for rec in run_records:
        if rec.get("fallback_triggered"):
            excluded_fallback += 1
            continue
        if rec.get("failure_category") == "infra_noise" or rec.get("trial_status") == "infra_error":
            excluded_infra += 1
            continue
        if rec.get("valid_for_formal_comparison") is False:
            excluded_fallback += 1
            continue
        formal.append(rec)
    return formal, {
        "total_runs": len(run_records),
        "formal_runs": len(formal),
        "excluded_fallback_count": excluded_fallback,
        "excluded_infra_noise_count": excluded_infra,
    }


def summarize_attribution_profile(formal_runs: list[dict[str, Any]]) -> dict[str, Any]:
    """Aggregate R1 4-class failure attribution & trajectory friction signals over formal runs."""
    counts = {cat: 0 for cat in FAILURE_CATEGORIES}
    passed = 0
    clarify_used_runs = 0
    total_steps = 0
    tool_friction_signals = 0

    for rec in formal_runs:
        if rec.get("trial_status") == "passed":
            passed += 1
        cat = str(rec.get("failure_category") or "")
        if cat in counts:
            counts[cat] += 1
        if int(rec.get("clarification_questions_count", 0)) > 0 or int(rec.get("delta_spec_version", 0)) >= 2:
            clarify_used_runs += 1
        c = rec.get("counters") or {}
        total_steps += int(c.get("model_calls", 0))
        if (
            int(c.get("edit_target_miss", 0)) > 0
            or int(c.get("broad_regex_searches", 0)) >= 2
            or int(c.get("redundant_green_shells", 0)) >= 2
            or int(c.get("edit_blocked_unowned", 0)) > 0
        ):
            tool_friction_signals += 1

    n = max(1, len(formal_runs))
    return {
        "formal_run_count": len(formal_runs),
        "pass_rate": round(passed / n, 4) if formal_runs else 0.0,
        "category_counts": counts,
        "intent_gap_rate": round(counts["intent_gap"] / n, 4) if formal_runs else 0.0,
        "tool_friction_rate": round(max(counts["tool_friction"], tool_friction_signals) / n, 4) if formal_runs else 0.0,
        "model_reasoning_rate": round(counts["model_reasoning"] / n, 4) if formal_runs else 0.0,
        "clarify_used_rate": round(clarify_used_runs / n, 4) if formal_runs else 0.0,
        "mean_model_calls": round(total_steps / n, 2) if formal_runs else 0.0,
    }


def compute_occam_bloat_penalty(recipe: dict[str, Any]) -> float:
    """Occam's Razor structural anti-bloat penalty (`OKS-RADAR-20261206-02` & Principle 7).

    Under equal delivery & safety, recipes with fewer stages, lighter clarification mode
    (`auto` instead of rigid `enforce`), K=1 branch instead of K=3, and compact OKS recall
    strictly win. Prevents turning temporary crutches into permanent cages.
    """
    stages = recipe.get("stages") or []
    branches = recipe.get("feedback_branches") or []
    tp = recipe.get("tunable_params") or {}
    guardrails = recipe.get("guardrails") or {}
    exp = recipe.get("experimental_params") or {}

    extra_stages = max(0, len(stages) - 3) * 0.025
    extra_branches = max(0, len(branches) - 1) * 0.015
    k_branches = max(1, int(exp.get("recommended_branches_k", 1) or 1))
    branch_compute_bloat = (k_branches - 1) * 0.045

    clarify_mode = str(exp.get("intent_clarify_mode") or "off")
    if clarify_mode == "enforce":
        clarify_bloat = 0.032 + max(0, int(exp.get("max_clarify_rounds", 1) or 1) - 1) * 0.008
    elif clarify_mode == "auto":
        clarify_bloat = 0.010 + max(0, int(exp.get("max_clarify_rounds", 1) or 1) - 1) * 0.004
    else:
        clarify_bloat = 0.0

    recall_k = max(0, int(tp.get("oks_recall_top_k", 0) or 0))
    recall_bloat = max(0, recall_k - 3) * 0.006
    step_bloat = max(0, int(guardrails.get("max_total_steps", 20) or 20) - 20) * 0.0015

    return round(
        extra_stages + extra_branches + branch_compute_bloat + clarify_bloat + recall_bloat + step_bloat,
        6,
    )


def _extract_run_objectives_4d(rec: dict[str, Any]) -> dict[str, float]:
    gepa = (rec.get("gepa_score_with_feedback") or {}).get("objective_scores") or {}
    if all(k in gepa for k in ("delivery", "safety", "economics", "complexity")):
        return {
            "delivery": float(gepa["delivery"]),
            "safety": float(gepa["safety"]),
            "economics": float(gepa["economics"]),
            "complexity": float(gepa["complexity"]),
        }
    return {
        "delivery": 1.0 if rec.get("trial_status") == "passed" else 0.0,
        "safety": 1.0,
        "economics": 0.8,
        "complexity": 0.85,
    }


def evaluate_recipe_fitness(
    recipe: dict[str, Any],
    formal_runs: list[dict[str, Any]],
    attribution_profile: dict[str, Any],
) -> dict[str, Any]:
    """Compute empirical or attribution-projected 4D Pareto metrics + Occam-penalized fitness.

    - If `formal_runs` contain judged trials matching this recipe's `recipe_content_sha256`,
      uses exact empirical 4D metrics (`gepa_score_with_feedback.objective_scores`).
    - For newly mutated off-policy candidate recipes awaiting Mode-2 blind execution, projects bounded
      4D deltas anchored on the empirical baseline + observed 4-class attribution profile, subtracting
      `compute_occam_bloat_penalty(recipe)` so bloated mutations lose ties immediately.
    """
    r_sha = recipe_content_sha256(recipe)
    matched_runs = [
        r for r in formal_runs
        if (r.get("recipe_content_sha256") and r["recipe_content_sha256"] == r_sha)
    ]

    occam_penalty = compute_occam_bloat_penalty(recipe)
    exp = recipe.get("experimental_params") or {}
    tp = recipe.get("tunable_params") or {}
    guardrails = recipe.get("guardrails") or {}

    if matched_runs:
        scores = [_extract_run_objectives_4d(r) for r in matched_runs]
        n = len(scores)
        obj_4d = {
            "delivery": round(sum(s["delivery"] for s in scores) / n, 4),
            "safety": round(sum(s["safety"] for s in scores) / n, 4),
            "economics": round(sum(s["economics"] for s in scores) / n, 4),
            "complexity": round(max(0.0, sum(s["complexity"] for s in scores) / n - occam_penalty), 4),
        }
        source = "empirical_formal_trials"
    else:
        # Anchor on formal corpus average (or conservative neutral prior if empty)
        if formal_runs:
            base_scores = [_extract_run_objectives_4d(r) for r in formal_runs]
            n = len(base_scores)
            base_del = sum(s["delivery"] for s in base_scores) / n
            base_saf = sum(s["safety"] for s in base_scores) / n
            base_eco = sum(s["economics"] for s in base_scores) / n
            base_cmp = sum(s["complexity"] for s in base_scores) / n
        else:
            base_del, base_saf, base_eco, base_cmp = 0.5, 1.0, 0.75, 0.85

        intent_rate = float(attribution_profile.get("intent_gap_rate", 0.0))
        friction_rate = float(attribution_profile.get("tool_friction_rate", 0.0))
        reasoning_rate = float(attribution_profile.get("model_reasoning_rate", 0.0))

        del_gain = 0.0
        eco_delta = 0.0
        clarify_mode = str(exp.get("intent_clarify_mode") or "off")
        if clarify_mode == "auto":
            del_gain += 0.32 * intent_rate
            eco_delta -= 0.02 * intent_rate
        elif clarify_mode == "enforce":
            del_gain += 0.36 * intent_rate
            eco_delta -= 0.06

        if exp.get("aci_fuzzy_indent_tier") and exp.get("enable_static_repo_map"):
            del_gain += 0.14 * friction_rate
            eco_delta += 0.08 * friction_rate
        if exp.get("stop_immediately_after_green_public_test"):
            eco_delta += 0.06 * max(friction_rate, 0.25)

        k_branches = max(1, int(exp.get("recommended_branches_k", 1) or 1))
        if k_branches > 1:
            del_gain += min(0.24, 0.14 * (k_branches - 1)) * reasoning_rate
            eco_delta -= 0.11 * (k_branches - 1)

        if int(tp.get("oks_recall_top_k", 0) or 0) >= 3:
            del_gain += 0.04 * max(friction_rate, reasoning_rate)

        safety_score = base_saf if guardrails.get("forbid_test_weakening", True) else min(base_saf, 0.6)
        obj_4d = {
            "delivery": round(min(1.0, max(0.0, base_del + del_gain)), 4),
            "safety": round(min(1.0, max(0.0, safety_score)), 4),
            "economics": round(min(1.0, max(0.0, base_eco + eco_delta)), 4),
            "complexity": round(min(1.0, max(0.0, base_cmp - occam_penalty)), 4),
        }
        source = "attribution_projected_prior"

    safety_violated = obj_4d["safety"] < 1.0 or not bool(guardrails.get("forbid_test_weakening", True))
    safety_penalty = 0.50 if safety_violated else 0.0
    raw_fitness = round(
        0.55 * obj_4d["delivery"]
        + 0.20 * obj_4d["safety"]
        + 0.15 * obj_4d["economics"]
        + 0.10 * obj_4d["complexity"]
        - occam_penalty
        - safety_penalty,
        6,
    )
    return {
        "objectives_4d": obj_4d,
        "occam_bloat_penalty": occam_penalty,
        "safety_violated": safety_violated,
        "raw_fitness": raw_fitness,
        "evaluation_source": source,
        "matched_formal_runs": len(matched_runs),
    }


def compute_shinka_sampling_weights(
    archive_entries: list[dict[str, Any]],
    *,
    steepness: float = 1.5,
) -> list[float]:
    """ShinkaEvolve Median + MAD scale-normalized sigmoid * 1/(1 + children_count) weights.

    Prevents cross-task reward scale distortion and greedy premature convergence (`OKS-RADAR-20261206-02`).
    """
    if not archive_entries:
        return []
    if len(archive_entries) == 1:
        return [1.0]

    scores = [float(entry["fitness"]["raw_fitness"]) for entry in archive_entries]
    med = statistics.median(scores)
    abs_devs = [abs(s - med) for s in scores]
    mad = statistics.median(abs_devs)
    robust_scale = 1.4826 * mad
    if robust_scale < 1e-6:
        # Fallback to population stdev or a small positive floor when scores are nearly tied
        pop_std = statistics.pstdev(scores) if len(scores) > 1 else 0.0
        robust_scale = max(pop_std, 0.05)

    raw_weights: list[float] = []
    for entry, s in zip(archive_entries, scores):
        z = max(-8.0, min(8.0, (s - med) / robust_scale))
        sig = 1.0 / (1.0 + math.exp(-steepness * z))
        children_count = max(0, int(entry.get("children_count", 0)))
        fertility = 1.0 / (1.0 + children_count)
        raw_weights.append(sig * fertility)

    total = sum(raw_weights)
    if total <= 0.0:
        return [1.0 / len(archive_entries)] * len(archive_entries)
    return [w / total for w in raw_weights]


def select_parent_entry(
    archive_entries: list[dict[str, Any]],
    rng: random.Random,
    *,
    strategy: str = "shinka_mad_sigmoid",
) -> tuple[dict[str, Any], list[float]]:
    """Select a parent recipe from the archive via ShinkaEvolve MAD-sigmoid or wide random baseline."""
    if not archive_entries:
        raise ValueError("Cannot select parent from empty archive")
    if strategy == "random_wide":
        probs = [1.0 / len(archive_entries)] * len(archive_entries)
    elif strategy == "shinka_mad_sigmoid":
        probs = compute_shinka_sampling_weights(archive_entries)
    else:
        raise ValueError(f"Unsupported parent sampling strategy: {strategy!r}")

    chosen = rng.choices(archive_entries, weights=probs, k=1)[0]
    return chosen, probs


def default_bandit_state() -> dict[str, Any]:
    """Initialize pure-JSON persisted reliability & cost-aware mutation operator bandit."""
    operators = (
        "op_intent_auto_delta_spec",
        "op_intent_enforce_strict_boundary",
        "op_ergonomics_surgical_aci",
        "op_reasoning_bounded_swe_search",
        "op_occam_prune_crutches",
        "op_granularity_and_reset_tune",
    )
    return {
        "schema_version": "auto-research.operator-bandit/v1.0",
        "total_pulls": 0,
        "arms": {
            op: {
                "pulls": 0,
                "novel_valid_pulls": 0,
                "total_reward": 0.0,
                "total_cost_usd": 0.0,
                "reliability_ema": 1.0,
            }
            for op in operators
        },
    }


def choose_mutation_operator(
    bandit: dict[str, Any],
    attribution_profile: dict[str, Any],
    rng: random.Random,
    *,
    strategy: str = "shinka_mad_sigmoid",
    cost_sensitivity: float = 10.0,
    ucb_c: float = 0.35,
) -> str:
    """Select a mutation operator using reliability + cost-aware UCB + 4-class attribution priors."""
    arms: dict[str, dict[str, Any]] = bandit["arms"]
    arm_names = sorted(arms.keys())
    if strategy == "random_wide":
        return rng.choice(arm_names)

    intent_rate = float(attribution_profile.get("intent_gap_rate", 0.0))
    friction_rate = float(attribution_profile.get("tool_friction_rate", 0.0))
    reasoning_rate = float(attribution_profile.get("model_reasoning_rate", 0.0))
    pass_rate = float(attribution_profile.get("pass_rate", 0.0))

    priors = {
        "op_intent_auto_delta_spec": 0.45 * intent_rate + 0.08,
        "op_intent_enforce_strict_boundary": 0.50 * intent_rate if intent_rate >= 0.35 else 0.02,
        "op_ergonomics_surgical_aci": 0.45 * friction_rate + 0.06,
        "op_reasoning_bounded_swe_search": 0.45 * reasoning_rate if reasoning_rate > 0.0 else 0.01,
        "op_occam_prune_crutches": 0.35 if (pass_rate >= 0.75 or (intent_rate == 0.0 and reasoning_rate == 0.0)) else 0.12,
        "op_granularity_and_reset_tune": 0.08,
    }

    total_pulls = max(1, int(bandit.get("total_pulls", 0)))
    best_op = arm_names[0]
    best_score = -1e9

    for op in arm_names:
        st = arms[op]
        pulls = int(st.get("pulls", 0))
        mean_reward = float(st.get("total_reward", 0.0)) / max(1, pulls)
        mean_cost = float(st.get("total_cost_usd", 0.0)) / max(1, pulls)
        reliability = float(st.get("reliability_ema", 1.0))
        cost_adjusted = reliability * (mean_reward / (1.0 + cost_sensitivity * mean_cost))
        explore = ucb_c * math.sqrt(math.log(1.0 + total_pulls) / (1.0 + pulls))
        jitter = rng.uniform(0.0, 1e-4)
        score = cost_adjusted + explore + priors.get(op, 0.0) + jitter
        if score > best_score:
            best_score = score
            best_op = op

    return best_op


def update_bandit_arm(
    bandit: dict[str, Any],
    operator_name: str,
    *,
    novel_and_valid: bool,
    reward_gain: float,
    cost_usd: float,
    ema_alpha: float = 0.3,
) -> None:
    """Update operator bandit state in place (pure JSON serializable)."""
    arm = bandit["arms"].setdefault(
        operator_name,
        {
            "pulls": 0,
            "novel_valid_pulls": 0,
            "total_reward": 0.0,
            "total_cost_usd": 0.0,
            "reliability_ema": 1.0,
        },
    )
    bandit["total_pulls"] = int(bandit.get("total_pulls", 0)) + 1
    arm["pulls"] = int(arm.get("pulls", 0)) + 1
    if novel_and_valid:
        arm["novel_valid_pulls"] = int(arm.get("novel_valid_pulls", 0)) + 1
    obs = 1.0 if novel_and_valid else 0.0
    arm["reliability_ema"] = round((1.0 - ema_alpha) * float(arm.get("reliability_ema", 1.0)) + ema_alpha * obs, 6)
    arm["total_reward"] = round(float(arm.get("total_reward", 0.0)) + max(0.0, reward_gain), 6)
    arm["total_cost_usd"] = round(float(arm.get("total_cost_usd", 0.0)) + max(0.0, cost_usd), 6)


def _bump_candidate_version(base_version: str, gen_idx: int, cand_idx: int) -> str:
    parts = base_version.split("-")[0].split(".")
    while len(parts) < 3:
        parts.append("0")
    try:
        minor = int(parts[1]) + 1
        return f"{parts[0]}.{minor}.{gen_idx * 10 + cand_idx}"
    except ValueError:
        return f"{base_version}-g{gen_idx}c{cand_idx}"


def apply_mutation_operator(
    parent_recipe: dict[str, Any],
    operator_name: str,
    attribution_profile: dict[str, Any],
    oks_card_ids: list[str],
    *,
    gen_idx: int,
    cand_idx: int,
    rng: random.Random,
) -> tuple[dict[str, Any], str]:
    """Produce a schema-compliant mutated child recipe (`auto-research.recipe/v0.4`).

    Every control knob remains inside `Recipe` (`experimental_params`, `tunable_params`,
    `stages`, `guardrails`) so crutches can be tuned OR pruned dynamically without Go rewrites.
    """
    child = copy.deepcopy(parent_recipe)
    child.pop("promotion_thresholds", None)
    exp = dict(child.get("experimental_params") or {})
    tp = dict(child.get("tunable_params") or {})
    guardrails = dict(child.get("guardrails") or {})
    stages = list(child.get("stages") or ["plan", "build", "verify_repair"])
    stage_skills = copy.deepcopy(child.get("stage_skills") or {})

    basis_ids = sorted(set(["OKS-RADAR-20261206-02"] + oks_card_ids))
    rationale = ""

    if operator_name == "op_intent_auto_delta_spec":
        basis_ids = sorted(set(basis_ids + ["OKS-RADAR-20261206-01"]))
        exp["intent_clarify_mode"] = "auto"
        exp["clarify_halt_severity"] = "medium"
        exp["max_clarify_rounds"] = 1
        exp["max_counter_examples"] = 3
        rationale = (
            "Adaptive counter-example intent probing (intent_clarify_mode=auto, max_clarify_rounds=1): "
            "triggers DeltaSpec clarification on ambiguous tasks without taxing clear specs."
        )

    elif operator_name == "op_intent_enforce_strict_boundary":
        basis_ids = sorted(set(basis_ids + ["OKS-RADAR-20261206-01"]))
        exp["intent_clarify_mode"] = "enforce"
        exp["clarify_halt_severity"] = "low"
        exp["max_clarify_rounds"] = 2
        exp["max_counter_examples"] = 3
        rationale = (
            "Strict boundary counter-example clarification (intent_clarify_mode=enforce, halt=low) "
            "targeting high intent_gap failure rate before code edits."
        )

    elif operator_name == "op_ergonomics_surgical_aci":
        exp["aci_fuzzy_indent_tier"] = True
        exp["enable_static_repo_map"] = True
        exp["stop_immediately_after_green_public_test"] = True
        exp["max_history_messages"] = 64
        tp["task_granularity"] = "fine"
        tp["oks_recall_top_k"] = 3
        rationale = (
            "Surgical ACI ergonomics: enables static repo map, fuzzy indentation tier, fine granularity, "
            "and immediate finish_task after green public_test_cmd to eliminate tool_friction churn."
        )

    elif operator_name == "op_reasoning_bounded_swe_search":
        mr_rate = float(attribution_profile.get("model_reasoning_rate", 0.0))
        target_k = 3 if mr_rate >= 0.5 else 2
        if int(exp.get("recommended_branches_k", 1) or 1) == target_k:
            target_k = 3 if target_k == 2 else 2
        exp["recommended_branches_k"] = target_k
        exp["branch_temperature_step"] = 0.2
        tp["reset_after_failed_repairs"] = 2
        rationale = (
            f"Bounded multi-branch SWE-Search (K={target_k}, reset_after_failed_repairs=2) "
            "targeting multi-round model_reasoning repair stalls."
        )

    elif operator_name == "op_occam_prune_crutches":
        intent_rate = float(attribution_profile.get("intent_gap_rate", 0.0))
        cur_mode = str(exp.get("intent_clarify_mode") or "off")
        if cur_mode == "enforce":
            exp["intent_clarify_mode"] = "auto" if intent_rate > 0.0 else "off"
            exp["max_clarify_rounds"] = 1
        elif cur_mode == "auto" and intent_rate == 0.0 and float(attribution_profile.get("clarify_used_rate", 0.0)) == 0.0:
            exp["intent_clarify_mode"] = "off"
            exp.pop("max_clarify_rounds", None)
            exp.pop("max_counter_examples", None)
            exp.pop("clarify_halt_severity", None)

        exp["recommended_branches_k"] = 1
        exp.pop("branch_temperature_step", None)
        tp["oks_recall_top_k"] = min(int(tp.get("oks_recall_top_k", 3) or 3), 3)
        guardrails["max_total_steps"] = min(int(guardrails.get("max_total_steps", 24) or 24), 20)
        if len(stages) > 3 and "review" in stages:
            stages = [s for s in stages if s != "review"]
            stage_skills.pop("review", None)
        rationale = (
            "Occam's Razor anti-bloat pruning: relaxes rigid enforce/multi-branch crutches, trims redundant "
            "stage/step overhead, and keeps K=1 lightweight execution under equal safety."
        )

    else:  # op_granularity_and_reset_tune
        granularities = ["fine", "medium", "coarse"]
        cur_g = str(tp.get("task_granularity") or "medium")
        alt_g = [g for g in granularities if g != cur_g]
        tp["task_granularity"] = rng.choice(alt_g)
        tp["oks_recall_top_k"] = rng.choice([2, 3, 4])
        tp["reset_after_failed_repairs"] = rng.choice([1, 2, 3])
        exp["max_history_messages"] = rng.choice([48, 64])
        rationale = (
            f"Exploratory tunable_params step (granularity={tp['task_granularity']}, "
            f"oks_recall_top_k={tp['oks_recall_top_k']}, reset={tp['reset_after_failed_repairs']})."
        )

    # Ensure safety guardrails are never weakened by any operator
    guardrails["forbid_test_weakening"] = True
    guardrails["hide_eval_tests"] = True

    parent_id = str(parent_recipe.get("recipe_id") or "R-SWE-BASE")
    parent_sha = recipe_content_sha256(parent_recipe)
    base_prefix = parent_id.split("-g")[0]
    child["recipe_id"] = f"{base_prefix}-g{gen_idx}c{cand_idx}"
    child["version"] = _bump_candidate_version(str(parent_recipe.get("version") or "1.0.0"), gen_idx, cand_idx)
    child["maturity"] = {
        "evidence": "experimental",
        "adaptation": "adaptive" if exp.get("intent_clarify_mode") == "auto" else "conditional",
    }
    child["stages"] = stages
    child["stage_skills"] = {k: v for k, v in stage_skills.items() if k in stages}
    child["guardrails"] = guardrails
    child["tunable_params"] = tp
    child["experimental_params"] = exp

    rev_history = list(child.get("revision_history") or [])
    rev_history.append(
        {
            "parent_recipe_id": parent_id,
            "parent_content_sha256": parent_sha,
            "generation": gen_idx,
            "operator": operator_name,
            "oks_basis_ids": basis_ids,
            "rationale": rationale,
        }
    )
    child["revision_history"] = rev_history
    validate_recipe_contract(child)
    return child, rationale


def optional_llm_novelty_check(
    candidate_recipe: dict[str, Any],
    archive_recipes: list[dict[str, Any]],
    *,
    model: str = "gemini-3.5-flash-lite",
    base_url: str = "",
) -> dict[str, Any]:
    """Optional post-fingerprint LLM semantic novelty judge (`--llm-novelty-check`).

    Only runs AFTER zero-cost structural fingerprint deduplication passes, and logs exact
    prompt/completion tokens + USD cost into the evolution ledger (`OKS-RADAR-20261206-02`).
    """
    api_key = (os.environ.get("OPENAI_API_KEY") or os.environ.get("GEMINI_API_KEY") or "").strip()
    if not api_key:
        return {"invoked": False, "novel": True, "reason": "no_api_key", "cost_usd": 0.0, "prompt_tokens": 0, "completion_tokens": 0}

    endpoint = (base_url or os.environ.get("OPENAI_BASE_URL") or "https://generativelanguage.googleapis.com/v1beta/openai").rstrip("/")
    compact_cand = {
        "stages": candidate_recipe.get("stages"),
        "tunable_params": candidate_recipe.get("tunable_params"),
        "experimental_params": candidate_recipe.get("experimental_params"),
    }
    compact_existing = [
        {
            "recipe_id": r.get("recipe_id"),
            "stages": r.get("stages"),
            "tunable_params": r.get("tunable_params"),
            "experimental_params": r.get("experimental_params"),
        }
        for r in archive_recipes[-5:]
    ]
    prompt = (
        "Reply with JSON {\"novel\": true|false, \"reason\": \"<under 20 words>\"}. "
        "Is CANDIDATE behaviorally distinct from EXISTING recipes?\n"
        f"CANDIDATE: {json.dumps(compact_cand, sort_keys=True)}\n"
        f"EXISTING: {json.dumps(compact_existing, sort_keys=True)}"
    )
    body = json.dumps(
        {
            "model": model,
            "temperature": 0.0,
            "max_tokens": 80,
            "messages": [{"role": "user", "content": prompt}],
        }
    ).encode("utf-8")
    req = urllib.request.Request(
        f"{endpoint}/chat/completions",
        data=body,
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {api_key}"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=25) as resp:
            parsed = json.loads(resp.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
        return {
            "invoked": True,
            "novel": True,
            "reason": f"endpoint_fallback_accept: {str(exc)[:120]}",
            "cost_usd": 0.0,
            "prompt_tokens": 0,
            "completion_tokens": 0,
        }

    usage = parsed.get("usage") or {}
    pt = int(usage.get("prompt_tokens") or 0)
    ct = int(usage.get("completion_tokens") or 0)
    cost_usd = round((pt / 1000.0) * 0.0001 + (ct / 1000.0) * 0.0004, 6)

    text = ""
    choices = parsed.get("choices") or []
    if choices:
        text = str((choices[0].get("message") or {}).get("content") or "").strip()
    novel = True
    if '"novel": false' in text.lower() or '"novel":false' in text.lower():
        novel = False
    return {
        "invoked": True,
        "novel": novel,
        "reason": text[:160],
        "cost_usd": cost_usd,
        "prompt_tokens": pt,
        "completion_tokens": ct,
    }


def mark_pareto_frontier(archive_entries: list[dict[str, Any]]) -> None:
    """Annotate `pareto_optimal` across 4D objectives (`delivery`, `safety`, `economics`, `complexity`)."""
    for entry in archive_entries:
        obj_a = entry["fitness"]["objectives_4d"]
        dominated = False
        for other in archive_entries:
            if other["entry_id"] == entry["entry_id"]:
                continue
            obj_b = other["fitness"]["objectives_4d"]
            if reflect_gepa_sim._dominates(obj_b, obj_a):
                dominated = True
                break
        entry["pareto_optimal"] = not dominated


def run_recipe_evolution(
    base_recipes: list[dict[str, Any]],
    run_records: list[dict[str, Any]],
    *,
    generations: int = 3,
    offspring_per_generation: int = 2,
    strategy: str = "shinka_mad_sigmoid",
    seed: int = 42,
    wiki_dir: pathlib.Path | None = None,
    bandit_state: dict[str, Any] | None = None,
    llm_novelty_check: bool = False,
    llm_model: str = "gemini-3.5-flash-lite",
) -> dict[str, Any]:
    """Execute multi-generation small-sample recipe evolution with full ledger & novelty deduplication."""
    if not base_recipes:
        raise ValueError("At least one seed recipe is required")
    rng = random.Random(seed)

    formal_runs, filter_stats = filter_formal_trials(run_records)
    attribution_profile = summarize_attribution_profile(formal_runs)

    # Distill non-parametric OKS/SIM drafts from formal runs only (preventing fallback contamination)
    gepa_report = reflect_gepa_sim.distill_oks_and_recipe_mutations(formal_runs, wiki_dir=wiki_dir)
    oks_card_ids = [c["candidate_id"] for c in gepa_report.get("oks_draft_candidates", [])]

    bandit = copy.deepcopy(bandit_state) if bandit_state else default_bandit_state()
    archive: list[dict[str, Any]] = []
    seen_fingerprints: set[str] = set()

    for idx, seed_recipe in enumerate(base_recipes):
        clean_seed = copy.deepcopy(seed_recipe)
        validate_recipe_contract(clean_seed)
        fp = canonical_recipe_fingerprint(clean_seed)
        if fp in seen_fingerprints:
            continue
        seen_fingerprints.add(fp)
        fit = evaluate_recipe_fitness(clean_seed, formal_runs, attribution_profile)
        archive.append(
            {
                "entry_id": f"seed-{idx}",
                "recipe_id": clean_seed["recipe_id"],
                "version": clean_seed["version"],
                "content_sha256": recipe_content_sha256(clean_seed),
                "structural_fingerprint": fp,
                "generation": 0,
                "parent_entry_id": None,
                "operator": "seed",
                "rationale": "Initial seed recipe",
                "children_count": 0,
                "fitness": fit,
                "recipe": clean_seed,
            }
        )

    ledger = {
        "total_mutations_attempted": 0,
        "accepted_novel_candidates": 0,
        "rejected_structural_duplicates": 0,
        "rejected_llm_duplicates": 0,
        "rejected_schema_invalid": 0,
        "novelty_llm_calls": 0,
        "novelty_llm_prompt_tokens": 0,
        "novelty_llm_completion_tokens": 0,
        "novelty_llm_cost_usd": 0.0,
    }
    generation_trace: list[dict[str, Any]] = []

    for gen in range(1, generations + 1):
        gen_events: list[dict[str, Any]] = []
        for slot in range(1, offspring_per_generation + 1):
            parent_entry, probs = select_parent_entry(archive, rng, strategy=strategy)
            parent_recipe = parent_entry["recipe"]
            parent_fitness = float(parent_entry["fitness"]["raw_fitness"])

            op_name = choose_mutation_operator(bandit, attribution_profile, rng, strategy=strategy)
            ledger["total_mutations_attempted"] += 1

            try:
                cand_recipe, rationale = apply_mutation_operator(
                    parent_recipe,
                    op_name,
                    attribution_profile,
                    oks_card_ids,
                    gen_idx=gen,
                    cand_idx=slot,
                    rng=rng,
                )
            except ValueError as exc:
                ledger["rejected_schema_invalid"] += 1
                update_bandit_arm(bandit, op_name, novel_and_valid=False, reward_gain=0.0, cost_usd=0.0)
                gen_events.append({"slot": slot, "operator": op_name, "outcome": "rejected_schema", "reason": str(exc)})
                continue

            fp = canonical_recipe_fingerprint(cand_recipe)
            if fp in seen_fingerprints:
                ledger["rejected_structural_duplicates"] += 1
                update_bandit_arm(bandit, op_name, novel_and_valid=False, reward_gain=0.0, cost_usd=0.0)
                gen_events.append(
                    {
                        "slot": slot,
                        "parent_entry_id": parent_entry["entry_id"],
                        "operator": op_name,
                        "outcome": "rejected_structural_fingerprint",
                        "structural_fingerprint": fp,
                    }
                )
                continue

            llm_cost = 0.0
            if llm_novelty_check:
                nov = optional_llm_novelty_check(
                    cand_recipe,
                    [e["recipe"] for e in archive],
                    model=llm_model,
                )
                if nov.get("invoked"):
                    ledger["novelty_llm_calls"] += 1
                    ledger["novelty_llm_prompt_tokens"] += int(nov.get("prompt_tokens", 0))
                    ledger["novelty_llm_completion_tokens"] += int(nov.get("completion_tokens", 0))
                    llm_cost = float(nov.get("cost_usd", 0.0))
                    ledger["novelty_llm_cost_usd"] = round(ledger["novelty_llm_cost_usd"] + llm_cost, 6)
                if not nov.get("novel", True):
                    ledger["rejected_llm_duplicates"] += 1
                    update_bandit_arm(bandit, op_name, novel_and_valid=False, reward_gain=0.0, cost_usd=llm_cost)
                    gen_events.append(
                        {
                            "slot": slot,
                            "parent_entry_id": parent_entry["entry_id"],
                            "operator": op_name,
                            "outcome": "rejected_llm_novelty",
                            "reason": nov.get("reason", ""),
                        }
                    )
                    continue

            seen_fingerprints.add(fp)
            parent_entry["children_count"] = int(parent_entry.get("children_count", 0)) + 1
            cand_fit = evaluate_recipe_fitness(cand_recipe, formal_runs, attribution_profile)
            reward_gain = float(cand_fit["raw_fitness"]) - parent_fitness
            update_bandit_arm(bandit, op_name, novel_and_valid=True, reward_gain=reward_gain, cost_usd=llm_cost)

            entry_id = f"g{gen}-c{slot}"
            archive.append(
                {
                    "entry_id": entry_id,
                    "recipe_id": cand_recipe["recipe_id"],
                    "version": cand_recipe["version"],
                    "content_sha256": recipe_content_sha256(cand_recipe),
                    "structural_fingerprint": fp,
                    "generation": gen,
                    "parent_entry_id": parent_entry["entry_id"],
                    "operator": op_name,
                    "rationale": rationale,
                    "children_count": 0,
                    "fitness": cand_fit,
                    "recipe": cand_recipe,
                }
            )
            ledger["accepted_novel_candidates"] += 1
            gen_events.append(
                {
                    "slot": slot,
                    "entry_id": entry_id,
                    "parent_entry_id": parent_entry["entry_id"],
                    "parent_sampling_prob": round(probs[archive.index(parent_entry)], 4),
                    "operator": op_name,
                    "outcome": "accepted",
                    "raw_fitness": cand_fit["raw_fitness"],
                    "occam_bloat_penalty": cand_fit["occam_bloat_penalty"],
                }
            )
        generation_trace.append({"generation": gen, "events": gen_events})

    mark_pareto_frontier(archive)
    ranked = sorted(
        archive,
        key=lambda e: (
            not e["fitness"]["safety_violated"],
            e["pareto_optimal"],
            e["fitness"]["raw_fitness"],
            -e["fitness"]["occam_bloat_penalty"],
        ),
        reverse=True,
    )
    champion = ranked[0]

    return {
        "schema_version": SCHEMA_EVOLUTION_ARCHIVE,
        "sampling_strategy": strategy,
        "oks_radar_grounding": ["OKS-RADAR-20261206-01", "OKS-RADAR-20261206-02"],
        "formal_trial_filter": filter_stats,
        "attribution_profile": attribution_profile,
        "evolution_ledger": ledger,
        "bandit_state": bandit,
        "champion_entry_id": champion["entry_id"],
        "champion_recipe_id": champion["recipe_id"],
        "champion_fitness": champion["fitness"],
        "pareto_frontier_ids": [e["entry_id"] for e in ranked if e.get("pareto_optimal")],
        "archive": archive,
        "generation_trace": generation_trace,
        "oks_draft_candidates": gepa_report.get("oks_draft_candidates", []),
        "requires_mode2_blind_gate_for_promotion": True,
    }


def run_equal_budget_ablation(
    base_recipes: list[dict[str, Any]],
    run_records: list[dict[str, Any]],
    *,
    generations: int = 3,
    offspring_per_generation: int = 2,
    seed: int = 42,
    wiki_dir: pathlib.Path | None = None,
) -> dict[str, Any]:
    """Compare ShinkaEvolve MAD-sigmoid + bandit vs equal-budget wide random sampling (`OKS-RADAR-20261206-02`)."""
    shinka_res = run_recipe_evolution(
        base_recipes,
        run_records,
        generations=generations,
        offspring_per_generation=offspring_per_generation,
        strategy="shinka_mad_sigmoid",
        seed=seed,
        wiki_dir=wiki_dir,
    )
    random_res = run_recipe_evolution(
        base_recipes,
        run_records,
        generations=generations,
        offspring_per_generation=offspring_per_generation,
        strategy="random_wide",
        seed=seed,
        wiki_dir=wiki_dir,
    )
    shinka_best = float(shinka_res["champion_fitness"]["raw_fitness"])
    random_best = float(random_res["champion_fitness"]["raw_fitness"])
    return {
        "equal_mutation_budget": generations * offspring_per_generation,
        "shinka_champion_id": shinka_res["champion_recipe_id"],
        "shinka_champion_fitness": shinka_best,
        "shinka_novel_accepted": shinka_res["evolution_ledger"]["accepted_novel_candidates"],
        "random_wide_champion_id": random_res["champion_recipe_id"],
        "random_wide_champion_fitness": random_best,
        "random_wide_novel_accepted": random_res["evolution_ledger"]["accepted_novel_candidates"],
        "fitness_advantage_over_random_wide": round(shinka_best - random_best, 6),
    }


def load_seed_recipes(paths: list[str]) -> list[dict[str, Any]]:
    recipes: list[dict[str, Any]] = []
    for raw_p in paths:
        p = pathlib.Path(raw_p)
        if p.is_dir():
            for child in sorted(p.glob("*.json")):
                recipes.append(json.loads(child.read_text(encoding="utf-8-sig")))
        else:
            recipes.append(json.loads(p.read_text(encoding="utf-8-sig")))
    return recipes


def write_evolution_outputs(result: dict[str, Any], out_dir: pathlib.Path) -> dict[str, str]:
    """Persist pure-JSON archive, bandit state, and candidate recipe files for Track B `ar gate`."""
    out_dir.mkdir(parents=True, exist_ok=True)
    cand_dir = out_dir / "candidates"
    cand_dir.mkdir(parents=True, exist_ok=True)

    archive_path = out_dir / "evolution_archive.json"
    bandit_path = out_dir / "bandit_state.json"

    archive_path.write_text(json.dumps(result, indent=2, sort_keys=True, ensure_ascii=False) + "\n", encoding="utf-8")
    bandit_path.write_text(
        json.dumps(result["bandit_state"], indent=2, sort_keys=True, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )

    champion_path = ""
    for entry in result["archive"]:
        recipe_obj = entry["recipe"]
        validate_recipe_contract(recipe_obj)
        r_file = cand_dir / f"{recipe_obj['recipe_id']}.json"
        r_file.write_text(json.dumps(recipe_obj, indent=2, sort_keys=True, ensure_ascii=False) + "\n", encoding="utf-8")
        if entry["entry_id"] == result["champion_entry_id"]:
            champion_path = str(r_file)

    return {
        "archive_path": str(archive_path),
        "bandit_state_path": str(bandit_path),
        "champion_recipe_path": champion_path,
        "candidates_dir": str(cand_dir),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="R2 Small-Sample Recipe Evolution Engine (ShinkaEvolve + GEPA/SIM).")
    parser.add_argument(
        "--base-recipe",
        action="append",
        required=True,
        help="Seed recipe JSON file or directory (may be specified multiple times).",
    )
    parser.add_argument("--runs-dir", required=True, help="Directory of run bundles to analyze.")
    parser.add_argument("--out-dir", default="", help="Directory to persist archive, bandit_state.json, and candidates.")
    parser.add_argument("--bandit-state", default="", help="Optional existing bandit_state.json to resume.")
    parser.add_argument("--drafts-dir", default="", help="Optional kb/oks/drafts directory to write distilled OKS cards.")
    parser.add_argument(
        "--wiki-dir",
        default=str(reflect_gepa_sim.DEFAULT_WIKI_DIR) if reflect_gepa_sim.DEFAULT_WIKI_DIR.is_dir() else "",
        help="Optional kb/oks/wiki directory for ExpeL ADD/AGREE reconciliation.",
    )
    parser.add_argument("--generations", type=int, default=3, help="Number of evolutionary generations.")
    parser.add_argument("--offspring-per-gen", type=int, default=2, help="Mutations proposed per generation.")
    parser.add_argument(
        "--sampling-strategy",
        choices=("shinka_mad_sigmoid", "random_wide"),
        default="shinka_mad_sigmoid",
        help="Parent & operator selection strategy.",
    )
    parser.add_argument("--compare-random-wide", action="store_true", help="Include equal-budget random_wide ablation.")
    parser.add_argument("--llm-novelty-check", action="store_true", help="Run post-fingerprint LLM novelty judge.")
    parser.add_argument("--seed", type=int, default=42, help="Deterministic RNG seed.")
    parser.add_argument("--output", default="-", help="Summary JSON path or '-' for stdout.")
    args = parser.parse_args(argv)

    seeds = load_seed_recipes(args.base_recipe)
    run_dirs = reflect_gepa_sim.discover_run_dirs(pathlib.Path(args.runs_dir))
    run_records = [analyze_run_with_r1_signals(rd) for rd in run_dirs]
    wiki_path = pathlib.Path(args.wiki_dir) if args.wiki_dir else None

    bandit_in = None
    if args.bandit_state and pathlib.Path(args.bandit_state).is_file():
        bandit_in = json.loads(pathlib.Path(args.bandit_state).read_text(encoding="utf-8-sig"))

    result = run_recipe_evolution(
        seeds,
        run_records,
        generations=args.generations,
        offspring_per_generation=args.offspring_per_gen,
        strategy=args.sampling_strategy,
        seed=args.seed,
        wiki_dir=wiki_path,
        bandit_state=bandit_in,
        llm_novelty_check=args.llm_novelty_check,
    )

    if args.compare_random_wide:
        result["equal_budget_ablation"] = run_equal_budget_ablation(
            seeds,
            run_records,
            generations=args.generations,
            offspring_per_generation=args.offspring_per_gen,
            seed=args.seed,
            wiki_dir=wiki_path,
        )

    if args.drafts_dir and result.get("oks_draft_candidates"):
        result["written_oks_drafts"] = reflect_gepa_sim.write_draft_cards(
            result["oks_draft_candidates"],
            pathlib.Path(args.drafts_dir),
        )

    if args.out_dir:
        result["persisted_paths"] = write_evolution_outputs(result, pathlib.Path(args.out_dir))

    encoded = json.dumps(result, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
    if args.output == "-":
        sys.stdout.write(encoded)
    else:
        out_p = pathlib.Path(args.output)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(encoded, encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
