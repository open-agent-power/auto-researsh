"""Prepare the public more-itertools 10.8.0 repair fixture for the CP0 Harness."""

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tarfile
import urllib.request
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
SOURCE = "https://files.pythonhosted.org/packages/ea/5d/38b681d3fce7a266dd9ab73c66959406d565b3e85f21d5e66e1181d93721/more_itertools-10.8.0.tar.gz"
SOURCE_SHA256 = "f638ddf8a1a0d134181275fb5d58b086ead7c6a72429ad725c67503f13ba30bd"
MODEL = "gemini-3.5-flash-lite"
TASK = "more_itertools_exactly_n_negative"
TARGET = "more_itertools/more.py"


def git(cwd: Path, *args: str) -> str:
    settings = os.environ | {
        "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_AUTHOR_NAME": "Auto Research Fixture", "GIT_AUTHOR_EMAIL": "fixture@example.invalid",
        "GIT_COMMITTER_NAME": "Auto Research Fixture", "GIT_COMMITTER_EMAIL": "fixture@example.invalid",
        "GIT_AUTHOR_DATE": "2026-11-26T00:00:00Z", "GIT_COMMITTER_DATE": "2026-11-26T00:00:00Z",
    }
    return subprocess.check_output(
        ["git", "-c", "core.autocrlf=false", "-c", f"core.hooksPath={os.devnull}", *args],
        cwd=cwd, env=settings, text=True,
    ).strip()


def prepare(run: Path, *, model: str = MODEL) -> None:
    run.mkdir(parents=True, exist_ok=False)
    with TemporaryDirectory(prefix="ar-more-itertools-") as folder:
        scratch = Path(folder)
        archive = scratch / "more_itertools.tar.gz"
        with urllib.request.urlopen(SOURCE, timeout=30) as source, archive.open("wb") as output:
            shutil.copyfileobj(source, output)
        if hashlib.sha256(archive.read_bytes()).hexdigest() != SOURCE_SHA256:
            raise ValueError("The PyPI source archive failed its SHA-256 check.")
        with tarfile.open(archive) as release:
            release.extractall(scratch, filter="data")
        source = scratch / "more_itertools-10.8.0"
        target = run / "source"
        shutil.copytree(source, target)
    shutil.copyfile(ROOT / "eval_packs" / "smoke" / "more_itertools_exactly_n.py",
                    target / "tests" / "test_auto_research_regression.py")
    git(target, "init", "-q", "-b", "main")
    git(target, "add", "--all", "--chmod=-x")
    git(target, "commit", "-qm", "Import more-itertools 10.8.0 and public regression test")
    task = {
        "run_id": run.name, "task_id": TASK, "dataset_split": "smoke", "repo_path": "source",
        "repo_url": "https://github.com/more-itertools/more-itertools", "base_commit": git(target, "rev-parse", "HEAD"),
        "description": "In more-itertools 10.8.0, exactly_n should return False for any negative count without consuming the iterable. A sufficiently negative count currently raises ValueError. Preserve behavior for zero and positive counts. Fix it in more_itertools/more.py. Do not edit the public regression or existing tests.",
        "owned_paths": [TARGET],
        "public_test_cmd": ["{python}", "-m", "unittest", "discover", "-s", "tests", "-q"],
        "upstream_source": SOURCE, "upstream_source_sha256": SOURCE_SHA256,
    }
    recipe_file = ROOT / "recipes" / "swe" / "R-SWE-02-DEFECT-REPAIR.json"
    original = recipe_file.read_bytes()
    recipe = json.loads(original)
    resolved = {
        "schema_version": "auto-research.resolved-recipe/v0.4", "recipe_id": recipe["recipe_id"],
        "recipe_version": recipe["version"], "recipe_content_sha256": hashlib.sha256(original).hexdigest(),
        "router_mode": "passthrough", "stage_model_map": dict.fromkeys(recipe["stages"], model),
        "resolved_params": recipe["tunable_params"], "guardrails": recipe["guardrails"],
    }
    for filename, data in (("task_input.json", task), ("resolved_recipe.json", resolved)):
        (run / filename).write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(f"Prepared {task['task_id']} at {run}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--model", default=MODEL, help="Frozen model snapshot ID (default: Google Gemini).")
    args = parser.parse_args()
    try:
        prepare(args.out.resolve(), model=args.model)
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        print(error, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
