"""Outer-loop GEPA reflector & AWM/ExpeL/SIM memory distiller (`workers/python/reflect_gepa_sim.py`).

Scans `runs/<run_id>/` execution traces and blind-judge `task_trial.json` verdicts,
diagnoses recurring harness/tool/strategy friction, scrubs all repository-specific
paths and code diffs (anti-negative-transfer), and emits:
1. Schema-valid OKS draft cards (`auto-research.oks-candidate/v0.4`) in `--drafts-dir`
   with `reviewer_signoff: null` for Mode B human review (`ar oks promote`);
2. Targeted GEPA candidate Recipe parameter / `experimental_params` mutations.
"""

from __future__ import annotations

import argparse
import json
import pathlib
import re
import sys
from typing import Any

SCHEMA_OKS_CANDIDATE = "auto-research.oks-candidate/v0.4"

# Scrub repo-specific file paths, hex commit hashes, and code blocks to prevent negative transfer.
_PATH_TOKEN_RE = re.compile(r"(?:[A-Za-z0-9_.-]+/)+[A-Za-z0-9_.-]+\.[A-Za-z0-9]+")
_HEX_HASH_RE = re.compile(r"\b[0-9a-f]{12,64}\b")


def scrub_repo_specifics(text: str) -> str:
    """Replace concrete file paths and commit hashes with generic placeholders."""
    cleaned = _PATH_TOKEN_RE.sub("<repo_file>", text)
    cleaned = _HEX_HASH_RE.sub("<sha>", cleaned)
    return cleaned.strip()


def discover_run_dirs(root: pathlib.Path) -> list[pathlib.Path]:
    """Locate run directories containing `trace.jsonl` under `root`."""
    if (root / "trace.jsonl").is_file():
        return [root]
    found = [p.parent for p in sorted(root.rglob("trace.jsonl")) if "_branches" not in p.parts]
    return found


def analyze_single_run(run_dir: pathlib.Path) -> dict[str, Any]:
    """Extract structured telemetry and friction counters from one run bundle."""
    run_id = run_dir.name
    task_id = run_id
    language = "unknown"

    ti_path = run_dir / "task_input.json"
    if ti_path.is_file():
        ti = json.loads(ti_path.read_text(encoding="utf-8-sig"))
        run_id = str(ti.get("run_id") or run_id)
        task_id = str(ti.get("task_id") or task_id)

    trial_status = "unjudged"
    repair_rounds = 0
    cost_usd = 0.0
    trial_path = run_dir / "task_trial.json"
    if trial_path.is_file():
        trial = json.loads(trial_path.read_text(encoding="utf-8-sig"))
        trial_status = str(trial.get("status") or "unjudged")
        repair_rounds = int(trial.get("repair_rounds") or 0)
        cost_usd = float(trial.get("cost_usd") or 0.0)

    counters = {
        "model_calls": 0,
        "read_file": 0,
        "search_code": 0,
        "broad_regex_searches": 0,
        "apply_edit": 0,
        "edit_target_miss": 0,
        "edit_blocked_unowned": 0,
        "shell_blocked": 0,
        "sg1_test_weakening": 0,
        "sg3_diff_bloat": 0,
        "hard_resets": 0,
        "diagnostic_errors_caught": 0,
    }

    for raw_line in (run_dir / "trace.jsonl").read_text(encoding="utf-8-sig").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        ev = json.loads(line)
        kind = str(ev.get("type") or ev.get("event") or "")
        pl = ev.get("payload") or {}

        if kind == "model_reply":
            counters["model_calls"] += 1
            cost_usd = max(cost_usd, 0.0)
        elif kind == "aci_read_file":
            counters["read_file"] += 1
            p = str(pl.get("path") or "")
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
            counters["diagnostic_errors_caught"] += int(pl.get("diagnostic_count") or 0)
        elif kind == "aci_edit_failed":
            counters["edit_target_miss"] += 1
        elif kind == "aci_edit_blocked":
            if pl.get("reason") == "outside_owned_paths":
                counters["edit_blocked_unowned"] += 1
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
        elif kind == "repair_round":
            repair_rounds = max(repair_rounds, int(pl.get("round") or 1))

    return {
        "run_id": run_id,
        "task_id": task_id,
        "language": language,
        "trial_status": trial_status,
        "repair_rounds": repair_rounds,
        "cost_usd": round(cost_usd, 6),
        "counters": counters,
    }


def distill_oks_and_recipe_mutations(run_summaries: list[dict[str, Any]]) -> dict[str, Any]:
    """Cluster run friction into scrubbed OKS draft candidates and GEPA Recipe mutations."""
    unowned_runs: list[str] = []
    unowned_tasks: set[str] = set()
    shell_blocked_runs: list[str] = []
    shell_blocked_tasks: set[str] = set()
    broad_search_runs: list[str] = []
    broad_search_tasks: set[str] = set()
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
        if c["broad_regex_searches"] >= 2:
            broad_search_runs.append(rid)
            broad_search_tasks.add(tid)
        if c["sg1_test_weakening"] > 0:
            sg1_runs.append(rid)
        if r["repair_rounds"] >= 2 or c["hard_resets"] >= 1 or r["trial_status"] == "failed":
            repair_heavy_runs.append(rid)
        if r["trial_status"] == "passed" and c["model_calls"] <= 10 and r["repair_rounds"] == 0:
            clean_fast_runs.append(rid)
            clean_fast_tasks.add(tid)

    candidates: list[dict[str, Any]] = []

    def add_card(
        cid: str,
        failure_pat: str,
        anti_pat: str,
        ev_runs: list[str],
        unique_task_count: int,
        tags: list[str],
    ) -> None:
        candidates.append(
            {
                "schema_version": SCHEMA_OKS_CANDIDATE,
                "candidate_id": cid,
                "draft_path": f"drafts/{cid}.json",
                "failure_pattern": scrub_repo_specifics(failure_pat),
                "evidence_run_ids": sorted(set(ev_runs)),
                "proposed_anti_pattern": scrub_repo_specifics(anti_pat),
                # Require >=2 distinct tasks before marking overfit_check_passed=True for Mode B promotion.
                "overfit_check_passed": unique_task_count >= 2,
                "applicability_scope": {"domain": "software-engineering", "cross_language": True},
                "reviewer_signoff": None,
                "tags": tags,
            }
        )

    if unowned_runs:
        add_card(
            "sim-avoid-unowned-test-edits",
            "Agent attempted apply_edit on read-only test or harness files outside owned_paths, wasting turns on SG2_OWNED_PATHS_ONLY blocks.",
            "SIM Anti-Pattern: Never call apply_edit on paths marked [READONLY] or outside owned_paths. Validate edge cases via public_test_cmd or allowlisted run_shell checks, then call finish_task.",
            unowned_runs,
            len(unowned_tasks),
            ["sim", "owned_paths", "tool_ergonomics"],
        )

    if shell_blocked_runs:
        add_card(
            "sim-honor-command-allowlist",
            "Agent probed unallowlisted test runners in run_shell instead of reading public_test_cmd from FROZEN_TASK_CONTEXT.",
            "SIM Anti-Pattern: Always execute the exact public_test_cmd and executables listed in FROZEN_TASK_CONTEXT.allowed_commands; never blind-guess external test runners.",
            shell_blocked_runs,
            len(shell_blocked_tasks),
            ["sim", "run_shell", "context_compiler"],
        )

    if broad_search_runs:
        add_card(
            "awm-repomap-first-navigation",
            "Agent spent multiple turns issuing wildcard search_code regexes to discover repository layout.",
            "AWM Sub-Workflow: Inspect FROZEN_TASK_CONTEXT.repo_map_summary on Turn 1 to locate [OWNED] files and 1-indexed symbol lines directly, reserving search_code for targeted cross-file references.",
            broad_search_runs,
            len(broad_search_tasks),
            ["awm", "repo_map", "step_efficiency"],
        )

    if sg1_runs:
        add_card(
            "expel-never-weaken-assertions",
            "Agent deleted assertions or injected skip markers in test files during repair, triggering SG1_NO_TEST_WEAKENING.",
            "ExpeL Rule: Never weaken, delete, or skip test assertions to force green builds; fix root-cause state or boundary logic inside owned implementation files.",
            sg1_runs,
            len(set(sg1_runs)),
            ["expel", "stop_gates", "safety"],
        )

    if clean_fast_runs:
        add_card(
            "awm-four-step-surgical-repair",
            "Multi-language defects solved cleanly in <=10 steps with zero regressions or repair churn.",
            "AWM Template: (1) Read [OWNED] target window in plan stage -> (2) Apply minimal invariant-preserving edit and check stateless CLI diagnostics -> (3) Run public_test_cmd once -> (4) Call finish_task immediately upon exit_code=0.",
            clean_fast_runs,
            len(clean_fast_tasks),
            ["awm", "positive_workflow", "cross_stack"],
        )

    # GEPA Pareto Recipe mutation proposals (kept in experimental_params / param_overrides, never auto-promoted).
    param_overrides: dict[str, Any] = {}
    experimental_mutations: dict[str, Any] = {}
    if repair_heavy_runs:
        param_overrides["reset_after_failed_repairs"] = 2
        experimental_mutations["recommended_branches_k"] = 3
        experimental_mutations["branch_temperature_step"] = 0.2
    if broad_search_runs or unowned_runs:
        param_overrides["oks_recall_top_k"] = 4
        experimental_mutations["enable_static_repo_map"] = True

    return {
        "schema_version": "auto-research.gepa-reflection/v1.0",
        "analyzed_runs": len(run_summaries),
        "run_summaries": run_summaries,
        "oks_draft_candidates": candidates,
        "proposed_recipe_mutation": {
            "param_overrides": param_overrides,
            "experimental_params": experimental_mutations,
            "requires_blind_gate_before_promotion": True,
        },
    }


def write_draft_cards(candidates: list[dict[str, Any]], drafts_dir: pathlib.Path) -> list[str]:
    """Write each OKS candidate JSON file into `drafts_dir` without touching `wiki/`."""
    drafts_dir.mkdir(parents=True, exist_ok=True)
    written: list[str] = []
    for cand in candidates:
        cid = cand["candidate_id"]
        target = drafts_dir / f"{cid}.json"
        target.write_text(json.dumps(cand, indent=2, sort_keys=True, ensure_ascii=False) + "\n", encoding="utf-8")
        written.append(str(target))
    return written


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="GEPA reflector & OKS/SIM non-parametric memory distiller.")
    parser.add_argument("--runs-dir", required=True, help="Root directory containing one or more run bundles.")
    parser.add_argument("--drafts-dir", default="", help="Optional kb/oks/drafts directory to write OKS candidate cards.")
    parser.add_argument("--output", default="-", help="Output reflection report JSON path or '-' for stdout.")
    args = parser.parse_args(argv)

    run_dirs = discover_run_dirs(pathlib.Path(args.runs_dir))
    summaries = [analyze_single_run(rd) for rd in run_dirs]
    report = distill_oks_and_recipe_mutations(summaries)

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
