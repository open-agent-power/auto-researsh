"""M4.1 Eval pack loader: catalog.yaml, Group Split leakage guard, and governance.yaml."""

from __future__ import annotations

import hashlib
import re
import shlex
from dataclasses import dataclass
from pathlib import Path
from typing import Any

VALID_SPLITS = ("smoke", "dev", "validation", "sealed_holdout")
NON_OVERLAPPING_SPLITS = frozenset({"dev", "validation", "sealed_holdout"})
COMMIT_SHA_RE = re.compile(r"^[0-9a-f]{40}$")


@dataclass(frozen=True)
class TaskSpec:
    """Validated public metadata for one evaluation task."""

    task_id: str
    domain: str
    language: str
    split: str
    group_id: str
    base_commit: str
    public_test_cmd: tuple[str, ...]
    repo_url: str | None = None
    upstream_version: str | None = None
    upstream_source_sha256: str | None = None
    prepare_script: str | None = None
    owned_paths: tuple[str, ...] = ()
    extra: dict[str, Any] | None = None


def _strip_comment(line: str) -> str:
    in_single = False
    in_double = False
    for idx, ch in enumerate(line):
        if ch == "'" and not in_double:
            in_single = not in_single
        elif ch == '"' and not in_single:
            in_double = not in_double
        elif ch == "#" and not in_single and not in_double:
            if idx == 0 or line[idx - 1].isspace():
                return line[:idx].rstrip()
    return line.rstrip()


def _parse_scalar(raw: str) -> Any:
    value = raw.strip()
    if not value:
        return ""
    if (value.startswith('"') and value.endswith('"')) or (
        value.startswith("'") and value.endswith("'")
    ):
        return value[1:-1]
    if value.startswith("[") and value.endswith("]"):
        inner = value[1:-1].strip()
        if not inner:
            return []
        return [_parse_scalar(part) for part in inner.split(",")]
    lower = value.lower()
    if lower == "true":
        return True
    if lower == "false":
        return False
    if lower in {"null", "none", "~"}:
        return None
    if re.fullmatch(r"-?\d+", value):
        return int(value)
    if re.fullmatch(r"-?\d+\.\d+", value):
        return float(value)
    return value


def parse_simple_yaml(text: str) -> dict[str, Any]:
    """Parse the restricted YAML subset used by catalog.yaml and governance.yaml."""
    root: dict[str, Any] = {}
    current_list_key: str | None = None
    current_item: dict[str, Any] | None = None

    for lineno, raw_line in enumerate(text.splitlines(), start=1):
        cleaned = _strip_comment(raw_line)
        if not cleaned.strip():
            continue
        indent = len(cleaned) - len(cleaned.lstrip(" "))
        stripped = cleaned.lstrip(" ")

        if indent == 0:
            current_item = None
            if ":" not in stripped:
                raise ValueError(f"YAML line {lineno}: expected key: value")
            key, rest = stripped.split(":", 1)
            key = key.strip()
            rest = rest.strip()
            if not rest:
                root[key] = []
                current_list_key = key
            else:
                root[key] = _parse_scalar(rest)
                current_list_key = None
            continue

        if current_list_key is None or not isinstance(root.get(current_list_key), list):
            raise ValueError(f"YAML line {lineno}: unexpected indented block")

        if stripped.startswith("- "):
            body = stripped[2:].strip()
            if ":" in body:
                key, rest = body.split(":", 1)
                current_item = {key.strip(): _parse_scalar(rest)}
                root[current_list_key].append(current_item)
            else:
                current_item = None
                root[current_list_key].append(_parse_scalar(body))
            continue

        if current_item is None or ":" not in stripped:
            raise ValueError(f"YAML line {lineno}: expected mapping entry inside list item")
        key, rest = stripped.split(":", 1)
        current_item[key.strip()] = _parse_scalar(rest)

    return root


def _normalize_command(raw_cmd: Any, task_id: str) -> tuple[str, ...]:
    if isinstance(raw_cmd, list):
        parts = [str(part).strip() for part in raw_cmd if str(part).strip()]
    elif isinstance(raw_cmd, str) and raw_cmd.strip():
        parts = shlex.split(raw_cmd, posix=True)
    else:
        raise ValueError(f"Task {task_id}: public_test_cmd must be a nonempty command string or list")
    if not parts:
        raise ValueError(f"Task {task_id}: public_test_cmd must not be empty")
    return tuple(parts)


def load_catalog(catalog_path: Path) -> list[TaskSpec]:
    """Load and validate eval_packs/catalog.yaml with Group Split anti-leakage checks."""
    raw = parse_simple_yaml(catalog_path.read_text(encoding="utf-8-sig"))
    entries = raw.get("tasks")
    if not isinstance(entries, list) or not entries:
        raise ValueError(f"{catalog_path}: expected nonempty 'tasks' list")

    tasks: list[TaskSpec] = []
    seen_ids: set[str] = set()
    group_splits: dict[str, set[str]] = {}

    for idx, entry in enumerate(entries):
        if not isinstance(entry, dict):
            raise ValueError(f"{catalog_path}: task entry #{idx} must be a mapping")
        for required in ("task_id", "domain", "language", "split", "group_id", "base_commit", "public_test_cmd"):
            if not entry.get(required):
                raise ValueError(f"{catalog_path}: task entry #{idx} missing required field '{required}'")

        task_id = str(entry["task_id"]).strip()
        if task_id in seen_ids:
            raise ValueError(f"{catalog_path}: duplicate task_id '{task_id}'")
        seen_ids.add(task_id)

        split = str(entry["split"]).strip()
        if split not in VALID_SPLITS:
            raise ValueError(f"{catalog_path}: task '{task_id}' has invalid split '{split}'")

        base_commit = str(entry["base_commit"]).strip()
        if not COMMIT_SHA_RE.fullmatch(base_commit):
            raise ValueError(f"{catalog_path}: task '{task_id}' base_commit must be a 40-char lowercase Git SHA")

        group_id = str(entry["group_id"]).strip()
        if split in NON_OVERLAPPING_SPLITS:
            splits_for_group = group_splits.setdefault(group_id, set())
            splits_for_group.add(split)
            if len(splits_for_group) > 1:
                ordered = ", ".join(sorted(splits_for_group))
                raise ValueError(
                    f"{catalog_path}: Group Split leakage detected for group_id '{group_id}' across splits ({ordered})"
                )

        owned_raw = entry.get("owned_paths")
        if owned_raw is None:
            owned_paths: tuple[str, ...] = ()
        elif isinstance(owned_raw, list):
            owned_paths = tuple(str(p).strip() for p in owned_raw if str(p).strip())
        elif isinstance(owned_raw, str) and owned_raw.strip():
            owned_paths = (owned_raw.strip(),)
        else:
            raise ValueError(f"{catalog_path}: task '{task_id}' has invalid owned_paths")

        known_keys = {
            "task_id", "domain", "language", "split", "group_id", "base_commit",
            "public_test_cmd", "repo_url", "upstream_version",
            "upstream_source_sha256", "prepare_script", "owned_paths",
        }
        extra = {k: v for k, v in entry.items() if k not in known_keys} or None

        tasks.append(
            TaskSpec(
                task_id=task_id,
                domain=str(entry["domain"]).strip(),
                language=str(entry["language"]).strip(),
                split=split,
                group_id=group_id,
                base_commit=base_commit,
                public_test_cmd=_normalize_command(entry["public_test_cmd"], task_id),
                repo_url=str(entry["repo_url"]).strip() if entry.get("repo_url") else None,
                upstream_version=str(entry["upstream_version"]).strip() if entry.get("upstream_version") else None,
                upstream_source_sha256=(
                    str(entry["upstream_source_sha256"]).strip() if entry.get("upstream_source_sha256") else None
                ),
                prepare_script=str(entry["prepare_script"]).strip() if entry.get("prepare_script") else None,
                owned_paths=owned_paths,
                extra=extra,
            )
        )

    return tasks


def get_task(catalog_path: Path, task_id: str) -> TaskSpec:
    """Return a single validated TaskSpec by task_id."""
    for task in load_catalog(catalog_path):
        if task.task_id == task_id:
            return task
    raise KeyError(f"Task '{task_id}' not found in {catalog_path}")


def filter_tasks(catalog_path: Path, split: str | None = None) -> list[TaskSpec]:
    """Return validated tasks, optionally filtered by dataset split."""
    tasks = load_catalog(catalog_path)
    if split is None:
        return tasks
    if split not in VALID_SPLITS:
        raise ValueError(f"Invalid split '{split}'; expected one of {VALID_SPLITS}")
    return [task for task in tasks if task.split == split]


def load_governance(governance_path: Path) -> tuple[dict[str, Any], str]:
    """Load eval_packs/governance.yaml and return (policy_dict, file_sha256)."""
    raw_bytes = governance_path.read_bytes()
    policy = parse_simple_yaml(raw_bytes.decode("utf-8-sig"))
    if policy.get("schema_version") != "auto-research.governance/v0.4":
        raise ValueError(f"{governance_path}: unsupported governance schema_version")
    required_numeric = (
        "zero_regression_min",
        "max_infra_error_rate",
        "min_repeats_per_task",
        "min_independent_tasks_for_keep",
        "pareto_min_pass_at_1_gain",
    )
    for key in required_numeric:
        if key not in policy or not isinstance(policy[key], (int, float)):
            raise ValueError(f"{governance_path}: missing numeric governance key '{key}'")
    return policy, hashlib.sha256(raw_bytes).hexdigest()
