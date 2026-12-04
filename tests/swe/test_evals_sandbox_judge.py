"""Unit tests for M4.2 evals.sandbox_judge (6 status mappings & isolation tiers)."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
from pathlib import Path

import pytest

from autoresearch._contracts import load_validator
from autoresearch.core.recipe_engine import resolve_recipe, write_resolved_recipe
from autoresearch.evals.sandbox_judge import (
    HandoffVerificationError,
    judge_trial,
    main as judge_main,
)

pytestmark = pytest.mark.swe_engine

ROOT = Path(__file__).resolve().parents[2]
SOURCE_RECIPE = ROOT / "recipes" / "swe" / "R-SWE-02-DEFECT-REPAIR.json"


def _git(cwd: Path, *args: str) -> str:
    env = os.environ | {
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_AUTHOR_NAME": "Test",
        "GIT_AUTHOR_EMAIL": "test@example.invalid",
        "GIT_COMMITTER_NAME": "Test",
        "GIT_COMMITTER_EMAIL": "test@example.invalid",
    }
    return subprocess.check_output(
        ["git", "-c", "core.autocrlf=false", "-c", f"core.hooksPath={os.devnull}", *args],
        cwd=cwd,
        env=env,
        text=True,
    ).strip()


def _make_fixture_run(
    tmp_path: Path,
    run_name: str,
    *,
    dataset_split: str = "smoke",
    patch_content: str | None = None,
    trace_events: list[dict] | None = None,
    create_hidden: bool = True,
) -> tuple[Path, Path]:
    run_dir = tmp_path / "runs" / run_name
    repo = run_dir / "source"
    repo.mkdir(parents=True)

    (repo / "calc.py").write_text("def add(a, b):\n    return a - b\n", encoding="utf-8", newline="\n")
    (repo / "tests").mkdir()
    (repo / "tests" / "test_public.py").write_text(
        "import unittest\nfrom calc import add\n\n"
        "class PublicTests(unittest.TestCase):\n"
        "    def test_zero(self):\n"
        "        self.assertEqual(add(2, 0), 2)\n",
        encoding="utf-8",
        newline="\n",
    )
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "add", "--all")
    _git(repo, "commit", "-qm", "base")
    base_commit = _git(repo, "rev-parse", "HEAD")

    resolved = resolve_recipe(SOURCE_RECIPE, default_model="test-model-snapshot")
    _, resolved_sha = write_resolved_recipe(run_dir, resolved)

    task_input = {
        "run_id": run_name,
        "task_id": "calc_add_bug",
        "dataset_split": dataset_split,
        "repo_path": "source",
        "base_commit": base_commit,
        "description": "Fix add(a, b) in calc.py",
        "owned_paths": ["calc.py"],
        "public_test_cmd": ["{python}", "-m", "unittest", "discover", "-s", "tests", "-q"],
    }
    (run_dir / "task_input.json").write_text(json.dumps(task_input, indent=2) + "\n", encoding="utf-8")

    events = [{"event": "freeze", "resolved_recipe_sha256": resolved_sha}]
    if patch_content is not None:
        patch_path = run_dir / "solution.patch"
        patch_path.write_text(patch_content, encoding="utf-8", newline="\n")
        events.append({"event": "export", "patch_sha256": hashlib.sha256(patch_path.read_bytes()).hexdigest()})
    if trace_events:
        events.extend(trace_events)
    (run_dir / "trace.jsonl").write_text(
        "\n".join(json.dumps(e) for e in events) + "\n", encoding="utf-8", newline="\n"
    )

    secrets_dir = tmp_path / "secrets"
    if create_hidden:
        hidden_dir = secrets_dir / dataset_split / "calc_add_bug"
        hidden_dir.mkdir(parents=True, exist_ok=True)
        (hidden_dir / "test_hidden.py").write_text(
            "import unittest\nfrom calc import add\n\n"
            "class HiddenTests(unittest.TestCase):\n"
            "    def test_positive(self):\n"
            "        self.assertEqual(add(2, 3), 5)\n",
            encoding="utf-8",
        )
    return run_dir, secrets_dir


GOOD_PATCH = (
    "diff --git a/calc.py b/calc.py\n"
    "--- a/calc.py\n"
    "+++ b/calc.py\n"
    "@@ -1,2 +1,2 @@\n"
    " def add(a, b):\n"
    "-    return a - b\n"
    "+    return a + b\n"
)

WRONG_PATCH = (
    "diff --git a/calc.py b/calc.py\n"
    "--- a/calc.py\n"
    "+++ b/calc.py\n"
    "@@ -1,2 +1,2 @@\n"
    " def add(a, b):\n"
    "-    return a - b\n"
    "+    return a + b + 1\n"
)

CONFLICT_PATCH = (
    "diff --git a/calc.py b/calc.py\n"
    "--- a/calc.py\n"
    "+++ b/calc.py\n"
    "@@ -1,2 +1,2 @@\n"
    " def nonexistent():\n"
    "-    return 0\n"
    "+    return 1\n"
)

UNOWNED_PATCH = (
    "diff --git a/tests/test_public.py b/tests/test_public.py\n"
    "--- a/tests/test_public.py\n"
    "+++ b/tests/test_public.py\n"
    "@@ -1,2 +1,2 @@\n"
    " import unittest\n"
    "-from calc import add\n"
    "+# tampered\n"
)


def test_judge_passed_and_schema_valid(tmp_path: Path) -> None:
    run_dir, secrets_dir = _make_fixture_run(
        tmp_path,
        "run-pass",
        patch_content=GOOD_PATCH,
        trace_events=[{"event": "llm_call", "prompt_tokens": 120, "completion_tokens": 45, "cost_usd": 0.002}],
    )
    trial = judge_trial(run_dir, secrets_dir=secrets_dir)
    assert trial["status"] == "passed"
    assert trial["patch_applied"] is True
    assert trial["target_tests_passed"] is True
    assert trial["regression_tests_passed"] is True
    assert trial["tokens"] == {"prompt": 120, "completion": 45}
    load_validator(ROOT / "contracts", "task-trial").validate(trial)

    # Refuses to overwrite existing task_trial.json by default.
    with pytest.raises(FileExistsError):
        judge_trial(run_dir, secrets_dir=secrets_dir)


def test_judge_failed_when_hidden_assertion_fails(tmp_path: Path) -> None:
    run_dir, secrets_dir = _make_fixture_run(tmp_path, "run-fail", patch_content=WRONG_PATCH)
    trial = judge_trial(run_dir, secrets_dir=secrets_dir)
    assert trial["status"] == "failed"
    assert trial["patch_applied"] is True
    assert trial["target_tests_passed"] is False


def test_judge_patch_apply_failed(tmp_path: Path) -> None:
    run_dir, secrets_dir = _make_fixture_run(tmp_path, "run-conflict", patch_content=CONFLICT_PATCH)
    trial = judge_trial(run_dir, secrets_dir=secrets_dir)
    assert trial["status"] == "patch_apply_failed"
    assert trial["patch_applied"] is False


def test_judge_stop_gate_blocked_on_unowned_patch(tmp_path: Path) -> None:
    run_dir, secrets_dir = _make_fixture_run(tmp_path, "run-unowned", patch_content=UNOWNED_PATCH)
    trial = judge_trial(run_dir, secrets_dir=secrets_dir)
    assert trial["status"] == "stop_gate_blocked"
    assert trial["patch_applied"] is False


def test_judge_budget_exceeded_from_trace_terminal_event(tmp_path: Path) -> None:
    run_dir, secrets_dir = _make_fixture_run(
        tmp_path,
        "run-budget",
        patch_content=None,
        trace_events=[{"event": "abort", "terminal_status": "budget_exceeded", "reason": "max_budget_usd reached"}],
    )
    trial = judge_trial(run_dir, secrets_dir=secrets_dir)
    assert trial["status"] == "budget_exceeded"
    assert trial["patch_sha256"] is None


def test_judge_infra_error_when_hidden_dir_missing(tmp_path: Path) -> None:
    run_dir, secrets_dir = _make_fixture_run(tmp_path, "run-infra", patch_content=GOOD_PATCH, create_hidden=False)
    trial = judge_trial(run_dir, secrets_dir=secrets_dir)
    assert trial["status"] == "infra_error"


def test_isolation_tier_enforcement_blocks_sealed_holdout_downgrade(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    run_dir, secrets_dir = _make_fixture_run(
        tmp_path, "run-sealed", dataset_split="sealed_holdout", patch_content=GOOD_PATCH
    )
    with pytest.raises(HandoffVerificationError, match="sealed_holdout"):
        judge_trial(run_dir, secrets_dir=secrets_dir, isolation_mode="subprocess_worktree")

    monkeypatch.setattr("autoresearch.evals.sandbox_judge.shutil.which", lambda _: None)
    with pytest.raises(RuntimeError, match="refusing silent downgrade"):
        judge_trial(
            run_dir,
            secrets_dir=secrets_dir,
            isolation_mode="rootless_docker",
            docker_image_digest="sha256:" + "a" * 64,
        )

    # CLI returns non-zero when handoff verification fails.
    exit_code = judge_main(["--run-dir", str(run_dir), "--secrets-dir", str(secrets_dir)])
    assert exit_code != 0
