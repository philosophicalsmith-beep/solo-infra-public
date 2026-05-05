"""Topic research collection adapters.

Collection engines are intentionally not bundled in the core repository.
Future collectors should be exposed as skills or explicit external adapters.
"""

from __future__ import annotations


def build_engine_requests(
    *,
    topic: str,
    locale: str,
    depth: str,
    window_days: int,
    search_overrides: dict[str, list[str]] | None = None,
) -> list[dict]:
    del topic, window_days, search_overrides
    normalized_locale = str(locale or "dual").strip().lower() or "dual"
    _normalize_depth(depth)
    if normalized_locale not in {"en", "cn", "dual"}:
        raise ValueError(f"不支持的 locale: {locale}")
    return []


def run_engine_requests(
    requests: list[dict],
    *,
    timeout_seconds: int = 240,
) -> list[dict]:
    del requests, timeout_seconds
    return []


def _normalize_depth(depth: str) -> str:
    normalized = str(depth or "standard").strip().lower() or "standard"
    if normalized in {"standard", "quick"}:
        return "standard"
    if normalized in {"deep", "full"}:
        return "deep"
    raise ValueError(f"不支持的 depth: {depth}")
