"""Approve repair plans and freeze their v0.4 dispatch contracts."""

import shlex

from pydantic import BaseModel, ConfigDict, Field

from .tools import Workspace


class RepairPlan(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    summary: str = Field(min_length=1)
    locations: list[str] = Field(min_length=1)
    steps: list[str] = Field(min_length=1)
    owned_paths: list[str] = Field(min_length=1)


def approve_plan(data: object, workspace: Workspace) -> RepairPlan:
    plan = RepairPlan.model_validate(data)
    if any(not value.strip() for value in [plan.summary, *plan.steps]):
        raise ValueError("The repair summary and every step must contain text.")
    if len(set(plan.owned_paths)) != len(plan.owned_paths):
        raise ValueError("The plan must list each owned path once.")
    extra = set(plan.owned_paths) - workspace.owned
    if extra:
        raise PermissionError(f"PLAN requested paths outside the approved Owned-Paths: {sorted(extra)}")
    for path in plan.locations:
        if path not in workspace.tracked:
            raise ValueError(f"PLAN location must be a tracked source file: {path}")
        workspace.path(path)
    for path in plan.owned_paths:
        workspace.path(path)
    return plan


def build_dispatch(run_id: str, plan: RepairPlan, public_test_cmd: list[str]) -> dict:
    return {
        "schema_version": "auto-research.dispatch-contract/v0.4",
        "dispatch_id": f"{run_id}-build",
        "run_id": run_id,
        "stage": "build",
        "role": "implementer",
        "owned_paths": plan.owned_paths,
        "mounted_skills": [],
        "acceptance_cmd": shlex.join(public_test_cmd),
        "stop_gate_results": {"status": "pending"},
    }
