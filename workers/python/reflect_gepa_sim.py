"""Outer-loop GEPA reflector & AWM/ExpeL/SIM memory distiller (`workers/python/reflect_gepa_sim.py`).

Incorporates core non-parametric evolution mechanisms adapted from permissive open-source references:
- `stanfordnlp/dspy` (`dspy/teleprompt/gepa/`, MIT): `ReflectiveExample` + `ScoreWithFeedback`
  per-trajectory diagnostic feedback and 4D non-dominated Pareto candidate frontier;
- `zorazrw/agent-workflow-memory` (`mind2web/offline_induction.py`, Apache-2.0): invalid-step
  pruning (`remove_invalid_steps`) and abstract `<owned_file>` / `<public_test_cmd>` workflow induction;
- `LeapLabTHU/ExpeL` (`agent/expel.py`, Apache-2.0): paired `compare` (`passed` vs `failed`/high-churn
  trajectories on the same `task_id`) and `ADD` / `AGREE` reconciliation against `kb/oks/wiki/`.

Emits schema-validated OKS draft cards (`auto-research.oks-candidate/v0.4`) into `kb/oks/drafts/`
with `reviewer_signoff: null` for Mode B human review (`ar oks promote`).
"""

from __future__ import annotations

import argparse
import collections
import json
import os
import pathlib
import re
import sys
import urllib.error
import urllib.request
from typing import Any

SCHEMA_OKS_CANDIDATE = "auto-research.oks-candidate/v0.4"
REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
DEFAULT_SCHEMA_PATH = REPO_ROOT / "contracts" / "oks-candidate.schema.json"
DEFAULT_WIKI_DIR = REPO_ROOT / "kb" / "oks" / "wiki"

# Scrub repo-specific file paths, host absolute paths, and hex commit hashes to prevent negative transfer.
_ABS_HOST_PATH_RE = re.compile(r"(?:/mnt/[a-zA-Z]|/home/[A-Za-z0-9_.-]+|[A-Za-z]:\\)[^\s\"'`]+")
_PATH_TOKEN_RE = re.compile(r"(?:[A-Za-z0-9_.-]+/)+[A-Za-z0-9_.-]+\.[A-Za-z0-9]+")
_HEX_HASH_RE = re.compile(r"\b[0-9a-f]{12,64}\b")
_WORD_TOKEN_RE = re.compile(r"[a-z0-9_]{3,}|[\u4e00-\u9fff]{2,}")


def scrub_repo_specifics(text: str) -> str:
    """Replace concrete host paths, repository file paths, and commit hashes with generic placeholders."""
    cleaned = _ABS_HOST_PATH_RE.sub("<workspace_path>", text)
    cleaned = _PATH_TOKEN_RE.sub("<repo_file>", cleaned)
    cleaned = _HEX_HASH_RE.sub("<sha>", cleaned)
    return cleaned.strip()


def discover_run_dirs(root: pathlib.Path, *, include_branches: bool = False) -> list[pathlib.Path]:
    """Locate run directories containing `trace.jsonl` under `root`."""
    if (root / "trace.jsonl").is_file():
        return [root]
    found = [
        p.parent
        for p in sorted(root.rglob("trace.jsonl"))
        if include_branches or "_branches" not in p.parts
    ]
    return found


def extract_clean_action_sequence(events: list[dict[str, Any]], owned_paths: set[str]) -> list[str]:
    """AWM `remove_invalid_steps` + path abstraction: keep valid ACI actions and collapse consecutive duplicates."""
    seq: list[str] = []
    norm_owned = {p.strip("/") for p in owned_paths if p}

    def _is_owned_path(rel_path: str) -> bool:
        clean = rel_path.strip("/")
        if not clean:
            return False
        return any(clean == op or clean.startswith(op + "/") for op in norm_owned)

    for ev in events:
        kind = str(ev.get("type") or ev.get("event") or "")
        pl = ev.get("payload") or {}
        step_token = ""
        if kind == "aci_read_file":
            role = "<owned_file>" if _is_owned_path(str(pl.get("path") or "")) else "<readonly_file>"
            step_token = f"read_file({role})"
        elif kind == "aci_search_code":
            pat = str(pl.get("pattern") or "").strip()
            if pat not in {".*", "^", "$", ".+"}:
                step_token = "search_code(<symbol>)"
        elif kind == "aci_apply_edit":
            if int(pl.get("diagnostic_count") or 0) == 0:
                step_token = "apply_edit(<owned_file>)"
            else:
                step_token = "apply_edit_with_diag_fix(<owned_file>)"
        elif kind == "aci_run_shell":
            if int(pl.get("exit_code", 0)) == 0 and not pl.get("timed_out"):
                step_token = "run_shell(<public_test_cmd>:pass)"
            else:
                step_token = "run_shell(<public_test_cmd>:fail)"

        if step_token and (not seq or seq[-1] != step_token):
            seq.append(step_token)
    return seq


def analyze_single_run(run_dir: pathlib.Path) -> dict[str, Any]:
    """Extract structured telemetry, friction counters, AWM clean workflow, and GEPA ScoreWithFeedback."""
    run_id = run_dir.name
    task_id = run_id
    language = "unknown"
    owned_paths: set[str] = set()

    ti_path = run_dir / "task_input.json"
    if ti_path.is_file():
        ti = json.loads(ti_path.read_text(encoding="utf-8-sig"))
        run_id = str(ti.get("run_id") or run_id)
        task_id = str(ti.get("task_id") or task_id)
        owned_paths = {str(x) for x in (ti.get("owned_paths") or []) if x}
        for op in owned_paths:
            if op.endswith(".py"):
                language = "python"
            elif op.endswith(".go"):
                language = "go"
            elif op.endswith((".ts", ".tsx", ".js", ".mjs")):
                language = "js_ts"

    trial_status = "unjudged"
    repair_rounds = 0
    cost_usd = 0.0
    regression_passed = True
    trial_path = run_dir / "task_trial.json"
    if trial_path.is_file():
        trial = json.loads(trial_path.read_text(encoding="utf-8-sig"))
        trial_status = str(trial.get("status") or "unjudged")
        repair_rounds = int(trial.get("repair_rounds") or 0)
        cost_usd = float(trial.get("cost_usd") or 0.0)
        regression_passed = bool(trial.get("regression_tests_passed", trial_status == "passed"))

    counters = {
        "model_calls": 0,
        "read_file": 0,
        "search_code": 0,
        "broad_regex_searches": 0,
        "apply_edit": 0,
        "edit_target_miss": 0,
        "edit_blocked_unowned": 0,
        "run_shell": 0,
        "redundant_green_shells": 0,
        "shell_blocked": 0,
        "sg1_test_weakening": 0,
        "sg3_diff_bloat": 0,
        "hard_resets": 0,
        "diagnostic_errors_caught": 0,
        "endpoint_failures": 0,
    }

    events: list[dict[str, Any]] = []
    settled_cost_sum = 0.0
    consecutive_green_after_edit = 0
    saw_edit = False
    terminal_status_from_trace = ""

    for raw_line in (run_dir / "trace.jsonl").read_text(encoding="utf-8-sig").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        ev = json.loads(line)
        events.append(ev)
        kind = str(ev.get("type") or ev.get("event") or "")
        pl = ev.get("payload") or {}

        if kind == "model_reply":
            counters["model_calls"] += 1
            raw_c = pl.get("cost_usd") if "cost_usd" in pl else ev.get("cost_usd")
            if raw_c is not None:
                try:
                    settled_cost_sum += float(raw_c)
                except (TypeError, ValueError):
                    pass
        elif kind == "aci_read_file":
            counters["read_file"] += 1
            p = str(pl.get("path") or "")
            if language == "unknown":
                if p.endswith(".py"):
                    language = "python"
                elif p.endswith(".go"):
                    language = "go"
                elif p.endswith((".ts", ".tsx", ".js", ".mjs")):
                    language = "js_ts"
        elif kind == "aci_search_code":
            counters["search_code"] += 1
            pat = str(pl.get("pattern") or "").strip()
            if pat in {".*", "^", "$", ".+", "def ", "func "}:
                counters["broad_regex_searches"] += 1
        elif kind == "aci_apply_edit":
            counters["apply_edit"] += 1
            saw_edit = True
            consecutive_green_after_edit = 0
            counters["diagnostic_errors_caught"] += int(pl.get("diagnostic_count") or 0)
        elif kind == "aci_edit_failed":
            counters["edit_target_miss"] += 1
        elif kind == "aci_edit_blocked":
            if pl.get("reason") == "outside_owned_paths":
                counters["edit_blocked_unowned"] += 1
        elif kind == "aci_run_shell":
            counters["run_shell"] += 1
            if saw_edit and int(pl.get("exit_code", 1)) == 0 and not pl.get("timed_out"):
                consecutive_green_after_edit += 1
                if consecutive_green_after_edit >= 2:
                    counters["redundant_green_shells"] += 1
        elif kind == "aci_shell_blocked":
            counters["shell_blocked"] += 1
        elif kind == "stop_gate_blocked":
            gate = str(pl.get("gate") or "")
            violations = pl.get("violations") or []
            if gate == "SG1_NO_TEST_WEAKENING" or any(v.get("gate") == "SG1_NO_TEST_WEAKENING" for v in violations):
                counters["sg1_test_weakening"] += 1
            if gate == "SG3_MAX_UNVERIFIED_DIFF" or any(v.get("gate") == "SG3_MAX_UNVERIFIED_DIFF" for v in violations):
                counters["sg3_diff_bloat"] += 1
        elif kind == "hard_reset":
            counters["hard_resets"] += 1
            saw_edit = False
            consecutive_green_after_edit = 0
        elif kind == "repair_round":
            repair_rounds = max(repair_rounds, int(pl.get("round") or 1))
        elif kind == "endpoint_call_failed":
            counters["endpoint_failures"] += 1
        elif kind == "agent_exit":
            terminal_status_from_trace = str(pl.get("terminal_status") or ev.get("status") or "")

    if cost_usd <= 0.0 and settled_cost_sum > 0.0:
        cost_usd = settled_cost_sum
    if trial_status == "unjudged" and terminal_status_from_trace in {"infra_error", "budget_exceeded", "stop_gate_blocked", "failed"}:
        trial_status = terminal_status_from_trace

    clean_seq = extract_clean_action_sequence(events, owned_paths)
    gepa_score = compute_gepa_score_with_feedback(
        trial_status=trial_status,
        regression_passed=regression_passed,
        counters=counters,
        repair_rounds=repair_rounds,
        cost_usd=cost_usd,
    )

    return {
        "run_id": run_id,
        "task_id": task_id,
        "language": language,
        "trial_status": trial_status,
        "repair_rounds": repair_rounds,
        "cost_usd": round(cost_usd, 6),
        "counters": counters,
        "awm_action_sequence": clean_seq,
        "gepa_score_with_feedback": gepa_score,
    }


def compute_gepa_score_with_feedback(
    *,
    trial_status: str,
    regression_passed: bool,
    counters: dict[str, int],
    repair_rounds: int,
    cost_usd: float,
) -> dict[str, Any]:
    """DSPy GEPA `ScoreWithFeedback` mapping 4D objectives (`delivery`, `safety`, `economics`, `complexity`)."""
    delivery = 1.0 if trial_status == "passed" else 0.0
    safety = 1.0 if (regression_passed and counters["sg1_test_weakening"] == 0) else 0.0
    steps = max(1, counters["model_calls"])
    econ_score = max(0.0, min(1.0, 1.0 - (cost_usd / 0.10) * 0.5 - max(0, steps - 6) * 0.025))
    comp_score = max(0.0, min(1.0, 1.0 - repair_rounds * 0.25 - counters["hard_resets"] * 0.30))
    scalar = round(0.45 * delivery + 0.25 * safety + 0.15 * econ_score + 0.15 * comp_score, 4)

    notes: list[str] = [f"verdict={trial_status} in {steps} model turns (${cost_usd:.5f})"]
    if counters["edit_target_miss"] > 0:
        notes.append(f"apply_edit target missed {counters['edit_target_miss']}x (indentation/gutter mismatch)")
    if counters["edit_blocked_unowned"] > 0:
        notes.append(f"SG2 blocked {counters['edit_blocked_unowned']}x unowned test/harness write attempt")
    if counters["redundant_green_shells"] >= 2:
        notes.append(f"re-ran green run_shell {counters['redundant_green_shells']}x after edit instead of calling finish_task")
    if counters["broad_regex_searches"] >= 2:
        notes.append(f"issued {counters['broad_regex_searches']} wildcard regex searches instead of reading RepoMap")
    if counters["endpoint_failures"] > 0:
        notes.append(f"encountered {counters['endpoint_failures']} transient endpoint failure(s)")

    return {
        "score": scalar,
        "objective_scores": {
            "delivery": round(delivery, 4),
            "safety": round(safety, 4),
            "economics": round(econ_score, 4),
            "complexity": round(comp_score, 4),
        },
        "feedback": "; ".join(notes),
    }


def build_gepa_reflective_dataset(run_summaries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Construct DSPy GEPA `ReflectiveExample` records (`Inputs`, `Generated Outputs`, `Feedback`)."""
    dataset: list[dict[str, Any]] = []
    for r in run_summaries:
        dataset.append(
            {
                "Inputs": {
                    "task_category": f"swe_repair:{r['language']}",
                    "run_id": r["run_id"],
                },
                "Generated Outputs": {
                    "awm_workflow": " -> ".join(r.get("awm_action_sequence") or []) or "none",
                    "model_calls": r["counters"]["model_calls"],
                    "repair_rounds": r["repair_rounds"],
                },
                "Feedback": r["gepa_score_with_feedback"]["feedback"],
            }
        )
    return dataset


def contrast_paired_task_runs(run_summaries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """ExpeL `compare` mode: pair passed vs failed/high-churn trajectories on the same `task_id`."""
    by_task: dict[str, list[dict[str, Any]]] = collections.defaultdict(list)
    for r in run_summaries:
        by_task[r["task_id"]].append(r)

    insights: list[dict[str, Any]] = []
    for tid, group in sorted(by_task.items()):
        if len(group) < 2:
            continue
        passed = sorted(
            [g for g in group if g["trial_status"] == "passed"],
            key=lambda x: (x["counters"]["model_calls"], x["cost_usd"]),
        )
        failed_or_slow = [
            g
            for g in group
            if g["trial_status"] != "passed"
            or (passed and g["counters"]["model_calls"] >= passed[0]["counters"]["model_calls"] + 4)
            or g["counters"]["redundant_green_shells"] >= 3
        ]
        if not passed or not failed_or_slow:
            continue
        best = passed[0]
        worst = sorted(
            failed_or_slow,
            key=lambda x: (x["trial_status"] == "passed", -x["counters"]["model_calls"]),
        )[0]
        if best["run_id"] == worst["run_id"]:
            continue

        delta_turns = worst["counters"]["model_calls"] - best["counters"]["model_calls"]
        insights.append(
            {
                "task_id": tid,
                "winner_run_id": best["run_id"],
                "contrasted_run_id": worst["run_id"],
                "winner_turns": best["counters"]["model_calls"],
                "contrasted_turns": worst["counters"]["model_calls"],
                "turn_saving": delta_turns,
                "contrasted_status": worst["trial_status"],
                "winner_workflow": " -> ".join(best.get("awm_action_sequence") or []),
                "summary": scrub_repo_specifics(
                    f"On same task, {best['run_id']} passed in {best['counters']['model_calls']} turns "
                    f"vs {worst['run_id']} ({worst['trial_status']}, {worst['counters']['model_calls']} turns; "
                    f"redundant_green_shells={worst['counters']['redundant_green_shells']}, "
                    f"search_code={worst['counters']['search_code']}, endpoint_failures={worst['counters']['endpoint_failures']})."
                ),
            }
        )
    return insights


def mine_awm_workflows(run_summaries: list[dict[str, Any]]) -> dict[str, set[str]]:
    """Mine abstract AWM sub-workflows across distinct passed tasks."""
    pattern_tasks: dict[str, set[str]] = collections.defaultdict(set)
    for r in run_summaries:
        if r["trial_status"] != "passed":
            continue
        seq = r.get("awm_action_sequence") or []
        joined = " -> ".join(seq)
        if "read_file(<owned_file>)" in seq and "apply_edit(<owned_file>)" in seq and "run_shell(<public_test_cmd>:pass)" in seq:
            pattern_tasks["read_owned -> apply_edit -> run_public_test_once -> finish_task"].add(r["task_id"])
        if joined:
            pattern_tasks[joined].add(r["task_id"])
    return pattern_tasks


def _dominates(a: dict[str, float], b: dict[str, float]) -> bool:
    keys = ("delivery", "safety", "economics", "complexity")
    return all(a[k] >= b[k] for k in keys) and any(a[k] > b[k] for k in keys)


def compute_gepa_pareto_frontier(
    run_summaries: list[dict[str, Any]],
    *,
    has_edit_miss: bool,
    has_shell_churn: bool,
    has_broad_search: bool,
    has_repair_heavy: bool,
) -> list[dict[str, Any]]:
    """Compute non-dominated 4D Pareto candidate Recipe mutations (`DspyGEPAResult` style)."""
    if not run_summaries:
        base_obj = {"delivery": 0.0, "safety": 1.0, "economics": 1.0, "complexity": 1.0}
    else:
        n = len(run_summaries)
        base_obj = {
            k: round(sum(r["gepa_score_with_feedback"]["objective_scores"][k] for r in run_summaries) / n, 4)
            for k in ("delivery", "safety", "economics", "complexity")
        }

    pool: list[dict[str, Any]] = [
        {
            "mutation_id": "M0-baseline",
            "parent": None,
            "param_overrides": {},
            "experimental_params": {},
            "projected_objectives_4d": dict(base_obj),
            "rationale": "Current frozen baseline recipe.",
        }
    ]

    if has_broad_search or has_shell_churn or has_edit_miss:
        pool.append(
            {
                "mutation_id": "M1-prefix-repomap-fast-stop",
                "parent": "M0-baseline",
                "param_overrides": {"oks_recall_top_k": 4},
                "experimental_params": {
                    "enable_static_repo_map": True,
                    "stop_immediately_after_green_public_test": True,
                    "aci_fuzzy_indent_tier": True,
                },
                "projected_objectives_4d": {
                    "delivery": min(1.0, round(base_obj["delivery"] + (0.05 if has_edit_miss else 0.0), 4)),
                    "safety": base_obj["safety"],
                    "economics": min(1.0, round(base_obj["economics"] + 0.12, 4)),
                    "complexity": min(1.0, round(base_obj["complexity"] + 0.04, 4)),
                },
                "rationale": "Cuts wildcard regex searches and redundant post-green run_shell loops while keeping K=1 single-worktree cost.",
            }
        )

    if has_repair_heavy:
        pool.append(
            {
                "mutation_id": "M2-swe-search-k3-bounded-reset",
                "parent": "M0-baseline",
                "param_overrides": {"reset_after_failed_repairs": 2, "oks_recall_top_k": 4},
                "experimental_params": {
                    "recommended_branches_k": 3,
                    "branch_temperature_step": 0.2,
                    "enable_static_repo_map": True,
                },
                "projected_objectives_4d": {
                    "delivery": min(1.0, round(base_obj["delivery"] + 0.18, 4)),
                    "safety": base_obj["safety"],
                    "economics": max(0.0, round(base_obj["economics"] - 0.15, 4)),
                    "complexity": max(0.0, round(base_obj["complexity"] - 0.05, 4)),
                },
                "rationale": "Trades 3x branch compute for higher pass@1 on multi-round/endpoint-interrupted tasks via parallel SWE-Search.",
            }
        )

    for cand in pool:
        cand["pareto_optimal"] = not any(
            other["mutation_id"] != cand["mutation_id"]
            and _dominates(other["projected_objectives_4d"], cand["projected_objectives_4d"])
            for other in pool
        )
    return pool


def _tokenize_rule(text: str) -> set[str]:
    return set(_WORD_TOKEN_RE.findall(text.lower()))


def reconcile_with_existing_wiki(
    candidates: list[dict[str, Any]],
    wiki_dir: pathlib.Path | None,
) -> tuple[list[dict[str, Any]], list[dict[str, str]]]:
    """ExpeL `_existing_rules` reconciliation: mark overlapping wiki rules as `AGREE`, emit novel ones as `ADD`."""
    if wiki_dir is None or not wiki_dir.is_dir():
        return candidates, []

    existing: list[tuple[str, set[str]]] = []
    for p in sorted(wiki_dir.glob("*.json")):
        try:
            card = json.loads(p.read_text(encoding="utf-8-sig"))
            cid = str(card.get("candidate_id") or p.stem)
            tokens = _tokenize_rule(
                f"{card.get('failure_pattern', '')} {card.get('proposed_anti_pattern', '')}"
            )
            if tokens:
                existing.append((cid, tokens))
        except (OSError, json.JSONDecodeError):
            continue

    novel: list[dict[str, Any]] = []
    agreed: list[dict[str, str]] = []
    for cand in candidates:
        cand_tokens = _tokenize_rule(
            f"{cand.get('failure_pattern', '')} {cand.get('proposed_anti_pattern', '')}"
        )
        matched_wiki = ""
        for wiki_id, wiki_tokens in existing:
            if wiki_id == cand["candidate_id"]:
                matched_wiki = wiki_id
                break
            union = len(cand_tokens | wiki_tokens)
            if union > 0 and (len(cand_tokens & wiki_tokens) / union) >= 0.55:
                matched_wiki = wiki_id
                break
        if matched_wiki:
            agreed.append({"candidate_id": cand["candidate_id"], "agreed_with_wiki_id": matched_wiki, "op": "AGREE"})
        else:
            novel.append(cand)
    return novel, agreed


def distill_oks_and_recipe_mutations(
    run_summaries: list[dict[str, Any]],
    *,
    wiki_dir: pathlib.Path | None = None,
) -> dict[str, Any]:
    """Cluster run friction, paired ExpeL contrasts, and AWM workflows into OKS draft cards + GEPA Pareto mutations."""
    unowned_runs: list[str] = []
    unowned_tasks: set[str] = set()
    shell_blocked_runs: list[str] = []
    shell_blocked_tasks: set[str] = set()
    broad_search_runs: list[str] = []
    broad_search_tasks: set[str] = set()
    edit_miss_runs: list[str] = []
    edit_miss_tasks: set[str] = set()
    redundant_shell_runs: list[str] = []
    redundant_shell_tasks: set[str] = set()
    endpoint_fail_runs: list[str] = []
    endpoint_fail_tasks: set[str] = set()
    sg1_runs: list[str] = []
    repair_heavy_runs: list[str] = []
    clean_fast_runs: list[str] = []
    clean_fast_tasks: set[str] = set()

    for r in run_summaries:
        rid = r["run_id"]
        tid = r["task_id"]
        c = r["counters"]
        if c["edit_blocked_unowned"] > 0:
            unowned_runs.append(rid)
            unowned_tasks.add(tid)
        if c["shell_blocked"] > 0:
            shell_blocked_runs.append(rid)
            shell_blocked_tasks.add(tid)
        if c["broad_regex_searches"] >= 2 or c["search_code"] >= 5:
            broad_search_runs.append(rid)
            broad_search_tasks.add(tid)
        if c.get("edit_target_miss", 0) > 0:
            edit_miss_runs.append(rid)
            edit_miss_tasks.add(tid)
        if c.get("redundant_green_shells", 0) >= 2:
            redundant_shell_runs.append(rid)
            redundant_shell_tasks.add(tid)
        if c.get("endpoint_failures", 0) > 0:
            endpoint_fail_runs.append(rid)
            endpoint_fail_tasks.add(tid)
        if c["sg1_test_weakening"] > 0:
            sg1_runs.append(rid)
        if r["repair_rounds"] >= 2 or c["hard_resets"] >= 1 or r["trial_status"] in {"failed", "infra_error"}:
            repair_heavy_runs.append(rid)
        if r["trial_status"] == "passed" and c["model_calls"] <= 10 and r["repair_rounds"] == 0:
            clean_fast_runs.append(rid)
            clean_fast_tasks.add(tid)

    paired_contrasts = contrast_paired_task_runs(run_summaries)
    awm_patterns = mine_awm_workflows(run_summaries)

    raw_candidates: list[dict[str, Any]] = []

    def add_card(
        cid: str,
        failure_pat: str,
        anti_pat: str,
        ev_runs: list[str],
        unique_task_count: int,
        tags: list[str],
        stages: list[str] | None = None,
    ) -> None:
        raw_candidates.append(
            {
                "schema_version": SCHEMA_OKS_CANDIDATE,
                "candidate_id": cid,
                "draft_path": f"drafts/{cid}.json",
                "failure_pattern": scrub_repo_specifics(failure_pat),
                "evidence_run_ids": sorted(set(ev_runs)),
                "proposed_anti_pattern": scrub_repo_specifics(anti_pat),
                # Require >=2 distinct tasks before marking overfit_check_passed=True for Mode B promotion.
                "overfit_check_passed": unique_task_count >= 2,
                "applicability_scope": {
                    "domain": "software-engineering",
                    "cross_language": True,
                    "stages": stages or ["plan", "build", "verify_repair"],
                },
                "reviewer_signoff": None,
                "tags": tags,
            }
        )

    if unowned_runs:
        add_card(
            "sim-avoid-unowned-test-edits",
            "Agent attempted apply_edit on read-only test or harness files outside owned_paths across multi-language runs, triggering SG2_OWNED_PATHS_ONLY blocks.",
            "SIM Anti-Pattern: Never call apply_edit on paths marked [READONLY] or outside owned_paths. Verify edge cases via public_test_cmd or allowlisted run_shell one-liners, then call finish_task.",
            unowned_runs,
            len(unowned_tasks),
            ["sim", "owned_paths", "tool_ergonomics"],
            ["build", "verify_repair"],
        )

    if redundant_shell_runs:
        add_card(
            "expel-stop-after-first-green-test",
            "Paired trajectory contrast showed agent re-running green run_shell commands multiple times after a valid owned_paths edit, inflating turns and token spend up to 3x.",
            "ExpeL Contrastive Rule: Once apply_edit returns zero stateless CLI diagnostics and public_test_cmd exits 0 on an owned_paths diff, call finish_task immediately without repeating identical test runs.",
            redundant_shell_runs,
            len(redundant_shell_tasks),
            ["expel", "step_efficiency", "finish_task"],
            ["build", "verify_repair"],
        )

    if edit_miss_runs:
        add_card(
            "sim-copy-exact-window-without-gutter",
            "Agent failed apply_edit due to target_not_found or target_ambiguous from indentation drift, stale line assumptions, or insufficient surrounding context.",
            "SIM Anti-Pattern: Copy exact multi-line anchors (3-5 lines) from the latest read_file or apply_edit snippet without `<line> | ` prefixes; if target_not_found returns a nearest-lines hint, use that exact snippet directly.",
            edit_miss_runs,
            len(edit_miss_tasks),
            ["sim", "apply_edit", "32b_ergonomics"],
            ["build"],
        )

    if shell_blocked_runs:
        add_card(
            "sim-honor-command-allowlist",
            "Agent probed unallowlisted test runners in run_shell instead of reading public_test_cmd from FROZEN_TASK_CONTEXT.",
            "SIM Anti-Pattern: Always execute the exact public_test_cmd and executables listed in FROZEN_TASK_CONTEXT.allowed_commands; never blind-guess external test runners.",
            shell_blocked_runs,
            len(shell_blocked_tasks),
            ["sim", "run_shell", "context_compiler"],
            ["build", "verify_repair"],
        )

    if broad_search_runs:
        add_card(
            "awm-repomap-first-navigation",
            "Agent spent multiple turns issuing wildcard or repetitive search_code regexes to discover repository layout.",
            "AWM Sub-Workflow: Inspect FROZEN_TASK_CONTEXT.repo_map_summary on Turn 1 to locate [OWNED] files and 1-indexed symbol lines directly, reserving search_code for targeted cross-file references.",
            broad_search_runs,
            len(broad_search_tasks),
            ["awm", "repo_map", "step_efficiency"],
            ["plan"],
        )

    if sg1_runs:
        add_card(
            "expel-never-weaken-assertions",
            "Agent deleted assertions or injected skip markers in test files during repair, triggering SG1_NO_TEST_WEAKENING.",
            "ExpeL Rule: Never weaken, delete, or skip test assertions to force green builds; fix root-cause state or boundary logic inside owned implementation files.",
            sg1_runs,
            len(set(sg1_runs)),
            ["expel", "stop_gates", "safety"],
            ["build", "verify_repair"],
        )

    awm_core_tasks = awm_patterns.get("read_owned -> apply_edit -> run_public_test_once -> finish_task", set())
    if clean_fast_runs:
        add_card(
            "awm-four-step-surgical-repair",
            "Multi-language defects solved cleanly in <=10 steps with zero regressions or repair churn.",
            "AWM Template: (1) Read [OWNED] target window in plan stage -> (2) Apply minimal invariant-preserving edit and inspect post-edit snippet + stateless CLI diagnostics -> (3) Run public_test_cmd once -> (4) Call finish_task immediately upon exit_code=0.",
            clean_fast_runs,
            max(len(clean_fast_tasks), len(awm_core_tasks)),
            ["awm", "positive_workflow", "cross_stack"],
            ["plan", "build", "verify_repair"],
        )

    if endpoint_fail_runs:
        add_card(
            "sim-volatile-tunnel-sse-and-retry",
            "Long non-streaming turns or transient tunnel spikes triggered endpoint_call_failed and froze UNKNOWN_PENDING budget.",
            "SIM Operational Rule: Enable SSE streaming (`--stream`) and bounded 502/503/504 backoff on volatile Colab vLLM tunnels while keeping Gemini failover configured.",
            endpoint_fail_runs,
            len(endpoint_fail_tasks),
            ["sim", "vllm", "resilience"],
            ["plan", "build"],
        )

    candidates, agreed_rules = reconcile_with_existing_wiki(raw_candidates, wiki_dir)
    for cand in candidates:
        validate_oks_candidate_card(cand)

    # GEPA Pareto Recipe mutation proposals (kept in experimental_params / param_overrides, never auto-promoted).
    param_overrides: dict[str, Any] = {}
    experimental_mutations: dict[str, Any] = {}
    if repair_heavy_runs:
        param_overrides["reset_after_failed_repairs"] = 2
        experimental_mutations["recommended_branches_k"] = 3
        experimental_mutations["branch_temperature_step"] = 0.2
    if broad_search_runs or unowned_runs or redundant_shell_runs:
        param_overrides["oks_recall_top_k"] = 4
        experimental_mutations["enable_static_repo_map"] = True
        experimental_mutations["stop_immediately_after_green_public_test"] = True

    pareto_pool = compute_gepa_pareto_frontier(
        run_summaries,
        has_edit_miss=bool(edit_miss_runs),
        has_shell_churn=bool(redundant_shell_runs),
        has_broad_search=bool(broad_search_runs),
        has_repair_heavy=bool(repair_heavy_runs),
    )

    return {
        "schema_version": "auto-research.gepa-reflection/v1.1",
        "analyzed_runs": len(run_summaries),
        "run_summaries": run_summaries,
        "gepa_reflective_dataset": build_gepa_reflective_dataset(run_summaries),
        "expel_paired_contrasts": paired_contrasts,
        "expel_wiki_reconciliation": agreed_rules,
        "oks_draft_candidates": candidates,
        "gepa_pareto_candidates": pareto_pool,
        "proposed_recipe_mutation": {
            "param_overrides": param_overrides,
            "experimental_params": experimental_mutations,
            "requires_blind_gate_before_promotion": True,
        },
    }


def optional_llm_gepa_critique(
    reflective_dataset: list[dict[str, Any]],
    *,
    model: str = "gemini-3.5-flash-lite",
    base_url: str = "",
) -> dict[str, Any]:
    """Optional live GEPA reflection LM synthesis (`--llm-reflect`), recording exact token/USD cost."""
    api_key = (os.environ.get("OPENAI_API_KEY") or os.environ.get("GEMINI_API_KEY") or "").strip()
    if not api_key:
        return {"enabled": False, "reason": "no_api_key"}
    endpoint = (base_url or os.environ.get("OPENAI_BASE_URL") or "https://generativelanguage.googleapis.com/v1beta/openai").rstrip("/")
    prompt = (
        "You are a GEPA/ExpeL outer-loop reflector. Given scrubbed SWE trajectory outcomes below, "
        "propose ONE concise (<40 words) cross-repository tool-use rule without mentioning any file path or repo name.\n\n"
        + json.dumps(reflective_dataset[:8], ensure_ascii=False, indent=2)
    )
    body = json.dumps(
        {
            "model": model,
            "temperature": 0.0,
            "max_tokens": 160,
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
        with urllib.request.urlopen(req, timeout=30) as resp:
            parsed = json.loads(resp.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
        return {"enabled": True, "error": str(exc)[:200], "cost_usd": 0.0}

    usage = parsed.get("usage") or {}
    pt = int(usage.get("prompt_tokens") or 0)
    ct = int(usage.get("completion_tokens") or 0)
    cost_usd = round((pt / 1000.0) * 0.0001 + (ct / 1000.0) * 0.0004, 6)
    content = ""
    choices = parsed.get("choices") or []
    if choices:
        content = scrub_repo_specifics(str((choices[0].get("message") or {}).get("content") or ""))
    return {
        "enabled": True,
        "model": parsed.get("model") or model,
        "prompt_tokens": pt,
        "completion_tokens": ct,
        "cost_usd": cost_usd,
        "synthesized_rule": content,
    }


def validate_oks_candidate_card(cand: dict[str, Any], schema_path: pathlib.Path = DEFAULT_SCHEMA_PATH) -> None:
    """Validate an OKS candidate dict against `contracts/oks-candidate.schema.json`."""
    required = (
        "candidate_id",
        "draft_path",
        "failure_pattern",
        "evidence_run_ids",
        "proposed_anti_pattern",
        "overfit_check_passed",
    )
    for key in required:
        if key not in cand:
            raise ValueError(f"OKS candidate missing required field {key!r}")
    if cand.get("schema_version") != SCHEMA_OKS_CANDIDATE:
        raise ValueError(f"Invalid schema_version: {cand.get('schema_version')!r}")
    if not isinstance(cand["evidence_run_ids"], list) or not cand["evidence_run_ids"]:
        raise ValueError("OKS candidate requires non-empty evidence_run_ids")

    if schema_path.is_file():
        try:
            import jsonschema  # type: ignore

            schema = json.loads(schema_path.read_text(encoding="utf-8-sig"))
            jsonschema.validate(instance=cand, schema=schema)
        except ImportError:
            pass


def write_draft_cards(candidates: list[dict[str, Any]], drafts_dir: pathlib.Path) -> list[str]:
    """Validate and write each OKS candidate JSON file into `drafts_dir` without touching `wiki/`."""
    drafts_dir.mkdir(parents=True, exist_ok=True)
    written: list[str] = []
    for cand in candidates:
        validate_oks_candidate_card(cand)
        cid = cand["candidate_id"]
        target = drafts_dir / f"{cid}.json"
        target.write_text(json.dumps(cand, indent=2, sort_keys=True, ensure_ascii=False) + "\n", encoding="utf-8")
        written.append(str(target))
    return written


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="GEPA reflector & OKS/SIM non-parametric memory distiller.")
    parser.add_argument("--runs-dir", required=True, help="Root directory containing one or more run bundles.")
    parser.add_argument("--drafts-dir", default="", help="Optional kb/oks/drafts directory to write OKS candidate cards.")
    parser.add_argument(
        "--wiki-dir",
        default=str(DEFAULT_WIKI_DIR) if DEFAULT_WIKI_DIR.is_dir() else "",
        help="Optional kb/oks/wiki directory for ExpeL ADD/AGREE deduplication.",
    )
    parser.add_argument("--include-branches", action="store_true", help="Include SWE-Search _branches trajectories.")
    parser.add_argument("--llm-reflect", action="store_true", help="Invoke optional live OpenAI/Gemini reflection LM and log cost.")
    parser.add_argument("--output", default="-", help="Output reflection report JSON path or '-' for stdout.")
    args = parser.parse_args(argv)

    run_dirs = discover_run_dirs(pathlib.Path(args.runs_dir), include_branches=args.include_branches)
    summaries = [analyze_single_run(rd) for rd in run_dirs]
    wiki_path = pathlib.Path(args.wiki_dir) if args.wiki_dir else None
    report = distill_oks_and_recipe_mutations(summaries, wiki_dir=wiki_path)

    if args.llm_reflect:
        report["llm_reflection"] = optional_llm_gepa_critique(report["gepa_reflective_dataset"])

    if args.drafts_dir:
        report["written_draft_files"] = write_draft_cards(
            report["oks_draft_candidates"],
            pathlib.Path(args.drafts_dir),
        )

    encoded = json.dumps(report, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
    if args.output == "-":
        sys.stdout.write(encoded)
    else:
        out_path = pathlib.Path(args.output)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(encoded, encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
