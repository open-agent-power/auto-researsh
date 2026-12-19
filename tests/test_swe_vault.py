import datetime as dt
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "scripts"))

import swe_vault  # noqa: E402


class TestSWEVault(unittest.TestCase):
    def test_real_repo_vault_lints_cleanly(self) -> None:
        errors, _ = swe_vault.lint_vault(REPO_ROOT)
        self.assertEqual(errors, [], f"unexpected vault lint errors: {errors}")
        cards = swe_vault.load_vault(REPO_ROOT)
        self.assertGreaterEqual(len(cards), 65)

    def test_recall_path_anchor_and_antipattern_boost(self) -> None:
        hits = swe_vault.recall_cards(
            REPO_ROOT,
            query="Docker 沙盒 静默降级",
            stack="go",
            edit_path="internal/sandbox/docker.go",
            top_k=5,
        )
        self.assertTrue(hits, "expected anchored hits for internal/sandbox/docker.go")
        ids = [h["id"] for h in hits]
        self.assertEqual(ids[0], "antipattern-01-fake-ai-theater-and-silent-downgrade")
        self.assertTrue(hits[0]["explain"]["anti_pattern_boost"])
        self.assertIn("internal/sandbox/docker.go", hits[0]["explain"]["anchor_hits"])

    def test_recall_stack_isolation_and_refusal_floor(self) -> None:
        # Querying for CSS typography with stack=go must NOT inject web UI cards
        ui_hits = swe_vault.recall_cards(
            REPO_ROOT,
            query="紫青霓虹 排版 留白 骨架屏",
            stack="go",
            top_k=5,
        )
        for h in ui_hits:
            self.assertIn("go", h["applies_to"])
            self.assertNotEqual(h["asset_type"], "ui-craft")

        # Nonsense query must trigger refusal gate (0 cards injected)
        none_hits = swe_vault.recall_cards(
            REPO_ROOT,
            query="量子纠缠火星种植土豆配方",
            top_k=5,
        )
        self.assertEqual(none_hits, [])

    def test_missing_code_anchor_fails_lint_and_sync_oks_works_in_temp_repo(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "src").mkdir()
            (root / "src" / "app.py").write_text("print('ok')\n", encoding="utf-8")
            (root / "vault" / "anti-patterns").mkdir(parents=True)

            bad_card = root / "vault" / "anti-patterns" / "broken.md"
            bad_card.write_text(
                """---
id: ap-broken-anchor
title: 损坏锚点测试卡
asset_type: anti-pattern
vertical: swe-core
status: verified
applies_to: [python]
when_not_to_use: 无
tags: [test, anchor]
code_anchors: [src/deleted_file.py]
last_verified_commit: deadbeef
provenance: unit-test
references: [https://owasp.org/]
verified_runs: 1
updated: 2026-12-13
---

测试损坏锚点会被 lint 拦住。
""",
                encoding="utf-8",
            )
            errs, _ = swe_vault.lint_vault(root)
            self.assertTrue(any("STALE_ANCHOR" in e for e in errs), f"expected STALE_ANCHOR error, got {errs}")

            # Fix anchor and verify lint passes + sync-oks writes valid draft JSON
            bad_card.write_text(bad_card.read_text(encoding="utf-8").replace("src/deleted_file.py", "src/app.py"), encoding="utf-8")
            errs2, _ = swe_vault.lint_vault(root)
            self.assertEqual(errs2, [])

            changed, _ = swe_vault.sync_oks_drafts(root, kb_rel="kb/oks", check_only=False)
            self.assertEqual(len(changed), 1)
            draft_file = root / changed[0]
            payload = json.loads(draft_file.read_text(encoding="utf-8"))
            self.assertEqual(payload["schema_version"], "auto-research.oks-candidate/v0.4")
            self.assertIsNone(payload["reviewer_signoff"])

            # Second check-only run must report zero drift
            drift, _ = swe_vault.sync_oks_drafts(root, kb_rel="kb/oks", check_only=True)
            self.assertEqual(drift, [])

    def test_real_repo_policy_enforcer_passes_and_catches_real_violations(self) -> None:
        rep = swe_vault.enforce_vault_rules(REPO_ROOT)
        self.assertTrue(rep["ok"], f"expected clean repo enforcement, got violations: {rep['violations']}")
        self.assertGreaterEqual(rep["rules_evaluated"], 35)

        # Synthetic repo with 4 distinct violations must all be caught mechanically
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "vault" / "enforcers").mkdir(parents=True)
            rules_src = (REPO_ROOT / "vault" / "enforcers" / "rules.json").read_text(encoding="utf-8")
            (root / "vault" / "enforcers" / "rules.json").write_text(rules_src, encoding="utf-8")

            (root / "internal" / "domain").mkdir(parents=True)
            (root / "internal" / "domain" / "bad.go").write_text(
                'package domain\nimport (\n  "os"\n  "github.com/open-agent-power/auto-research-agentarts/internal/judge"\n)\nvar _ = judge.ErrInvalid\nfunc x(){ _ = os.Getenv("X") }\n',
                encoding="utf-8",
            )
            (root / "frontend" / "src").mkdir(parents=True)
            (root / "frontend" / "src" / "slop.css").write_text(".hero { color: #7C3AED; }\n", encoding="utf-8")
            (root / "internal" / "api").mkdir(parents=True)
            (root / "internal" / "api" / "bad_test.go").write_text("package api\nfunc TestX(t *testing.T){ t.Skip(\"lazy\") }\n", encoding="utf-8")

            bad_rep = swe_vault.enforce_vault_rules(root)
            self.assertFalse(bad_rep["ok"])
            hit_rules = {v["rule_id"] for v in bad_rep["violations"]}
            self.assertIn("enforcer-go-4layer-boundaries", hit_rules)
            self.assertIn("enforcer-no-scattered-env-in-core", hit_rules)
            self.assertIn("enforcer-no-ai-slop-gradient", hit_rules)
            self.assertIn("enforcer-no-test-skip-tampering", hit_rules)

    def test_validate_assets_passes_real_repo_and_catches_broken_sql_and_missing_owned_tables(self) -> None:
        rep = swe_vault.validate_assets(REPO_ROOT)
        self.assertTrue(rep["ok"], f"expected real repo assets valid, got errors: {rep['errors']}")
        self.assertGreaterEqual(rep["ui_presets_checked"], 6)
        self.assertGreaterEqual(rep["business_modules_checked"], 8)
        self.assertGreaterEqual(rep["sql_tables_verified"], 38)
        self.assertGreaterEqual(rep["scaffolds_verified"], 16)

        # Copy assets into a temp dir and inject broken SQL + missing owned_table + bad CSS + broken scaffold
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            shutil.copytree(REPO_ROOT / "assets", root / "assets")
            # Create dummy anchored files for modules so only injected errors trigger
            for rel_anchor in (
                "internal/sweflow/engine.go",
                "internal/sweflow/modules.go",
                "internal/sweflow/evolve.go",
                "internal/store/sqlite.go",
                "internal/api/server.go",
                "internal/scheduler/scheduler.go",
                "scripts/swe_vault.py",
                "internal/oks/oks.go",
                "vault/backend-arch/09-file-upload-streaming-and-content-safety.md",
            ):
                p = root / rel_anchor
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text("package stub\n", encoding="utf-8")

            # 1) Break SQL syntax in module 01
            m1_sql = root / "assets" / "business-modules" / "01-iam-workspace" / "schema.sql"
            m1_sql.write_text("CREATE TABL broken_syntax (id TEXT;\n", encoding="utf-8")

            # 2) Drop a declared owned_table from module 02 schema.sql
            m2_sql = root / "assets" / "business-modules" / "02-billing-quota-ledger" / "schema.sql"
            m2_sql.write_text("CREATE TABLE IF NOT EXISTS billing_plans (plan_id TEXT PRIMARY KEY);\n", encoding="utf-8")

            # 3) Inject forbidden transition: all in preset 01 CSS
            p1_css = root / "assets" / "ui-references" / "01-botanical-mist-workbench" / "blocks" / "proof-workbench-card.css"
            p1_css.write_text(p1_css.read_text(encoding="utf-8") + "\n.bad { transition: all 200ms; }\n", encoding="utf-8")

            # 4) Inject forbidden http.DefaultClient + os.Getenv in module 06 Go scaffold
            m6_go = root / "assets" / "business-modules" / "06-file-media-storage-and-upload" / "scaffolds" / "media_upload.go"
            m6_go.write_text("package media\nimport (\n\"net/http\"\n\"os\"\n)\nvar c = http.DefaultClient\nvar s = os.Getenv(\"X\")\n", encoding="utf-8")

            bad = swe_vault.validate_assets(root)
            self.assertFalse(bad["ok"])
            joined = "\n".join(bad["errors"])
            self.assertIn("SQLite execution error", joined)
            self.assertIn("declared owned_table `billing_reservations` was not created", joined)
            self.assertIn("forbidden `transition: all`", joined)
            self.assertIn("forbidden `http.DefaultClient`", joined)
            self.assertIn("forbidden `os.Getenv`", joined)

    def test_enforce_merges_business_module_enforcers(self) -> None:
        rep = swe_vault.enforce_vault_rules(REPO_ROOT)
        self.assertTrue(rep["ok"], f"unexpected repo enforcement violations: {rep['violations']}")
        self.assertGreaterEqual(rep["rules_evaluated"], 35)

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            shutil.copytree(REPO_ROOT / "assets" / "business-modules", root / "assets" / "business-modules")
            # Inject float money column in billing schema & JWT none alg in Go
            bad_sql = root / "assets" / "business-modules" / "02-billing-quota-ledger" / "bad_migration.sql"
            bad_sql.write_text("CREATE TABLE t (amount_micro_usd REAL NOT NULL);\n", encoding="utf-8")
            (root / "internal" / "auth").mkdir(parents=True)
            (root / "internal" / "auth" / "jwt.go").write_text(
                "package auth\nvar m = jwt.SigningMethodNone\n", encoding="utf-8"
            )
            (root / "internal" / "wf").mkdir(parents=True)
            (root / "internal" / "wf" / "bypass.go").write_text(
                "package wf\nvar SkipHumanApproval = true\n", encoding="utf-8"
            )

            bad_rep = swe_vault.enforce_vault_rules(root)
            self.assertFalse(bad_rep["ok"])
            hit_rules = {v["rule_id"] for v in bad_rep["violations"]}
            self.assertIn("bm-billing-no-float-money-sql", hit_rules)
            self.assertIn("bm-iam-no-jwt-none-alg", hit_rules)
            self.assertIn("bm-wf-no-bypass-approval-flag", hit_rules)

    def test_recall_signal_mode_progressive_l0_l2_ttl_and_telemetry(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "vault" / "anti-patterns").mkdir(parents=True)
            (root / "vault" / "ui-craft").mkdir(parents=True)

            # High-scoring fresh anti-pattern card
            (root / "vault" / "anti-patterns" / "ap1.md").write_text(
                """---
id: ap-timeout-retry
title: Timeout Retry Guard
asset_type: anti-pattern
vertical: swe-core
status: verified
applies_to: [go]
when_not_to_use: never
tags: [timeout, retry, error]
code_anchors: []
last_verified_commit: ""
provenance: test
references: [https://owasp.org/]
verified_runs: 2
updated: 2026-12-10
---

""" + ("Always bound HTTP retries with explicit context deadlines and backoff jitter. " * 15),
                encoding="utf-8",
            )

            # Low-scoring fresh card for L0 title-only check
            (root / "vault" / "ui-craft" / "ui1.md").write_text(
                """---
id: ui-retry-banner
title: Inline Banner Spacing
asset_type: ui-craft
vertical: web-ui
status: verified
applies_to: [go, typescript]
when_not_to_use: cli only
tags: [spacing, banner]
code_anchors: []
last_verified_commit: ""
provenance: test
references: [https://component.gallery/]
verified_runs: 1
updated: 2026-12-10
---

Shows a quiet retry banner when network timeout occurs in browser views.
""",
                encoding="utf-8",
            )

            # Stale TTL anti-pattern card (older than 180 days from 2026-12-14)
            (root / "vault" / "anti-patterns" / "stale.md").write_text(
                """---
id: ap-stale-timeout
title: Legacy Timeout Recovery
asset_type: anti-pattern
vertical: swe-core
status: verified
applies_to: [go]
when_not_to_use: never
tags: [timeout, retry, error]
code_anchors: []
last_verified_commit: ""
provenance: test
references: [https://owasp.org/]
verified_runs: 1
updated: 2025-01-01
---

Legacy timeout card that should be hidden by TTL gate unless include_stale is set.
""",
                encoding="utf-8",
            )

            ref_today = dt.date(2026, 12, 14)
            telem = root / "runs" / "asset-telemetry.jsonl"

            # Signal mode: top_k=2 default, floor=0.9 default, excludes stale & non-troubleshooting UI card
            sig_hits = swe_vault.recall_cards(
                root,
                query="timeout retry error",
                mode="signal",
                ttl_days=180,
                telemetry_file=telem,
                reference_date=ref_today,
            )
            self.assertEqual([h["id"] for h in sig_hits], ["ap-timeout-retry"])
            self.assertLessEqual(len(sig_hits), 2)
            self.assertEqual(sig_hits[0]["explain"]["mode"], "signal")
            self.assertFalse(sig_hits[0]["stale_ttl"])

            # Verify telemetry JSONL recorded the hit
            lines = telem.read_text(encoding="utf-8").strip().splitlines()
            self.assertEqual(len(lines), 1)
            rec = json.loads(lines[0])
            self.assertEqual(rec["mode"], "signal")
            self.assertEqual(rec["hit_ids"], ["ap-timeout-retry"])

            # Stale card appears only when include_stale=True
            stale_hits = swe_vault.recall_cards(
                root,
                query="timeout retry error",
                mode="signal",
                ttl_days=180,
                include_stale=True,
                reference_date=ref_today,
            )
            stale_map = {h["id"]: h for h in stale_hits}
            self.assertIn("ap-stale-timeout", stale_map)
            self.assertTrue(stale_map["ap-stale-timeout"]["stale_ttl"])

            # L0 vs L2 truncation check: lower floor to 0.2, title_only_floor=1.0
            budget_hits = swe_vault.recall_cards(
                root,
                query="timeout retry",
                floor=0.2,
                title_only_floor=1.0,
                preview_chars=120,
                reference_date=ref_today,
            )
            by_id = {h["id"]: h for h in budget_hits}
            self.assertIn("ap-timeout-retry", by_id)
            self.assertIn("ui-retry-banner", by_id)
            self.assertEqual(by_id["ui-retry-banner"]["disclosure_level"], "L0")
            self.assertEqual(by_id["ui-retry-banner"]["preview"], "")
            self.assertIn(by_id["ap-timeout-retry"]["disclosure_level"], {"L2", "L3"})
            self.assertTrue(by_id["ap-timeout-retry"]["preview"].endswith("..."))

    def test_freeze_ui_generates_valid_css_variables_and_json(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "frozen-theme"
            res = swe_vault.freeze_ui_preset(REPO_ROOT, "01-botanical-mist-workbench", out_dir)
            self.assertTrue(res["ok"])
            self.assertGreaterEqual(res["tokens_count"], 20)

            json_file = out_dir / "design-tokens.json"
            css_file = out_dir / "design-tokens.css"
            self.assertTrue(json_file.exists())
            self.assertTrue(css_file.exists())

            tokens_doc = json.loads(json_file.read_text(encoding="utf-8"))
            self.assertEqual(tokens_doc["color"]["bg"]["canvas"]["$value"], "#F4F5F2")

            css_text = css_file.read_text(encoding="utf-8")
            self.assertIn(":root {", css_text)
            self.assertIn("--color-bg-canvas: #F4F5F2;", css_text)
            self.assertIn('--font-family-ui: "Segoe UI", "PingFang SC", system-ui, sans-serif;', css_text)
            self.assertNotIn("#7C3AED", css_text.upper())
            self.assertNotIn("transition: all", css_text.lower())

    def test_catalog_builds_unified_inventory_with_telemetry_hits(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out_file = Path(tmp) / "catalog.json"
            cat = swe_vault.build_asset_catalog(REPO_ROOT, out_path=out_file)
            self.assertTrue(out_file.exists())
            self.assertEqual(cat["schema_version"], "auto-research.asset-catalog/v0.1")
            self.assertGreaterEqual(cat["summary"]["ui_references"], 6)
            self.assertGreaterEqual(cat["summary"]["business_modules"], 8)
            self.assertGreaterEqual(cat["summary"]["enforcer_rules"], 35)
            self.assertGreaterEqual(cat["summary"]["vault_cards"], 65)

            # Verify telemetry hit counting in a temp workspace
            troot = Path(tmp) / "repo"
            shutil.copytree(REPO_ROOT / "assets", troot / "assets")
            (troot / "runs").mkdir(parents=True)
            (troot / "runs" / "asset-telemetry.jsonl").write_text(
                json.dumps({"hit_ids": ["01-botanical-mist-workbench", "02-billing-quota-ledger"]}) + "\n",
                encoding="utf-8",
            )
            tcat = swe_vault.build_asset_catalog(troot, out_path=troot / "assets" / "catalog.json")
            ui_hits = {u["id"]: u["hit_count"] for u in tcat["ui_references"]}
            bm_hits = {m["module_id"]: m["hit_count"] for m in tcat["business_modules"]}
            self.assertEqual(ui_hits["01-botanical-mist-workbench"], 1)
            self.assertEqual(bm_hits["02-billing-quota-ledger"], 1)

    def test_capture_fixup_in_temp_git_repo(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            env = {
                "GIT_AUTHOR_NAME": "Test User",
                "GIT_AUTHOR_EMAIL": "test@example.com",
                "GIT_COMMITTER_NAME": "Test User",
                "GIT_COMMITTER_EMAIL": "test@example.com",
                "PATH": "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin",
            }
            subprocess.run(["git", "init", "-q"], cwd=str(root), env=env, check=True)
            sample = root / "service.py"
            sample.write_text("def calc(x):\n    return x + 1\n", encoding="utf-8")
            subprocess.run(["git", "add", "service.py"], cwd=str(root), env=env, check=True)
            subprocess.run(["git", "commit", "-q", "-m", "agent patch"], cwd=str(root), env=env, check=True)

            # Human applies a fixup commit
            sample.write_text("def calc(x):\n    if x < 0:\n        raise ValueError('neg')\n    return x + 1\n", encoding="utf-8")
            subprocess.run(["git", "add", "service.py"], cwd=str(root), env=env, check=True)
            subprocess.run(["git", "commit", "-q", "-m", "human fixup"], cwd=str(root), env=env, check=True)

            res = swe_vault.capture_human_fixup(
                root,
                base_ref="HEAD~1",
                head_ref="HEAD",
                run_id="swe-run-999",
                runs_dir="runs",
                kb_dir="kb/oks",
            )
            self.assertTrue(res["ok"])
            self.assertEqual(res["candidate_id"], "fixup-swe-run-999")
            self.assertEqual(res["modified_files"], ["service.py"])
            self.assertGreaterEqual(res["changed_lines"], 2)

            draft = json.loads((root / "kb" / "oks" / "drafts" / "fixup-swe-run-999.json").read_text(encoding="utf-8"))
            self.assertEqual(draft["schema_version"], "auto-research.oks-candidate/v0.4")
            self.assertFalse(draft["overfit_check_passed"])
            self.assertIsNone(draft["reviewer_signoff"])
            self.assertEqual(draft["evidence_run_ids"], ["swe-run-999"])

            evo_lines = (root / "runs" / "evolution.jsonl").read_text(encoding="utf-8").strip().splitlines()
            self.assertEqual(len(evo_lines), 1)
            evo = json.loads(evo_lines[0])
            self.assertEqual(evo["status"], "human_fixup")
            self.assertEqual(evo["run_id"], "swe-run-999")
            self.assertEqual(evo["human_fixup_lines"], res["changed_lines"])

    def test_refresh_flags_and_demotes_blamed_expired_and_missing_anchor_cards(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "src").mkdir(parents=True)
            (root / "src" / "keep.py").write_text("x = 1\n", encoding="utf-8")
            (root / "runs").mkdir(parents=True)
            (root / "vault" / "backend-arch").mkdir(parents=True)

            def write_card(name: str, cid: str, updated: str, anchor: str) -> Path:
                p = root / "vault" / "backend-arch" / f"{name}.md"
                p.write_text(
                    "\n".join(
                        [
                            "---",
                            f"id: {cid}",
                            f"title: Card {cid}",
                            "asset_type: backend-arch",
                            "vertical: swe-backend",
                            "status: verified",
                            "applies_to: [python]",
                            "when_not_to_use: never",
                            "tags: [python]",
                            f"code_anchors: [{anchor}]",
                            "provenance: unit test",
                            "references: [https://docs.python.org/3/]",
                            f"updated: {updated}",
                            "---",
                            f"# Card {cid}",
                            "Guidance body with python sqlite details.",
                            "",
                        ]
                    ),
                    encoding="utf-8",
                )
                return p

            clean_p = write_card("01-clean", "card-clean", "2026-12-10", "src/keep.py")
            blamed_p = write_card("02-blamed", "card-blamed", "2026-12-10", "src/keep.py")
            expired_p = write_card("03-expired", "card-expired", "2025-01-01", "src/keep.py")
            missing_p = write_card("04-missing", "card-missing", "2026-12-10", "src/gone.py")

            (root / "runs" / "decisions.jsonl").write_text(
                json.dumps({"run_id": "r1", "decision": "reject", "blamed_asset_ids": ["card-blamed"]}) + "\n",
                encoding="utf-8",
            )
            (root / "runs" / "asset-telemetry.jsonl").write_text(
                json.dumps({"hit_ids": ["card-clean"]}) + "\n",
                encoding="utf-8",
            )

            dry = swe_vault.refresh_vault(
                root,
                ttl_days=180,
                apply_stale=False,
                reference_date=dt.date(2026, 12, 14),
            )
            self.assertEqual(dry["counts"]["keep"], 1)
            self.assertEqual(dry["counts"]["demote_stale"], 3)
            self.assertEqual(dry["counts"]["missing_anchor"], 1)
            self.assertEqual(dry["demoted_ids"], [])

            applied = swe_vault.refresh_vault(
                root,
                ttl_days=180,
                apply_stale=True,
                reference_date=dt.date(2026, 12, 14),
            )
            self.assertEqual(sorted(applied["demoted_ids"]), ["card-blamed", "card-expired", "card-missing"])
            self.assertIn("status: verified", clean_p.read_text(encoding="utf-8"))
            self.assertIn("status: stale", blamed_p.read_text(encoding="utf-8"))
            self.assertIn("status: stale", expired_p.read_text(encoding="utf-8"))
            self.assertIn("status: stale", missing_p.read_text(encoding="utf-8"))

            hits = swe_vault.recall_cards(
                root,
                query="python sqlite",
                stack="python",
                reference_date=dt.date(2026, 12, 14),
            )
            self.assertEqual([h["id"] for h in hits], ["card-clean"])

    def test_recall_online_feedback_suppresses_blamed_and_boosts_approved(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "vault" / "backend-arch").mkdir(parents=True)
            (root / "runs").mkdir(parents=True)

            def write_card(cid: str, title: str, body: str) -> None:
                (root / "vault" / "backend-arch" / f"{cid}.md").write_text(
                    "\n".join(
                        [
                            "---",
                            f"id: {cid}",
                            f"title: {title}",
                            "asset_type: backend-arch",
                            "vertical: swe-backend",
                            "status: verified",
                            "applies_to: [go]",
                            "when_not_to_use: never for non-go",
                            "code_anchors: [internal/store/sqlite.go]",
                            "tags: [go, sqlite, wal]",
                            "updated: 2026-12-14",
                            "---",
                            f"# {title}",
                            body,
                        ]
                    )
                    + "\n",
                    encoding="utf-8",
                )

            (root / "internal" / "store").mkdir(parents=True)
            (root / "internal" / "store" / "sqlite.go").write_text("package store\n", encoding="utf-8")

            write_card("card-alpha", "SQLite WAL pattern A", "Use busy_timeout and WAL safely in Go.")
            write_card("card-beta", "SQLite WAL pattern B", "Use single writer pool in Go.")
            write_card("card-bad", "SQLite WAL misleading card", "Misleading timeout shortcut in Go.")

            (root / "runs" / "asset-telemetry.jsonl").write_text(
                "\n".join(
                    [
                        json.dumps({"event": "human_decision", "run_id": "r-fail", "decision": "reject", "blamed_asset_ids": ["card-bad"]}),
                        json.dumps({"event": "human_decision", "run_id": "r-ok-1", "decision": "approve", "approved_asset_ids": ["card-beta"]}),
                        json.dumps({"event": "human_decision", "run_id": "r-ok-2", "decision": "approve", "approved_asset_ids": ["card-beta"]}),
                    ]
                )
                + "\n",
                encoding="utf-8",
            )

            hits = swe_vault.recall_cards(
                root,
                query="SQLite WAL Go",
                stack="go",
                edit_path="internal/store/sqlite.go",
                runs_dir=root / "runs",
                reference_date=dt.date(2026, 12, 14),
            )
            ids = [h["id"] for h in hits]
            self.assertNotIn("card-bad", ids)
            self.assertEqual(ids[0], "card-beta")
            self.assertGreater(hits[0]["explain"]["approved_boost"], 0.0)

    def test_new_enforcers_and_studio_presets_and_oks_sync(self) -> None:
        # 1) Verify real repo kb/oks/drafts is cleanly in sync
        drift, _ = swe_vault.sync_oks_drafts(REPO_ROOT, kb_rel="kb/oks", check_only=True)
        self.assertEqual(drift, [], f"unexpected OKS draft drift: {drift}")

        # 2) Verify new UI presets freeze cleanly
        with tempfile.TemporaryDirectory() as tmp:
            for pid, expected_bg in (
                ("05-obsidian-pro-dark-studio", "#0B0C0F"),
                ("06-editorial-paper-and-craft", "#F8F7F4"),
            ):
                out_dir = Path(tmp) / pid
                res = swe_vault.freeze_ui_preset(REPO_ROOT, pid, out_dir)
                self.assertTrue(res["ok"])
                css_text = (out_dir / "design-tokens.css").read_text(encoding="utf-8")
                self.assertIn(f"--color-bg-canvas: {expected_bg};", css_text)

        # 3) Verify new vault + module enforcers catch violations cleanly
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            shutil.copytree(REPO_ROOT / "vault" / "enforcers", root / "vault" / "enforcers")
            shutil.copytree(REPO_ROOT / "assets" / "business-modules", root / "assets" / "business-modules")
            (root / "frontend" / "src").mkdir(parents=True)
            (root / "frontend" / "src" / "bad.ts").write_text(
                "document.write('x');\nconst x = ({} as any);\n",
                encoding="utf-8",
            )
            (root / "assets" / "ui-references" / "05-obsidian-pro-dark-studio" / "blocks").mkdir(parents=True)
            (root / "assets" / "ui-references" / "05-obsidian-pro-dark-studio" / "blocks" / "bad.html").write_text(
                "<button>👍 Approve</button>\n",
                encoding="utf-8",
            )
            (root / "internal" / "sweflow").mkdir(parents=True)
            (root / "internal" / "sweflow" / "bad.go").write_text(
                'package sweflow\nimport "math/rand"\nvar _ = rand.Int()\nvar MaxAttempts = 0\n',
                encoding="utf-8",
            )
            (root / "scripts").mkdir(parents=True)
            (root / "scripts" / "bad.py").write_text(
                "import subprocess\nsubprocess.run('ls', shell=True)\n",
                encoding="utf-8",
            )

            rep = swe_vault.enforce_vault_rules(root)
            self.assertFalse(rep["ok"])
            hit_rules = {v["rule_id"] for v in rep["violations"]}
            self.assertIn("enforcer-no-document-write-frontend", hit_rules)
            self.assertIn("enforcer-no-ts-ignore-or-as-any", hit_rules)
            self.assertIn("enforcer-no-emoji-in-ui-assets-and-styles", hit_rules)
            self.assertIn("bm-obs-no-math-rand-bucketing", hit_rules)
            self.assertIn("bm-jobs-no-unbounded-retries", hit_rules)
            self.assertIn("enforcer-no-python-shell-true", hit_rules)

    def test_scaffold_project_and_external_enforce_target(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "demo-project"
            res = swe_vault.scaffold_project(
                REPO_ROOT,
                out_dir=out_dir,
                project_id="demo-project",
                ui_preset="05",
                module_selectors=["01", "06", "07"],
            )
            self.assertTrue(res["ok"])
            self.assertEqual(res["ui_preset"], "05-obsidian-pro-dark-studio")
            self.assertEqual(
                res["modules"],
                [
                    "01-iam-workspace",
                    "06-file-media-storage-and-upload",
                    "07-async-jobs-scheduler-and-dlq",
                ],
            )
            self.assertGreaterEqual(len(res["tables_verified"]), 12)
            self.assertTrue((out_dir / "ui" / "design-tokens.css").exists())
            self.assertTrue((out_dir / "project-harness.json").exists())
            self.assertTrue((out_dir / "scripts" / "verify_migrations.py").exists())

            # Run generated verification script inside scaffolded directory.
            proc = subprocess.run(
                [sys.executable, str(out_dir / "scripts" / "verify_migrations.py"), "--memory"],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)

            # Enforce rules from REPO_ROOT against external target directory (clean -> 0 violations).
            clean_rep = swe_vault.enforce_vault_rules(REPO_ROOT, target_root=out_dir)
            self.assertTrue(clean_rep["ok"], f"unexpected scaffold violations: {clean_rep['violations']}")

            # Inject bad file in external target and ensure --target catches it without touching REPO_ROOT.
            (out_dir / "scripts" / "unsafe.py").write_text(
                "import subprocess\nsubprocess.run('id', shell=True)\n",
                encoding="utf-8",
            )
            dirty_rep = swe_vault.enforce_vault_rules(REPO_ROOT, target_root=out_dir)
            self.assertFalse(dirty_rep["ok"])
            self.assertIn("enforcer-no-python-shell-true", {v["rule_id"] for v in dirty_rep["violations"]})


if __name__ == "__main__":
    unittest.main()
