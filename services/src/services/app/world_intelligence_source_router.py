"""Federated collect router for world intelligence.

The external/business alias `intel_feed` is normalized to the historical
internal source key `cn_wire` before dispatch.
"""

from __future__ import annotations

import re
from typing import Any, Callable

from services.app.world_intelligence_cn_wire import execute_world_intelligence_cn_wire_collect
from services.app.world_intelligence_ingest import compute_window
from services.app.world_intelligence_sources import resolve_world_intelligence_sources

CollectFn = Callable[..., dict[str, Any]]

DEFAULT_WORLD_INTELLIGENCE_COLLECTORS: dict[str, CollectFn] = {
    "cn_wire": execute_world_intelligence_cn_wire_collect,
}


def execute_world_intelligence_collect(
    db_path: str,
    *,
    since_hours: int = 24,
    now=None,
    sources: list[str] | tuple[str, ...] | str | None = None,
    collectors: dict[str, CollectFn] | None = None,
) -> dict[str, Any]:
    enabled_sources = resolve_world_intelligence_sources(sources)
    active_collectors = dict(DEFAULT_WORLD_INTELLIGENCE_COLLECTORS)
    active_collectors.update(dict(collectors or {}))
    window_start, window_end = compute_window(since_hours=since_hours, now=now)
    reports: list[dict[str, Any]] = []
    for source in enabled_sources:
        collector = active_collectors[source]
        try:
            report = dict(collector(db_path, since_hours=since_hours, now=now))
        except Exception as exc:
            report = {
                "status": "failed",
                "source": source,
                "window_start": window_start,
                "window_end": window_end,
                "raw_item_count": 0,
                "inserted_raw_count": 0,
                "error_kind": "collector_exception",
                "error_type": exc.__class__.__name__,
                "error_message": _scrub_collector_error_message(exc),
            }
        report.setdefault("source", source)
        report.setdefault("window_start", window_start)
        report.setdefault("window_end", window_end)
        report.setdefault("raw_item_count", 0)
        report.setdefault("inserted_raw_count", 0)
        reports.append(report)
    statuses = [str(item.get("status") or "") for item in reports]
    failed_statuses = {"failed", "degraded_source"}
    successful_statuses = {"ok", "duplicate"}
    if any(status in failed_statuses for status in statuses):
        status = "partial_source" if any(status in successful_statuses for status in statuses) else "degraded_source"
    elif statuses and all(status == "skipped" for status in statuses):
        status = "skipped"
    elif statuses and all(status == "duplicate" for status in statuses):
        status = "duplicate"
    else:
        status = "ok"
    return {
        "status": status,
        "source": "federated" if len(enabled_sources) > 1 else enabled_sources[0],
        "enabled_sources": enabled_sources,
        "window_start": window_start,
        "window_end": window_end,
        "raw_item_count": sum(int(item.get("raw_item_count") or 0) for item in reports),
        "inserted_raw_count": sum(int(item.get("inserted_raw_count") or 0) for item in reports),
        "source_reports": reports,
    }


def _scrub_collector_error_message(exc: Exception, *, max_length: int = 160) -> str:
    message = str(exc or "").strip()
    if not message:
        return "collector_exception"
    message = re.sub(r"https?://\S+", "[redacted_url]", message)
    message = re.sub(
        r"(?i)\bauthorization\b\s*[:=]\s*['\"]?(?:bearer\s+)?[^'\"\s,;]+",
        "authorization=[redacted]",
        message,
    )
    message = re.sub(
        r"(?i)\b(api[-_]?key|token|password|passwd|secret)\b\s*[:=]\s*['\"]?[^'\"\s,;]+",
        r"\1=[redacted]",
        message,
    )
    message = re.sub(r"(?i)\bbearer\s+[a-z0-9._~+/=-]+", "Bearer [redacted]", message)
    message = re.sub(r"\s+", " ", message).strip()
    if len(message) > max_length:
        return f"{message[:max_length].rstrip()}..."
    return message or "collector_exception"
