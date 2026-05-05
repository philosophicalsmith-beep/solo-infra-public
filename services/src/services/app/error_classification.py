from __future__ import annotations


def classify_llm_error_kind(exc: Exception, *, stage: str = "other") -> str:
    text = str(exc or "").lower()
    if any(
        hint in text
        for hint in (
            "429",
            "throttl",
            "quota exceeded",
            "rate limit",
            "too many requests",
            "concurrency allocated quota exceeded",
        )
    ):
        return "rate_limit"
    if isinstance(exc, TimeoutError) or any(
        hint in text
        for hint in (
            "timeout",
            "timed out",
            "read timeout",
            "connect timeout",
            "request timeout",
        )
    ):
        normalized_stage = str(stage or "").strip().lower()
        if normalized_stage and normalized_stage != "other":
            return f"{normalized_stage}_timeout"
        return "timeout"
    return "other"
