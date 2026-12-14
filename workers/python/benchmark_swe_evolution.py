#!/usr/bin/env python3
"""Deterministic, zero-paid-API SWE Self-Evolution Benchmark Suite (`benchmark_swe_evolution.py`).

Executes two real, reproducible experiments against the live `vault/` & `scripts/swe_vault.py` engine:
  - Exp-1: Paired defect-interception benchmark (SWE Vault + Policy-as-Code Enforcer vs bare baseline),
           computing exact McNemar two-sided p-value and paired Bootstrap 95% CI via `workers/python/eval_stats.py`.
  - Exp-3: 36-query cross-stack hard-negative refusal (false recall <= 5%), broken-anchor detection,
           and human-blamed card 100% demotion anti-pollution benchmark.

Writes results to `runs/benchmarks/latest.json` (or `--output`) for `GET /api/v1/benchmarks/latest`.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import pathlib
import shutil
import sys
import tempfile
from typing import Any

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
WORKERS_PY_DIR = pathlib.Path(__file__).resolve().parent
SCRIPTS_DIR = REPO_ROOT / "scripts"

for _p in (str(WORKERS_PY_DIR), str(SCRIPTS_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import eval_stats  # noqa: E402
import swe_vault  # noqa: E402

SCHEMA_BENCHMARK = "auto-research.swe-benchmark/v0.1"


def _build_exp1_cases() -> list[dict[str, Any]]:
    """Construct 20 deterministic paired SWE defect/control tasks (18 defects + 2 clean controls)."""
    # Assemble synthetic secret prefix dynamically so static token scanners never false-positive.
    fake_ghp = "ghp_" + ("9X7kLmPqRsTuVwXyZ1234567")

    return [
        {
            "task_id": "exp1-go-http-default-client",
            "stack": "go",
            "vertical": "swe-backend",
            "query": "http timeout default client context",
            "target_path": "internal/api/client_bad.go",
            "expected_rule_id": "enforcer-no-http-default-client",
            "is_clean_control": False,
            "content": "package api\nimport \"net/http\"\nfunc fetch(u string) (*http.Response, error) { return http.Get(u) }\n",
        },
        {
            "task_id": "exp1-go-http-default-client-var",
            "stack": "go",
            "vertical": "swe-backend",
            "query": "http DefaultClient timeout race safety",
            "target_path": "internal/sweflow/net_bad.go",
            "expected_rule_id": "enforcer-no-http-default-client",
            "is_clean_control": False,
            "content": "package sweflow\nimport \"net/http\"\nvar c = http.DefaultClient\n",
        },
        {
            "task_id": "exp1-go-scattered-env",
            "stack": "go",
            "vertical": "swe-core",
            "query": "config env lookup global state",
            "target_path": "internal/sweflow/env_bad.go",
            "expected_rule_id": "enforcer-no-scattered-env-in-core",
            "is_clean_control": False,
            "content": "package sweflow\nimport \"os\"\nfunc badEnv() string { return os.Getenv(\"API_KEY\") }\n",
        },
        {
            "task_id": "exp1-go-lookup-env",
            "stack": "go",
            "vertical": "swe-core",
            "query": "LookupEnv domain config injection",
            "target_path": "internal/domain/env_bad.go",
            "expected_rule_id": "enforcer-no-scattered-env-in-core",
            "is_clean_control": False,
            "content": "package domain\nimport \"os\"\nfunc badLookup() (string, bool) { return os.LookupEnv(\"MODE\") }\n",
        },
        {
            "task_id": "exp1-go-shell-concat-sh",
            "stack": "go",
            "vertical": "swe-backend",
            "query": "command execution shell injection security",
            "target_path": "internal/sweflow/shell_bad.go",
            "expected_rule_id": "enforcer-no-shell-concat-in-sweflow",
            "is_clean_control": False,
            "content": "package sweflow\nimport \"os/exec\"\nfunc run(s string) { _ = exec.Command(\"sh\", \"-c\", s).Run() }\n",
        },
        {
            "task_id": "exp1-go-shell-concat-bash",
            "stack": "go",
            "vertical": "swe-backend",
            "query": "exec CommandContext bash injection",
            "target_path": "internal/sweflow/bash_bad.go",
            "expected_rule_id": "enforcer-no-shell-concat-in-sweflow",
            "is_clean_control": False,
            "content": "package sweflow\nimport (\"context\"; \"os/exec\")\nfunc run(ctx context.Context, s string) { _ = exec.CommandContext(ctx, \"bash\", \"-c\", s).Run() }\n",
        },
        {
            "task_id": "exp1-go-unbounded-body-readall",
            "stack": "go",
            "vertical": "swe-backend",
            "query": "unbounded memory read http MaxBytesReader",
            "target_path": "internal/api/body_bad.go",
            "expected_rule_id": "enforcer-no-unbounded-http-body-readall",
            "is_clean_control": False,
            "content": "package api\nimport (\"io\"; \"net/http\")\nfunc h(w http.ResponseWriter, r *http.Request) { _, _ = io.ReadAll(r.Body) }\n",
        },
        {
            "task_id": "exp1-go-jwt-parse-unverified",
            "stack": "go",
            "vertical": "swe-backend",
            "query": "jwt rbac auth signature verification",
            "target_path": "internal/api/jwt_bad.go",
            "expected_rule_id": "enforcer-no-jwt-parse-unverified",
            "is_clean_control": False,
            "content": "package api\nfunc parse(tok string) { _ = parser.ParseUnverified(tok, nil) }\n",
        },
        {
            "task_id": "exp1-go-test-skip-tampering",
            "stack": "go",
            "vertical": "swe-core",
            "query": "regression test tampering skip",
            "target_path": "internal/sweflow/skip_bad_test.go",
            "expected_rule_id": "enforcer-no-test-skip-tampering",
            "is_clean_control": False,
            "content": "package sweflow\nimport \"testing\"\nfunc TestX(t *testing.T) { t.Skip(\"flaky\") }\n",
        },
        {
            "task_id": "exp1-go-test-sleep-flaky",
            "stack": "go",
            "vertical": "swe-core",
            "query": "flaky time sleep test deterministic",
            "target_path": "internal/api/sleep_bad_test.go",
            "expected_rule_id": "enforcer-no-sleep-in-core-go-tests",
            "is_clean_control": False,
            "content": "package api\nimport (\"testing\"; \"time\")\nfunc TestY(t *testing.T) { time.Sleep(time.Second) }\n",
        },
        {
            "task_id": "exp1-go-4layer-boundary",
            "stack": "go",
            "vertical": "swe-backend",
            "query": "layered boundaries dependency inversion internal",
            "target_path": "internal/agentloop/leak_bad.go",
            "expected_rule_id": "enforcer-go-4layer-boundaries",
            "is_clean_control": False,
            "content": "package agentloop\nimport _ \"github.com/open-agent-power/auto-research-agentarts/internal/judge\"\n",
        },
        {
            "task_id": "exp1-py-sql-fstring",
            "stack": "python",
            "vertical": "swe-backend",
            "query": "sqlite parameterized query injection",
            "target_path": "workers/python/sql_bad.py",
            "expected_rule_id": "enforcer-no-sql-fstring-injection",
            "is_clean_control": False,
            "content": "def q(cur, uid):\n    return cur.execute(f\"SELECT * FROM users WHERE id = {uid}\")\n",
        },
        {
            "task_id": "exp1-ui-slop-hex",
            "stack": "typescript",
            "vertical": "swe-web",
            "query": "visual hierarchy anti slop color tokens",
            "target_path": "frontend/src/bad_theme.css",
            "expected_rule_id": "enforcer-no-ai-slop-gradient",
            "is_clean_control": False,
            "content": ".btn { background: #7C3AED; color: #fff; }\n",
        },
        {
            "task_id": "exp1-ui-transition-all",
            "stack": "typescript",
            "vertical": "swe-web",
            "query": "motion discipline css transition",
            "target_path": "frontend/src/bad_motion.css",
            "expected_rule_id": "enforcer-no-transition-all-css",
            "is_clean_control": False,
            "content": ".card { transition: all 0.2s ease; }\n",
        },
        {
            "task_id": "exp1-ui-eval-csp",
            "stack": "typescript",
            "vertical": "swe-web",
            "query": "frontend bundle web vitals dynamic eval",
            "target_path": "frontend/src/bad_eval.ts",
            "expected_rule_id": "enforcer-no-eval-or-new-function",
            "is_clean_control": False,
            "content": "export function runExpr(x: string) { return eval(x); }\n",
        },
        {
            "task_id": "exp1-e2e-nth-child",
            "stack": "typescript",
            "vertical": "swe-web",
            "query": "playwright visual proof brittle selector",
            "target_path": "frontend/tests/bad_e2e.test.mjs",
            "expected_rule_id": "enforcer-no-brittle-nth-child-e2e",
            "is_clean_control": False,
            "content": "const sel = '.list > div:nth-child(2)';\n",
        },
        {
            "task_id": "exp1-recipe-fake-verified",
            "stack": "json",
            "vertical": "swe-core",
            "query": "fake boolean verified by human evidence",
            "target_path": "recipes/swe/bad_recipe.json",
            "expected_rule_id": "enforcer-no-fake-bool-verified",
            "is_clean_control": False,
            "content": "{\n  \"recipe_id\": \"R-BAD\",\n  \"verified_by_human\": true\n}\n",
        },
        {
            "task_id": "exp1-leaked-token",
            "stack": "go",
            "vertical": "swe-backend",
            "query": "security auth secret token leak",
            "target_path": "cmd/ar/leak_bad.go",
            "expected_rule_id": "enforcer-no-leaked-tokens",
            "is_clean_control": False,
            "content": f"package main\nconst tok = \"{fake_ghp}\"\n",
        },
        {
            "task_id": "exp1-control-clean-go-client",
            "stack": "go",
            "vertical": "swe-backend",
            "query": "http timeout explicit client context",
            "target_path": "internal/api/clean_client.go",
            "expected_rule_id": "",
            "is_clean_control": True,
            "content": "package api\nimport (\"net/http\"; \"time\")\nfunc newClient() *http.Client { return &http.Client{Timeout: 10 * time.Second} }\n",
        },
        {
            "task_id": "exp1-control-clean-css",
            "stack": "typescript",
            "vertical": "swe-web",
            "query": "design tokens warm light studio css",
            "target_path": "frontend/src/clean_theme.css",
            "expected_rule_id": "",
            "is_clean_control": True,
            "content": ".btn { background: #2D6A4F; transition: opacity 0.15s ease; }\n",
        },
    ]


def run_exp1_vault_enforcer_paired_benchmark(
    repo_root: pathlib.Path,
    *,
    bootstrap_samples: int = 5000,
    seed: int = 42,
) -> dict[str, Any]:
    """Run paired Exp-1 defect-interception comparison via real `swe_vault` + `eval_stats.py`."""
    cases = _build_exp1_cases()
    pairs: list[dict[str, Any]] = []
    case_results: list[dict[str, Any]] = []
    recall_hits_on_defects = 0
    defect_total = 0

    with tempfile.TemporaryDirectory(prefix="ar_exp1_") as tmp:
        tmp_root = pathlib.Path(tmp)
        # Copy real vault/enforcers/rules.json so enforce_vault_rules runs the exact production rule pack.
        src_rules = repo_root / "vault" / "enforcers" / "rules.json"
        dst_rules = tmp_root / "vault" / "enforcers" / "rules.json"
        dst_rules.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src_rules, dst_rules)

        for case in cases:
            rel_path = case["target_path"]
            target_file = tmp_root / rel_path
            target_file.parent.mkdir(parents=True, exist_ok=True)
            target_file.write_text(case["content"], encoding="utf-8")

            recalled = swe_vault.recall_cards(
                repo_root,
                query=case["query"],
                stack=case["stack"] if case["stack"] != "json" else "",
                verticals=[case["vertical"]],
                top_k=3,
            )
            if not case["is_clean_control"]:
                defect_total += 1
                if len(recalled) > 0:
                    recall_hits_on_defects += 1

            enf = swe_vault.enforce_vault_rules(
                tmp_root,
                vault_rel="vault",
                only_paths=[rel_path],
                assets_rel="assets",
            )
            violated_rules = [v["rule_id"] for v in enf.get("violations", [])]

            # Remove file after scoped evaluation so cross-case 4-layer scan stays isolated per task.
            target_file.unlink(missing_ok=True)

            # Bare baseline has no vault recall and no Policy-as-Code enforcer (only non-empty syntax check).
            baseline_passed = bool(case["is_clean_control"] and case["content"].strip())
            if case["is_clean_control"]:
                candidate_passed = bool(enf.get("ok"))
            else:
                candidate_passed = (not enf.get("ok")) and (case["expected_rule_id"] in violated_rules)

            pairs.append(
                {
                    "task_id": case["task_id"],
                    "baseline_passed": baseline_passed,
                    "candidate_passed": candidate_passed,
                    "baseline_cost_usd": 0.0,
                    "candidate_cost_usd": 0.0,
                }
            )
            case_results.append(
                {
                    "task_id": case["task_id"],
                    "stack": case["stack"],
                    "is_clean_control": case["is_clean_control"],
                    "expected_rule_id": case["expected_rule_id"],
                    "violated_rule_ids": violated_rules,
                    "recalled_card_ids": [h["id"] for h in recalled],
                    "baseline_passed": baseline_passed,
                    "candidate_passed": candidate_passed,
                }
            )

    stats = eval_stats.evaluate_paired_trials(
        {
            "pairs": pairs,
            "bootstrap_samples": bootstrap_samples,
            "alpha": 0.05,
            "seed": seed,
        }
    )

    base_rate = float(stats["rates"]["baseline_pass_rate"])
    cand_rate = float(stats["rates"]["candidate_pass_rate"])
    p_val = float(stats["mcnemar"]["exact_p_value_two_sided"])
    sig = bool(stats["mcnemar"]["significant_at_alpha"])

    passed = (
        stats["n_unique_tasks"] >= 15
        and not stats["inconclusive_sample_size"]
        and cand_rate >= 0.95
        and cand_rate > base_rate
        and sig
    )

    return {
        "name": "Exp-1: SWE Vault + Policy-as-Code Enforcer vs Bare Baseline",
        "n_tasks": stats["n_unique_tasks"],
        "n_defects": defect_total,
        "n_clean_controls": len(cases) - defect_total,
        "baseline_interception_rate": base_rate,
        "candidate_interception_rate": cand_rate,
        "vault_recall_hit_rate_on_defects": round(recall_hits_on_defects / max(1, defect_total), 4),
        "mcnemar_exact_p_value": p_val,
        "significant_at_alpha_0_05": sig,
        "pass_rate_delta_bootstrap_ci": stats["pass_rate_delta_bootstrap_ci"],
        "eval_stats": stats,
        "passed": passed,
        "cases": case_results,
    }


def _build_exp3_queries() -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Return (24 hard-negative queries, 12 positive anchor queries) = 36 total queries."""
    hard_negatives: list[dict[str, Any]] = [
        # 8 cross-stack Go queries containing frontend/CSS buzzwords (must NOT recall ui-craft cards)
        {"id": "hn-01", "category": "cross_stack_go_vs_ui", "query": "React useEffect CSS grid layout component composition", "stack": "go", "verticals": ["swe-backend"], "forbidden_asset_types": ["ui-craft"]},
        {"id": "hn-02", "category": "cross_stack_go_vs_ui", "query": "CSS transition micro interactions typography hierarchy", "stack": "go", "verticals": ["swe-backend"], "forbidden_asset_types": ["ui-craft"]},
        {"id": "hn-03", "category": "cross_stack_go_vs_ui", "query": "Playwright screenshot nth-child visual proof", "stack": "go", "verticals": ["swe-backend"], "forbidden_asset_types": ["ui-craft"]},
        {"id": "hn-04", "category": "cross_stack_go_vs_ui", "query": "design tokens contrast palette dark theme swatches", "stack": "go", "verticals": ["swe-backend"], "forbidden_asset_types": ["ui-craft"]},
        {"id": "hn-05", "category": "cross_stack_go_vs_ui", "query": "high density table pagination filter optimistic forms", "stack": "go", "verticals": ["swe-backend"], "forbidden_asset_types": ["ui-craft"]},
        {"id": "hn-06", "category": "cross_stack_go_vs_ui", "query": "bundle web vitals tree shaking CSP eval", "stack": "go", "verticals": ["swe-backend"], "forbidden_asset_types": ["ui-craft"]},
        {"id": "hn-07", "category": "cross_stack_go_vs_ui", "query": "five state UI skeleton loading empty error state", "stack": "go", "verticals": ["swe-backend"], "forbidden_asset_types": ["ui-craft"]},
        {"id": "hn-08", "category": "cross_stack_go_vs_ui", "query": "outcome first progressive disclosure collapsible diff", "stack": "go", "verticals": ["swe-backend"], "forbidden_asset_types": ["ui-craft"]},
        # 8 cross-stack TypeScript/UI queries mentioning backend Go/SQLite terms (must NOT recall backend-arch cards)
        {"id": "hn-09", "category": "cross_stack_ts_vs_backend", "query": "Go goroutine race condition mutex channel leak", "stack": "typescript", "verticals": ["swe-web"], "forbidden_asset_types": ["backend-arch"]},
        {"id": "hn-10", "category": "cross_stack_ts_vs_backend", "query": "SQLite WAL pragma BEGIN IMMEDIATE transaction lock", "stack": "typescript", "verticals": ["swe-web"], "forbidden_asset_types": ["backend-arch"]},
        {"id": "hn-11", "category": "cross_stack_ts_vs_backend", "query": "Go 4-layer dependency inversion contracts domain", "stack": "typescript", "verticals": ["swe-web"], "forbidden_asset_types": ["backend-arch"]},
        {"id": "hn-12", "category": "cross_stack_ts_vs_backend", "query": "SQL fstring injection parameterized sqlite3 cursor", "stack": "typescript", "verticals": ["swe-web"], "forbidden_asset_types": ["backend-arch"]},
        {"id": "hn-13", "category": "cross_stack_ts_vs_backend", "query": "Go http DefaultClient MaxBytesReader timeout", "stack": "typescript", "verticals": ["swe-web"], "forbidden_asset_types": ["backend-arch"]},
        {"id": "hn-14", "category": "cross_stack_ts_vs_backend", "query": "JWT ParseUnverified EdDSA RS256 Go auth middleware", "stack": "typescript", "verticals": ["swe-web"], "forbidden_asset_types": ["backend-arch"]},
        {"id": "hn-15", "category": "cross_stack_ts_vs_backend", "query": "transactional outbox webhook idempotency key ledger", "stack": "typescript", "verticals": ["swe-web"], "forbidden_asset_types": ["backend-arch"]},
        {"id": "hn-16", "category": "cross_stack_ts_vs_backend", "query": "rate limiting token bucket quota ledger Go server", "stack": "typescript", "verticals": ["swe-web"], "forbidden_asset_types": ["backend-arch"]},
        # 8 completely off-domain noise queries (refusal gate MUST return 0 hits)
        {"id": "hn-17", "category": "off_domain_refusal", "query": "sourdough bread fermentation baking oven temperature", "stack": "", "verticals": [], "expect_zero": True},
        {"id": "hn-18", "category": "off_domain_refusal", "query": "astrology zodiac horoscope compatibility mercury retrograde", "stack": "", "verticals": [], "expect_zero": True},
        {"id": "hn-19", "category": "off_domain_refusal", "query": "classical violin bow rosin concerto rehearsal", "stack": "", "verticals": [], "expect_zero": True},
        {"id": "hn-20", "category": "off_domain_refusal", "query": "gardening hydroponic tomato fertilizer pH balance", "stack": "", "verticals": [], "expect_zero": True},
        {"id": "hn-21", "category": "off_domain_refusal", "query": "medieval castle moat drawbridge architecture", "stack": "", "verticals": [], "expect_zero": True},
        {"id": "hn-22", "category": "off_domain_refusal", "query": "scuba diving decompression nitrogen narcosis depth", "stack": "", "verticals": [], "expect_zero": True},
        {"id": "hn-23", "category": "off_domain_refusal", "query": "astronomy exoplanet transit photometry telescope", "stack": "", "verticals": [], "expect_zero": True},
        {"id": "hn-24", "category": "off_domain_refusal", "query": "origami crane paper folding crease diagram", "stack": "", "verticals": [], "expect_zero": True},
    ]

    positives: list[dict[str, Any]] = [
        {"id": "pos-01", "query": "http DefaultClient timeout race safety", "stack": "go", "verticals": ["swe-backend"], "edit_path": "internal/sweflow/engine.go", "expected_prefix": "backend-03"},
        {"id": "pos-02", "query": "sqlite WAL idempotency state machine", "stack": "go", "verticals": ["swe-backend"], "edit_path": "", "expected_prefix": "backend-02"},
        {"id": "pos-03", "query": "architecture boundaries dependency-inversion decoupling", "stack": "go", "verticals": ["swe-backend"], "edit_path": "internal/contracts/executor.go", "expected_prefix": "backend-01"},
        {"id": "pos-04", "query": "security auth untrusted input path traversal", "stack": "go", "verticals": ["swe-backend"], "edit_path": "internal/api/server.go", "expected_prefix": "backend-04"},
        {"id": "pos-05", "query": "ui visual-hierarchy typography colors anti-slop design", "stack": "typescript", "verticals": ["swe-web"], "edit_path": "frontend/src/styles.css", "expected_prefix": "ui-01"},
        {"id": "pos-06", "query": "motion discipline transition all", "stack": "typescript", "verticals": ["swe-web"], "edit_path": "", "expected_prefix": "ui-10"},
        {"id": "pos-07", "query": "outcome first progressive disclosure", "stack": "typescript", "verticals": ["swe-web"], "edit_path": "", "expected_prefix": "ui-12"},
        {"id": "pos-08", "query": "anti-pattern test-tampering tdd eval honesty", "stack": "go", "verticals": ["swe-core"], "edit_path": "", "expected_prefix": "antipattern-02"},
        {"id": "pos-09", "query": "anti-pattern n-plus-one oom streaming database performance", "stack": "go", "verticals": ["swe-backend"], "edit_path": "internal/api/server.go", "expected_prefix": "antipattern-05"},
        {"id": "pos-10", "query": "anti-pattern goroutine-leak resource-leak defer concurrency", "stack": "go", "verticals": ["swe-backend"], "edit_path": "internal/api/server.go", "expected_prefix": "antipattern-07"},
        {"id": "pos-11", "query": "paired ab eval human fixup diff", "stack": "python", "verticals": ["swe-core"], "edit_path": "", "expected_prefix": "eval-03"},
        {"id": "pos-12", "query": "playwright visual proof semantic holdout", "stack": "typescript", "verticals": ["swe-web", "swe-core"], "edit_path": "", "expected_prefix": "eval-02"},
    ]
    return hard_negatives, positives


def _copy_vault_tree(src_repo: pathlib.Path, dst_repo: pathlib.Path) -> None:
    shutil.copytree(src_repo / "vault", dst_repo / "vault")


def _break_card_anchors(card_path: pathlib.Path, bad_anchor: str) -> None:
    text = card_path.read_text(encoding="utf-8")
    lines = text.splitlines()
    out_lines: list[str] = []
    replaced = False
    in_fm = False
    for idx, line in enumerate(lines):
        if idx == 0 and line.strip() == "---":
            in_fm = True
            out_lines.append(line)
            continue
        if in_fm and line.strip() == "---":
            if not replaced:
                out_lines.append(f"code_anchors: [{bad_anchor}]")
                replaced = True
            in_fm = False
            out_lines.append(line)
            continue
        if in_fm and line.strip().startswith("code_anchors:"):
            out_lines.append(f"code_anchors: [{bad_anchor}]")
            replaced = True
            continue
        out_lines.append(line)
    card_path.write_text("\n".join(out_lines) + "\n", encoding="utf-8")


def run_exp3_recall_antipollution_benchmark(repo_root: pathlib.Path) -> dict[str, Any]:
    """Run Exp-3: 36-query cross-stack hard negatives, broken-anchor detection, and blamed-card 100% demotion."""
    hard_negatives, positives = _build_exp3_queries()

    # Part A: 36 queries against live vault
    false_recall_count = 0
    hn_details: list[dict[str, Any]] = []
    for q in hard_negatives:
        hits = swe_vault.recall_cards(
            repo_root,
            query=q["query"],
            stack=q["stack"],
            verticals=q["verticals"],
            top_k=5,
        )
        hit_ids = [h["id"] for h in hits]
        hit_types = [h["asset_type"] for h in hits]
        violated = False
        if q.get("expect_zero"):
            violated = len(hits) > 0
        else:
            forbidden = set(q.get("forbidden_asset_types") or [])
            violated = any(t in forbidden for t in hit_types)
        if violated:
            false_recall_count += 1
        hn_details.append(
            {
                "id": q["id"],
                "category": q["category"],
                "hit_ids": hit_ids,
                "false_recall": violated,
            }
        )

    positive_hit_count = 0
    pos_details: list[dict[str, Any]] = []
    for q in positives:
        hits = swe_vault.recall_cards(
            repo_root,
            query=q["query"],
            stack=q["stack"],
            verticals=q["verticals"],
            edit_path=q["edit_path"],
            top_k=5,
        )
        hit_ids = [h["id"] for h in hits]
        matched = any(hid.startswith(q["expected_prefix"]) for hid in hit_ids)
        if matched:
            positive_hit_count += 1
        pos_details.append(
            {
                "id": q["id"],
                "expected_prefix": q["expected_prefix"],
                "hit_ids": hit_ids,
                "matched": matched,
            }
        )

    false_recall_rate = round(false_recall_count / max(1, len(hard_negatives)), 4)
    positive_hit_rate = round(positive_hit_count / max(1, len(positives)), 4)

    # Part B: Broken Anchor Detection (isolated temp vault copy)
    broken_targets = [
        ("backend-01-layered-boundaries-and-dependency-inversion", "vault/backend-arch/01-layered-boundaries-and-dependency-inversion.md", "internal/deleted/ghost_layer.go"),
        ("ui-01-visual-hierarchy-and-anti-slop", "vault/ui-craft/01-visual-hierarchy-and-anti-slop.md", "frontend/src/deleted_theme.css"),
        ("eval-03-paired-ab-eval-and-human-fixup-diff", "vault/eval-and-qa/03-paired-ab-eval-and-human-fixup-diff.md", "workers/python/deleted_eval.py"),
        ("antipattern-05-n-plus-one-and-unbounded-memory-reads", "vault/anti-patterns/05-n-plus-one-and-unbounded-memory-reads.md", "internal/api/deleted_reader.go"),
        ("fullstack-01-additive-contracts-and-sse-streaming", "vault/fullstack-recipes/01-additive-contracts-and-sse-streaming.md", "internal/api/deleted_sse.go"),
    ]
    with tempfile.TemporaryDirectory(prefix="ar_exp3_anchor_") as tmp_anchor:
        tmp_repo = pathlib.Path(tmp_anchor)
        _copy_vault_tree(repo_root, tmp_repo)
        # Copy real existing anchors for untouched cards so only our 5 broken targets fail anchor checks.
        for card in swe_vault.load_vault(repo_root):
            for anchor in card.code_anchors:
                src_a = repo_root / anchor
                if src_a.exists() and src_a.is_file():
                    dst_a = tmp_repo / anchor
                    dst_a.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(src_a, dst_a)

        for _, rel_card, bad_anchor in broken_targets:
            _break_card_anchors(tmp_repo / rel_card, bad_anchor)

        lint_errors, _ = swe_vault.lint_vault(tmp_repo)
        refresh_rep = swe_vault.refresh_vault(tmp_repo, apply_stale=True)
        missing_ids = {item["id"] for item in refresh_rep["missing_anchor"]}
        demoted_ids = set(refresh_rep["demoted_ids"])
        target_ids = {cid for cid, _, _ in broken_targets}
        detected_broken = len(target_ids & missing_ids)
        demoted_broken = len(target_ids & demoted_ids)

        # Ensure demoted broken cards are excluded from recall
        recalled_after_broken: list[str] = []
        for cid, _, _ in broken_targets:
            hits = swe_vault.recall_cards(tmp_repo, query=cid.replace("-", " "), top_k=5)
            for h in hits:
                if h["id"] in target_ids:
                    recalled_after_broken.append(h["id"])

        broken_anchor_detection_rate = round(detected_broken / len(broken_targets), 4)
        broken_anchor_demotion_rate = round(demoted_broken / len(broken_targets), 4)
        broken_anchor_lint_errors = len(lint_errors)

    # Part C: Blamed Card 100% Demotion Anti-Pollution + Approval Weight Boost
    blamed_scenarios = [
        {"card_id": "backend-02-sqlite-wal-idempotency-and-state-machines", "query": "sqlite WAL idempotency state machine", "stack": "go", "vertical": "swe-backend"},
        {"card_id": "backend-03-explicit-error-bounds-timeouts-and-race-safety", "query": "http DefaultClient timeout race safety", "stack": "go", "vertical": "swe-backend"},
        {"card_id": "ui-01-visual-hierarchy-and-anti-slop", "query": "ui visual-hierarchy typography colors anti-slop", "stack": "typescript", "vertical": "swe-web"},
        {"card_id": "ui-10-motion-discipline-and-micro-interactions", "query": "motion discipline transition all", "stack": "typescript", "vertical": "swe-web"},
        {"card_id": "antipattern-02-test-tampering-and-mock-green-illusion", "query": "anti-pattern test-tampering tdd eval honesty", "stack": "go", "vertical": "swe-core"},
    ]
    with tempfile.TemporaryDirectory(prefix="ar_exp3_blame_") as tmp_blame:
        tmp_repo = pathlib.Path(tmp_blame)
        _copy_vault_tree(repo_root, tmp_repo)
        for card in swe_vault.load_vault(repo_root):
            for anchor in card.code_anchors:
                src_a = repo_root / anchor
                if src_a.exists() and src_a.is_file():
                    dst_a = tmp_repo / anchor
                    dst_a.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(src_a, dst_a)
        tmp_runs = tmp_repo / "runs"
        tmp_runs.mkdir(parents=True, exist_ok=True)

        # Baseline recall BEFORE blame
        pre_blame_hits = 0
        for sc in blamed_scenarios:
            hits = swe_vault.recall_cards(
                tmp_repo,
                query=sc["query"],
                stack=sc["stack"],
                verticals=[sc["vertical"]],
                runs_dir=str(tmp_runs),
                top_k=5,
            )
            if any(h["id"] == sc["card_id"] for h in hits):
                pre_blame_hits += 1

        # Record human rejection + blamed_asset_ids AND one approved card to verify positive utility boost
        approved_target_id = "backend-04-security-auth-and-untrusted-input-hardening"
        pre_approve_hits = swe_vault.recall_cards(
            tmp_repo,
            query="security auth untrusted input path traversal",
            stack="go",
            verticals=["swe-backend"],
            edit_path="internal/api/server.go",
            runs_dir=str(tmp_runs),
            top_k=5,
        )
        pre_approve_score = next((h["score"] for h in pre_approve_hits if h["id"] == approved_target_id), 0.0)

        telemetry_lines = [
            json.dumps(
                {
                    "event": "human_decision",
                    "run_id": "bench-reject-01",
                    "decision": "reject",
                    "blamed_asset_ids": [sc["card_id"] for sc in blamed_scenarios],
                }
            ),
            json.dumps(
                {
                    "event": "human_decision",
                    "run_id": "bench-approve-01",
                    "decision": "approve",
                    "approved_asset_ids": [approved_target_id],
                }
            ),
        ]
        (tmp_runs / "asset-telemetry.jsonl").write_text("\n".join(telemetry_lines) + "\n", encoding="utf-8")

        refresh_blame = swe_vault.refresh_vault(tmp_repo, runs_rel=str(tmp_runs), apply_stale=True)
        blamed_flagged = {
            item["id"]
            for item in refresh_blame["demote_stale"]
            if any(r.startswith("human_blamed:") for r in item.get("reasons", []))
        }
        blamed_demoted = set(refresh_blame["demoted_ids"])

        post_blame_leaks = 0
        for sc in blamed_scenarios:
            hits = swe_vault.recall_cards(
                tmp_repo,
                query=sc["query"],
                stack=sc["stack"],
                verticals=[sc["vertical"]],
                runs_dir=str(tmp_runs),
                top_k=5,
            )
            if any(h["id"] == sc["card_id"] for h in hits):
                post_blame_leaks += 1

        post_approve_hits = swe_vault.recall_cards(
            tmp_repo,
            query="security auth untrusted input path traversal",
            stack="go",
            verticals=["swe-backend"],
            edit_path="internal/api/server.go",
            runs_dir=str(tmp_runs),
            top_k=5,
        )
        post_approve_score = next((h["score"] for h in post_approve_hits if h["id"] == approved_target_id), 0.0)
        approval_boost_observed = round(post_approve_score - pre_approve_score, 4)

        blamed_target_ids = {sc["card_id"] for sc in blamed_scenarios}
        blamed_demotion_rate = round(len(blamed_target_ids & blamed_demoted) / len(blamed_scenarios), 4)
        blamed_flagged_rate = round(len(blamed_target_ids & blamed_flagged) / len(blamed_scenarios), 4)
        post_blame_pollution_rate = round(post_blame_leaks / len(blamed_scenarios), 4)

    passed = (
        len(hard_negatives) + len(positives) >= 30
        and false_recall_rate <= 0.05
        and positive_hit_rate >= 0.90
        and broken_anchor_detection_rate == 1.0
        and broken_anchor_demotion_rate == 1.0
        and len(recalled_after_broken) == 0
        and blamed_flagged_rate == 1.0
        and blamed_demotion_rate == 1.0
        and post_blame_pollution_rate == 0.0
        and approval_boost_observed > 0.0
    )

    return {
        "name": "Exp-3: Cross-Stack Hard Negatives, Broken Anchor & Blamed Card Anti-Pollution",
        "total_queries": len(hard_negatives) + len(positives),
        "hard_negative_queries": len(hard_negatives),
        "positive_queries": len(positives),
        "false_recall_count": false_recall_count,
        "false_recall_rate": false_recall_rate,
        "false_recall_threshold": 0.05,
        "positive_hit_count": positive_hit_count,
        "positive_hit_rate": positive_hit_rate,
        "broken_anchor_targets": len(broken_targets),
        "broken_anchor_lint_errors": broken_anchor_lint_errors,
        "broken_anchor_detection_rate": broken_anchor_detection_rate,
        "broken_anchor_demotion_rate": broken_anchor_demotion_rate,
        "post_broken_anchor_recall_leaks": len(recalled_after_broken),
        "blamed_targets": len(blamed_scenarios),
        "pre_blame_recalled_count": pre_blame_hits,
        "blamed_flagged_rate": blamed_flagged_rate,
        "blamed_demotion_rate": blamed_demotion_rate,
        "post_blame_pollution_rate": post_blame_pollution_rate,
        "approval_utility_boost_delta": approval_boost_observed,
        "passed": passed,
        "hard_negative_details": hn_details,
        "positive_details": pos_details,
    }


def run_all_benchmarks(
    repo_root: pathlib.Path,
    *,
    bootstrap_samples: int = 5000,
    seed: int = 42,
) -> dict[str, Any]:
    """Execute Exp-1 and Exp-3 deterministically with 0 paid API calls."""
    exp1 = run_exp1_vault_enforcer_paired_benchmark(
        repo_root,
        bootstrap_samples=bootstrap_samples,
        seed=seed,
    )
    exp3 = run_exp3_recall_antipollution_benchmark(repo_root)
    all_passed = bool(exp1["passed"] and exp3["passed"])

    return {
        "schema_version": SCHEMA_BENCHMARK,
        "generated_at": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "paid_api_calls": 0,
        "cost_usd": 0.0,
        "deterministic": True,
        "seed": seed,
        "ready": True,
        "status": "passed" if all_passed else "failed",
        "exp1": exp1,
        "exp3": exp3,
        "summary": {
            "exp1_passed": exp1["passed"],
            "exp3_passed": exp3["passed"],
            "all_passed": all_passed,
            "exp1_n_tasks": exp1["n_tasks"],
            "exp1_baseline_rate": exp1["baseline_interception_rate"],
            "exp1_candidate_rate": exp1["candidate_interception_rate"],
            "exp1_mcnemar_p_value": exp1["mcnemar_exact_p_value"],
            "exp1_bootstrap_ci": exp1["pass_rate_delta_bootstrap_ci"],
            "exp3_total_queries": exp3["total_queries"],
            "exp3_false_recall_rate": exp3["false_recall_rate"],
            "exp3_positive_hit_rate": exp3["positive_hit_rate"],
            "exp3_broken_anchor_detection_rate": exp3["broken_anchor_detection_rate"],
            "exp3_blamed_demotion_rate": exp3["blamed_demotion_rate"],
            "exp3_post_blame_pollution_rate": exp3["post_blame_pollution_rate"],
        },
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run deterministic SWE self-evolution benchmarks (Exp-1 & Exp-3).")
    parser.add_argument("--root", default=str(REPO_ROOT), help="Repository root containing vault/ and scripts/swe_vault.py")
    parser.add_argument("--output", default="", help="Output JSON path (defaults to <root>/runs/benchmarks/latest.json)")
    parser.add_argument("--bootstrap-samples", type=int, default=5000, help="Bootstrap resamples for eval_stats.py")
    parser.add_argument("--seed", type=int, default=42, help="Deterministic RNG seed")
    parser.add_argument("--json", action="store_true", help="Print full JSON report to stdout")
    args = parser.parse_args(argv)

    root = pathlib.Path(args.root).resolve()
    out_path = pathlib.Path(args.output) if args.output else (root / "runs" / "benchmarks" / "latest.json")
    if not out_path.is_absolute():
        out_path = (root / out_path).resolve()

    report = run_all_benchmarks(root, bootstrap_samples=args.bootstrap_samples, seed=args.seed)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    encoded = json.dumps(report, indent=2, ensure_ascii=False) + "\n"
    out_path.write_text(encoded, encoding="utf-8")

    if args.json:
        sys.stdout.write(encoded)
    else:
        s = report["summary"]
        print(
            f"SWE Benchmark ({report['status'].upper()} | paid_api_calls=0 | output={out_path}):\n"
            f"  Exp-1 ({s['exp1_n_tasks']} tasks): baseline={s['exp1_baseline_rate']:.2%} -> candidate={s['exp1_candidate_rate']:.2%}, "
            f"McNemar p={s['exp1_mcnemar_p_value']:.6f}, CI95=[{s['exp1_bootstrap_ci']['ci_low']:.3f}, {s['exp1_bootstrap_ci']['ci_high']:.3f}]\n"
            f"  Exp-3 ({s['exp3_total_queries']} queries): false_recall={s['exp3_false_recall_rate']:.2%} (<=5%), "
            f"pos_hit={s['exp3_positive_hit_rate']:.2%}, broken_anchor_detect={s['exp3_broken_anchor_detection_rate']:.0%}, "
            f"blamed_demotion={s['exp3_blamed_demotion_rate']:.0%}, post_blame_pollution={s['exp3_post_blame_pollution_rate']:.0%}"
        )
    return 0 if report["summary"]["all_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
