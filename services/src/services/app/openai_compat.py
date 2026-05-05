"""Helpers for OpenAI-compatible providers."""

from __future__ import annotations

from typing import Any
from urllib.parse import urlparse


def normalize_optional_bool(value: Any) -> bool | None:
    if isinstance(value, bool):
        return value
    if value is None:
        return None
    text = str(value).strip().lower()
    if not text or text in {"none", "null"}:
        return None
    if text in {"1", "true", "yes", "on"}:
        return True
    if text in {"0", "false", "no", "off"}:
        return False
    return None


def is_siliconflow_base_url(base_url: str | None) -> bool:
    parsed = urlparse(str(base_url or "").strip())
    host = parsed.netloc.lower()
    return "siliconflow.cn" in host


def build_openai_chat_kwargs(
    *,
    base_url: str | None,
    model: str,
    messages: Any,
    temperature: float | None,
    response_format: Any = None,
    enable_thinking: Any = None,
) -> dict[str, Any]:
    kwargs: dict[str, Any] = {
        "model": model,
        "messages": messages,
    }
    if temperature is not None:
        kwargs["temperature"] = temperature
    if response_format is not None:
        kwargs["response_format"] = response_format
    normalized_enable_thinking = normalize_optional_bool(enable_thinking)
    if is_siliconflow_base_url(base_url) and normalized_enable_thinking is not None:
        kwargs["extra_body"] = {"enable_thinking": normalized_enable_thinking}
    return kwargs
