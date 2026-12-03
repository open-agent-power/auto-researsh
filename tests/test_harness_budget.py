"""Check request and spend reservations without using the cloud."""

import json
from decimal import Decimal

import pytest

pytest.importorskip("minisweagent")

from minisweagent.exceptions import InterruptAgentFlow

from autoresearch.harness.stage_runner import CALL_RESERVE, Budget, EventStream, INPUT_RATE, OUTPUT_RATE


def test_dollar_guard_blocks_before_the_next_request(tmp_path):
    trace = EventStream(tmp_path / "trace.jsonl")
    budget = Budget(8, CALL_RESERVE, trace)
    budget.reserve()
    cost = budget.settle(42, 10)
    assert budget.spent == 42 * INPUT_RATE + 10 * OUTPUT_RATE == cost
    with pytest.raises(InterruptAgentFlow):
        budget.reserve()
    assert budget.attempts == 1
    records = [json.loads(line) for line in trace.path.read_text(encoding="utf-8").splitlines()]
    assert [record["event"] for record in records] == ["model_request", "budget_blocked"]


def test_step_limit_keeps_a_reservation_on_uncertain_usage(tmp_path):
    budget = Budget(1, Decimal("0.50"), EventStream(tmp_path / "trace.jsonl"))
    budget.reserve()
    with pytest.raises(InterruptAgentFlow):
        budget.reserve()
    assert budget.attempts == 1
    assert budget.spent == CALL_RESERVE
