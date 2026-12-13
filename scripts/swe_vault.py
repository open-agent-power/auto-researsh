#!/usr/bin/env python3
"""Deterministic CLI for the SWE Craft Asset Library (`vault/`).

Zero third-party dependencies (Python 3.10+ stdlib only).
Provides:
  - `status`:   Asset inventory across groups, verticals, statuses, and anchor health.
  - `lint`:     Schema validation, unique ID check, and code_anchors existence/drift verification.
  - `recall`:   Scoped, code-anchor boosted, 1.8x anti-pattern weighted, floor-gated, char-budgeted recall.
  - `sync-oks`: Deterministic export of verified anti-pattern cards to `kb/oks/drafts/` (Mode-B safe).
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass, field
import fnmatch
import json
from pathlib import Path
import re
import subprocess
import sys
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]

VALID_ASSET_TYPES = {
    "project-profile",
    "ui-craft",
    "backend-arch",
    "fullstack-recipe",
    "eval-and-qa",
    "anti-pattern",
}
VALID_STATUSES = {"raw", "candidate", "verified", "deprecated"}
REQUIRED_FIELDS = (
    "id",
    "title",
    "asset_type",
    "vertical",
    "status",
    "applies_to",
    "when_not_to_use",
    "tags",
    "provenance",
    "references",
    "updated",
)

ANTI_PATTERN_BOOST = 1.8
ANCHOR_EXACT_BONUS = 3.0


@dataclass
class VaultCard:
    path: Path
    rel_path: str
    card_id: str
    title: str
    asset_type: str
    vertical: str
    status: str
    applies_to: list[str]
    when_not_to_use: str
    tags: list[str]
    code_anchors: list[str]
    last_verified_commit: str
    provenance: str
    references: list[str]
    verified_runs: int
    updated: str
    body: str
    raw_meta: dict[str, Any] = field(default_factory=dict)


def parse_scalar_or_list(raw_val: str) -> Any:
    val = raw_val.strip()
    if not val:
        return ""
    if val.startswith("[") and val.endswith("]"):
        inner = val[1:-1].strip()
        if not inner:
            return []
        return [item.strip().strip("'\"") for item in inner.split(",") if item.strip()]
    if (val.startswith('"') and val.endswith('"')) or (val.startswith("'") and val.endswith("'")):
        return val[1:-1]
    if val.isdigit():
        return int(val)
    return val


def parse_frontmatter(md_text: str) -> tuple[dict[str, Any], str]:
    normalized = md_text.replace("\r\n", "\n")
    if not normalized.startswith("---\n"):
        return {}, normalized.strip()
    end = normalized.find("\n---\n", 4)
    if end < 0:
        if normalized.endswith("\n---"):
            end = len(normalized) - 4
        else:
            return {}, normalized.strip()
    raw_fm = normalized[4:end]
    body = normalized[end + 5 :].strip() if end + 5 <= len(normalized) else ""
    meta: dict[str, Any] = {}
    for line in raw_fm.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or ":" not in stripped:
            continue
        k, v = stripped.split(":", 1)
        meta[k.strip()] = parse_scalar_or_list(v)
    return meta, body


def as_list(val: Any) -> list[str]:
    if val is None or val == "":
        return []
    if isinstance(val, list):
        return [str(x).strip() for x in val if str(x).strip()]
    return [item.strip() for item in str(val).split(",") if item.strip()]


def load_vault(repo_root: Path, vault_rel: str = "vault") -> list[VaultCard]:
    vault_dir = (repo_root / vault_rel).resolve()
    if not vault_dir.exists():
        return []
    cards: list[VaultCard] = []
    for md_path in sorted(vault_dir.rglob("*.md")):
        rel = md_path.relative_to(repo_root).as_posix()
        text = md_path.read_text(encoding="utf-8", errors="replace")
        meta, body = parse_frontmatter(text)
        cards.append(
            VaultCard(
                path=md_path,
                rel_path=rel,
                card_id=str(meta.get("id", "")).strip(),
                title=str(meta.get("title", "")).strip(),
                asset_type=str(meta.get("asset_type", "")).strip(),
                vertical=str(meta.get("vertical", "")).strip(),
                status=str(meta.get("status", "")).strip(),
                applies_to=[s.lower() for s in as_list(meta.get("applies_to"))],
                when_not_to_use=str(meta.get("when_not_to_use", "")).strip(),
                tags=[s.lower() for s in as_list(meta.get("tags"))],
                code_anchors=as_list(meta.get("code_anchors")),
                last_verified_commit=str(meta.get("last_verified_commit", "")).strip(),
                provenance=str(meta.get("provenance", "")).strip(),
                references=as_list(meta.get("references")),
                verified_runs=int(meta.get("verified_runs", 0) or 0),
                updated=str(meta.get("updated", "")).strip(),
                body=body,
                raw_meta=meta,
            )
        )
    return cards


def git_anchor_changed_count(repo_root: Path, since_commit: str, anchor: str) -> int | None:
    if not since_commit or not (repo_root / ".git").exists():
        return None
    try:
        proc = subprocess.run(
            ["git", "rev-list", "--count", f"{since_commit}..HEAD", "--", anchor],
            cwd=str(repo_root),
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        if proc.returncode != 0:
            return None
        return int(proc.stdout.strip() or "0")
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def lint_vault(repo_root: Path, vault_rel: str = "vault", check_git_drift: bool = False) -> tuple[list[str], list[str]]:
    cards = load_vault(repo_root, vault_rel)
    errors: list[str] = []
    warnings: list[str] = []
    seen_ids: dict[str, str] = {}

    if not cards:
        errors.append(f"No markdown asset cards found under `{vault_rel}/`")
        return errors, warnings

    for card in cards:
        if not card.raw_meta:
            errors.append(f"{card.rel_path}: missing YAML frontmatter block")
            continue
        for req in REQUIRED_FIELDS:
            val = card.raw_meta.get(req)
            if val is None or val == "" or (isinstance(val, list) and not val):
                errors.append(f"{card.rel_path}: missing required frontmatter field `{req}`")
        if card.card_id:
            if card.card_id in seen_ids:
                errors.append(f"{card.rel_path}: duplicate id `{card.card_id}` (also in {seen_ids[card.card_id]})")
            else:
                seen_ids[card.card_id] = card.rel_path
        if card.asset_type and card.asset_type not in VALID_ASSET_TYPES:
            errors.append(f"{card.rel_path}: invalid asset_type `{card.asset_type}`")
        if card.status and card.status not in VALID_STATUSES:
            errors.append(f"{card.rel_path}: invalid status `{card.status}`")
        if not card.body.strip():
            errors.append(f"{card.rel_path}: empty markdown body")
        for ref in card.references:
            if not (ref.startswith("https://") or ref.startswith("http://")):
                errors.append(f"{card.rel_path}: reference `{ref}` must be an http(s) URL")

        for anchor in card.code_anchors:
            anchor_path = (repo_root / anchor).resolve()
            try:
                anchor_path.relative_to(repo_root.resolve())
            except ValueError:
                errors.append(f"{card.rel_path}: code_anchor `{anchor}` escapes repository root")
                continue
            if not anchor_path.exists():
                errors.append(f"{card.rel_path}: STALE_ANCHOR missing path `{anchor}`")
            elif check_git_drift and card.last_verified_commit:
                changed = git_anchor_changed_count(repo_root, card.last_verified_commit, anchor)
                if changed is not None and changed > 0:
                    warnings.append(
                        f"{card.rel_path}: DRIFT_ANCHOR `{anchor}` modified in {changed} commit(s) since {card.last_verified_commit}"
                    )

    rules_file = (repo_root / vault_rel / "enforcers" / "rules.json").resolve()
    if rules_file.exists():
        try:
            rules_doc = json.loads(rules_file.read_text(encoding="utf-8"))
            for rule in rules_doc.get("rules", []):
                cid = str(rule.get("card_id", "")).strip()
                if cid and cid not in seen_ids:
                    errors.append(f"{vault_rel}/enforcers/rules.json: rule `{rule.get('rule_id')}` references unknown card_id `{cid}`")
        except Exception as exc:
            errors.append(f"{vault_rel}/enforcers/rules.json: invalid JSON ({exc})")

    return errors, warnings


def parse_go_imports(go_src: str) -> list[str]:
    imports: list[str] = []
    for m in re.finditer(r'(?m)^\s*import\s+(?:[A-Za-z0-9_.]+\s+)?"([^"]+)"', go_src):
        imports.append(m.group(1))
    for block in re.finditer(r'(?s)\bimport\s*\((.*?)\)', go_src):
        for m in re.finditer(r'"([^"]+)"', block.group(1)):
            imports.append(m.group(1))
    return imports


def enforce_go_4layer_boundaries(repo_root: Path, rule: dict[str, Any]) -> list[dict[str, Any]]:
    internal_dir = repo_root / "internal"
    if not internal_dir.exists():
        return []
    violations: list[dict[str, Any]] = []
    contract_pkgs = {"contracts", "domain"}
    exec_pkgs = {"agentloop", "aci", "stopgates", "scheduler", "harness", "sweflow"}
    eval_pkgs = {"judge", "gate", "evalpack"}
    impl_pkgs = exec_pkgs | eval_pkgs | {"store", "sandbox", "proxy", "api", "oks", "recipe"}

    for go_file in sorted(internal_dir.rglob("*.go")):
        rel = go_file.relative_to(repo_root).as_posix()
        pkg = go_file.relative_to(internal_dir).parts[0]
        src = go_file.read_text(encoding="utf-8", errors="replace")
        imports = parse_go_imports(src)

        for imp in imports:
            if "/internal/" not in imp:
                continue
            target_pkg = imp.split("/internal/", 1)[1].split("/", 1)[0]
            reason = ""
            if pkg in contract_pkgs and target_pkg in impl_pkgs:
                reason = f"Layer 1 contract pkg `{pkg}` must not reverse-import implementation pkg `{target_pkg}`"
            elif pkg in exec_pkgs and target_pkg in eval_pkgs:
                reason = f"Execution pkg `{pkg}` must not import evaluation pkg `{target_pkg}`"
            elif pkg in eval_pkgs and not rel.endswith("_test.go") and target_pkg in (exec_pkgs - {"sweflow"}):
                reason = f"Evaluation pkg `{pkg}` production code must not reverse-import execution pkg `{target_pkg}`"
            if reason:
                violations.append(
                    {
                        "rule_id": rule["rule_id"],
                        "card_id": rule["card_id"],
                        "severity": rule.get("severity", "error"),
                        "file": rel,
                        "line": 1,
                        "message": f"{reason} (import: {imp})",
                        "fix_hint": rule.get("fix_hint", ""),
                    }
                )
        if pkg in {"agentloop", "scheduler"} and not rel.endswith("_test.go") and "NewSWEPack(" in src:
            violations.append(
                {
                    "rule_id": rule["rule_id"],
                    "card_id": rule["card_id"],
                    "severity": rule.get("severity", "error"),
                    "file": rel,
                    "line": 1,
                    "message": f"Core pkg `{pkg}` must depend on domain.DomainPack interface, not hardcode NewSWEPack()",
                    "fix_hint": rule.get("fix_hint", ""),
                }
            )
    return violations


def matches_any_glob(rel_path: str, globs: list[str]) -> bool:
    for pattern in globs:
        if fnmatch.fnmatch(rel_path, pattern):
            return True
        if pattern.startswith("**/") and fnmatch.fnmatch(rel_path, pattern[3:]):
            return True
        if "/**/" in pattern:
            head, tail = pattern.split("/**/", 1)
            if rel_path.startswith(head + "/") and fnmatch.fnmatch(rel_path, head + "/*" + tail if not tail.startswith("*") else head + "/" + tail):
                return True
            if rel_path.startswith(head + "/") and fnmatch.fnmatch(Path(rel_path).name, tail):
                return True
    return False


def enforce_vault_rules(
    repo_root: Path,
    vault_rel: str = "vault",
    only_paths: list[str] | None = None,
) -> dict[str, Any]:
    rules_file = (repo_root / vault_rel / "enforcers" / "rules.json").resolve()
    if not rules_file.exists():
        return {"ok": True, "rules_evaluated": 0, "violations": [], "warnings": []}

    rules_doc = json.loads(rules_file.read_text(encoding="utf-8"))
    rules = rules_doc.get("rules", [])
    violations: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    only_set = {p.strip().lstrip("./") for p in (only_paths or []) if p.strip()}

    # Pre-collect candidate files (skipping .git, node_modules, runs, .venv)
    skip_dirs = {".git", "node_modules", "runs", ".venv", "__pycache__", "bin"}
    all_files: list[str] = []
    for p in repo_root.rglob("*"):
        if not p.is_file():
            continue
        rel_parts = p.relative_to(repo_root).parts
        if any(part in skip_dirs for part in rel_parts):
            continue
        rel = "/".join(rel_parts)
        if only_set and rel not in only_set:
            continue
        all_files.append(rel)

    for rule in rules:
        kind = rule.get("kind", "")
        sev = rule.get("severity", "error")
        found: list[dict[str, Any]] = []

        if kind == "go_layer_boundaries":
            found = enforce_go_4layer_boundaries(repo_root, rule)
        elif kind == "forbid_regex":
            globs = rule.get("globs", [])
            excludes = rule.get("exclude_globs", [])
            rx = re.compile(rule["pattern"])
            for rel in all_files:
                if not matches_any_glob(rel, globs):
                    continue
                if excludes and matches_any_glob(rel, excludes):
                    continue
                text = (repo_root / rel).read_text(encoding="utf-8", errors="replace")
                for line_no, line in enumerate(text.splitlines(), start=1):
                    if rx.search(line):
                        found.append(
                            {
                                "rule_id": rule["rule_id"],
                                "card_id": rule["card_id"],
                                "severity": sev,
                                "file": rel,
                                "line": line_no,
                                "message": rule["message"],
                                "fix_hint": rule.get("fix_hint", ""),
                            }
                        )
        for v in found:
            if v.get("severity") == "warn":
                warnings.append(v)
            else:
                violations.append(v)

    return {
        "ok": len(violations) == 0,
        "rules_evaluated": len(rules),
        "files_scanned": len(all_files),
        "violations": violations,
        "warnings": warnings,
    }


def tokenize(text: str) -> set[str]:
    low = text.lower()
    tokens: set[str] = set()
    for word in re.findall(r"[a-z0-9][a-z0-9_\-\./]*", low):
        if len(word) >= 2:
            tokens.add(word)
    for run in re.findall(r"[\u4e00-\u9fff]+", low):
        if len(run) == 1:
            tokens.add(run)
        else:
            for i in range(len(run) - 1):
                tokens.add(run[i : i + 2])
            if len(run) <= 6:
                tokens.add(run)
    return tokens


def recall_cards(
    repo_root: Path,
    query: str = "",
    stack: str = "",
    verticals: list[str] | None = None,
    edit_path: str = "",
    top_k: int = 5,
    floor: float = 0.8,
    budget_chars: int = 3500,
    per_card_chars: int = 600,
    include_raw: bool = False,
    include_profiles: bool = False,
    vault_rel: str = "vault",
) -> list[dict[str, Any]]:
    cards = load_vault(repo_root, vault_rel)
    query_tokens = tokenize(query)
    stack_norm = stack.strip().lower()
    allowed_verticals = {v.strip().lower() for v in (verticals or []) if v.strip()}
    norm_edit_path = edit_path.strip().lstrip("./")

    scored: list[tuple[float, VaultCard, dict[str, Any]]] = []
    for card in cards:
        if card.status == "deprecated":
            continue
        if card.status == "raw" and not include_raw:
            continue
        if card.asset_type == "project-profile" and not include_profiles:
            continue
        if stack_norm and card.applies_to and stack_norm not in card.applies_to:
            continue
        if allowed_verticals and card.vertical.lower() not in allowed_verticals:
            continue

        title_tokens = tokenize(card.title)
        tag_tokens = tokenize(" ".join(card.tags + card.applies_to + [card.vertical, card.asset_type]))
        body_tokens = tokenize(card.body)

        matched_title = sorted(query_tokens & title_tokens)
        matched_tags = sorted(query_tokens & tag_tokens)
        matched_body = sorted((query_tokens & body_tokens) - set(matched_title) - set(matched_tags))

        base_score = 0.0
        if query_tokens:
            raw_hits = 1.6 * len(matched_title) + 1.2 * len(matched_tags) + 0.45 * len(matched_body)
            norm_denom = max(1.0, len(query_tokens) ** 0.5)
            base_score = raw_hits / norm_denom

        anchor_hits: list[str] = []
        if norm_edit_path:
            for anchor in card.code_anchors:
                norm_anchor = anchor.lstrip("./")
                if norm_edit_path == norm_anchor or norm_edit_path.startswith(norm_anchor.rstrip("/") + "/") or norm_anchor.startswith(norm_edit_path.rstrip("/") + "/"):
                    anchor_hits.append(anchor)
        anchor_bonus = ANCHOR_EXACT_BONUS if anchor_hits else 0.0

        score = base_score + anchor_bonus
        boosted = False
        if score > 0 and card.asset_type == "anti-pattern":
            score *= ANTI_PATTERN_BOOST
            boosted = True

        if score < floor:
            continue

        all_matched = sorted(set(matched_title) | set(matched_tags) | set(matched_body))
        scored.append(
            (
                round(score, 3),
                card,
                {
                    "matched_terms": all_matched[:12],
                    "anchor_hits": anchor_hits,
                    "anti_pattern_boost": boosted,
                    "base_score": round(base_score, 3),
                    "anchor_bonus": anchor_bonus,
                },
            )
        )

    scored.sort(key=lambda item: (-item[0], item[1].card_id))

    results: list[dict[str, Any]] = []
    used_chars = 0
    for score, card, explain in scored[: max(1, top_k)]:
        compact_body = re.sub(r"\n{3,}", "\n\n", card.body.strip())
        preview = compact_body[:per_card_chars]
        if len(compact_body) > per_card_chars:
            preview = preview.rstrip() + " ..."
        if used_chars + len(preview) > budget_chars and results:
            break
        used_chars += len(preview)
        results.append(
            {
                "id": card.card_id,
                "title": card.title,
                "asset_type": card.asset_type,
                "vertical": card.vertical,
                "status": card.status,
                "path": card.rel_path,
                "applies_to": card.applies_to,
                "when_not_to_use": card.when_not_to_use,
                "code_anchors": card.code_anchors,
                "score": score,
                "explain": explain,
                "preview": preview,
            }
        )
    return results


def build_oks_draft_payload(card: VaultCard) -> dict[str, Any]:
    cid = f"vault-{card.card_id}"
    lines = [ln.strip() for ln in card.body.splitlines() if ln.strip() and not ln.strip().startswith("#")]
    summary = " ".join(lines[:4])[:480]
    return {
        "schema_version": "auto-research.oks-candidate/v0.4",
        "candidate_id": cid,
        "draft_path": f"drafts/{cid}.json",
        "failure_pattern": f"{card.title}（来源：{card.rel_path}）",
        "evidence_run_ids": [f"vault:{card.rel_path}@{card.last_verified_commit or 'local'}"],
        "proposed_anti_pattern": summary or card.title,
        "overfit_check_passed": True,
        "applicability_scope": {
            "domains": ["software-engineering"],
            "vertical": card.vertical,
            "applies_to": card.applies_to,
            "when_not_to_use": card.when_not_to_use,
            "code_anchors": card.code_anchors,
            "model_tier": "all",
        },
        "reviewer_signoff": None,
        "tags": sorted(set(card.tags + [card.vertical, card.asset_type])),
    }


def sync_oks_drafts(repo_root: Path, kb_rel: str = "kb/oks", check_only: bool = False, vault_rel: str = "vault") -> tuple[list[str], list[str]]:
    cards = [
        c
        for c in load_vault(repo_root, vault_rel)
        if c.status == "verified" and c.asset_type == "anti-pattern"
    ]
    drafts_dir = (repo_root / kb_rel / "drafts").resolve()
    wiki_dir = (repo_root / kb_rel / "wiki").resolve()
    changed: list[str] = []
    skipped_promoted: list[str] = []

    if not check_only:
        drafts_dir.mkdir(parents=True, exist_ok=True)

    for card in cards:
        payload = build_oks_draft_payload(card)
        cid = payload["candidate_id"]
        if (wiki_dir / f"{cid}.json").exists():
            skipped_promoted.append(cid)
            continue
        target = drafts_dir / f"{cid}.json"
        rendered = json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
        existing = target.read_text(encoding="utf-8") if target.exists() else None
        if existing != rendered:
            changed.append(target.relative_to(repo_root).as_posix())
            if not check_only:
                target.write_text(rendered, encoding="utf-8")
    return changed, skipped_promoted


def cmd_status(repo_root: Path, as_json: bool, vault_rel: str) -> int:
    cards = load_vault(repo_root, vault_rel)
    errors, warnings = lint_vault(repo_root, vault_rel, check_git_drift=True)
    by_type: dict[str, int] = {}
    by_status: dict[str, int] = {}
    by_vertical: dict[str, int] = {}
    total_anchors = 0
    for c in cards:
        by_type[c.asset_type] = by_type.get(c.asset_type, 0) + 1
        by_status[c.status] = by_status.get(c.status, 0) + 1
        by_vertical[c.vertical] = by_vertical.get(c.vertical, 0) + 1
        total_anchors += len(c.code_anchors)

    summary = {
        "vault_dir": vault_rel,
        "total_cards": len(cards),
        "by_asset_type": dict(sorted(by_type.items())),
        "by_status": dict(sorted(by_status.items())),
        "by_vertical": dict(sorted(by_vertical.items())),
        "total_code_anchors": total_anchors,
        "lint_errors": len(errors),
        "drift_warnings": len(warnings),
    }
    if as_json:
        print(json.dumps(summary, ensure_ascii=False, indent=2))
    else:
        print(f"SWE Vault Status ({vault_rel}/): {len(cards)} cards | {total_anchors} code anchors | {len(errors)} lint error(s) | {len(warnings)} drift warning(s)")
        print("  By asset_type:", ", ".join(f"{k}={v}" for k, v in sorted(by_type.items())))
        print("  By vertical:  ", ", ".join(f"{k}={v}" for k, v in sorted(by_vertical.items())))
        print("  By status:    ", ", ".join(f"{k}={v}" for k, v in sorted(by_status.items())))
    return 0 if not errors else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Manage and query the SWE Craft Asset Library (`vault/`).")
    parser.add_argument("--root", default=str(REPO_ROOT), help="Repository root directory")
    parser.add_argument("--vault", default="vault", help="Vault directory relative to root")
    sub = parser.add_subparsers(dest="command", required=True)

    p_status = sub.add_parser("status", help="Show vault health and counts")
    p_status.add_argument("--json", action="store_true", help="Emit JSON summary")

    p_lint = sub.add_parser("lint", help="Validate card frontmatter, references, and code_anchors")
    p_lint.add_argument("--check-git-drift", action="store_true", help="Warn on anchored files modified since last_verified_commit")

    p_enforce = sub.add_parser("enforce", help="Execute Policy-as-Code rules bound to vault cards")
    p_enforce.add_argument("--paths", default="", help="Optional comma-separated relative paths to scope scan")
    p_enforce.add_argument("--json", action="store_true", help="Emit JSON enforcement report")

    p_recall = sub.add_parser("recall", help="Recall relevant SWE craft cards with scope & budget limits")
    p_recall.add_argument("--query", default="", help="Task or problem query")
    p_recall.add_argument("--stack", default="", help="Hard filter by stack (e.g. go, typescript, python)")
    p_recall.add_argument("--vertical", default="", help="Comma-separated mounted verticals")
    p_recall.add_argument("--path", default="", help="File path currently being edited for code_anchors exact boost")
    p_recall.add_argument("--top-k", type=int, default=5)
    p_recall.add_argument("--floor", type=float, default=0.8)
    p_recall.add_argument("--budget-chars", type=int, default=3500)
    p_recall.add_argument("--include-raw", action="store_true")
    p_recall.add_argument("--include-profiles", action="store_true")
    p_recall.add_argument("--json", action="store_true")

    p_sync = sub.add_parser("sync-oks", help="Bridge verified anti-pattern cards into kb/oks/drafts/ (Mode-B safe)")
    p_sync.add_argument("--kb", default="kb/oks")
    p_sync.add_argument("--check", action="store_true", help="Exit 1 if drafts are out of sync without writing")

    args = parser.parse_args(argv)
    root = Path(args.root).resolve()

    if args.command == "status":
        return cmd_status(root, as_json=args.json, vault_rel=args.vault)

    if args.command == "lint":
        errors, warnings = lint_vault(root, vault_rel=args.vault, check_git_drift=args.check_git_drift)
        for w in warnings:
            print(f"WARN  {w}", file=sys.stderr)
        if errors:
            for e in errors:
                print(f"ERROR {e}", file=sys.stderr)
            print(f"FAIL: {len(errors)} lint error(s)", file=sys.stderr)
            return 1
        print(f"PASS: vault lint clean ({len(load_vault(root, args.vault))} cards, {len(warnings)} drift warning(s))")
        return 0

    if args.command == "enforce":
        scoped = [p.strip() for p in args.paths.split(",") if p.strip()]
        report = enforce_vault_rules(root, vault_rel=args.vault, only_paths=scoped or None)
        if args.json:
            print(json.dumps(report, ensure_ascii=False, indent=2))
        else:
            if report["ok"]:
                print(
                    f"PASS: Policy-as-Code enforcement clean ({report['rules_evaluated']} rules, "
                    f"{report['files_scanned']} files scanned, 0 violations)"
                )
            else:
                for v in report["violations"]:
                    print(
                        f"FAIL [{v['rule_id']} -> {v['card_id']}] {v['file']}:{v['line']} — {v['message']} (Fix: {v['fix_hint']})",
                        file=sys.stderr,
                    )
                print(f"FAIL: {len(report['violations'])} policy violation(s)", file=sys.stderr)
        return 0 if report["ok"] else 1

    if args.command == "recall":
        verts = [v.strip() for v in args.vertical.split(",") if v.strip()]
        hits = recall_cards(
            root,
            query=args.query,
            stack=args.stack,
            verticals=verts,
            edit_path=args.path,
            top_k=args.top_k,
            floor=args.floor,
            budget_chars=args.budget_chars,
            include_raw=args.include_raw,
            include_profiles=args.include_profiles,
            vault_rel=args.vault,
        )
        if args.json:
            print(json.dumps({"total": len(hits), "hits": hits}, ensure_ascii=False, indent=2))
        else:
            if not hits:
                print("NO_RECALL: no card cleared scope/floor threshold (0 injected — refusal gate active).")
                return 0
            for idx, h in enumerate(hits, start=1):
                boost = " [1.8x anti-pattern]" if h["explain"]["anti_pattern_boost"] else ""
                anchor = f" [anchor:{','.join(h['explain']['anchor_hits'])}]" if h["explain"]["anchor_hits"] else ""
                print(f"{idx}. [{h['score']}] {h['id']} ({h['asset_type']} / {h['vertical']}){boost}{anchor}")
                print(f"   {h['title']}  ({h['path']})")
                print(f"   排除: {h['when_not_to_use']}")
        return 0

    if args.command == "sync-oks":
        changed, skipped = sync_oks_drafts(root, kb_rel=args.kb, check_only=args.check, vault_rel=args.vault)
        if args.check:
            if changed:
                print("DRIFT detected in kb/oks/drafts/:", ", ".join(changed), file=sys.stderr)
                return 1
            print(f"OK: kb/oks/drafts/ in sync with verified vault anti-patterns (already promoted: {len(skipped)})")
            return 0
        print(f"Synced {len(changed)} draft(s) into {args.kb}/drafts/ (already in wiki: {len(skipped)})")
        for p in changed:
            print(f"  - {p}")
        return 0

    return 2


if __name__ == "__main__":
    raise SystemExit(main())
