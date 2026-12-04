"""Exercise read-only PLAN and freeze the approved dispatch before BUILD."""

import json
from decimal import Decimal
from pathlib import Path

import pytest

from autoresearch._contracts import load_validator
from autoresearch.harness.run_task import write_dispatch
from autoresearch.harness.team_dispatcher import approve_plan, build_dispatch

pytest.importorskip("minisweagent")

from minisweagent.exceptions import InterruptAgentFlow

from autoresearch.harness.stage_runner import STAGE_TOOLS, Budget, EventStream, WorkspaceEnvironment

ROOT = Path(__file__).resolve().parents[1]


class ProbeWorkspace:
    owned = frozenset({"src/main.py", "src/extra.py"})
    tracked = frozenset({"src/main.py", "src/extra.py", "tests/test_main.py"})

    def __init__(self):
        self.commands = []

    def path(self, name):
        return Path(name)

    def dispatch(self, command):
        self.commands.append(command)
        return 0, "workspace read"


def proposal(*paths):
    return {
        "summary": "Correct the boundary condition.",
        "locations": ["src/main.py"],
        "steps": ["Edit the condition and run public tests."],
        "owned_paths": list(paths),
    }


def test_plan_advertises_read_only_tools_and_blocks_writes_and_tests(tmp_path):
    assert {entry["function"]["name"] for entry in STAGE_TOOLS["plan"]} == {
        "read_file", "search_code", "submit_plan",
    }
    workspace = ProbeWorkspace()
    trace = EventStream(tmp_path / "trace.jsonl")
    env = WorkspaceEnvironment(workspace, Budget(8, Decimal("0.50"), trace), "plan")
    for command in (
        'apply_edit {"path":"src/main.py","old_str":"old","new_str":"new"}',
        "run_shell {}",
    ):
        result = env.execute({"command": command})
        assert result["returncode"] == 1
        assert result["output"].startswith("PLAN does not allow ")
    assert workspace.commands == []
    assert env.execute({"command": 'read_file {"path":"src/main.py"}'})["returncode"] == 0
    rows = [json.loads(line) for line in trace.path.read_text(encoding="utf-8").splitlines()]
    assert [(row["stage"], row["returncode"]) for row in rows] == [
        ("plan", 1), ("plan", 1), ("plan", 0),
    ]


def test_plan_rejects_an_unapproved_path_and_accepts_a_subset(tmp_path):
    workspace = ProbeWorkspace()
    trace = EventStream(tmp_path / "trace.jsonl")
    env = WorkspaceEnvironment(workspace, Budget(8, Decimal("0.50"), trace), "plan")
    blocked = env.execute({"command": "submit_plan " + json.dumps(proposal("tests/test_main.py"))})
    assert blocked["returncode"] == 1
    assert "outside the approved Owned-Paths" in blocked["output"]
    with pytest.raises(InterruptAgentFlow) as accepted:
        env.execute({"command": "submit_plan " + json.dumps(proposal("src/main.py"))})
    approved = accepted.value.messages[0]["extra"]
    assert approved["exit_status"] == "PlanSubmitted"
    assert approved["plan"]["owned_paths"] == ["src/main.py"]


def test_dispatch_freezes_approved_paths_and_can_record_terminal_result(tmp_path):
    plan = approve_plan(proposal("src/main.py"), ProbeWorkspace())
    record = build_dispatch("run-1", plan, ["{python}", "-m", "unittest"])
    target = tmp_path / "dispatch_contracts.jsonl"
    write_dispatch(target, record)
    pending = json.loads(target.read_text(encoding="utf-8"))
    assert pending["owned_paths"] == ["src/main.py"]
    assert pending["role"] == "implementer"
    assert pending["stop_gate_results"] == {"status": "pending"}

    record["stop_gate_results"] = {"status": "passed"}
    write_dispatch(target, record, update=True)
    completed = json.loads(target.read_text(encoding="utf-8"))
    load_validator(ROOT / "contracts", "dispatch-contract").validate(completed)
    assert completed == pending | {"stop_gate_results": {"status": "passed"}}
    assert list(tmp_path.iterdir()) == [target]


def test_plan_and_build_share_one_action_budget(tmp_path):
    workspace = ProbeWorkspace()
    trace = EventStream(tmp_path / "trace.jsonl")
    budget = Budget(1, Decimal("0.50"), trace)
    plan = WorkspaceEnvironment(workspace, budget, "plan")
    build = WorkspaceEnvironment(workspace, budget, "build")
    plan.execute({"command": 'read_file {"path":"src/main.py"}'})
    with pytest.raises(InterruptAgentFlow):
        build.execute({"command": "run_shell {}"})
    assert len(workspace.commands) == 1


def test_cli_flow_publishes_only_after_approved_plan_and_clean_replay(tmp_path, monkeypatch):
    import hashlib
    from types import SimpleNamespace

    from openai.types.chat import ChatCompletion

    from autoresearch.harness import stage_runner
    from autoresearch.harness.run_task import run_task
    from autoresearch.harness.tools import git

    source = tmp_path / "source"
    source.mkdir()
    (source / "code.py").write_text("def answer():\n    return 1\n", encoding="utf-8")
    (source / "extra.py").write_text("untouched = True\n", encoding="utf-8")
    (source / "test_code.py").write_text(
        "import unittest\nfrom code import answer\n\n"
        "class PublicTests(unittest.TestCase):\n"
        "    def test_answer(self):\n"
        "        self.assertEqual(answer(), 2)\n",
        encoding="utf-8",
    )
    git(source, "init", "-q")
    git(source, "add", "--all")
    git(source, "-c", "user.email=test@example.invalid", "-c", "user.name=Test", "commit", "-qm", "seed")

    run = tmp_path / "run-1"
    run.mkdir()
    task = {
        "task_id": "offline-fixture", "run_id": run.name, "repo_path": "../source",
        "base_commit": git(source, "rev-parse", "HEAD").decode().strip(),
        "description": "Return the correct answer.", "owned_paths": ["code.py", "extra.py"],
        "public_test_cmd": ["{python}", "-m", "unittest", "discover", "-q"],
    }
    recipe_source = (ROOT / "recipes/swe/R-SWE-02-DEFECT-REPAIR.json").read_bytes()
    base = json.loads(recipe_source)
    recipe = {
        "schema_version": "auto-research.resolved-recipe/v0.4", "recipe_id": base["recipe_id"],
        "recipe_version": base["version"], "recipe_content_sha256": hashlib.sha256(recipe_source).hexdigest(),
        "router_mode": "passthrough", "stage_model_map": dict.fromkeys(base["stages"], stage_runner.MODEL_ID),
        "resolved_params": base["tunable_params"], "guardrails": base["guardrails"],
    }
    for name, data in (("task_input.json", task), ("resolved_recipe.json", recipe)):
        (run / name).write_text(json.dumps(data), encoding="utf-8")

    plan = {
        "summary": "Return 2 instead of 1.", "locations": ["code.py"],
        "steps": ["Change the returned number and run public tests."], "owned_paths": ["code.py"],
    }
    expected = [
        ("apply_edit", {"path": "code.py", "old_str": "return 1", "new_str": "return 9"}),
        ("read_file", {"path": "code.py"}),
        ("submit_plan", plan),
        ("apply_edit", {"path": "extra.py", "old_str": "True", "new_str": "False"}),
        ("apply_edit", {"path": "code.py", "old_str": "return 1", "new_str": "return 2"}),
        ("run_shell", {}),
        ("submit", {}),
    ]
    responses = []

    def create(*, model, messages, tools, **kwargs):
        index = len(responses)
        name, arguments = expected[index]
        responses.append(name)
        tool_names = {tool["function"]["name"] for tool in tools}
        if index == 1:
            assert "PLAN does not allow apply_edit" in messages[-1]["content"]
        if index == 3:
            assert "submit" in tool_names and "submit_plan" not in tool_names
            assert json.loads((run / "plan.json").read_text(encoding="utf-8"))["owned_paths"] == ["code.py"]
            dispatch = json.loads((run / "dispatch_contracts.jsonl").read_text(encoding="utf-8"))
            assert dispatch["owned_paths"] == ["code.py"]
            assert dispatch["stop_gate_results"]["status"] == "pending"
        if index == 4:
            assert "Owned-Paths forbids editing extra.py" in messages[-1]["content"]
        return ChatCompletion(
            id=f"offline-{index}", created=1, model=model, object="chat.completion",
            choices=[{
                "index": 0, "finish_reason": "tool_calls",
                "message": {"role": "assistant", "tool_calls": [{
                    "id": f"tool-{index}", "type": "function",
                    "function": {"name": name, "arguments": json.dumps(arguments)},
                }]},
            }],
            usage={"prompt_tokens": 50, "completion_tokens": 10, "total_tokens": 60},
        )

    client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)), close=lambda: None)
    monkeypatch.setattr(stage_runner, "OpenAI", lambda **kwargs: client)
    monkeypatch.setenv("GEMINI_API_KEY", "offline-test-credential")
    monkeypatch.setenv("DASH_SCOPE_API_KEY", "offline-test-credential")
    for name in ("MSWEA_GLOBAL_CONFIG_DIR", "MSWEA_SILENT_STARTUP",
                 "LITELLM_LOCAL_MODEL_COST_MAP", "LITELLM_TELEMETRY"):
        monkeypatch.delenv(name, raising=False)

    assert run_task(run) == 0
    assert responses == [name for name, _ in expected]
    assert b"+    return 2" in (run / "solution.patch").read_bytes()
    assert b"extra.py" not in (run / "solution.patch").read_bytes()
    assert git(source, "status", "--porcelain") == b""
    trace = [json.loads(line) for line in (run / "trace.jsonl").read_text(encoding="utf-8").splitlines()]
    assert [item["stage"] for item in trace if item["event"] == "stage"] == [
        "plan", "build", "verify_repair", "review",
    ]
    assert [item["returncode"] for item in trace if item["event"] in {"public_test", "patch_replay"}] == [1, 0, 0]
    dispatch = json.loads((run / "dispatch_contracts.jsonl").read_text(encoding="utf-8"))
    assert dispatch["stop_gate_results"]["status"] == "passed"
    receipt = json.loads((run / "lineage_receipt.json").read_text(encoding="utf-8"))
    for field, name in (("plan_sha256", "plan.json"), ("dispatch_sha256", "dispatch_contracts.jsonl"),
                        ("patch_sha256", "solution.patch")):
        assert receipt[field] == hashlib.sha256((run / name).read_bytes()).hexdigest()
