#!/usr/bin/env python3
"""Deterministic CLI for the SWE Craft Asset Library (`vault/` & `assets/`).

Zero third-party dependencies (Python 3.10+ stdlib only, including built-in `sqlite3`).
Provides:
  - `status`:          Asset inventory across groups, verticals, statuses, and anchor health.
  - `lint`:            Schema validation, unique ID check, and code_anchors existence/drift verification.
  - `enforce`:         Policy-as-Code enforcement merging `vault/enforcers/rules.json` and `assets/business-modules/*/enforcers.json`.
  - `validate-assets`: Validates `assets/ui-references/*` (W3C tokens) and `assets/business-modules/*` (including live SQLite DDL execution).
  - `recall`:          Scoped, code-anchor boosted, 1.8x anti-pattern weighted, L0-L3 budgeted, TTL-aware recall (`default` | `signal`).
  - `catalog`:         Generates unified `assets/catalog.json` with drift/TTL health and optional telemetry hit counts.
  - `freeze-ui`:       Compiles a UI preset's W3C `tokens.json` into frozen `design-tokens.json` + `design-tokens.css`.
  - `capture-fixup`:   Captures a Human Fixup Diff into a Mode-B OKS draft and appends to `runs/evolution.jsonl`.
  - `sync-oks`:        Deterministic export of verified anti-pattern cards to `kb/oks/drafts/` (Mode-B safe).
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass, field
import datetime as dt
import fnmatch
import json
from pathlib import Path
import re
import shutil
import sqlite3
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
VALID_STATUSES = {"raw", "candidate", "verified", "stale", "deprecated"}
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
DEFAULT_TTL_DAYS = 180
DEFAULT_PREVIEW_CHARS = 220
DEFAULT_TITLE_ONLY_FLOOR = 0.5
SIGNAL_DEFAULT_FLOOR = 0.9
SIGNAL_DEFAULT_TOP_K = 2
FORBIDDEN_SLOP_HEX_RE = re.compile(r"#7[cC]3[aA][eE][dD]")
FORBIDDEN_TRANSITION_ALL_RE = re.compile(r"transition\s*:\s*all\b", re.IGNORECASE)
HEX_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}([0-9a-fA-F]{2})?$")
VALID_W3C_TOKEN_TYPES = {
    "color",
    "dimension",
    "fontFamily",
    "fontWeight",
    "duration",
    "cubicBezier",
    "number",
    "shadow",
    "typography",
    "border",
    "transition",
    "gradient",
}
REQUIRED_W3C_TOKEN_TYPES = {"color", "dimension", "fontFamily", "duration"}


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


def load_all_enforcer_rules(
    repo_root: Path,
    vault_rel: str = "vault",
    assets_rel: str = "assets",
) -> list[dict[str, Any]]:
    rules: list[dict[str, Any]] = []
    vault_rules_file = (repo_root / vault_rel / "enforcers" / "rules.json").resolve()
    if vault_rules_file.exists():
        rules_doc = json.loads(vault_rules_file.read_text(encoding="utf-8"))
        for rule in rules_doc.get("rules", []):
            item = dict(rule)
            item.setdefault("source", f"{vault_rel}/enforcers/rules.json")
            rules.append(item)

    bm_root = (repo_root / assets_rel / "business-modules").resolve()
    if bm_root.exists():
        for enf_file in sorted(bm_root.glob("*/enforcers.json")):
            enf_doc = json.loads(enf_file.read_text(encoding="utf-8"))
            rel_src = enf_file.relative_to(repo_root.resolve()).as_posix()
            for rule in enf_doc.get("rules", []):
                item = dict(rule)
                item.setdefault("source", rel_src)
                rules.append(item)
    return rules


def enforce_vault_rules(
    repo_root: Path,
    vault_rel: str = "vault",
    only_paths: list[str] | None = None,
    assets_rel: str = "assets",
    target_root: Path | None = None,
) -> dict[str, Any]:
    rules = load_all_enforcer_rules(repo_root, vault_rel=vault_rel, assets_rel=assets_rel)
    scan_root = (target_root or repo_root).resolve()
    if not rules:
        return {
            "ok": True,
            "target_root": str(scan_root),
            "rules_evaluated": 0,
            "files_scanned": 0,
            "violations": [],
            "warnings": [],
        }

    violations: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    only_set = {p.strip().lstrip("./") for p in (only_paths or []) if p.strip()}

    # Pre-collect candidate files (skipping .git, node_modules, runs, .venv)
    skip_dirs = {".git", "node_modules", "runs", ".venv", "__pycache__", "bin"}
    all_files: list[str] = []
    for p in scan_root.rglob("*"):
        if not p.is_file():
            continue
        rel_parts = p.relative_to(scan_root).parts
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
            found = enforce_go_4layer_boundaries(scan_root, rule)
        elif kind == "forbid_regex":
            globs = rule.get("globs", [])
            excludes = rule.get("exclude_globs", [])
            rx = re.compile(rule["pattern"])
            for rel in all_files:
                if not matches_any_glob(rel, globs):
                    continue
                if excludes and matches_any_glob(rel, excludes):
                    continue
                text = (scan_root / rel).read_text(encoding="utf-8", errors="replace")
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
        "target_root": str(scan_root),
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


def parse_iso_date(raw: str) -> dt.date | None:
    text = (raw or "").strip()
    if not text:
        return None
    try:
        return dt.date.fromisoformat(text[:10])
    except ValueError:
        return None


def compute_age_days(updated: str, reference_date: dt.date | None = None) -> int | None:
    parsed = parse_iso_date(updated)
    if parsed is None:
        return None
    today = reference_date or dt.date.today()
    return max(0, (today - parsed).days)


def recall_cards(
    repo_root: Path,
    query: str = "",
    stack: str = "",
    verticals: list[str] | None = None,
    edit_path: str = "",
    top_k: int | None = None,
    floor: float | None = None,
    budget_chars: int = 3500,
    per_card_chars: int | None = None,
    preview_chars: int = DEFAULT_PREVIEW_CHARS,
    title_only_floor: float = DEFAULT_TITLE_ONLY_FLOOR,
    mode: str = "default",
    ttl_days: int = DEFAULT_TTL_DAYS,
    include_stale: bool = False,
    include_raw: bool = False,
    include_profiles: bool = False,
    telemetry_file: str | Path | None = None,
    runs_dir: str | Path | None = None,
    vault_rel: str = "vault",
    reference_date: dt.date | None = None,
) -> list[dict[str, Any]]:
    norm_mode = (mode or "default").strip().lower()
    if norm_mode not in {"default", "signal"}:
        raise ValueError(f"unsupported recall mode: {mode}")

    effective_top_k = top_k if top_k is not None else (SIGNAL_DEFAULT_TOP_K if norm_mode == "signal" else 5)
    effective_floor = floor if floor is not None else (SIGNAL_DEFAULT_FLOOR if norm_mode == "signal" else 0.8)
    base_preview_chars = per_card_chars if per_card_chars is not None else preview_chars

    cards = load_vault(repo_root, vault_rel)
    blamed_counts: dict[str, int] = {}
    approved_counts: dict[str, int] = {}
    effective_runs_path: Path | None = None
    if runs_dir:
        rp = Path(runs_dir)
        effective_runs_path = rp if rp.is_absolute() else (repo_root / rp)
    elif telemetry_file:
        tf = Path(telemetry_file)
        effective_runs_path = (tf if tf.is_absolute() else (repo_root / tf)).parent
    if effective_runs_path is not None and effective_runs_path.exists():
        blamed_counts = _load_blamed_asset_counts(effective_runs_path)
        approved_counts = _load_approved_asset_counts(effective_runs_path)
    query_tokens = tokenize(query)
    stack_norm = stack.strip().lower()
    allowed_verticals = {v.strip().lower() for v in (verticals or []) if v.strip()}
    norm_edit_path = edit_path.strip().lstrip("./")
    signal_tags = {
        "anti-pattern",
        "error",
        "debug",
        "debugging",
        "timeout",
        "race",
        "security",
        "sqlite",
        "leak",
        "flaky",
        "triage",
        "retry",
        "recovery",
        "eval",
        "test",
    }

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

        age_days = compute_age_days(card.updated, reference_date=reference_date)
        stale_ttl = bool(ttl_days > 0 and age_days is not None and age_days > ttl_days)
        if (card.status == "stale" or stale_ttl) and not include_stale:
            continue
        blamed_cnt = blamed_counts.get(card.card_id, 0)
        if blamed_cnt >= 1 and not include_stale:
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
        approved_cnt = approved_counts.get(card.card_id, 0)
        approved_boost = round(min(0.6, 0.15 * approved_cnt), 3) if (score > 0 and approved_cnt > 0) else 0.0
        score += approved_boost

        if norm_mode == "signal":
            is_troubleshoot = card.asset_type == "anti-pattern" or bool(set(card.tags) & signal_tags) or bool(anchor_hits)
            if not is_troubleshoot:
                continue

        if score < effective_floor:
            continue

        all_matched = sorted(set(matched_title) | set(matched_tags) | set(matched_body))
        scored.append(
            (
                round(score, 3),
                card,
                {
                    "mode": norm_mode,
                    "matched_terms": all_matched[:12],
                    "anchor_hits": anchor_hits,
                    "anti_pattern_boost": boosted,
                    "approved_boost": approved_boost,
                    "blamed_count": blamed_cnt,
                    "base_score": round(base_score, 3),
                    "anchor_bonus": anchor_bonus,
                    "age_days": age_days,
                    "stale_ttl": stale_ttl,
                },
            )
        )

    scored.sort(key=lambda item: (-item[0], item[1].card_id))

    results: list[dict[str, Any]] = []
    used_chars = 0
    for score, card, explain in scored[: max(1, effective_top_k)]:
        compact_body = re.sub(r"\n{3,}", "\n\n", card.body.strip())
        if score < title_only_floor:
            disclosure_level = "L0"
            preview = ""
        else:
            if explain["anchor_hits"] or score >= 4.0:
                disclosure_level = "L3"
                target_chars = max(base_preview_chars * 3, 600)
            elif score >= max(title_only_floor * 2.0, 1.8):
                disclosure_level = "L2"
                target_chars = max(base_preview_chars * 2, base_preview_chars)
            else:
                disclosure_level = "L1"
                target_chars = base_preview_chars

            remaining = budget_chars - used_chars
            if remaining <= 0 and results:
                break
            if results and remaining < min(target_chars, 80):
                disclosure_level = "L0"
                preview = ""
            else:
                cap = min(target_chars, max(remaining, base_preview_chars if not results else remaining))
                preview = compact_body[:cap]
                if len(compact_body) > cap:
                    preview = preview.rstrip() + " ..."
                if used_chars + len(preview) > budget_chars and results:
                    disclosure_level = "L0"
                    preview = ""

        used_chars += len(preview)
        explain["disclosure_level"] = disclosure_level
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
                "disclosure_level": disclosure_level,
                "stale_ttl": explain["stale_ttl"],
                "explain": explain,
                "preview": preview,
            }
        )

    if telemetry_file:
        tpath = Path(telemetry_file)
        if not tpath.is_absolute():
            tpath = (repo_root / tpath).resolve()
        tpath.parent.mkdir(parents=True, exist_ok=True)
        record = {
            "timestamp": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "mode": norm_mode,
            "query": query[:200],
            "stack": stack_norm,
            "edit_path": norm_edit_path,
            "floor": effective_floor,
            "top_k": effective_top_k,
            "hit_count": len(results),
            "hit_ids": [h["id"] for h in results],
            "disclosure_levels": [h["disclosure_level"] for h in results],
        }
        with tpath.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(record, ensure_ascii=False) + "\n")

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


def to_kebab_case(segment: str) -> str:
    step1 = re.sub(r"([a-z0-9])([A-Z])", r"\1-\2", segment)
    step2 = re.sub(r"[^a-zA-Z0-9]+", "-", step1)
    return step2.strip("-").lower()


def flatten_w3c_tokens(
    node: Any,
    prefix: tuple[str, ...] = (),
) -> tuple[list[dict[str, Any]], set[str], list[str]]:
    tokens: list[dict[str, Any]] = []
    seen_types: set[str] = set()
    errors: list[str] = []

    if not isinstance(node, dict):
        errors.append(f"token node at `{'.'.join(prefix) or '<root>'}` must be an object")
        return tokens, seen_types, errors

    if "$value" in node or "$type" in node:
        path_label = ".".join(prefix) or "<root>"
        if "$value" not in node:
            errors.append(f"token `{path_label}` missing `$value`")
            return tokens, seen_types, errors
        if "$type" not in node:
            errors.append(f"token `{path_label}` missing `$type`")
            return tokens, seen_types, errors
        tok_type = str(node["$type"]).strip()
        if tok_type not in VALID_W3C_TOKEN_TYPES:
            errors.append(f"token `{path_label}` has invalid `$type` `{tok_type}`")
            return tokens, seen_types, errors
        val = node["$value"]
        if tok_type == "fontFamily" and isinstance(val, list):
            css_val = ", ".join(f'"{item}"' if " " in str(item) else str(item) for item in val)
        else:
            css_val = str(val)
        if FORBIDDEN_SLOP_HEX_RE.search(css_val):
            errors.append(f"token `{path_label}` contains forbidden AI-slop color `#7C3AED`")
        css_var = "--" + "-".join(to_kebab_case(part) for part in prefix if part)
        seen_types.add(tok_type)
        tokens.append(
            {
                "path": path_label,
                "css_var": css_var,
                "type": tok_type,
                "value": val,
                "css_value": css_val,
            }
        )
        return tokens, seen_types, errors

    for key, child in node.items():
        if key.startswith("$"):
            continue
        sub_tokens, sub_types, sub_errors = flatten_w3c_tokens(child, prefix + (key,))
        tokens.extend(sub_tokens)
        seen_types.update(sub_types)
        errors.extend(sub_errors)
    return tokens, seen_types, errors


def validate_assets(repo_root: Path, assets_rel: str = "assets") -> dict[str, Any]:
    assets_dir = (repo_root / assets_rel).resolve()
    errors: list[str] = []
    warnings: list[str] = []
    ui_checked = 0
    bm_checked = 0
    sql_tables_verified = 0
    scaffolds_verified = 0
    gofmt_bin = shutil.which("gofmt")

    ui_root = assets_dir / "ui-references"
    if not ui_root.exists():
        errors.append(f"Missing UI references directory `{assets_rel}/ui-references/`")
    else:
        preset_dirs = sorted([d for d in ui_root.iterdir() if d.is_dir() and not d.name.startswith(".")])
        if not preset_dirs:
            errors.append(f"No UI preset directories found under `{assets_rel}/ui-references/`")

        ui_catalog_path = ui_root / "catalog.json"
        if ui_catalog_path.exists():
            try:
                cat_doc = json.loads(ui_catalog_path.read_text(encoding="utf-8"))
                indexed_ids = {str(p.get("id", "")).strip() for p in cat_doc.get("presets", []) if isinstance(p, dict)}
                dir_ids = {d.name for d in preset_dirs}
                for missing_dir in sorted(indexed_ids - dir_ids):
                    errors.append(f"{assets_rel}/ui-references/catalog.json: indexed preset `{missing_dir}` directory missing")
            except Exception as exc:
                errors.append(f"{assets_rel}/ui-references/catalog.json: invalid JSON ({exc})")

        for pdir in preset_dirs:
            ui_checked += 1
            rel_dir = f"{assets_rel}/ui-references/{pdir.name}"

            # 1. preset.json
            preset_file = pdir / "preset.json"
            if not preset_file.exists():
                errors.append(f"{rel_dir}: missing `preset.json`")
            else:
                try:
                    preset_doc = json.loads(preset_file.read_text(encoding="utf-8"))
                    for field_name in ("id", "title", "archetype", "best_for", "when_not_to_use", "preview_swatches", "owner", "ttl_days", "updated"):
                        val = preset_doc.get(field_name)
                        if val is None or val == "" or (isinstance(val, list) and not val):
                            errors.append(f"{rel_dir}/preset.json: missing required field `{field_name}`")
                    if str(preset_doc.get("id", "")).strip() != pdir.name:
                        errors.append(f"{rel_dir}/preset.json: `id` must match folder name `{pdir.name}`")
                    swatches = preset_doc.get("preview_swatches", [])
                    if not isinstance(swatches, list) or len(swatches) != 5:
                        errors.append(f"{rel_dir}/preset.json: `preview_swatches` must contain exactly 5 hex colors")
                    else:
                        for sw in swatches:
                            sw_s = str(sw).strip()
                            if not HEX_COLOR_RE.match(sw_s):
                                errors.append(f"{rel_dir}/preset.json: invalid hex swatch `{sw_s}`")
                            if FORBIDDEN_SLOP_HEX_RE.search(sw_s):
                                errors.append(f"{rel_dir}/preset.json: forbidden `#7C3AED` swatch detected")
                except Exception as exc:
                    errors.append(f"{rel_dir}/preset.json: invalid JSON ({exc})")

            # 2. tokens.json
            tokens_file = pdir / "tokens.json"
            if not tokens_file.exists():
                errors.append(f"{rel_dir}: missing `tokens.json`")
            else:
                raw_tokens = tokens_file.read_text(encoding="utf-8")
                if FORBIDDEN_SLOP_HEX_RE.search(raw_tokens):
                    errors.append(f"{rel_dir}/tokens.json: forbidden `#7C3AED` color detected")
                try:
                    tok_doc = json.loads(raw_tokens)
                    flat_tokens, seen_types, tok_errs = flatten_w3c_tokens(tok_doc)
                    for te in tok_errs:
                        errors.append(f"{rel_dir}/tokens.json: {te}")
                    if not flat_tokens:
                        errors.append(f"{rel_dir}/tokens.json: no W3C `$value`/`$type` tokens found")
                    missing_types = sorted(REQUIRED_W3C_TOKEN_TYPES - seen_types)
                    if missing_types:
                        errors.append(f"{rel_dir}/tokens.json: missing required W3C token types: {', '.join(missing_types)}")
                except Exception as exc:
                    errors.append(f"{rel_dir}/tokens.json: invalid JSON ({exc})")

            # 3. sources.json
            sources_file = pdir / "sources.json"
            if not sources_file.exists():
                errors.append(f"{rel_dir}: missing `sources.json`")
            else:
                try:
                    src_doc = json.loads(sources_file.read_text(encoding="utf-8"))
                    reg_url = str(src_doc.get("registry_standard", "")).strip()
                    if not reg_url.startswith(("https://", "http://")):
                        errors.append(f"{rel_dir}/sources.json: `registry_standard` must be an http(s) URL")
                    systems = src_doc.get("design_systems")
                    if not isinstance(systems, list) or not systems:
                        errors.append(f"{rel_dir}/sources.json: `design_systems` must be a non-empty list")
                    else:
                        for entry in systems:
                            url = str((entry or {}).get("url", "")).strip()
                            if not url.startswith(("https://", "http://")):
                                errors.append(f"{rel_dir}/sources.json: design_systems entry missing valid http(s) `url`")
                    mobbin = src_doc.get("mobbin_links")
                    if not isinstance(mobbin, list):
                        errors.append(f"{rel_dir}/sources.json: `mobbin_links` must be a list (empty `[]` allowed)")
                except Exception as exc:
                    errors.append(f"{rel_dir}/sources.json: invalid JSON ({exc})")

            # 4. blocks/*.html + blocks/*.css
            blocks_dir = pdir / "blocks"
            if not blocks_dir.exists() or not blocks_dir.is_dir():
                errors.append(f"{rel_dir}: missing `blocks/` directory")
            else:
                html_files = sorted(blocks_dir.glob("*.html"))
                css_files = sorted(blocks_dir.glob("*.css"))
                if not html_files:
                    errors.append(f"{rel_dir}/blocks/: missing `.html` reference block")
                if not css_files:
                    errors.append(f"{rel_dir}/blocks/: missing `.css` reference block")
                for css_file in css_files:
                    css_text = css_file.read_text(encoding="utf-8", errors="replace")
                    if FORBIDDEN_SLOP_HEX_RE.search(css_text):
                        errors.append(f"{rel_dir}/blocks/{css_file.name}: forbidden `#7C3AED` detected")
                    if FORBIDDEN_TRANSITION_ALL_RE.search(css_text):
                        errors.append(f"{rel_dir}/blocks/{css_file.name}: forbidden `transition: all` detected")
                    if ":nth-child(" in css_text:
                        errors.append(f"{rel_dir}/blocks/{css_file.name}: forbidden `:nth-child(` selector detected")
                for html_file in html_files:
                    html_text = html_file.read_text(encoding="utf-8", errors="replace")
                    if FORBIDDEN_SLOP_HEX_RE.search(html_text):
                        errors.append(f"{rel_dir}/blocks/{html_file.name}: forbidden `#7C3AED` detected")
                    if re.search(r"[👍👎↩🚀🔥✨🎉]", html_text):
                        errors.append(f"{rel_dir}/blocks/{html_file.name}: forbidden emoji in UI reference block")

    bm_root = assets_dir / "business-modules"
    if not bm_root.exists():
        errors.append(f"Missing business modules directory `{assets_rel}/business-modules/`")
    else:
        module_dirs = sorted([d for d in bm_root.iterdir() if d.is_dir() and not d.name.startswith(".")])
        if not module_dirs:
            errors.append(f"No business module directories found under `{assets_rel}/business-modules/`")

        for mdir in module_dirs:
            bm_checked += 1
            rel_dir = f"{assets_rel}/business-modules/{mdir.name}"

            # 1. blueprint.md
            bp_file = mdir / "blueprint.md"
            if not bp_file.exists() or not bp_file.read_text(encoding="utf-8", errors="replace").strip():
                errors.append(f"{rel_dir}: missing or empty `blueprint.md`")

            # 2. module.manifest.json
            manifest_file = mdir / "module.manifest.json"
            owned_tables: list[str] = []
            if not manifest_file.exists():
                errors.append(f"{rel_dir}: missing `module.manifest.json`")
            else:
                try:
                    man = json.loads(manifest_file.read_text(encoding="utf-8"))
                    if man.get("schema_version") != "auto-research.business-module/v0.1":
                        errors.append(f"{rel_dir}/module.manifest.json: unexpected `schema_version`")
                    if str(man.get("module_id", "")).strip() != mdir.name:
                        errors.append(f"{rel_dir}/module.manifest.json: `module_id` must match folder `{mdir.name}`")
                    for req in ("domain", "owner", "ttl_days", "updated", "public_api", "owned_tables", "reference_repos"):
                        val = man.get(req)
                        if val is None or val == "" or (isinstance(val, list) and not val):
                            errors.append(f"{rel_dir}/module.manifest.json: missing required field `{req}`")
                    for list_field in ("published_events", "subscribed_events"):
                        if not isinstance(man.get(list_field), list):
                            errors.append(f"{rel_dir}/module.manifest.json: `{list_field}` must be a list")
                    owned_tables = [str(t).strip() for t in man.get("owned_tables", []) if str(t).strip()]
                    for ref in man.get("reference_repos", []):
                        rurl = str((ref or {}).get("url", "")).strip()
                        if not rurl.startswith(("https://", "http://")):
                            errors.append(f"{rel_dir}/module.manifest.json: reference_repos entry missing valid http(s) URL")
                    for anchor in man.get("code_anchors", []) or []:
                        anchor_path = (repo_root / str(anchor)).resolve()
                        try:
                            anchor_path.relative_to(repo_root.resolve())
                        except ValueError:
                            errors.append(f"{rel_dir}/module.manifest.json: code_anchor `{anchor}` escapes repo root")
                            continue
                        if not anchor_path.exists():
                            errors.append(f"{rel_dir}/module.manifest.json: missing code_anchor `{anchor}`")
                except Exception as exc:
                    errors.append(f"{rel_dir}/module.manifest.json: invalid JSON ({exc})")

            # 3. contracts/api.schema.json
            schema_json_file = mdir / "contracts" / "api.schema.json"
            if not schema_json_file.exists():
                errors.append(f"{rel_dir}: missing `contracts/api.schema.json`")
            else:
                try:
                    api_schema = json.loads(schema_json_file.read_text(encoding="utf-8"))
                    if not isinstance(api_schema, dict) or "$schema" not in api_schema or "properties" not in api_schema:
                        errors.append(f"{rel_dir}/contracts/api.schema.json: must be a valid JSON Schema object with `$schema` and `properties`")
                except Exception as exc:
                    errors.append(f"{rel_dir}/contracts/api.schema.json: invalid JSON ({exc})")

            # 4. enforcers.json
            enf_file = mdir / "enforcers.json"
            if not enf_file.exists():
                errors.append(f"{rel_dir}: missing `enforcers.json`")
            else:
                try:
                    enf_doc = json.loads(enf_file.read_text(encoding="utf-8"))
                    rules = enf_doc.get("rules")
                    if not isinstance(rules, list) or not rules:
                        errors.append(f"{rel_dir}/enforcers.json: `rules` must be a non-empty list")
                    else:
                        for rule in rules:
                            if not rule.get("rule_id") or not rule.get("message"):
                                errors.append(f"{rel_dir}/enforcers.json: rule missing `rule_id` or `message`")
                            if rule.get("kind") == "forbid_regex":
                                try:
                                    re.compile(str(rule.get("pattern", "")))
                                except re.error as rx_err:
                                    errors.append(f"{rel_dir}/enforcers.json: rule `{rule.get('rule_id')}` invalid regex ({rx_err})")
                except Exception as exc:
                    errors.append(f"{rel_dir}/enforcers.json: invalid JSON ({exc})")

            # 5. acceptance_matrix.json
            acc_file = mdir / "acceptance_matrix.json"
            if not acc_file.exists():
                errors.append(f"{rel_dir}: missing `acceptance_matrix.json`")
            else:
                try:
                    acc_doc = json.loads(acc_file.read_text(encoding="utf-8"))
                    cases = acc_doc.get("cases")
                    if not isinstance(cases, list) or not cases:
                        errors.append(f"{rel_dir}/acceptance_matrix.json: `cases` must be a non-empty list")
                    else:
                        for case in cases:
                            for ck in ("case_id", "scenario", "expected_status_or_invariant", "must_fail_without_guard"):
                                if not str((case or {}).get(ck, "")).strip():
                                    errors.append(f"{rel_dir}/acceptance_matrix.json: case missing `{ck}`")
                except Exception as exc:
                    errors.append(f"{rel_dir}/acceptance_matrix.json: invalid JSON ({exc})")

            # 6. schema.sql — execute live inside in-memory SQLite 3 and assert owned_tables exist!
            sql_file = mdir / "schema.sql"
            if not sql_file.exists():
                errors.append(f"{rel_dir}: missing `schema.sql`")
            else:
                sql_text = sql_file.read_text(encoding="utf-8")
                if not sql_text.strip():
                    errors.append(f"{rel_dir}/schema.sql: file is empty")
                else:
                    conn = sqlite3.connect(":memory:")
                    try:
                        conn.executescript(sql_text)
                        cur = conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
                        created_tables = {str(row[0]) for row in cur.fetchall()}
                        for tbl in owned_tables:
                            if tbl not in created_tables:
                                errors.append(
                                    f"{rel_dir}/schema.sql: declared owned_table `{tbl}` was not created by schema.sql"
                                )
                            else:
                                sql_tables_verified += 1
                    except sqlite3.Error as sql_err:
                        errors.append(f"{rel_dir}/schema.sql: SQLite execution error ({sql_err})")
                    finally:
                        conn.close()

            # 7. scaffolds/ — reusable Go + TypeScript snippets checked for hygiene & syntax
            scaffolds_dir = mdir / "scaffolds"
            if not scaffolds_dir.exists() or not scaffolds_dir.is_dir():
                errors.append(f"{rel_dir}: missing `scaffolds/` directory")
            else:
                go_scaffolds = sorted(scaffolds_dir.glob("*.go"))
                ts_scaffolds = sorted(scaffolds_dir.glob("*.ts"))
                if not go_scaffolds:
                    errors.append(f"{rel_dir}/scaffolds/: missing reusable `.go` scaffold")
                if not ts_scaffolds:
                    errors.append(f"{rel_dir}/scaffolds/: missing reusable `.ts` scaffold")

                for go_file in go_scaffolds:
                    go_src = go_file.read_text(encoding="utf-8", errors="replace")
                    if not go_src.strip():
                        errors.append(f"{rel_dir}/scaffolds/{go_file.name}: file is empty")
                        continue
                    if not re.search(r"(?m)^\s*package\s+[a-z][a-z0-9_]*\b", go_src):
                        errors.append(f"{rel_dir}/scaffolds/{go_file.name}: missing Go `package` declaration")
                    if re.search(r"\bhttp\.(DefaultClient|Get|Post|Head)\b", go_src):
                        errors.append(f"{rel_dir}/scaffolds/{go_file.name}: forbidden `http.DefaultClient` / `http.Get`")
                    if re.search(r"\bos\.(Getenv|LookupEnv)\(", go_src):
                        errors.append(f"{rel_dir}/scaffolds/{go_file.name}: forbidden `os.Getenv` in reusable module scaffold")
                    if re.search(r"InsecureSkipVerify\s*:\s*true", go_src):
                        errors.append(f"{rel_dir}/scaffolds/{go_file.name}: forbidden `InsecureSkipVerify: true`")
                    if re.search(r"\bParseUnverified\(", go_src):
                        errors.append(f"{rel_dir}/scaffolds/{go_file.name}: forbidden `ParseUnverified(`")
                    if gofmt_bin:
                        try:
                            proc = subprocess.run(
                                [gofmt_bin, "-e", str(go_file)],
                                capture_output=True,
                                text=True,
                                timeout=5,
                                check=False,
                            )
                            if proc.returncode != 0:
                                errors.append(
                                    f"{rel_dir}/scaffolds/{go_file.name}: Go syntax error ({proc.stderr.strip()})"
                                )
                        except (OSError, subprocess.SubprocessError) as fmt_err:
                            warnings.append(f"{rel_dir}/scaffolds/{go_file.name}: gofmt skipped ({fmt_err})")
                    scaffolds_verified += 1

                for ts_file in ts_scaffolds:
                    ts_src = ts_file.read_text(encoding="utf-8", errors="replace")
                    if not ts_src.strip():
                        errors.append(f"{rel_dir}/scaffolds/{ts_file.name}: file is empty")
                        continue
                    if not re.search(r"(?m)^\s*export\s+(?:interface|type|class|function|async\s+function|const|enum)\b", ts_src):
                        errors.append(f"{rel_dir}/scaffolds/{ts_file.name}: missing TypeScript `export` symbol")
                    if FORBIDDEN_SLOP_HEX_RE.search(ts_src):
                        errors.append(f"{rel_dir}/scaffolds/{ts_file.name}: forbidden `#7C3AED`")
                    if re.search(r"\beval\(|\bnew\s+Function\(|\bdocument\.write\(", ts_src):
                        errors.append(f"{rel_dir}/scaffolds/{ts_file.name}: forbidden dynamic code execution")
                    if re.search(r"@ts-ignore|@ts-nocheck|\bas\s+any\b", ts_src):
                        errors.append(f"{rel_dir}/scaffolds/{ts_file.name}: forbidden `@ts-ignore` / `as any`")
                    scaffolds_verified += 1

    return {
        "ok": len(errors) == 0,
        "ui_presets_checked": ui_checked,
        "business_modules_checked": bm_checked,
        "sql_tables_verified": sql_tables_verified,
        "scaffolds_verified": scaffolds_verified,
        "errors": errors,
        "warnings": warnings,
    }


def freeze_ui_preset(
    repo_root: Path,
    preset_id: str,
    out_dir: str | Path,
    assets_rel: str = "assets",
) -> dict[str, Any]:
    preset_dir = (repo_root / assets_rel / "ui-references" / preset_id).resolve()
    tokens_file = preset_dir / "tokens.json"
    if not tokens_file.exists():
        raise FileNotFoundError(f"UI preset tokens not found: {tokens_file}")

    raw_text = tokens_file.read_text(encoding="utf-8")
    if FORBIDDEN_SLOP_HEX_RE.search(raw_text):
        raise ValueError(f"Preset `{preset_id}` tokens.json contains forbidden `#7C3AED` color")
    tokens_doc = json.loads(raw_text)
    flat_tokens, seen_types, tok_errs = flatten_w3c_tokens(tokens_doc)
    if tok_errs:
        raise ValueError(f"Invalid W3C tokens in `{preset_id}`: {'; '.join(tok_errs)}")
    if not flat_tokens:
        raise ValueError(f"Preset `{preset_id}` contains zero W3C tokens")

    target_dir = Path(out_dir)
    if not target_dir.is_absolute():
        target_dir = (repo_root / target_dir).resolve()
    target_dir.mkdir(parents=True, exist_ok=True)

    json_out = target_dir / "design-tokens.json"
    css_out = target_dir / "design-tokens.css"

    json_out.write_text(json.dumps(tokens_doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    css_lines = [
        f"/* Frozen design tokens generated from assets/ui-references/{preset_id}/tokens.json */",
        "/* Do not hand-edit generated variables; re-run `python3 scripts/swe_vault.py freeze-ui`. */",
        ":root {",
    ]
    for tok in sorted(flat_tokens, key=lambda item: item["css_var"]):
        css_lines.append(f"  {tok['css_var']}: {tok['css_value']};")
    css_lines.append("}")
    css_out.write_text("\n".join(css_lines) + "\n", encoding="utf-8")

    return {
        "ok": True,
        "preset_id": preset_id,
        "tokens_count": len(flat_tokens),
        "token_types": sorted(seen_types),
        "json_path": str(json_out),
        "css_path": str(css_out),
    }


def _resolve_asset_dir_selector(base_dir: Path, selector: str, kind_label: str) -> Path:
    sel = (selector or "").strip()
    if not sel:
        raise ValueError(f"Empty {kind_label} selector")
    candidates = sorted([d for d in base_dir.iterdir() if d.is_dir() and not d.name.startswith(".")]) if base_dir.exists() else []
    for cand in candidates:
        if cand.name == sel:
            return cand
    prefix_matches = [cand for cand in candidates if cand.name.startswith(sel + "-") or cand.name.startswith(sel)]
    if len(prefix_matches) == 1:
        return prefix_matches[0]
    if len(prefix_matches) > 1:
        names = ", ".join(c.name for c in prefix_matches)
        raise ValueError(f"Ambiguous {kind_label} selector `{sel}` matches multiple directories: {names}")
    avail = ", ".join(c.name for c in candidates)
    raise FileNotFoundError(f"Unknown {kind_label} `{sel}` (available: {avail})")


def scaffold_project(
    repo_root: Path,
    out_dir: str | Path,
    project_id: str | None = None,
    ui_preset: str = "05-obsidian-pro-dark-studio",
    module_selectors: list[str] | None = None,
    overwrite: bool = False,
    assets_rel: str = "assets",
) -> dict[str, Any]:
    """Instantiate selected UI preset + business modules + verified project-harness.json into out_dir."""
    target_dir = Path(out_dir)
    if not target_dir.is_absolute():
        target_dir = (repo_root / target_dir).resolve()
    else:
        target_dir = target_dir.resolve()

    if target_dir.exists() and any(target_dir.iterdir()) and not overwrite:
        raise FileExistsError(f"Target directory already exists and is non-empty (pass --overwrite): {target_dir}")

    ui_root = (repo_root / assets_rel / "ui-references").resolve()
    preset_dir = _resolve_asset_dir_selector(ui_root, ui_preset, "UI preset")
    resolved_preset = preset_dir.name

    bm_root = (repo_root / assets_rel / "business-modules").resolve()
    raw_selectors = [s.strip() for s in (module_selectors or ["01-iam-workspace"]) if s and s.strip()]
    if not raw_selectors:
        raw_selectors = ["01-iam-workspace"]

    resolved_modules: list[str] = []
    module_dirs: list[Path] = []
    seen_mod: set[str] = set()
    for sel in raw_selectors:
        mdir = _resolve_asset_dir_selector(bm_root, sel, "business module")
        if mdir.name not in seen_mod:
            seen_mod.add(mdir.name)
            resolved_modules.append(mdir.name)
            module_dirs.append(mdir)

    resolved_project_id = (project_id or "").strip() or to_kebab_case(target_dir.name) or "scaffolded-project"
    target_dir.mkdir(parents=True, exist_ok=True)

    # 1. Freeze UI tokens & copy UI blocks
    ui_out = target_dir / "ui"
    freeze_res = freeze_ui_preset(repo_root, resolved_preset, ui_out, assets_rel=assets_rel)
    blocks_src = preset_dir / "blocks"
    blocks_copied: list[str] = []
    if blocks_src.exists():
        blocks_dst = ui_out / "blocks"
        blocks_dst.mkdir(parents=True, exist_ok=True)
        for item in sorted(blocks_src.iterdir()):
            if item.is_file():
                shutil.copy2(item, blocks_dst / item.name)
                blocks_copied.append(f"ui/blocks/{item.name}")

    # 2. Stage migrations, executable scaffolds & contracts, and verify SQLite WAL composition
    migrations_dir = target_dir / "db" / "migrations"
    migrations_dir.mkdir(parents=True, exist_ok=True)
    contracts_dir = target_dir / "contracts"
    contracts_dir.mkdir(parents=True, exist_ok=True)
    scaffolds_root = target_dir / "scaffolds"
    scaffolds_root.mkdir(parents=True, exist_ok=True)

    migration_files: list[str] = []
    scaffold_files: list[str] = []
    contract_files: list[str] = []
    combined_tables: list[str] = []

    conn = sqlite3.connect(":memory:")
    try:
        conn.execute("PRAGMA foreign_keys = ON;")
        for idx, mdir in enumerate(module_dirs, start=1):
            schema_file = mdir / "schema.sql"
            if not schema_file.exists():
                raise FileNotFoundError(f"Business module `{mdir.name}` missing schema.sql")
            sql_text = schema_file.read_text(encoding="utf-8")
            conn.executescript(sql_text)

            mig_name = f"{idx:03d}_{mdir.name.replace('-', '_')}.sql"
            shutil.copy2(schema_file, migrations_dir / mig_name)
            migration_files.append(f"db/migrations/{mig_name}")

            api_schema = mdir / "contracts" / "api.schema.json"
            if api_schema.exists():
                cname = f"{mdir.name}.api.schema.json"
                shutil.copy2(api_schema, contracts_dir / cname)
                contract_files.append(f"contracts/{cname}")

            mod_scaffolds = mdir / "scaffolds"
            if mod_scaffolds.exists():
                dst_mod_scaffolds = scaffolds_root / mdir.name
                dst_mod_scaffolds.mkdir(parents=True, exist_ok=True)
                for sfile in sorted(mod_scaffolds.iterdir()):
                    if sfile.is_file():
                        shutil.copy2(sfile, dst_mod_scaffolds / sfile.name)
                        scaffold_files.append(f"scaffolds/{mdir.name}/{sfile.name}")

        rows = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
        ).fetchall()
        combined_tables = [r[0] for r in rows]
    finally:
        conn.close()

    # 3. Write runnable stdlib migration verifier script & valid project-harness.json
    scripts_dir = target_dir / "scripts"
    scripts_dir.mkdir(parents=True, exist_ok=True)
    verifier_path = scripts_dir / "verify_migrations.py"
    verifier_src = '''#!/usr/bin/env python3
"""Apply and verify scaffolded SQLite WAL migrations."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sqlite3


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify SQLite migrations in db/migrations/")
    parser.add_argument("--db", default="runs/app.sqlite3", help="Target SQLite database file")
    parser.add_argument("--memory", action="store_true", help="Run against in-memory SQLite")
    args = parser.parse_args()

    root = Path(__file__).resolve().parents[1]
    migrations = sorted((root / "db" / "migrations").glob("*.sql"))
    if args.memory:
        conn = sqlite3.connect(":memory:")
    else:
        db_path = (root / args.db).resolve() if not Path(args.db).is_absolute() else Path(args.db)
        db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(db_path))
        conn.execute("PRAGMA journal_mode = WAL;")
        conn.execute("PRAGMA busy_timeout = 10000;")

    try:
        conn.execute("PRAGMA foreign_keys = ON;")
        for mfile in migrations:
            conn.executescript(mfile.read_text(encoding="utf-8"))
        tables = [
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
            ).fetchall()
        ]
    finally:
        conn.close()

    print(json.dumps({"ok": True, "migrations": len(migrations), "tables": tables}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
'''
    verifier_path.write_text(verifier_src, encoding="utf-8")
    verifier_path.chmod(0o755)

    harness_doc = {
        "schema_version": "auto-research.project-harness/v0.1",
        "project_id": resolved_project_id,
        "domain_pack": "swe",
        "ui_preset": resolved_preset,
        "enabled_business_modules": resolved_modules,
        "mounted_verticals": ["swe-core", "swe-backend", "swe-web"],
        "non_goal_keywords": [],
        "immutable_judge_paths": ["project-harness.json", "contracts", "scripts/verify_migrations.py"],
        "commands": {
            "setup": ["python3", "scripts/verify_migrations.py", "--memory"],
            "migrate": ["python3", "scripts/verify_migrations.py", "--db", "runs/app.sqlite3"],
            "test": ["python3", "scripts/verify_migrations.py", "--memory"],
        },
        "gates": [
            {
                "level": "L1",
                "name": "sqlite-migrations-check",
                "argv": ["python3", "scripts/verify_migrations.py", "--memory"],
                "timeout_sec": 30,
            }
        ],
        "budget": {
            "max_run_usd": 1.0,
            "daily_cap_usd": 5.0,
            "max_consecutive_same_error": 2,
        },
    }
    harness_path = target_dir / "project-harness.json"
    harness_path.write_text(json.dumps(harness_doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    readme_lines = [
        f"# {resolved_project_id}",
        "",
        f"- UI Preset: `{resolved_preset}` (`{freeze_res['tokens_count']}` tokens frozen in `ui/design-tokens.css`)",
        f"- Business Modules ({len(resolved_modules)}): {', '.join(f'`{m}`' for m in resolved_modules)}",
        f"- Verified SQLite Tables ({len(combined_tables)}): {', '.join(f'`{t}`' for t in combined_tables)}",
        "",
        "## Quick Verify",
        "",
        "```bash",
        "python3 scripts/verify_migrations.py --memory",
        "```",
    ]
    (target_dir / "README.md").write_text("\n".join(readme_lines) + "\n", encoding="utf-8")

    return {
        "ok": True,
        "out_dir": str(target_dir),
        "project_id": resolved_project_id,
        "ui_preset": resolved_preset,
        "tokens_count": freeze_res["tokens_count"],
        "modules": resolved_modules,
        "tables_verified": combined_tables,
        "migration_files": migration_files,
        "scaffold_files": scaffold_files,
        "contract_files": contract_files,
        "ui_blocks": blocks_copied,
        "project_harness": "project-harness.json",
    }


def load_telemetry_hit_counts(repo_root: Path, telemetry_rel: str = "runs/asset-telemetry.jsonl") -> tuple[dict[str, int], bool]:
    tfile = (repo_root / telemetry_rel).resolve()
    if not tfile.exists():
        return {}, False
    counts: dict[str, int] = {}
    for line in tfile.read_text(encoding="utf-8", errors="replace").splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        try:
            rec = json.loads(stripped)
        except json.JSONDecodeError:
            continue
        for key in ("hit_ids", "asset_ids"):
            vals = rec.get(key)
            if isinstance(vals, list):
                for aid in vals:
                    aid_s = str(aid).strip()
                    if aid_s:
                        counts[aid_s] = counts.get(aid_s, 0) + 1
        single_id = str(rec.get("asset_id", "")).strip()
        if single_id:
            counts[single_id] = counts.get(single_id, 0) + 1
    return counts, True


def compute_health(
    updated: str,
    ttl_days: int,
    missing_anchors: int = 0,
    drift_commits: int = 0,
    status: str = "verified",
    reference_date: dt.date | None = None,
) -> tuple[str, int | None]:
    age_days = compute_age_days(updated, reference_date=reference_date)
    if status == "stale" or missing_anchors > 0 or (age_days is not None and ttl_days > 0 and age_days > ttl_days):
        return "red", age_days
    if drift_commits > 0 or status == "raw" or (age_days is not None and ttl_days > 0 and age_days > int(ttl_days * 0.75)):
        return "yellow", age_days
    return "green", age_days


def build_asset_catalog(
    repo_root: Path,
    out_path: str | Path | None = None,
    vault_rel: str = "vault",
    assets_rel: str = "assets",
    telemetry_rel: str = "runs/asset-telemetry.jsonl",
    default_ttl_days: int = DEFAULT_TTL_DAYS,
    reference_date: dt.date | None = None,
) -> dict[str, Any]:
    hit_counts, telemetry_present = load_telemetry_hit_counts(repo_root, telemetry_rel=telemetry_rel)

    # 1. UI references
    ui_entries: list[dict[str, Any]] = []
    ui_root = (repo_root / assets_rel / "ui-references").resolve()
    if ui_root.exists():
        for pdir in sorted([d for d in ui_root.iterdir() if d.is_dir() and not d.name.startswith(".")]):
            pfile = pdir / "preset.json"
            if not pfile.exists():
                continue
            pdoc = json.loads(pfile.read_text(encoding="utf-8"))
            pid = str(pdoc.get("id", pdir.name))
            ttl = int(pdoc.get("ttl_days", 90) or 90)
            updated = str(pdoc.get("updated", ""))
            health, age_days = compute_health(updated, ttl, reference_date=reference_date)
            blocks = sorted([b.name for b in (pdir / "blocks").glob("*") if b.is_file()]) if (pdir / "blocks").exists() else []
            design_systems: list[Any] = []
            sfile = pdir / "sources.json"
            if sfile.exists():
                try:
                    sdoc = json.loads(sfile.read_text(encoding="utf-8"))
                    if isinstance(sdoc.get("design_systems"), list):
                        design_systems = sdoc["design_systems"]
                except json.JSONDecodeError:
                    pass
            ui_entries.append(
                {
                    "id": pid,
                    "title": pdoc.get("title", ""),
                    "archetype": pdoc.get("archetype", ""),
                    "best_for": pdoc.get("best_for", ""),
                    "when_not_to_use": pdoc.get("when_not_to_use", ""),
                    "path": f"{assets_rel}/ui-references/{pdir.name}",
                    "preview_swatches": pdoc.get("preview_swatches", []),
                    "design_systems": design_systems,
                    "owner": pdoc.get("owner", ""),
                    "ttl_days": ttl,
                    "updated": updated,
                    "age_days": age_days,
                    "health": health,
                    "blocks": blocks,
                    "hit_count": hit_counts.get(pid, 0),
                }
            )

    # 2. Business modules
    bm_entries: list[dict[str, Any]] = []
    bm_root = (repo_root / assets_rel / "business-modules").resolve()
    if bm_root.exists():
        for mdir in sorted([d for d in bm_root.iterdir() if d.is_dir() and not d.name.startswith(".")]):
            mfile = mdir / "module.manifest.json"
            if not mfile.exists():
                continue
            mdoc = json.loads(mfile.read_text(encoding="utf-8"))
            mid = str(mdoc.get("module_id", mdir.name))
            ttl = int(mdoc.get("ttl_days", 180) or 180)
            updated = str(mdoc.get("updated", ""))
            anchors = [str(a) for a in (mdoc.get("code_anchors") or [])]
            missing_anchors = sum(1 for a in anchors if not (repo_root / a).exists())
            health, age_days = compute_health(updated, ttl, missing_anchors=missing_anchors, reference_date=reference_date)
            sqlite_ok = False
            schema_file = mdir / "schema.sql"
            if schema_file.exists():
                try:
                    conn = sqlite3.connect(":memory:")
                    conn.executescript(schema_file.read_text(encoding="utf-8"))
                    cur = conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
                    tables = {row[0] for row in cur.fetchall()}
                    conn.close()
                    owned = [str(t) for t in (mdoc.get("owned_tables") or [])]
                    sqlite_ok = bool(owned) and all(t in tables for t in owned)
                except sqlite3.Error:
                    sqlite_ok = False
            bm_entries.append(
                {
                    "module_id": mid,
                    "domain": mdoc.get("domain", ""),
                    "path": f"{assets_rel}/business-modules/{mdir.name}",
                    "owner": mdoc.get("owner", ""),
                    "owned_tables": mdoc.get("owned_tables", []),
                    "public_api": mdoc.get("public_api", []),
                    "public_api_count": len(mdoc.get("public_api", [])),
                    "scaffolds": sorted([s.name for s in (mdir / "scaffolds").glob("*") if s.is_file()]) if (mdir / "scaffolds").exists() else [],
                    "published_events": mdoc.get("published_events", []),
                    "subscribed_events": mdoc.get("subscribed_events", []),
                    "reference_repos": mdoc.get("reference_repos", []),
                    "sqlite_ok": sqlite_ok,
                    "code_anchors": anchors,
                    "ttl_days": ttl,
                    "updated": updated,
                    "age_days": age_days,
                    "health": health,
                    "hit_count": hit_counts.get(mid, 0),
                }
            )

    # 3. Enforcers (vault + business-modules)
    all_rules = load_all_enforcer_rules(repo_root, vault_rel=vault_rel, assets_rel=assets_rel)
    enforcer_entries = [
        {
            "rule_id": r.get("rule_id", ""),
            "card_id": r.get("card_id", ""),
            "kind": r.get("kind", ""),
            "severity": r.get("severity", "error"),
            "source": r.get("source", ""),
        }
        for r in all_rules
    ]

    # 4. Vault cards
    cards = load_vault(repo_root, vault_rel)
    card_entries: list[dict[str, Any]] = []
    health_counts = {"green": 0, "yellow": 0, "red": 0}
    for card in cards:
        missing_anchors = sum(1 for a in card.code_anchors if not (repo_root / a).exists())
        drift_commits = 0
        if card.last_verified_commit:
            for anchor in card.code_anchors:
                changed = git_anchor_changed_count(repo_root, card.last_verified_commit, anchor)
                if changed is not None and changed > 0:
                    drift_commits += changed
        health, age_days = compute_health(
            card.updated,
            default_ttl_days,
            missing_anchors=missing_anchors,
            drift_commits=drift_commits,
            status=card.status,
            reference_date=reference_date,
        )
        health_counts[health] += 1
        card_entries.append(
            {
                "id": card.card_id,
                "title": card.title,
                "asset_type": card.asset_type,
                "vertical": card.vertical,
                "status": card.status,
                "path": card.rel_path,
                "updated": card.updated,
                "age_days": age_days,
                "drift_commits": drift_commits,
                "missing_anchors": missing_anchors,
                "health": health,
                "hit_count": hit_counts.get(card.card_id, 0),
            }
        )

    for entry in ui_entries + bm_entries:
        health_counts[entry["health"]] += 1

    summary_obj = {
        "ui_references": len(ui_entries),
        "business_modules": len(bm_entries),
        "enforcer_rules": len(enforcer_entries),
        "vault_cards": len(card_entries),
        "health": health_counts,
    }
    catalog = {
        "schema_version": "auto-research.asset-catalog/v0.1",
        "generated_at": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "telemetry_source": telemetry_rel if telemetry_present else None,
        "summary": summary_obj,
        "vault_summary": summary_obj,
        "health_summary": health_counts,
        "ui_references": ui_entries,
        "ui_presets": ui_entries,
        "business_modules": bm_entries,
        "enforcers": enforcer_entries,
        "vault_cards": card_entries,
    }

    if out_path is not None:
        target = Path(out_path)
        if not target.is_absolute():
            target = (repo_root / target).resolve()
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(catalog, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    return catalog


def capture_human_fixup(
    repo_root: Path,
    base_ref: str,
    head_ref: str,
    run_id: str,
    runs_dir: str = "runs",
    kb_dir: str = "kb/oks",
) -> dict[str, Any]:
    diff_range = f"{base_ref}..{head_ref}"
    stat_proc = subprocess.run(
        ["git", "diff", "--stat", diff_range],
        cwd=str(repo_root),
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )
    if stat_proc.returncode != 0:
        raise RuntimeError(f"git diff --stat {diff_range} failed: {stat_proc.stderr.strip()}")

    patch_proc = subprocess.run(
        ["git", "diff", "--unified=2", diff_range],
        cwd=str(repo_root),
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )
    if patch_proc.returncode != 0:
        raise RuntimeError(f"git diff --unified=2 {diff_range} failed: {patch_proc.stderr.strip()}")

    stat_text = stat_proc.stdout.strip()
    patch_text = patch_proc.stdout.strip()
    modified_files: list[str] = []
    changed_lines = 0
    for ln in patch_text.splitlines():
        if ln.startswith("+++ b/"):
            modified_files.append(ln[6:].strip())
        elif (ln.startswith("+") and not ln.startswith("+++")) or (ln.startswith("-") and not ln.startswith("---")):
            changed_lines += 1

    safe_run_id = re.sub(r"[^A-Za-z0-9._-]", "-", run_id.strip()) or "unnamed"
    candidate_id = f"fixup-{safe_run_id}"
    drafts_dir = Path(kb_dir) / "drafts"
    if not drafts_dir.is_absolute():
        drafts_dir = (repo_root / drafts_dir).resolve()
    drafts_dir.mkdir(parents=True, exist_ok=True)
    draft_file = drafts_dir / f"{candidate_id}.json"

    excerpt = patch_text[:1800]
    if len(patch_text) > 1800:
        excerpt = excerpt.rstrip() + "\n... [truncated]"

    draft_payload = {
        "schema_version": "auto-research.oks-candidate/v0.4",
        "candidate_id": candidate_id,
        "draft_path": f"drafts/{candidate_id}.json",
        "failure_pattern": f"Human Fixup Diff captured for run `{run_id}` ({diff_range}; {changed_lines} changed line(s))",
        "evidence_run_ids": [run_id],
        "proposed_anti_pattern": (
            f"Human manual fixup required after run `{run_id}` ({diff_range}).\n"
            f"Stat:\n{stat_text or '(no changes)'}\n\n"
            f"Unified diff excerpt:\n{excerpt or '(empty diff)'}"
        ),
        "overfit_check_passed": False,
        "applicability_scope": {
            "domains": ["software-engineering"],
            "source": "human_fixup_diff",
            "base_ref": base_ref,
            "head_ref": head_ref,
            "modified_files": sorted(set(modified_files)),
            "model_tier": "all",
        },
        "reviewer_signoff": None,
        "tags": ["human-fixup", "mode-b-draft", "oks-candidate"],
    }
    draft_file.write_text(json.dumps(draft_payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    runs_path = Path(runs_dir)
    if not runs_path.is_absolute():
        runs_path = (repo_root / runs_path).resolve()
    runs_path.mkdir(parents=True, exist_ok=True)
    evolution_file = runs_path / "evolution.jsonl"

    try:
        draft_rel = draft_file.relative_to(repo_root.resolve()).as_posix()
    except ValueError:
        draft_rel = str(draft_file)

    evo_entry = {
        "schema_version": "auto-research.evolution-entry/v0.1",
        "run_id": run_id,
        "task_id": candidate_id,
        "title": f"Human Fixup Diff ({diff_range})",
        "trigger_source": "human_fixup_diff",
        "tier": "L2",
        "fast_lane": False,
        "status": "human_fixup",
        "attempts": 1,
        "gates_passed": 0,
        "gates_total": 0,
        "failure_category": "intent_gap" if changed_lines > 0 else "none",
        "valid_for_formal_comparison": True,
        "human_fixup_lines": changed_lines,
        "fixup_summary": stat_text.splitlines()[-1].strip() if stat_text else "no diff lines",
        "draft_rel_path": draft_rel,
        "recorded_at": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    with evolution_file.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(evo_entry, ensure_ascii=False) + "\n")

    return {
        "ok": True,
        "candidate_id": candidate_id,
        "draft_path": str(draft_file),
        "evolution_path": str(evolution_file),
        "changed_lines": changed_lines,
        "modified_files": sorted(set(modified_files)),
    }


def _load_blamed_asset_counts(runs_path: Path) -> dict[str, int]:
    counts: dict[str, int] = {}
    for fname in ("decisions.jsonl", "asset-telemetry.jsonl"):
        fpath = runs_path / fname
        if not fpath.exists():
            continue
        for line in fpath.read_text(encoding="utf-8", errors="replace").splitlines():
            stripped = line.strip()
            if not stripped:
                continue
            try:
                rec = json.loads(stripped)
            except json.JSONDecodeError:
                continue
            blamed = rec.get("blamed_asset_ids")
            if isinstance(blamed, list):
                for aid in blamed:
                    aid_s = str(aid).strip()
                    if aid_s:
                        counts[aid_s] = counts.get(aid_s, 0) + 1
    return counts


def _load_approved_asset_counts(runs_path: Path) -> dict[str, int]:
    seen: set[tuple[str, str]] = set()
    counts: dict[str, int] = {}
    for fname in ("decisions.jsonl", "asset-telemetry.jsonl"):
        fpath = runs_path / fname
        if not fpath.exists():
            continue
        for idx, line in enumerate(fpath.read_text(encoding="utf-8", errors="replace").splitlines()):
            stripped = line.strip()
            if not stripped:
                continue
            try:
                rec = json.loads(stripped)
            except json.JSONDecodeError:
                continue
            if str(rec.get("decision", "")).strip().lower() != "approve":
                continue
            run_key = str(rec.get("run_id") or f"{fname}:{idx}")
            ids_raw = rec.get("approved_asset_ids") or rec.get("injected_asset_ids")
            if isinstance(ids_raw, list):
                for aid in ids_raw:
                    aid_s = str(aid).strip()
                    if aid_s and (run_key, aid_s) not in seen:
                        seen.add((run_key, aid_s))
                        counts[aid_s] = counts.get(aid_s, 0) + 1
    return counts


def _demote_card_frontmatter_to_stale(card_path: Path) -> bool:
    text = card_path.read_text(encoding="utf-8")
    lines = text.splitlines()
    if len(lines) < 3 or lines[0].strip() != "---":
        return False
    end_idx = -1
    for i in range(1, len(lines)):
        if lines[i].strip() == "---":
            end_idx = i
            break
    if end_idx == -1:
        return False
    changed = False
    for i in range(1, end_idx):
        if re.match(r"^\s*status\s*:\s*verified\s*$", lines[i]):
            lines[i] = re.sub(r"verified\s*$", "stale", lines[i])
            changed = True
            break
    if not changed:
        return False
    trailing = "\n" if text.endswith("\n") else ""
    card_path.write_text("\n".join(lines) + trailing, encoding="utf-8")
    return True


def refresh_vault(
    repo_root: Path,
    *,
    vault_rel: str = "vault",
    runs_rel: str = "runs",
    ttl_days: int = DEFAULT_TTL_DAYS,
    apply_stale: bool = False,
    reference_date: dt.date | None = None,
) -> dict[str, Any]:
    """Selective Compound-Engineering-style refresh check across vault cards."""
    cards = load_vault(repo_root, vault_rel)
    runs_path = Path(runs_rel)
    if not runs_path.is_absolute():
        runs_path = (repo_root / runs_path).resolve()

    telemetry_path = runs_path / "asset-telemetry.jsonl"
    hit_counts, telemetry_present = load_telemetry_hit_counts(repo_root, str(telemetry_path))
    blamed_counts = _load_blamed_asset_counts(runs_path)

    keep: list[dict[str, Any]] = []
    needs_review: list[dict[str, Any]] = []
    demote_stale: list[dict[str, Any]] = []
    missing_anchor: list[dict[str, Any]] = []
    demoted_ids: list[str] = []

    for card in cards:
        missing = [a for a in card.code_anchors if not (repo_root / a).exists()]
        drift_commits = 0
        if card.last_verified_commit:
            for anchor in card.code_anchors:
                changed = git_anchor_changed_count(repo_root, card.last_verified_commit, anchor)
                if changed is not None and changed > 0:
                    drift_commits += changed
        age_days = compute_age_days(card.updated, reference_date=reference_date)
        ttl_expired = bool(ttl_days > 0 and age_days is not None and age_days > ttl_days)
        blamed = blamed_counts.get(card.card_id, 0)
        hits = hit_counts.get(card.card_id, 0)
        cold = telemetry_present and hits == 0

        reasons: list[str] = []
        if missing:
            reasons.append(f"missing_anchors:{','.join(missing)}")
        if ttl_expired:
            reasons.append(f"ttl_expired:{age_days}d>{ttl_days}d")
        if blamed >= 1:
            reasons.append(f"human_blamed:{blamed}")
        if drift_commits > 0:
            reasons.append(f"git_drift:{drift_commits}")
        if cold:
            reasons.append("cold_zero_hits")

        item = {
            "id": card.card_id,
            "path": card.rel_path,
            "status": card.status,
            "age_days": age_days,
            "drift_commits": drift_commits,
            "missing_anchors": missing,
            "blamed_count": blamed,
            "hit_count": hits,
            "reasons": reasons,
        }

        if missing:
            missing_anchor.append(item)
        if (missing or ttl_expired or blamed >= 1) and card.status != "deprecated":
            if apply_stale and card.status == "verified":
                if _demote_card_frontmatter_to_stale(repo_root / card.rel_path):
                    item["status"] = "stale"
                    item["applied_stale"] = True
                    demoted_ids.append(card.card_id)
            demote_stale.append(item)
        elif drift_commits > 0 or cold or card.status in {"raw", "stale"}:
            needs_review.append(item)
        else:
            keep.append(item)

    return {
        "ok": True,
        "apply_stale": apply_stale,
        "ttl_days": ttl_days,
        "telemetry_present": telemetry_present,
        "total_cards": len(cards),
        "counts": {
            "keep": len(keep),
            "needs_review": len(needs_review),
            "demote_stale": len(demote_stale),
            "missing_anchor": len(missing_anchor),
        },
        "keep": keep,
        "needs_review": needs_review,
        "demote_stale": demote_stale,
        "missing_anchor": missing_anchor,
        "demoted_ids": demoted_ids,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Manage and query the SWE Craft Asset Library (`vault/` & `assets/`).")
    parser.add_argument("--root", default=str(REPO_ROOT), help="Repository root directory")
    parser.add_argument("--vault", default="vault", help="Vault directory relative to root")
    parser.add_argument("--assets", default="assets", help="Assets directory relative to root")
    sub = parser.add_subparsers(dest="command", required=True)

    p_status = sub.add_parser("status", help="Show vault health and counts")
    p_status.add_argument("--json", action="store_true", help="Emit JSON summary")

    p_lint = sub.add_parser("lint", help="Validate card frontmatter, references, and code_anchors")
    p_lint.add_argument("--check-git-drift", action="store_true", help="Warn on anchored files modified since last_verified_commit")

    p_enforce = sub.add_parser("enforce", help="Execute Policy-as-Code rules bound to vault cards & business modules")
    p_enforce.add_argument("--paths", default="", help="Optional comma-separated relative paths to scope scan")
    p_enforce.add_argument("--target", default="", help="Optional external target repository/directory to scan (defaults to --root)")
    p_enforce.add_argument("--json", action="store_true", help="Emit JSON enforcement report")

    p_val_assets = sub.add_parser("validate-assets", help="Validate UI presets (W3C tokens) and business modules (live SQLite DDL)")
    p_val_assets.add_argument("--json", action="store_true", help="Emit JSON validation report")

    p_recall = sub.add_parser("recall", help="Recall relevant SWE craft cards with scope, TTL, and L0-L3 budget limits")
    p_recall.add_argument("--query", default="", help="Task or problem query")
    p_recall.add_argument("--stack", default="", help="Hard filter by stack (e.g. go, typescript, python)")
    p_recall.add_argument("--vertical", default="", help="Comma-separated mounted verticals")
    p_recall.add_argument("--path", default="", help="File path currently being edited for code_anchors exact boost")
    p_recall.add_argument("--mode", choices=["default", "signal"], default="default", help="Recall mode: default or high-precision signal recovery")
    p_recall.add_argument("--top-k", type=int, default=None)
    p_recall.add_argument("--floor", type=float, default=None)
    p_recall.add_argument("--budget-chars", type=int, default=3500)
    p_recall.add_argument("--preview-chars", type=int, default=DEFAULT_PREVIEW_CHARS)
    p_recall.add_argument("--title-only-floor", type=float, default=DEFAULT_TITLE_ONLY_FLOOR)
    p_recall.add_argument("--ttl-days", type=int, default=DEFAULT_TTL_DAYS)
    p_recall.add_argument("--include-stale", action="store_true", help="Include cards older than --ttl-days")
    p_recall.add_argument("--telemetry-file", default="", help="Optional JSONL file to append recall telemetry")
    p_recall.add_argument("--runs-dir", default="", help="Optional runs directory for online blamed/approved feedback weighting")
    p_recall.add_argument("--include-raw", action="store_true")
    p_recall.add_argument("--include-profiles", action="store_true")
    p_recall.add_argument("--json", action="store_true")

    p_catalog = sub.add_parser("catalog", help="Generate unified assets/catalog.json with drift/TTL health and telemetry hits")
    p_catalog.add_argument("--out", default="assets/catalog.json", help="Output path for unified catalog JSON")
    p_catalog.add_argument("--telemetry", default="runs/asset-telemetry.jsonl", help="Optional asset telemetry JSONL relative to root")
    p_catalog.add_argument("--ttl-days", type=int, default=DEFAULT_TTL_DAYS)
    p_catalog.add_argument("--json", action="store_true", help="Also print catalog JSON to stdout")

    p_freeze = sub.add_parser("freeze-ui", help="Compile a UI preset W3C tokens.json into frozen design-tokens.json + design-tokens.css")
    p_freeze.add_argument("preset_id", help="UI preset directory ID under assets/ui-references/")
    p_freeze.add_argument("--out-dir", required=True, help="Target output directory for frozen tokens")
    p_freeze.add_argument("--json", action="store_true")

    p_scaffold = sub.add_parser("scaffold", help="Instantiate UI preset, SQLite business modules, Go/TS scaffolds & project-harness.json")
    p_scaffold.add_argument("--out", required=True, help="Target directory for the scaffolded project")
    p_scaffold.add_argument("--project-id", default="", help="Optional project_id for project-harness.json")
    p_scaffold.add_argument("--ui-preset", default="05-obsidian-pro-dark-studio", help="UI preset ID or prefix (e.g. 05)")
    p_scaffold.add_argument("--modules", default="01-iam-workspace", help="Comma-separated module IDs or prefixes (e.g. 01,06,07)")
    p_scaffold.add_argument("--overwrite", action="store_true", help="Allow scaffolding into non-empty directory")
    p_scaffold.add_argument("--json", action="store_true")

    p_fixup = sub.add_parser("capture-fixup", help="Capture git diff into a Mode-B OKS draft and append human_fixup to evolution.jsonl")
    p_fixup.add_argument("--base", required=True, help="Base git ref (e.g. HEAD~1 or commit SHA)")
    p_fixup.add_argument("--head", required=True, help="Head git ref (e.g. HEAD)")
    p_fixup.add_argument("--run-id", required=True, help="Associated SWE run ID")
    p_fixup.add_argument("--runs-dir", default="runs", help="Directory containing evolution.jsonl")
    p_fixup.add_argument("--kb-dir", default="kb/oks", help="OKS knowledge base directory containing drafts/")
    p_fixup.add_argument("--json", action="store_true")

    p_sync = sub.add_parser("sync-oks", help="Bridge verified anti-pattern cards into kb/oks/drafts/ (Mode-B safe)")
    p_sync.add_argument("--kb", default="kb/oks")
    p_sync.add_argument("--check", action="store_true", help="Exit 1 if drafts are out of sync without writing")

    p_refresh = sub.add_parser("refresh", help="Selective Compound-Engineering-style refresh & stale/blamed card check")
    p_refresh.add_argument("--ttl-days", type=int, default=DEFAULT_TTL_DAYS)
    p_refresh.add_argument("--runs-dir", default="runs")
    p_refresh.add_argument("--apply-stale", action="store_true", help="Demote verified cards with missing anchors, expired TTL, or human blame to status: stale")
    p_refresh.add_argument("--json", action="store_true")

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

    if args.command == "validate-assets":
        report = validate_assets(root, assets_rel=args.assets)
        if args.json:
            print(json.dumps(report, ensure_ascii=False, indent=2))
        else:
            if report["ok"]:
                print(
                    f"PASS: assets validated cleanly ({report['ui_presets_checked']} UI presets, "
                    f"{report['business_modules_checked']} business modules, "
                    f"{report['sql_tables_verified']} SQLite tables executed & verified, "
                    f"{report.get('scaffolds_verified', 0)} Go/TS scaffolds verified)"
                )
            else:
                for e in report["errors"]:
                    print(f"ERROR {e}", file=sys.stderr)
                print(f"FAIL: {len(report['errors'])} asset validation error(s)", file=sys.stderr)
        return 0 if report["ok"] else 1

    if args.command == "enforce":
        scoped = [p.strip() for p in args.paths.split(",") if p.strip()]
        target_root = Path(args.target).resolve() if getattr(args, "target", "").strip() else None
        report = enforce_vault_rules(root, vault_rel=args.vault, only_paths=scoped or None, assets_rel=args.assets, target_root=target_root)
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
            preview_chars=args.preview_chars,
            title_only_floor=args.title_only_floor,
            mode=args.mode,
            ttl_days=args.ttl_days,
            include_stale=args.include_stale,
            include_raw=args.include_raw,
            include_profiles=args.include_profiles,
            telemetry_file=args.telemetry_file or None,
            runs_dir=args.runs_dir or None,
            vault_rel=args.vault,
        )
        if args.json:
            print(json.dumps({"total": len(hits), "mode": args.mode, "hits": hits}, ensure_ascii=False, indent=2))
        else:
            if not hits:
                print("NO_RECALL: no card cleared scope/floor threshold (0 injected — refusal gate active).")
                return 0
            for idx, h in enumerate(hits, start=1):
                boost = " [1.8x anti-pattern]" if h["explain"]["anti_pattern_boost"] else ""
                anchor = f" [anchor:{','.join(h['explain']['anchor_hits'])}]" if h["explain"]["anchor_hits"] else ""
                stale = " [stale_ttl]" if h.get("stale_ttl") else ""
                lvl = f" [{h.get('disclosure_level', 'L1')}]"
                print(f"{idx}. [{h['score']}] {h['id']} ({h['asset_type']} / {h['vertical']}){lvl}{boost}{anchor}{stale}")
                print(f"   {h['title']}  ({h['path']})")
                print(f"   排除: {h['when_not_to_use']}")
        return 0

    if args.command == "catalog":
        cat = build_asset_catalog(
            root,
            out_path=args.out,
            vault_rel=args.vault,
            assets_rel=args.assets,
            telemetry_rel=args.telemetry,
            default_ttl_days=args.ttl_days,
        )
        if args.json:
            print(json.dumps(cat, ensure_ascii=False, indent=2))
        else:
            s = cat["summary"]
            h = s["health"]
            print(
                f"OK: wrote unified catalog to {args.out} "
                f"(ui={s['ui_references']}, modules={s['business_modules']}, "
                f"enforcers={s['enforcer_rules']}, cards={s['vault_cards']}, "
                f"health=green:{h['green']}/yellow:{h['yellow']}/red:{h['red']})"
            )
        return 0

    if args.command == "freeze-ui":
        try:
            res = freeze_ui_preset(root, args.preset_id, args.out_dir, assets_rel=args.assets)
        except (FileNotFoundError, ValueError) as exc:
            print(f"FAIL: {exc}", file=sys.stderr)
            return 1
        if args.json:
            print(json.dumps(res, ensure_ascii=False, indent=2))
        else:
            print(
                f"OK: froze UI preset `{res['preset_id']}` ({res['tokens_count']} tokens) -> "
                f"{res['json_path']} & {res['css_path']}"
            )
        return 0

    if args.command == "scaffold":
        modules = [m.strip() for m in args.modules.split(",") if m.strip()]
        try:
            res = scaffold_project(
                root,
                out_dir=args.out,
                project_id=args.project_id or None,
                ui_preset=args.ui_preset,
                module_selectors=modules,
                overwrite=args.overwrite,
                assets_rel=args.assets,
            )
        except (FileExistsError, FileNotFoundError, ValueError, sqlite3.Error) as exc:
            print(f"FAIL: {exc}", file=sys.stderr)
            return 1
        if args.json:
            print(json.dumps(res, ensure_ascii=False, indent=2))
        else:
            print(
                f"OK: scaffolded `{res['project_id']}` -> {res['out_dir']} "
                f"(ui={res['ui_preset']}, modules={len(res['modules'])}, "
                f"tables={len(res['tables_verified'])}, scaffolds={len(res['scaffold_files'])})"
            )
        return 0

    if args.command == "capture-fixup":
        try:
            res = capture_human_fixup(
                root,
                base_ref=args.base,
                head_ref=args.head,
                run_id=args.run_id,
                runs_dir=args.runs_dir,
                kb_dir=args.kb_dir,
            )
        except RuntimeError as exc:
            print(f"FAIL: {exc}", file=sys.stderr)
            return 1
        if args.json:
            print(json.dumps(res, ensure_ascii=False, indent=2))
        else:
            print(
                f"OK: captured Human Fixup Diff `{res['candidate_id']}` ({res['changed_lines']} line(s), "
                f"{len(res['modified_files'])} file(s)) -> {res['draft_path']} & {res['evolution_path']}"
            )
        return 0

    if args.command == "refresh":
        report = refresh_vault(
            root,
            vault_rel=args.vault,
            runs_rel=args.runs_dir,
            ttl_days=args.ttl_days,
            apply_stale=args.apply_stale,
        )
        if args.json:
            print(json.dumps(report, ensure_ascii=False, indent=2))
        else:
            c = report["counts"]
            print(
                f"REFRESH ({report['total_cards']} cards): keep={c['keep']}, "
                f"needs_review={c['needs_review']}, demote_stale={c['demote_stale']}, "
                f"missing_anchor={c['missing_anchor']}"
            )
            if report["demoted_ids"]:
                print("Demoted to stale:", ", ".join(report["demoted_ids"]))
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
