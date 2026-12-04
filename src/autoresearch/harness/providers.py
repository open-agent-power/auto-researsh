"""OpenAI-compatible model provider configuration for the SWE harness."""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass

DEFAULT_MODEL_ID = "qwen-plus-2025-07-14"
DEFAULT_ENDPOINT = "https://dashscope.aliyuncs.com/compatible-mode/v1"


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

    Precedence for base_url: AR_OPENAI_BASE_URL > OPENAI_BASE_URL > DashScope DEFAULT_ENDPOINT.
    Precedence for api_key:  AR_OPENAI_API_KEY > OPENAI_API_KEY > DASH_SCOPE_API_KEY > DASHSCOPE_API_KEY.
    """
    source = os.environ if env is None else env
    if not isinstance(model_id, str) or not model_id.strip():
        raise ValueError("model_id must be a nonempty string.")
    base_url = (
        source.get("AR_OPENAI_BASE_URL")
        or source.get("OPENAI_BASE_URL")
        or DEFAULT_ENDPOINT
    ).strip()
    api_key = (
        source.get("AR_OPENAI_API_KEY")
        or source.get("OPENAI_API_KEY")
        or source.get("DASH_SCOPE_API_KEY")
        or source.get("DASHSCOPE_API_KEY")
        or ""
    ).strip()
    if not api_key:
        raise ValueError(
            "Set AR_OPENAI_API_KEY, OPENAI_API_KEY, DASH_SCOPE_API_KEY, or DASHSCOPE_API_KEY."
        )
    extra_body = {"enable_thinking": False} if "dashscope.aliyuncs.com" in base_url else None
    strict = source.get("AR_STRICT_MODEL_MATCH", "1").strip().lower() not in {"0", "false", "no"}
    return ProviderConfig(
        model_id=model_id.strip(),
        base_url=base_url,
        api_key=api_key,
        extra_body=extra_body,
        strict_model_match=strict,
    )
