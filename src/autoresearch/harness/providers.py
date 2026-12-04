"""OpenAI-compatible model provider configuration for the SWE harness (Google Gemini default)."""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass

GEMINI_ENDPOINT = "https://generativelanguage.googleapis.com/v1beta/openai/"
DASHSCOPE_ENDPOINT = "https://dashscope.aliyuncs.com/compatible-mode/v1"

DEFAULT_MODEL_ID = "gemini-3.5-flash-lite"
DEFAULT_ENDPOINT = GEMINI_ENDPOINT


@dataclass(frozen=True)
class ProviderConfig:
    """OpenAI-compatible model endpoint configuration for one execution stage."""

    model_id: str
    base_url: str
    api_key: str
    extra_body: dict | None = None
    strict_model_match: bool = True


def resolve_provider_config(
    model_id: str,
    env: Mapping[str, str] | None = None,
) -> ProviderConfig:
    """Resolve an OpenAI-compatible provider config from environment variables.

    Defaults to Google Gemini's OpenAI-compatible endpoint (`GEMINI_API_KEY` / `GOOGLE_API_KEY`).
    Explicit `AR_OPENAI_BASE_URL` / `OPENAI_BASE_URL` overrides the endpoint for vLLM or other backends.
    Legacy `qwen*` models without Gemini credentials fall back to DashScope automatically.
    """
    source = os.environ if env is None else env
    if not isinstance(model_id, str) or not model_id.strip():
        raise ValueError("model_id must be a nonempty string.")

    clean_model = model_id.strip()
    explicit_url = (source.get("AR_OPENAI_BASE_URL") or source.get("OPENAI_BASE_URL") or "").strip()
    gemini_key = (source.get("GEMINI_API_KEY") or source.get("GOOGLE_API_KEY") or "").strip()
    dashscope_key = (source.get("DASH_SCOPE_API_KEY") or source.get("DASHSCOPE_API_KEY") or "").strip()
    generic_key = (source.get("AR_OPENAI_API_KEY") or source.get("OPENAI_API_KEY") or "").strip()

    if explicit_url:
        base_url = explicit_url
        api_key = generic_key or gemini_key or dashscope_key
    elif clean_model.lower().startswith("qwen") and not gemini_key:
        base_url = DASHSCOPE_ENDPOINT
        api_key = dashscope_key or generic_key
    else:
        base_url = GEMINI_ENDPOINT
        api_key = gemini_key or generic_key

    if not api_key:
        raise ValueError(
            "Set GEMINI_API_KEY (or GOOGLE_API_KEY) for Google Gemini, "
            "or AR_OPENAI_API_KEY / OPENAI_API_KEY / DASHSCOPE_API_KEY for custom endpoints."
        )

    extra_body = {"enable_thinking": False} if "dashscope.aliyuncs.com" in base_url else None
    strict = source.get("AR_STRICT_MODEL_MATCH", "1").strip().lower() not in {"0", "false", "no"}
    return ProviderConfig(
        model_id=clean_model,
        base_url=base_url,
        api_key=api_key,
        extra_body=extra_body,
        strict_model_match=strict,
    )
