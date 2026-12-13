import json
from pathlib import Path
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
        self.assertGreaterEqual(len(cards), 17)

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
        self.assertGreaterEqual(rep["rules_evaluated"], 10)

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


if __name__ == "__main__":
    unittest.main()
