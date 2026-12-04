"""M4.2 Independent Sandbox Judge: clean checkout, off-repo hidden assertions, and task_trial.json."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from jsonschema import ValidationError

from autoresearch._contracts import load_validator
from autoresearch.evals.pack_loader import get_task

PROJECT_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_CONTRACTS_DIR = PROJECT_ROOT / "contracts"
COMMIT_SHA_RE = re.compile(r"^[0-9a-f]{40}$")
VALID_ISOLATION_MODES = ("subprocess_worktree", "rootless_docker")


class HandoffVerificationError(ValueError):
    """Raised when run artifacts fail identity, hash, or isolation handoff checks."""


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _read_json(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError) as error:
        raise HandoffVerificationError(f"{path}: invalid JSON: {error}") from error
    if not isinstance(data, dict):
        raise HandoffVerificationError(f"{path}: expected JSON object")
    return data


def _read_trace_events(trace_path: Path) -> list[dict[str, Any]]:
    if not trace_path.exists():
        return []
    events: list[dict[str, Any]] = []
    for lineno, line in enumerate(trace_path.read_text(encoding="utf-8-sig").splitlines(), start=1):
        if not line.strip():
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError as error:
            raise HandoffVerificationError(f"{trace_path}:{lineno}: invalid JSONL: {error}") from error
        if isinstance(record, dict):
            events.append(record)
    return events


def _extract_trace_metrics(events: list[dict[str, Any]]) -> dict[str, Any]:
    prompt_tokens = 0
    completion_tokens = 0
    cost_usd = 0.0
    repair_rounds = 0
    terminal_status: str | None = None
    terminal_reason: str | None = None
    recorded_patch_sha: str | None = None
    recorded_resolved_sha: str | None = None

    for event in events:
        kind = str(event.get("event") or event.get("type") or "").lower()
        usage = event.get("usage") if isinstance(event.get("usage"), dict) else event
        if isinstance(usage.get("prompt_tokens"), int):
            prompt_tokens += max(0, usage["prompt_tokens"])
        if isinstance(usage.get("completion_tokens"), int):
            completion_tokens += max(0, usage["completion_tokens"])
        if kind == "model_reply" and event.get("cost_usd") is not None:
            try:
                cost_usd += max(0.0, float(event["cost_usd"]))
            except (TypeError, ValueError):
                pass
        elif kind != "agent_exit" and isinstance(event.get("cost_usd"), (int, float)):
            cost_usd += max(0.0, float(event["cost_usd"]))
        if kind in {"repair_round", "verify_repair_retry"}:
            repair_rounds += 1
        if isinstance(event.get("patch_sha256"), str):
            recorded_patch_sha = event["patch_sha256"]
        if isinstance(event.get("resolved_recipe_sha256"), str):
            recorded_resolved_sha = event["resolved_recipe_sha256"]

        status_hint = str(event.get("terminal_status") or event.get("status") or kind).lower()
        if status_hint in {"stop_gate_blocked", "budget_exceeded", "infra_error"}:
            terminal_status = status_hint
            terminal_reason = str(event.get("reason") or event.get("message") or status_hint)

    return {
        "prompt_tokens": prompt_tokens,
        "completion_tokens": completion_tokens,
        "cost_usd": round(cost_usd, 6),
        "repair_rounds": repair_rounds,
        "terminal_status": terminal_status,
        "terminal_reason": terminal_reason,
        "recorded_patch_sha": recorded_patch_sha,
        "recorded_resolved_sha": recorded_resolved_sha,
    }


def _extract_patch_paths(patch_text: str) -> set[str]:
    paths: set[str] = set()
    for line in patch_text.splitlines():
        if line.startswith("+++ b/"):
            paths.add(line[len("+++ b/") :].strip())
        elif line.startswith("--- a/"):
            paths.add(line[len("--- a/") :].strip())
    paths.discard("/dev/null")
    return paths


def _run_git(cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
    env = {
        "PATH": os.environ.get("PATH", ""),
        "SYSTEMROOT": os.environ.get("SYSTEMROOT", ""),
        "TEMP": os.environ.get("TEMP", ""),
        "TMP": os.environ.get("TMP", ""),
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": os.devnull,
    }
    return subprocess.run(
        ["git", "-c", "core.autocrlf=false", "-c", f"core.hooksPath={os.devnull}", *args],
        cwd=cwd,
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )


def _run_test_cmd(cwd: Path, cmd: list[str], timeout_s: int = 180) -> tuple[bool, str, bool]:
    """Run a test command in a stripped environment. Returns (passed, summary, is_infra_error)."""
    resolved_cmd = [sys.executable if part == "{python}" else part for part in cmd]
    env = {
        "PATH": os.environ.get("PATH", ""),
        "SYSTEMROOT": os.environ.get("SYSTEMROOT", ""),
        "TEMP": os.environ.get("TEMP", ""),
        "TMP": os.environ.get("TMP", ""),
        "PYTHONDONTWRITEBYTECODE": "1",
    }
    try:
        proc = subprocess.run(
            resolved_cmd,
            cwd=cwd,
            env=env,
            text=True,
            capture_output=True,
            timeout=timeout_s,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        return False, f"infra_error: {error}", True

    combined = (proc.stdout + "\n" + proc.stderr).strip()
    summary = combined[-600:] if combined else f"exit_code={proc.returncode}"
    return proc.returncode == 0, summary, False


def verify_run_handoff(
    run_dir: Path,
    *,
    isolation_mode: str = "subprocess_worktree",
    docker_image_digest: str | None = None,
    catalog_path: Path | None = None,
    contracts_dir: Path | None = None,
) -> dict[str, Any]:
    """Verify cross-file identity, hash integrity, and isolation tier before judging."""
    if isolation_mode not in VALID_ISOLATION_MODES:
        raise HandoffVerificationError(f"Unsupported isolation_mode '{isolation_mode}'")

    contracts = contracts_dir or DEFAULT_CONTRACTS_DIR
    task_input = _read_json(run_dir / "task_input.json")
    resolved_path = run_dir / "resolved_recipe.json"
    resolved_bytes = resolved_path.read_bytes() if resolved_path.exists() else None
    if resolved_bytes is None:
        raise HandoffVerificationError(f"Missing required artifact: {resolved_path}")
    resolved_recipe = _read_json(resolved_path)
    try:
        load_validator(contracts, "resolved-recipe").validate(resolved_recipe)
    except ValidationError as error:
        raise HandoffVerificationError(f"resolved_recipe.json schema error: {error.message}") from error

    run_id = task_input.get("run_id")
    if not isinstance(run_id, str) or run_id != run_dir.name:
        raise HandoffVerificationError("task_input.run_id must match the run directory name")

    dataset_split = task_input.get("dataset_split")
    if dataset_split not in {"smoke", "dev", "validation", "sealed_holdout"}:
        raise HandoffVerificationError(f"Invalid dataset_split: {dataset_split}")

    if dataset_split == "sealed_holdout" and isolation_mode != "rootless_docker":
        raise HandoffVerificationError("sealed_holdout evaluation requires rootless_docker isolation")

    if isolation_mode == "rootless_docker":
        if not docker_image_digest:
            raise HandoffVerificationError("rootless_docker requires an explicit docker_image_digest")
        if shutil.which("docker") is None:
            raise RuntimeError("rootless_docker requested but docker runtime is unavailable; refusing silent downgrade")

    base_commit = task_input.get("base_commit")
    if not isinstance(base_commit, str) or not COMMIT_SHA_RE.fullmatch(base_commit):
        raise HandoffVerificationError("task_input.base_commit must be a 40-char lowercase Git SHA")

    if catalog_path is not None:
        spec = get_task(catalog_path, str(task_input["task_id"]))
        if spec.base_commit != base_commit:
            raise HandoffVerificationError(
                f"base_commit mismatch with catalog.yaml: {base_commit} != {spec.base_commit}"
            )

    receipt_path = run_dir / "lineage_receipt.json"
    receipt: dict[str, Any] | None = None
    if receipt_path.exists():
        receipt = _read_json(receipt_path)
        try:
            load_validator(contracts, "lineage-receipt").validate(receipt)
        except ValidationError as error:
            raise HandoffVerificationError(f"lineage_receipt.json schema error: {error.message}") from error
        if receipt["run_id"] != run_id:
            raise HandoffVerificationError("lineage_receipt.run_id does not match run_id")
        if receipt["recipe_content_sha256"] != resolved_recipe["recipe_content_sha256"]:
            raise HandoffVerificationError("lineage_receipt.recipe_content_sha256 mismatch with resolved_recipe.json")

    events = _read_trace_events(run_dir / "trace.jsonl")
    metrics = _extract_trace_metrics(events)

    actual_resolved_sha = _sha256_bytes(resolved_bytes)
    if metrics["recorded_resolved_sha"] and metrics["recorded_resolved_sha"] != actual_resolved_sha:
        raise HandoffVerificationError("resolved_recipe.json bytes do not match trace.jsonl resolved_recipe_sha256")

    patch_path = run_dir / "solution.patch"
    patch_sha: str | None = None
    if patch_path.exists():
        patch_sha = _sha256_bytes(patch_path.read_bytes())
        expected_patch_sha = None
        if receipt and isinstance(receipt.get("patch_sha256"), str):
            expected_patch_sha = receipt["patch_sha256"]
        elif metrics["recorded_patch_sha"]:
            expected_patch_sha = metrics["recorded_patch_sha"]
        if expected_patch_sha and expected_patch_sha != patch_sha:
            raise HandoffVerificationError("solution.patch SHA-256 mismatch with receipt/trace record")

    return {
        "task_input": task_input,
        "resolved_recipe": resolved_recipe,
        "receipt": receipt,
        "metrics": metrics,
        "patch_path": patch_path if patch_path.exists() else None,
        "patch_sha256": patch_sha,
    }


def judge_trial(
    run_dir: Path,
    *,
    secrets_dir: Path | None = None,
    isolation_mode: str = "subprocess_worktree",
    docker_image_digest: str | None = None,
    catalog_path: Path | None = None,
    contracts_dir: Path | None = None,
    hidden_test_cmd: list[str] | None = None,
    timeout_s: int = 180,
    overwrite: bool = False,
) -> dict[str, Any]:
    """Independently judge a run directory and write a schema-validated task_trial.json."""
    started = time.monotonic()
    contracts = contracts_dir or DEFAULT_CONTRACTS_DIR
    trial_path = run_dir / "task_trial.json"
    if trial_path.exists() and not overwrite:
        raise FileExistsError(f"Refusing to overwrite existing trial record: {trial_path}")

    verified = verify_run_handoff(
        run_dir,
        isolation_mode=isolation_mode,
        docker_image_digest=docker_image_digest,
        catalog_path=catalog_path,
        contracts_dir=contracts,
    )
    task = verified["task_input"]
    resolved = verified["resolved_recipe"]
    metrics = verified["metrics"]
    patch_path: Path | None = verified["patch_path"]
    patch_sha: str | None = verified["patch_sha256"]

    run_id = task["run_id"]
    task_id = task["task_id"]
    dataset_split = task["dataset_split"]
    base_commit = task["base_commit"]
    owned_paths = set(task.get("owned_paths") or [])
    public_test_cmd = list(task["public_test_cmd"])

    patch_applied = False
    target_tests_passed = False
    regression_tests_passed = False
    target_summary: str | None = None
    status: str

    if patch_path is None and metrics["terminal_status"] in {"stop_gate_blocked", "budget_exceeded", "infra_error"}:
        status = metrics["terminal_status"]
        target_summary = metrics["terminal_reason"]
    elif patch_path is None:
        status = "patch_apply_failed"
        target_summary = "solution.patch not found"
    else:
        patch_text = patch_path.read_text(encoding="utf-8-sig")
        touched = _extract_patch_paths(patch_text)
        if not patch_text.strip():
            status = "patch_apply_failed"
            target_summary = "solution.patch is empty"
        elif owned_paths and not touched.issubset(owned_paths):
            extra = sorted(touched - owned_paths)
            status = "stop_gate_blocked"
            target_summary = f"patch modifies unowned paths: {', '.join(extra)}"
        else:
            effective_secrets = secrets_dir
            if effective_secrets is None and os.environ.get("AR_EVAL_SECRETS_DIR"):
                effective_secrets = Path(os.environ["AR_EVAL_SECRETS_DIR"])
            hidden_dir = (effective_secrets / dataset_split / task_id) if effective_secrets else None

            source_repo = (run_dir / task["repo_path"]).resolve()
            if not source_repo.is_dir():
                status = "infra_error"
                target_summary = f"source repo not found: {source_repo}"
            elif hidden_dir is None or not hidden_dir.is_dir():
                status = "infra_error"
                target_summary = f"hidden eval directory not found: {hidden_dir}"
            else:
                with TemporaryDirectory(prefix="ar-judge-") as temp_root:
                    work_repo = Path(temp_root) / "checkout"
                    clone = _run_git(Path(temp_root), "clone", "--no-local", "--no-checkout", "--", str(source_repo), str(work_repo))
                    checkout = _run_git(work_repo, "checkout", "--detach", base_commit) if clone.returncode == 0 else clone
                    if checkout.returncode != 0:
                        status = "infra_error"
                        target_summary = f"failed to checkout base_commit {base_commit}: {checkout.stderr.strip()}"
                    else:
                        apply_proc = _run_git(work_repo, "apply", "--whitespace=nowarn", str(patch_path.resolve()))
                        if apply_proc.returncode != 0:
                            status = "patch_apply_failed"
                            target_summary = apply_proc.stderr.strip() or "git apply failed"
                        else:
                            patch_applied = True
                            hidden_files = sorted(hidden_dir.glob("*.py"))
                            if not hidden_files and hidden_test_cmd is None:
                                status = "infra_error"
                                target_summary = f"no hidden test files found in {hidden_dir}"
                            else:
                                # Run existing regression tests first on clean patched checkout.
                                reg_ok, reg_summary, reg_infra = _run_test_cmd(work_repo, public_test_cmd, timeout_s=timeout_s)
                                regression_tests_passed = reg_ok

                                # Copy hidden tests into isolated temporary checkout and run them.
                                injected_paths: list[Path] = []
                                hidden_test_dir = work_repo / "_ar_hidden_eval"
                                hidden_test_dir.mkdir(exist_ok=True)
                                for hf in hidden_files:
                                    dst = hidden_test_dir / hf.name
                                    shutil.copyfile(hf, dst)
                                    injected_paths.append(dst)

                                h_cmd = hidden_test_cmd or [
                                    "{python}", "-m", "unittest", "discover", "-s", "_ar_hidden_eval", "-p", "*.py", "-q"
                                ]
                                tgt_ok, tgt_summary, tgt_infra = _run_test_cmd(work_repo, h_cmd, timeout_s=timeout_s)
                                target_tests_passed = tgt_ok
                                target_summary = f"target: {tgt_summary} | regression: {reg_summary}"

                                if reg_infra or tgt_infra:
                                    status = "infra_error"
                                elif target_tests_passed and regression_tests_passed:
                                    status = "passed"
                                else:
                                    status = "failed"

    wall_clock_s = round(time.monotonic() - started, 3)
    trial: dict[str, Any] = {
        "schema_version": "auto-research.task-trial/v0.4",
        "trial_id": f"trial-{run_id}",
        "run_id": run_id,
        "task_id": task_id,
        "dataset_split": dataset_split,
        "recipe_id": resolved["recipe_id"],
        "recipe_content_sha256": resolved["recipe_content_sha256"],
        "status": status,
        "isolation_mode": isolation_mode,
        "patch_applied": patch_applied,
        "patch_sha256": patch_sha,
        "target_tests_passed": target_tests_passed,
        "regression_tests_passed": regression_tests_passed,
        "tokens": {
            "prompt": metrics["prompt_tokens"],
            "completion": metrics["completion_tokens"],
        },
        "cost_usd": metrics["cost_usd"],
        "wall_clock_s": wall_clock_s,
        "repair_rounds": metrics["repair_rounds"],
        "docker_image_digest": docker_image_digest,
        "target_tests_summary": target_summary,
    }

    load_validator(contracts, "task-trial").validate(trial)
    payload = (json.dumps(trial, indent=2, sort_keys=True, ensure_ascii=False) + "\n").encode("utf-8")
    mode = "wb" if overwrite else "xb"
    with trial_path.open(mode) as stream:
        stream.write(payload)
    return trial


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-dir", required=True, type=Path)
    parser.add_argument("--secrets-dir", type=Path, default=None)
    parser.add_argument("--isolation-mode", choices=VALID_ISOLATION_MODES, default="subprocess_worktree")
    parser.add_argument("--docker-image-digest", type=str, default=None)
    parser.add_argument("--catalog", type=Path, default=None)
    parser.add_argument("--contracts-dir", type=Path, default=DEFAULT_CONTRACTS_DIR)
    parser.add_argument("--overwrite", action="store_true")
    args = parser.parse_args(argv)
    try:
        trial = judge_trial(
            args.run_dir.resolve(),
            secrets_dir=args.secrets_dir.resolve() if args.secrets_dir else None,
            isolation_mode=args.isolation_mode,
            docker_image_digest=args.docker_image_digest,
            catalog_path=args.catalog.resolve() if args.catalog else None,
            contracts_dir=args.contracts_dir.resolve(),
            overwrite=args.overwrite,
        )
    except (HandoffVerificationError, FileExistsError, RuntimeError, ValueError, KeyError) as error:
        print(error, file=sys.stderr)
        return 2
    print(f"Judged {trial['run_id']}: status={trial['status']} -> {args.run_dir / 'task_trial.json'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
