"""Reproduce the A1 mini-SWE-agent smoke run against a synthetic Python defect."""

import argparse
import ast
import hashlib
import json
import os
import platform
import shlex
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory

from minisweagent import __version__ as mini_version
from minisweagent.agents.default import DefaultAgent
from minisweagent.exceptions import Submitted
from minisweagent.models.litellm_model import LitellmModel
from minisweagent.models.utils.actions_toolcall import BASH_TOOL
from openai import APIError, OpenAI

TASK = "Fix celsius_to_fahrenheit so that 0 Celsius becomes 32 Fahrenheit and negative temperatures are handled. Run the public tests."
MODEL = "qwen-plus"
ENDPOINT = "https://dashscope.aliyuncs.com/compatible-mode/v1"
SOLUTION = "temperature.py"
PUBLIC_TEST = "test_temperature.py"
CODE = "def celsius_to_fahrenheit(celsius):\n    return celsius * 9 / 5 - 32\n"
TESTS = """import unittest

from temperature import celsius_to_fahrenheit


class TemperatureTests(unittest.TestCase):
    def test_freezing(self):
        self.assertAlmostEqual(celsius_to_fahrenheit(0), 32)

    def test_boiling(self):
        self.assertAlmostEqual(celsius_to_fahrenheit(100), 212)

    def test_negative(self):
        self.assertAlmostEqual(celsius_to_fahrenheit(-40), -40)
"""
SUBMIT = "echo COMPLETE_TASK_AND_SUBMIT_FINAL_OUTPUT"
STEPS = 10
USD_LIMIT = 0.01
MAX_OUTPUT_TOKENS = 500
TEST_COMMAND = [sys.executable, "-E", "-s", "-B", "-m", "unittest", "-v"]


def process(argv, cwd):
    env = {name: os.environ[name] for name in ("PATH", "SystemRoot", "WINDIR", "TEMP", "TMP") if name in os.environ}
    env.update({
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_AUTHOR_NAME": "Auto Research Fixture",
        "GIT_AUTHOR_EMAIL": "fixture@example.invalid",
        "GIT_COMMITTER_NAME": "Auto Research Fixture",
        "GIT_COMMITTER_EMAIL": "fixture@example.invalid",
        "GIT_AUTHOR_DATE": "2026-11-26T00:00:00Z",
        "GIT_COMMITTER_DATE": "2026-11-26T00:00:00Z",
    })
    return subprocess.run(argv, cwd=cwd, env=env, capture_output=True, timeout=15, check=False)


def git(cwd, *args):
    result = process(["git", "-c", "core.autocrlf=false", *args], cwd)
    if result.returncode:
        raise RuntimeError(result.stderr.decode("utf-8", "replace"))
    return result.stdout


def bounded(output, limit=3000):
    if len(output) <= limit:
        return output
    half = limit // 2
    return output[:half] + f"\n[{len(output) - limit} characters omitted]\n" + output[-half:]


def output_of(result):
    return bounded((result.stdout + result.stderr).decode("utf-8", "replace"))


def write_json(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")


class Trace:
    def __init__(self, path):
        self.path = path
        self.sequence = 0
        path.touch(exist_ok=False)

    def add(self, event, **fields):
        self.sequence += 1
        record = {"seq": self.sequence, "ts": datetime.now(UTC).isoformat(), "event": event, **fields}
        with self.path.open("a", encoding="utf-8", newline="\n") as stream:
            stream.write(json.dumps(record, ensure_ascii=False) + "\n")


class DashScopeModel(LitellmModel):
    abort_exceptions = [*LitellmModel.abort_exceptions, APIError]

    def __init__(self, key, trace):
        super().__init__(
            model_name=MODEL,
            model_kwargs={"temperature": 0, "max_tokens": MAX_OUTPUT_TOKENS, "enable_thinking": False},
        )
        self.client = OpenAI(api_key=key, base_url=ENDPOINT, max_retries=0, timeout=25)
        self.trace = trace

    def _query(self, messages, **kwargs):
        options = self.config.model_kwargs | kwargs
        thinking = options.pop("enable_thinking")
        reply = self.client.chat.completions.create(
            model=self.config.model_name, messages=messages, tools=[BASH_TOOL],
            extra_body={"enable_thinking": thinking}, **options,
        )
        self.trace.add("model_reply", model=reply.model, request_id=reply.id,
                       tokens=reply.usage.model_dump(), **self._calculate_cost(reply))
        return reply

    def _calculate_cost(self, response):
        usage = response.usage
        if usage is None:
            raise ValueError("Missing usage information.")
        # Beijing Qwen Plus non-thinking list prices, inputs <=128k.
        return {"cost": (usage.prompt_tokens * 0.115 + usage.completion_tokens * 0.287) / 1_000_000}


def validate_return(expression):
    if not expression.startswith("return ") or len(expression) > 120 or "\n" in expression or "\r" in expression:
        raise ValueError("Supply a single return expression.")
    nodes = list(ast.walk(ast.parse(expression[7:], mode="eval")))
    allowed = (ast.Expression, ast.BinOp, ast.UnaryOp, ast.Constant, ast.Name, ast.Load,
               ast.Add, ast.Sub, ast.Mult, ast.Div, ast.UAdd, ast.USub)
    if len(nodes) > 24 or any(not isinstance(node, allowed) for node in nodes):
        raise ValueError("Only elementary arithmetic is allowed in the fixture.")
    for node in nodes:
        if isinstance(node, ast.Name) and node.id != "celsius":
            raise ValueError("The only available variable is celsius.")
        if isinstance(node, ast.Constant) and (type(node.value) not in (int, float) or abs(node.value) > 1000):
            raise ValueError("A constant must be a small number.")


class FixtureEnvironment:
    def __init__(self, root, trace):
        self.root = root
        self.trace = trace

    def get_template_vars(self):
        return {}

    def serialize(self):
        return {"info": {"config": {"environment_type": "a1.FixtureEnvironment", "owned_paths": [SOLUTION]}}}

    def perform(self, command):
        args = shlex.split(command)
        if args == ["ls"]:
            return f"{SOLUTION}\n{PUBLIC_TEST}\n", 0
        if len(args) == 2 and args[0] == "cat" and args[1] in (SOLUTION, PUBLIC_TEST):
            return (self.root / args[1]).read_text(encoding="utf-8"), 0
        if args == ["git", "diff"]:
            return git(self.root, "diff", "--", SOLUTION).decode("utf-8"), 0
        if args == ["python", "-m", "unittest", "-v"]:
            result = process(TEST_COMMAND, self.root)
            return output_of(result), result.returncode
        if args == shlex.split(SUBMIT):
            if process(TEST_COMMAND, self.root).returncode != 0:
                return "Submission rejected: the public tests still fail.", 1
            return "Submitted the verified workspace patch.", 0
        if len(args) == 4 and args[0] == "replace":
            _, file, old, new = args
            if file != SOLUTION:
                raise PermissionError(f"Owned-Paths permits editing only {SOLUTION}.")
            validate_return(new)
            path = self.root / file
            content = path.read_text(encoding="utf-8")
            if not old.startswith("return ") or content.count(old) != 1 or content.splitlines()[1] != f"    {old}":
                raise ValueError("The old return statement must match exactly once.")
            updated = content.replace(old, new, 1)
            ast.parse(updated)
            path.write_text(updated, encoding="utf-8", newline="\n")
            return f"Updated {file}.", 0
        raise PermissionError("Command outside the fixture allowlist.")

    def execute(self, action, cwd="", *, source="model"):
        command = action["command"]
        try:
            output, returncode = self.perform(command)
        except (ValueError, PermissionError, SyntaxError, subprocess.TimeoutExpired) as error:
            output, returncode = str(error), 1
        result = {"output": bounded(output), "returncode": returncode, "exception_info": ""}
        self.trace.add("tool_action", source=source, command=command, **result)
        if command.strip() == SUBMIT and returncode == 0:
            raise Submitted({"role": "exit", "content": output,
                             "extra": {"exit_status": "Submitted", "submission": output}})
        return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    project, run = args.project.resolve(), args.out.resolve()
    key = os.environ.get("DASH_SCOPE_API_KEY") or os.environ.get("DASHSCOPE_API_KEY")
    if not key:
        raise SystemExit("A local DashScope API credential is required.")
    run.mkdir(parents=True, exist_ok=False)
    trace = Trace(run / "trace.jsonl")
    project_commit = git(project, "rev-parse", "HEAD").decode().strip()
    recipe = project / "recipes" / "swe" / "R-SWE-02-DEFECT-REPAIR.json"
    with TemporaryDirectory(prefix="mini-a1-") as scratch:
        staging = Path(scratch)
        base, work, replay = (staging / name for name in ("base", "work", "replay"))
        base.mkdir()
        (base / SOLUTION).write_text(CODE, encoding="utf-8", newline="\n")
        (base / PUBLIC_TEST).write_text(TESTS, encoding="utf-8", newline="\n")
        git(base, "init", "-b", "main")
        git(base, "add", "--", SOLUTION, PUBLIC_TEST)
        git(base, "commit", "-m", "Seed Python temperature smoke fixture")
        base_sha = git(base, "rev-parse", "HEAD").decode().strip()
        baseline = process(TEST_COMMAND, base)
        (run / "baseline_tests.txt").write_text(output_of(baseline), encoding="utf-8", newline="\n")
        trace.add("baseline_tests", returncode=baseline.returncode, output=output_of(baseline))
        if baseline.returncode != 1 or "FAILED (failures=3)" not in output_of(baseline):
            raise RuntimeError("The seeded defect did not reproduce as expected.")
        git(staging, "clone", "--no-local", str(base), str(work))
        env = FixtureEnvironment(work, trace)
        probe = env.execute({"command": f"replace {PUBLIC_TEST} 'return 1' 'return 2'"}, source="path_lock_probe")
        if probe["returncode"] != 1 or "Owned-Paths" not in probe["output"]:
            raise RuntimeError("The boundary probe was not rejected.")
        model = DashScopeModel(key, trace)
        agent = DefaultAgent(
            model, env, step_limit=STEPS, cost_limit=USD_LIMIT, wall_time_limit_seconds=120,
            output_path=run / "mini.traj.json",
            system_template="Repair the synthetic Python fixture using the bash tool and the allowed commands.",
            instance_template="""{{task}}
Allowed commands, one per tool call:
ls
cat temperature.py
cat test_temperature.py
replace temperature.py 'exact old return statement' 'new return statement'
python -m unittest -v
git diff
echo COMPLETE_TASK_AND_SUBMIT_FINAL_OUTPUT
Read the file before editing, run the tests before submitting, and use the exact command shapes above.
""",
        )
        try:
            verdict = agent.run(TASK)
        except APIError as error:
            trace.add("api_error", error_type=type(error).__name__, http_status=getattr(error, "status_code", None))
            raise SystemExit(f"DashScope failed: {type(error).__name__}") from None
        status = verdict.get("exit_status")
        trace.add("agent_exit", status=status, calls=agent.n_calls, cost_usd=agent.cost)
        if status != "Submitted":
            raise RuntimeError(f"mini-SWE-agent ended with {status}")
        changed = git(work, "status", "--porcelain").decode().splitlines()
        if changed != [f" M {SOLUTION}"]:
            raise RuntimeError(f"Unexpected workspace diff: {changed}")
        patch = git(work, "diff", "--binary", "--", SOLUTION)
        if not patch:
            raise RuntimeError("Expected a nonempty patch.")
        patch_path = run / "solution.patch"
        patch_path.write_bytes(patch)
        git(staging, "clone", "--no-local", str(base), str(replay))
        git(replay, "apply", "--check", str(patch_path))
        git(replay, "apply", str(patch_path))
        verified = process(TEST_COMMAND, replay)
        (run / "replay_tests.txt").write_text(output_of(verified), encoding="utf-8", newline="\n")
        trace.add("patch_replay", returncode=verified.returncode, output=output_of(verified))
        if verified.returncode != 0:
            raise RuntimeError("The patch did not pass tests from a clean clone.")
        receipt = {
            "run_id": run.name,
            "idempotency_key": run.name,
            "repo_commit_sha": project_commit,
            "recipe_content_sha256": hashlib.sha256(recipe.read_bytes()).hexdigest(),
            "oks_snapshot_ref": "dir_sha256:" + hashlib.sha256(b"").hexdigest(),
            "model_snapshot_id": MODEL,
            "isolation_mode": "subprocess_worktree",
            "docker_image_digest": None,
            "task_base_commit_sha": base_sha,
            "upstream_agent_version": mini_version,
            "upstream_release": "https://github.com/SWE-agent/mini-swe-agent/releases/tag/v2.4.6",
            "model_id_is_alias": True,
            "oks_mounted": False,
            "task_kind": "synthetic_smoke",
            "patch_sha256": hashlib.sha256(patch).hexdigest(),
            "execution_environment": f"{platform.system()} fixture adapter; fixed commands; separate Git clones",
        }
        write_json(run / "lineage_receipt.json", receipt)
        write_json(run / "result.json", {
            "agent_status": status, "baseline_tests": baseline.returncode, "replay_tests": verified.returncode,
            "tool_actions": sum(1 for line in trace.path.read_text(encoding="utf-8").splitlines()
                                if (event := json.loads(line))["event"] == "tool_action" and event["source"] == "model"),
            "api_calls": agent.n_calls, "estimated_cost_usd": agent.cost, "allowed_paths": [SOLUTION],
            "step_limit": STEPS, "cost_limit_usd": USD_LIMIT, "max_response_tokens": MAX_OUTPUT_TOKENS,
        })
    print(f"mini-SWE-agent {mini_version}: {status}, {agent.n_calls} requests, patch replay passed.")


if __name__ == "__main__":
    main()
