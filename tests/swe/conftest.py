"""Shared pytest fixtures for SWE lifecycle engine unit tests."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
from pathlib import Path

from autoresearch.core.recipe_engine import resolve_recipe, write_resolved_recipe

ROOT = Path(__file__).resolve().parents[2]
SOURCE_RECIPE = ROOT / "recipes" / "swe" / "R-SWE-02-DEFECT-REPAIR.json"

GOOD_PATCH = (
    "diff --git a/calc.py b/calc.py\n"
    "--- a/calc.py\n"
    "+++ b/calc.py\n"
    "@@ -1,2 +1,2 @@\n"
    " def add(a, b):\n"
    "-    return a - b\n"
    "+    return a + b\n"
)


def git_run(cwd: Path, *args: str) -> str:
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


def make_fixture_run(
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
    git_run(repo, "init", "-q", "-b", "main")
    git_run(repo, "add", "--all")
    git_run(repo, "commit", "-qm", "base")
    base_commit = git_run(repo, "rev-parse", "HEAD")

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
