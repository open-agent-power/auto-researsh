"""Stateless statistical evaluation worker (`workers/python/eval_stats.py`).

Computes paired McNemar exact / continuity-corrected tests and task-clustered
paired Bootstrap 95% confidence intervals for 4D Pareto gate decisions (`internal/gate`).
"""

from __future__ import annotations

import argparse
import json
import math
import random
import sys
from typing import Any


def exact_mcnemar_two_sided_pvalue(b_only: int, c_only: int) -> float:
    """Exact two-sided binomial p-value on discordant pairs (b = base=1,cand=0; c = base=0,cand=1)."""
    n = b_only + c_only
    if n == 0:
        return 1.0
    k = min(b_only, c_only)
    # Sum exact two-tailed probabilities in log space for numerical stability on large n.
    log_denom = n * math.log(2.0)
    tail_prob = 0.0
    log_choose = 0.0
    for i in range(0, k + 1):
        if i > 0:
            log_choose += math.log(n - i + 1) - math.log(i)
        tail_prob += math.exp(log_choose - log_denom)
    return min(1.0, max(0.0, 2.0 * tail_prob))


def paired_bootstrap_ci(
    deltas_by_task: list[float],
    *,
    num_resamples: int = 10_000,
    alpha: float = 0.05,
    seed: int = 42,
) -> dict[str, float]:
    """Compute paired task-level bootstrap mean delta and percentile 95% CI."""
    m = len(deltas_by_task)
    if m == 0:
        return {"mean_delta": 0.0, "ci_low": 0.0, "ci_high": 0.0}
    mean_delta = sum(deltas_by_task) / m
    if m == 1:
        val = round(mean_delta, 6)
        return {"mean_delta": val, "ci_low": val, "ci_high": val}

    rng = random.Random(seed)
    boot_means: list[float] = []
    for _ in range(max(100, num_resamples)):
        total = 0.0
        for _ in range(m):
            total += deltas_by_task[rng.randrange(m)]
        boot_means.append(total / m)
    boot_means.sort()

    lo_idx = max(0, min(len(boot_means) - 1, int(math.floor((alpha / 2.0) * len(boot_means)))))
    hi_idx = max(0, min(len(boot_means) - 1, int(math.ceil((1.0 - alpha / 2.0) * len(boot_means))) - 1))
    return {
        "mean_delta": round(mean_delta, 6),
        "ci_low": round(boot_means[lo_idx], 6),
        "ci_high": round(boot_means[hi_idx], 6),
    }


def evaluate_paired_trials(payload: dict[str, Any]) -> dict[str, Any]:
    """Evaluate paired baseline vs candidate task outcomes.

    Input format:
    {
      "pairs": [
        {"task_id": "t1", "baseline_passed": false, "candidate_passed": true,
         "baseline_cost_usd": 0.12, "candidate_cost_usd": 0.10}
      ],
      "bootstrap_samples": 5000,
      "alpha": 0.05,
      "seed": 42
    }
    """
    pairs = payload.get("pairs") or []
    num_samples = int(payload.get("bootstrap_samples", 5000))
    alpha = float(payload.get("alpha", 0.05))
    seed = int(payload.get("seed", 42))

    both_pass = 0
    base_only = 0
    cand_only = 0
    both_fail = 0

    task_pass_deltas: dict[str, list[float]] = {}
    task_cost_deltas: dict[str, list[float]] = {}

    for idx, row in enumerate(pairs):
        task_id = str(row.get("task_id") or f"pair_{idx}")
        b_ok = bool(row.get("baseline_passed", False))
        c_ok = bool(row.get("candidate_passed", False))
        if b_ok and c_ok:
            both_pass += 1
        elif b_ok and not c_ok:
            base_only += 1
        elif not b_ok and c_ok:
            cand_only += 1
        else:
            both_fail += 1

        delta_pass = (1.0 if c_ok else 0.0) - (1.0 if b_ok else 0.0)
        task_pass_deltas.setdefault(task_id, []).append(delta_pass)

        if "baseline_cost_usd" in row and "candidate_cost_usd" in row:
            delta_cost = float(row["candidate_cost_usd"]) - float(row["baseline_cost_usd"])
            task_cost_deltas.setdefault(task_id, []).append(delta_cost)

    ordered_tasks = sorted(task_pass_deltas.keys())
    per_task_pass_delta = [sum(task_pass_deltas[t]) / len(task_pass_deltas[t]) for t in ordered_tasks]
    pass_ci = paired_bootstrap_ci(
        per_task_pass_delta,
        num_resamples=num_samples,
        alpha=alpha,
        seed=seed,
    )

    cost_ci = {"mean_delta": 0.0, "ci_low": 0.0, "ci_high": 0.0}
    if task_cost_deltas:
        ordered_cost_tasks = sorted(task_cost_deltas.keys())
        per_task_cost_delta = [sum(task_cost_deltas[t]) / len(task_cost_deltas[t]) for t in ordered_cost_tasks]
        cost_ci = paired_bootstrap_ci(
            per_task_cost_delta,
            num_resamples=num_samples,
            alpha=alpha,
            seed=seed + 1,
        )

    discordant = base_only + cand_only
    chi2_cc = ((abs(cand_only - base_only) - 1.0) ** 2 / discordant) if discordant > 0 else 0.0
    p_val = exact_mcnemar_two_sided_pvalue(base_only, cand_only)

    n_total = len(pairs)
    base_rate = (both_pass + base_only) / n_total if n_total > 0 else 0.0
    cand_rate = (both_pass + cand_only) / n_total if n_total > 0 else 0.0

    return {
        "schema_version": "auto-research.eval-stats/v1.0",
        "n_pairs": n_total,
        "n_unique_tasks": len(ordered_tasks),
        "inconclusive_sample_size": len(ordered_tasks) < 15,
        "contingency": {
            "both_passed": both_pass,
            "baseline_only_passed": base_only,
            "candidate_only_passed": cand_only,
            "both_failed": both_fail,
        },
        "rates": {
            "baseline_pass_rate": round(base_rate, 6),
            "candidate_pass_rate": round(cand_rate, 6),
        },
        "mcnemar": {
            "discordant_pairs": discordant,
            "chi2_continuity_corrected": round(chi2_cc, 6),
            "exact_p_value_two_sided": round(p_val, 6),
            "significant_at_alpha": p_val < alpha and cand_only > base_only,
        },
        "pass_rate_delta_bootstrap_ci": pass_ci,
        "cost_usd_delta_bootstrap_ci": cost_ci,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Paired McNemar + Bootstrap 95% CI evaluator.")
    parser.add_argument("--input", default="-", help="Input JSON path or '-' for stdin.")
    parser.add_argument("--output", default="-", help="Output JSON path or '-' for stdout.")
    args = parser.parse_args(argv)

    raw = sys.stdin.read() if args.input == "-" else open(args.input, encoding="utf-8-sig").read()
    payload = json.loads(raw)
    result = evaluate_paired_trials(payload)
    encoded = json.dumps(result, indent=2, sort_keys=True) + "\n"
    if args.output == "-":
        sys.stdout.write(encoded)
    else:
        with open(args.output, "w", encoding="utf-8") as fh:
            fh.write(encoded)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
