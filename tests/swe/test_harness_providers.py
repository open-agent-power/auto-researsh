"""Unit tests for OpenAI-compatible provider resolution and infra_error classification (S1-02)."""

from __future__ import annotations

import json
from decimal import Decimal
from pathlib import Path

import pytest

from autoresearch.harness.providers import (
    DASHSCOPE_ENDPOINT,
    GEMINI_ENDPOINT,
    resolve_provider_config,
)

pytestmark = pytest.mark.swe_engine


def test_resolve_provider_defaults_to_google_gemini() -> None:
    gemini = resolve_provider_config("gemini-2.5-flash", env={"GEMINI_API_KEY": "AIza-test-key"})
    assert gemini.base_url == GEMINI_ENDPOINT
    assert gemini.api_key == "AIza-test-key"
    assert gemini.extra_body is None
    assert gemini.strict_model_match is True

    google_alias = resolve_provider_config("gemini-2.5-pro", env={"GOOGLE_API_KEY": "AIza-google-key"})
    assert google_alias.base_url == GEMINI_ENDPOINT
    assert google_alias.api_key == "AIza-google-key"


def test_resolve_provider_supports_dashscope_and_generic_openai_vllm() -> None:
    ds = resolve_provider_config("qwen-plus-2025-07-14", env={"DASHSCOPE_API_KEY": "sk-ds"})
    assert ds.base_url == DASHSCOPE_ENDPOINT
    assert ds.api_key == "sk-ds"
    assert ds.extra_body == {"enable_thinking": False}
    assert ds.strict_model_match is True

    vllm = resolve_provider_config(
        "Qwen/Qwen2.5-Coder-32B-Instruct",
        env={
            "AR_OPENAI_BASE_URL": "http://127.0.0.1:8000/v1",
            "AR_OPENAI_API_KEY": "token-vllm",
            "AR_STRICT_MODEL_MATCH": "false",
        },
    )
    assert vllm.base_url == "http://127.0.0.1:8000/v1"
    assert vllm.api_key == "token-vllm"
    assert vllm.extra_body is None
    assert vllm.strict_model_match is False


def test_resolve_provider_rejects_missing_key_or_empty_model() -> None:
    with pytest.raises(ValueError, match="GEMINI_API_KEY"):
        resolve_provider_config("gemini-2.5-flash", env={})

    with pytest.raises(ValueError, match="model_id"):
        resolve_provider_config("   ", env={"GEMINI_API_KEY": "AIza-test"})


def test_api_error_records_infra_error_and_retains_reservation(tmp_path: Path) -> None:
    pytest.importorskip("minisweagent")
    httpx = pytest.importorskip("httpx")
    openai_mod = pytest.importorskip("openai")
    from minisweagent.exceptions import InterruptAgentFlow

    from autoresearch.harness.stage_runner import CALL_RESERVE, Budget, EventStream, OpenAICompatibleModel

    trace_path = tmp_path / "trace.jsonl"
    trace = EventStream(trace_path)
    budget = Budget(max_calls=4, limit=Decimal("0.50"), trace=trace)
    provider = resolve_provider_config(
        "local-coder-32b",
        env={"OPENAI_BASE_URL": "http://127.0.0.1:8000/v1", "OPENAI_API_KEY": "sk-local"},
    )
    model = OpenAICompatibleModel(provider.api_key, budget, "plan", provider=provider)

    request = httpx.Request("POST", "http://127.0.0.1:8000/v1/chat/completions")
    response = httpx.Response(400, request=request, json={"error": {"code": "Arrearage"}})

    def fake_create(**_kwargs):
        raise openai_mod.APIStatusError("arrearage", response=response, body={"error": {"code": "Arrearage"}})

    model.client.chat.completions.create = fake_create  # type: ignore[method-assign]

    with pytest.raises(InterruptAgentFlow):
        model._query([{"role": "user", "content": "hi"}])

    assert budget.attempts == 1
    assert budget.spent == CALL_RESERVE

    events = [json.loads(line) for line in trace_path.read_text(encoding="utf-8").splitlines()]
    error_events = [e for e in events if e.get("event") == "model_error"]
    assert len(error_events) == 1
    assert error_events[0]["terminal_status"] == "infra_error"
    assert error_events[0]["status"] == 400
