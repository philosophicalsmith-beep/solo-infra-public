"""Heart generic event wake evaluation."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from services.heart import gate_contract


def build_event_signal(
    *,
    event_source: str,
    event_name: str,
    event_ref: str | None = None,
    event_context: dict | None = None,
    now=None,
) -> dict:
    """Normalize one external event signal without introducing business routing."""
    normalized_ref = str(event_ref or "").strip()
    return {
        "event_source": str(event_source or "").strip().lower(),
        "event_name": str(event_name or "").strip().lower(),
        "event_ref": normalized_ref or None,
        "event_context": dict(event_context or {}),
        "event_at": _normalize_now(now).isoformat(),
    }


def should_wake_for_event(
    event_signal: dict,
    *,
    wake_profile: str = "event-driven",
    allowed_sources: list[str] | None = None,
) -> dict:
    """Convert one event signal into the shared Heart wake verdict."""
    signal = _normalize_event_signal(event_signal)
    profile = str(wake_profile or "event-driven").strip() or "event-driven"
    wake_payload = gate_contract.build_wake_payload(
        wake_at=signal["event_at"],
        wake_source="upstream",
        wake_profile=profile,
        wake_reason=f"event:{signal['event_name']}" if signal["event_name"] else "event",
        wake_context={
            "event_source": signal["event_source"],
            "event_name": signal["event_name"],
            "event_ref": signal["event_ref"],
            "event_context": dict(signal["event_context"]),
        },
    )
    errors = gate_contract.validate_wake_payload(wake_payload)

    if not signal["event_source"]:
        errors.append("字段 event_source 不能为空字符串")
    if not signal["event_name"]:
        errors.append("字段 event_name 不能为空字符串")

    normalized_allowed_sources = _normalize_allowed_sources(allowed_sources)
    if normalized_allowed_sources and signal["event_source"] not in normalized_allowed_sources:
        errors.append(f"字段 event_source 不在允许列表: {signal['event_source']}")

    return {
        "wake_payload": wake_payload,
        "errors": errors,
        "should_wake": not errors,
    }


def _normalize_event_signal(event_signal: dict[str, Any] | None) -> dict:
    payload = dict(event_signal or {})
    normalized_at = _parse_event_at(payload.get("event_at"))
    normalized_ref = str(payload.get("event_ref", "") or "").strip()
    context = payload.get("event_context")
    return {
        "event_source": str(payload.get("event_source", "") or "").strip().lower(),
        "event_name": str(payload.get("event_name", "") or "").strip().lower(),
        "event_ref": normalized_ref or None,
        "event_context": dict(context or {}) if isinstance(context, dict) else {},
        "event_at": normalized_at.isoformat(),
    }


def _parse_event_at(value: object) -> datetime:
    text = str(value or "").strip()
    if not text:
        return _normalize_now(None)
    normalized = text.replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(normalized)
    except ValueError:
        return _normalize_now(None)
    return _normalize_now(parsed)


def _normalize_allowed_sources(allowed_sources: list[str] | None) -> set[str]:
    if not allowed_sources:
        return set()
    return {
        str(source or "").strip().lower()
        for source in allowed_sources
        if str(source or "").strip()
    }


def _normalize_now(now: datetime | None) -> datetime:
    if now is None:
        return datetime.now(UTC)
    if now.tzinfo is None:
        return now.replace(tzinfo=UTC)
    return now.astimezone(UTC)
