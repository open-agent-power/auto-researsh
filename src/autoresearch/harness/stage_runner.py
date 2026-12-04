"""Integrate the mini-SWE-agent loop with a metered model and a guarded workspace."""

import json
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

from minisweagent import __version__ as MINI_VERSION
from minisweagent.agents.default import DefaultAgent
from minisweagent.exceptions import InterruptAgentFlow
from minisweagent.models.litellm_model import LitellmModel
from openai import APIError, OpenAI

from .providers import DEFAULT_ENDPOINT as ENDPOINT
from .providers import DEFAULT_MODEL_ID as MODEL_ID
from .providers import ProviderConfig, resolve_provider_config
from .team_dispatcher import RepairPlan, approve_plan
from .tools import Workspace, clip

INPUT_CAP = 98_304
OUTPUT_CAP = 1_200
INPUT_RATE = Decimal("0.115") / 1_000_000
OUTPUT_RATE = Decimal("0.287") / 1_000_000
# Qwen Plus 2025-07-14, Beijing, thinking disabled. Reserve against the
# provider-wide input cap, even if this run has much shorter prompts.
CALL_RESERVE = INPUT_CAP * INPUT_RATE + OUTPUT_CAP * OUTPUT_RATE


def function_tool(name: str, description: str, properties: dict, required: list[str]) -> dict:
    return {"type": "function", "function": {
        "name": name, "description": description,
        "parameters": {"type": "object", "properties": properties, "required": required,
                       "additionalProperties": False},
    }}


TEXT = {"type": "string"}
LINE = {"type": "integer", "minimum": 1}
READ_TOOLS = [
    function_tool("search_code", "Search tracked source for literal text.",
                  {"query": TEXT, "glob": TEXT}, ["query"]),
    function_tool("read_file", "Read numbered lines from one file.",
                  {"path": TEXT, "start_line": LINE, "end_line": LINE}, ["path"]),
]
PLAN_TOOLS = [*READ_TOOLS, {"type": "function", "function": {
    "name": "submit_plan", "description": "Submit the read-only repair plan and requested paths.",
    "parameters": RepairPlan.model_json_schema(),
}}]
BUILD_TOOLS = [
    *READ_TOOLS,
    function_tool("apply_edit", "Replace an exact unique match in an owned file.",
                  {"path": TEXT, "old_str": TEXT, "new_str": TEXT}, ["path", "old_str", "new_str"]),
    function_tool("run_shell", "Run the operator-approved public tests. Takes no arguments.", {}, []),
    function_tool("submit", "Finish the repair and hand off the patch for verification.", {}, []),
]
STAGE_TOOLS = {"plan": PLAN_TOOLS, "build": BUILD_TOOLS}


class EventStream:
    def __init__(self, path: Path):
        path.touch(exist_ok=False)
        self.path = path
        self.sequence = 0

    def add(self, event: str, **fields) -> None:
        self.sequence += 1
        data = {"seq": self.sequence, "ts": datetime.now(UTC).isoformat(), "event": event, **fields}
        with self.path.open("a", encoding="utf-8", newline="\n") as stream:
            stream.write(json.dumps(data, ensure_ascii=False) + "\n")


def stop(status: str, message: str, **details) -> InterruptAgentFlow:
    return InterruptAgentFlow({"role": "exit", "content": message, "extra": {
        "exit_status": status, "submission": "", **details,
    }})


class Budget:
    def __init__(self, max_calls: int, limit: Decimal, trace: EventStream):
        if max_calls <= 0 or not limit.is_finite() or limit < 0:
            raise ValueError("Budget requires a positive request limit and a finite nonnegative USD limit.")
        self.max_calls = max_calls
        self.limit = limit
        self.trace = trace
        self.attempts = 0
        self.tool_actions = 0
        self.spent = Decimal(0)

    def reserve(self, stage: str = "build") -> None:
        if self.attempts == self.max_calls or self.spent + CALL_RESERVE > self.limit:
            self.trace.add("budget_blocked", stage=stage, attempts=self.attempts, spent_usd=str(self.spent),
                           reserve_usd=str(CALL_RESERVE))
            raise stop("BudgetExceeded", "The next request cannot fit the run budget.")
        self.attempts += 1
        self.spent += CALL_RESERVE
        self.trace.add("model_request", stage=stage, attempt=self.attempts, reserved_usd=str(CALL_RESERVE))

    def authorize_tool(self, stage: str) -> None:
        if self.tool_actions >= self.max_calls:
            self.trace.add("tool_limit_blocked", stage=stage, actions=self.tool_actions)
            raise stop("ToolLimitExceeded", "The tool-action limit has been reached.")
        self.tool_actions += 1

    def settle(self, input_tokens: int, output_tokens: int) -> Decimal:
        if not 0 <= input_tokens <= INPUT_CAP or not 0 <= output_tokens <= OUTPUT_CAP:
            raise stop("UnexpectedUsage", "The provider reported usage outside its configured bounds.")
        cost = input_tokens * INPUT_RATE + output_tokens * OUTPUT_RATE
        self.spent += cost - CALL_RESERVE
        return cost


def _sanitize_messages(messages: list[dict]) -> list[dict]:
    """Strip non-standard null fields from message history while preserving Gemini thought_signature."""
    cleaned: list[dict] = []
    for msg in messages:
        role = msg.get("role")
        if role == "assistant":
            entry: dict = {"role": "assistant"}
            if msg.get("content") is not None:
                entry["content"] = msg["content"]
            if msg.get("tool_calls"):
                entry["tool_calls"] = msg["tool_calls"]
            elif "content" not in entry:
                entry["content"] = ""
            cleaned.append(entry)
        elif role == "tool":
            cleaned.append({
                "role": "tool",
                "tool_call_id": msg["tool_call_id"],
                "content": msg.get("content", ""),
            })
        else:
            cleaned.append({"role": role, "content": msg.get("content", "")})
    return cleaned


class DashScopeModel(LitellmModel):
    abort_exceptions = [*LitellmModel.abort_exceptions, APIError, InterruptAgentFlow]

    def __init__(self, key: str, budget: Budget, stage: str, *, provider: ProviderConfig | None = None):
        self.provider = provider or ProviderConfig(
            model_id=MODEL_ID,
            base_url=ENDPOINT,
            api_key=key,
            extra_body={"enable_thinking": False},
            strict_model_match=True,
        )
        super().__init__(
            model_name=self.provider.model_id,
            model_kwargs={"temperature": 0, "max_tokens": OUTPUT_CAP},
        )
        self.client = OpenAI(
            api_key=self.provider.api_key,
            base_url=self.provider.base_url,
            max_retries=0,
            timeout=25,
        )
        self.budget = budget
        self.stage = stage

    def _query(self, messages, **kwargs):
        self.budget.reserve(self.stage)
        request_kwargs = dict(self.config.model_kwargs | kwargs)
        if self.provider.extra_body:
            request_kwargs["extra_body"] = self.provider.extra_body
        try:
            reply = self.client.chat.completions.create(
                model=self.config.model_name,
                messages=_sanitize_messages(messages),
                tools=STAGE_TOOLS[self.stage],
                **request_kwargs,
            )
        except APIError as error:
            error_code = getattr(error, "code", None)
            self.budget.trace.add(
                "model_error",
                stage=self.stage,
                attempt=self.budget.attempts,
                error_type=type(error).__name__,
                status=getattr(error, "status_code", None),
                provider_code=error_code,
                error_message=str(error)[:400],
                terminal_status="infra_error",
            )
            reason = error_code or type(error).__name__
            raise stop("ModelError", f"The cloud request failed ({reason}). Its reservation was retained.") from None
        usage = reply.usage
        if usage is None:
            raise stop("MissingUsage", "The provider did not report token usage. Its reservation was retained.")
        cost = self.budget.settle(usage.prompt_tokens, usage.completion_tokens)
        self.budget.trace.add(
            "model_reply", stage=self.stage, model=reply.model, request_id=reply.id, attempt=self.budget.attempts,
            prompt_tokens=usage.prompt_tokens, completion_tokens=usage.completion_tokens,
            cost_usd=str(cost),
        )
        if self.provider.strict_model_match and reply.model != self.provider.model_id:
            raise stop("UnexpectedModel", "The provider reported a different model snapshot.")
        return reply

    def _parse_actions(self, response):
        calls = response.choices[0].message.tool_calls or []
        if not calls:
            return super()._parse_actions(response)
        return [{"command": f"{call.function.name} {call.function.arguments}", "tool_call_id": call.id}
                for call in calls]

    def _calculate_cost(self, response):
        usage = response.usage
        return {"cost": float(usage.prompt_tokens * INPUT_RATE + usage.completion_tokens * OUTPUT_RATE)}


class WorkspaceEnvironment:
    def __init__(self, workspace: Workspace, budget: Budget, stage: str):
        self.workspace = workspace
        self.budget = budget
        self.trace = budget.trace
        self.stage = stage
        self.allowed_tools = frozenset(tool["function"]["name"] for tool in STAGE_TOOLS[stage])

    def get_template_vars(self):
        return {}

    def serialize(self):
        return {"info": {"config": {
            "environment_type": type(self).__name__,
            "stage": self.stage,
            "owned_paths": sorted(self.workspace.owned),
            "allowed_tools": sorted(self.allowed_tools),
        }}}

    def execute(self, action, cwd=""):
        command = action["command"]
        self.budget.authorize_tool(self.stage)
        name, _, arguments = command.strip().partition(" ")
        try:
            if name not in self.allowed_tools:
                raise PermissionError(f"{self.stage.upper()} does not allow {name}.")
            if name == "submit_plan":
                plan = approve_plan(json.loads(arguments), self.workspace)
                message = "Submitted an approved repair plan."
                self.trace.add("tool_action", stage=self.stage, command=command, returncode=0, output=message)
                raise stop("PlanSubmitted", message, plan=plan.model_dump())
            if name == "submit":
                if json.loads(arguments) != {}:
                    raise ValueError("submit takes no arguments.")
                message = "Submitted for verification."
                self.trace.add("tool_action", stage=self.stage, command=command, returncode=0, output=message)
                raise stop("Submitted", message)
            code, output = self.workspace.dispatch(command)
        except (ValueError, TypeError, OSError) as error:
            code, output = 1, str(error)
        output = clip(output)
        self.trace.add("tool_action", stage=self.stage, command=command, returncode=code, output=output)
        return {"returncode": code, "output": output, "exception_info": ""}


STAGE_PROMPTS = {
    "plan": """{{task}}

This phase is read-only. Locate the defect with the supplied tools.
Approved path candidates: {{owned_paths}}.
Submit a concise plan including valid tracked file locations, implementation steps, and
the smallest set of required write paths selected from the approved candidates.
Use submit_plan to finish.
""",
    "build": """{{task}}

Approved plan: {{repair_plan}}
Only edit these frozen paths: {{owned_paths}}.
Follow the plan, make the smallest patch, and run public tests.
Call submit after the tests pass.
""",
}


def run_stage(stage: str, task: str, workspace: Workspace, budget: Budget,
              key: str, trajectory: Path, repair_plan: str = "",
              *, provider: ProviderConfig | None = None) -> dict:
    model = DashScopeModel(key, budget, stage, provider=provider)
    agent = DefaultAgent(
        model, WorkspaceEnvironment(workspace, budget, stage),
        step_limit=0, cost_limit=0, wall_time_limit_seconds=240, output_path=trajectory,
        system_template="You are repairing a non-security defect in a trusted project. Do not edit tests.",
        instance_template=STAGE_PROMPTS[stage],
    )
    try:
        return agent.run(task, owned_paths=sorted(workspace.owned), repair_plan=repair_plan)
    finally:
        model.client.close()
