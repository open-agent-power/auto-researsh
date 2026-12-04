"""Run a CP0 defect-repair task prepared as a v0.4 run directory."""

import argparse
import hashlib
import json
import os
import re
import sys
from decimal import Decimal
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryDirectory

from jsonschema import ValidationError

from autoresearch._contracts import load_validator

from .team_dispatcher import approve_plan, build_dispatch
from .tools import Workspace, git

PROJECT = Path(__file__).resolve().parents[3]


def json_file(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def write_json(path: Path, data: dict) -> None:
    with path.open("x", encoding="utf-8", newline="\n") as stream:
        json.dump(data, stream, indent=2, ensure_ascii=False)
        stream.write("\n")


def write_dispatch(path: Path, record: dict, *, update: bool = False) -> None:
    load_validator(PROJECT / "contracts", "dispatch-contract").validate(record)
    content = json.dumps(record, ensure_ascii=False) + "\n"
    if not update:
        with path.open("x", encoding="utf-8", newline="\n") as stream:
            stream.write(content)
        return
    with NamedTemporaryFile(mode="w", encoding="utf-8", newline="\n",
                            dir=path.parent, delete=False) as stream:
        temporary_path = Path(stream.name)
        stream.write(content)
    try:
        temporary_path.replace(path)
    finally:
        temporary_path.unlink(missing_ok=True)


def clone(source: Path, target: Path, commit: str) -> None:
    git(target.parent, "clone", "--no-local", "--no-checkout", "--", str(source), str(target))
    git(target, "checkout", "--detach", commit)


def run_task(run: Path) -> int:
    # Keep mini-SWE-agent configuration run-local and out of the user profile.
    os.environ["MSWEA_GLOBAL_CONFIG_DIR"] = str(run / ".mini-config")
    os.environ["MSWEA_SILENT_STARTUP"] = "1"
    os.environ["LITELLM_LOCAL_MODEL_COST_MAP"] = "True"
    os.environ["LITELLM_TELEMETRY"] = "False"
    from .stage_runner import MINI_VERSION, Budget, EventStream, resolve_provider_config, run_stage

    task = json_file(run / "task_input.json")
    resolved_path = run / "resolved_recipe.json"
    resolved_recipe_sha = hashlib.sha256(resolved_path.read_bytes()).hexdigest()
    recipe = json_file(resolved_path)
    load_validator(PROJECT / "contracts", "resolved-recipe").validate(recipe)
    if recipe["recipe_id"] != "R-SWE-02-DEFECT-REPAIR":
        raise ValueError("CP0 repair harness requires recipe_id R-SWE-02-DEFECT-REPAIR.")
    stage_models = recipe["stage_model_map"]
    plan_provider = resolve_provider_config(stage_models["plan"])
    build_provider = resolve_provider_config(stage_models["build"])
    if task.get("run_id", run.name) != run.name:
        raise ValueError("task_input.run_id must match the run directory name.")
    commit = task["base_commit"]
    if not isinstance(commit, str) or not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise ValueError("base_commit must be a full Git commit SHA.")
    if not isinstance(task["description"], str) or not task["description"].strip():
        raise ValueError("description must be nonempty text.")
    owned, test_command = task["owned_paths"], task["public_test_cmd"]
    for value in (owned, test_command):
        if not isinstance(value, list) or not value or any(not isinstance(x, str) or not x for x in value):
            raise ValueError("owned_paths and public_test_cmd must be nonempty arrays of strings.")
    # This uses an operator-approved argv and is for trusted source only.
    test_command = [sys.executable if part == "{python}" else part for part in test_command]
    source = (run / task["repo_path"]).resolve(strict=True)
    if not source.is_dir():
        raise ValueError("repo_path must point to a trusted local Git checkout.")
    checkout = Path(git(source, "rev-parse", "--show-toplevel").decode().strip()).resolve()
    if checkout != source:
        raise ValueError("repo_path must identify the checkout root.")
    # An existing trace is an exclusive run marker. Never overwrite run artifacts.
    trace = EventStream(run / "trace.jsonl")
    trace.add("recipe_frozen", recipe_id=recipe["recipe_id"], recipe_content_sha256=recipe["recipe_content_sha256"],
              resolved_recipe_sha256=resolved_recipe_sha)
    budget = Budget(recipe["guardrails"]["max_total_steps"],
                    Decimal(str(recipe["guardrails"]["max_budget_usd"])), trace)
    repository_commit = git(PROJECT, "rev-parse", "HEAD").decode().strip()
    harness_files = sorted(Path(__file__).resolve().parent.glob("*.py"))
    code_digest = hashlib.sha256()
    for file in harness_files:
        code_digest.update(file.name.encode() + b"\0" + file.read_bytes() + b"\0")
    dispatch_path = run / "dispatch_contracts.jsonl"
    dispatch = None
    stage = "preflight"
    try:
        with TemporaryDirectory(prefix="ar-cp0-") as scratch:
            work, replay = Path(scratch) / "work", Path(scratch) / "replay"
            clone(source, work, commit)
            workspace = Workspace(work, owned, test_command)
            original_code, original_output = workspace.run_shell()
            trace.add("public_test", stage=stage, returncode=original_code, output=original_output)
            if original_code != 1:
                raise RuntimeError("The task must reproduce a public test failure (exit code 1).")
            if workspace.patch():
                raise RuntimeError("The public test command changed the initial checkout.")

            stage = "plan"
            trace.add("stage", stage=stage, task_id=task["task_id"], base_commit=commit,
                      approved_path_candidates=sorted(workspace.owned))
            result = run_stage(stage, task["description"], workspace, budget, plan_provider.api_key,
                               run / "plan.traj.json", provider=plan_provider)
            status = result.get("exit_status")
            trace.add("agent_exit", stage=stage, status=status, requests=budget.attempts,
                      tool_actions=budget.tool_actions, cost_usd=str(budget.spent))
            if status != "PlanSubmitted":
                raise RuntimeError(f"PLAN stopped with status {status}.")
            plan = approve_plan(result["plan"], workspace)
            if workspace.patch():
                raise RuntimeError("The checkout changed during read-only PLAN.")
            plan_path = run / "plan.json"
            plan_artifact = {
                "run_id": run.name, "task_id": task["task_id"],
                **plan.model_dump(), "public_test_cmd": task["public_test_cmd"],
            }
            write_json(plan_path, plan_artifact)
            pending_dispatch = build_dispatch(run.name, plan, task["public_test_cmd"])
            write_dispatch(dispatch_path, pending_dispatch)
            dispatch = pending_dispatch
            trace.add("dispatch_frozen", dispatch_id=dispatch["dispatch_id"], owned_paths=dispatch["owned_paths"])

            stage = "build"
            trace.add("stage", stage=stage)
            workspace = Workspace(work, plan.owned_paths, test_command)
            result = run_stage(stage, task["description"], workspace, budget, build_provider.api_key,
                               run / "mini.traj.json",
                               repair_plan=json.dumps(plan_artifact, ensure_ascii=False),
                               provider=build_provider)
            status = result.get("exit_status")
            trace.add("agent_exit", stage=stage, status=status, requests=budget.attempts,
                      tool_actions=budget.tool_actions, cost_usd=str(budget.spent))
            if status != "Submitted":
                raise RuntimeError(f"BUILD stopped with status {status}.")

            stage = "verify_repair"
            trace.add("stage", stage=stage)
            patch = workspace.patch()
            if not patch:
                raise RuntimeError("The model did not produce a nonempty patch.")
            diff = git(work, "diff", "--numstat", "HEAD", "--").decode().splitlines()
            try:
                diff_lines = sum(int(value) for line in diff for value in line.split("\t", 2)[:2])
            except ValueError as error:
                raise RuntimeError("The first Harness supports text patches only.") from error
            if diff_lines > recipe["guardrails"]["max_unverified_diff_lines"]:
                raise RuntimeError("The patch exceeds the configured line budget.")
            code, output = workspace.run_shell()
            trace.add("public_test", stage=stage, returncode=code, output=output)
            if code != 0 or patch != workspace.patch():
                raise RuntimeError("The repair failed public tests or the test command changed the patch.")

            stage = "review"
            trace.add("stage", stage=stage)
            clone(source, replay, commit)
            scratch_patch = Path(scratch) / "solution.patch"
            scratch_patch.write_bytes(patch)
            git(replay, "apply", "--check", "--", str(scratch_patch))
            git(replay, "apply", "--", str(scratch_patch))
            clean = Workspace(replay, plan.owned_paths, test_command)
            code, output = clean.run_shell()
            trace.add("patch_replay", stage=stage, returncode=code, output=output)
            if code != 0 or clean.patch() != patch:
                raise RuntimeError("The replay failed or changed the recorded patch.")
            dispatch["stop_gate_results"] = {
                "status": "passed", "owned_paths": "passed", "diff_line_budget": "passed",
                "public_tests": "passed", "clean_replay": "passed",
            }
            write_dispatch(dispatch_path, dispatch, update=True)
            receipt = {
                "run_id": run.name, "idempotency_key": run.name, "repo_commit_sha": repository_commit,
                "recipe_content_sha256": recipe["recipe_content_sha256"],
                "oks_snapshot_ref": "dir_sha256:" + hashlib.sha256(b"").hexdigest(),
                "model_snapshot_id": build_provider.model_id, "isolation_mode": "subprocess_worktree", "docker_image_digest": None,
                "task_id": task["task_id"], "task_base_commit_sha": commit, "mini_swe_agent_version": MINI_VERSION,
                "harness_source_sha256": code_digest.hexdigest(), "oks_mounted": False,
                "patch_sha256": hashlib.sha256(patch).hexdigest(), "requests": budget.attempts,
                "cost_usd": float(budget.spent), "tool_actions": budget.tool_actions,
                "plan_sha256": hashlib.sha256(plan_path.read_bytes()).hexdigest(),
                "dispatch_sha256": hashlib.sha256(dispatch_path.read_bytes()).hexdigest(),
            }
            load_validator(PROJECT / "contracts", "lineage-receipt").validate(receipt)
            with (run / "solution.patch").open("xb") as stream:
                stream.write(patch)
            write_json(run / "lineage_receipt.json", receipt)
        trace.add("run_completed", patch_sha256=receipt["patch_sha256"])
    except Exception as error:
        if dispatch is not None:
            dispatch["stop_gate_results"] = {
                "status": "failed", "stage": stage, "error_type": type(error).__name__, "message": str(error),
            }
            try:
                write_dispatch(dispatch_path, dispatch, update=True)
            except OSError as write_error:
                trace.add("dispatch_write_failed", message=str(write_error))
        trace.add("run_failed", stage=stage, error_type=type(error).__name__, message=str(error))
        raise
    print(f"{task['task_id']}: patch replay passed; {budget.attempts} requests; USD {budget.spent}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-dir", type=Path, required=True)
    options = parser.parse_args()
    try:
        return run_task(options.run_dir.resolve(strict=True))
    except (OSError, RuntimeError, ValueError, KeyError, ValidationError) as error:
        print(error, file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
