"""Top-level routing from business events to surface consumers."""

from __future__ import annotations

from datetime import UTC, datetime


ROUTABLE_SURFACES = {
    "briefing_completed": ["task-triage"],
    "task_overdue": ["task-triage"],
    "new_triage_item": ["task-triage"],
    "kb_import_done": ["weekly-review", "knowledge-wiki-compile"],
}

PRIORITY_HINTS = {
    "briefing_completed": "medium",
    "task_overdue": "high",
    "new_triage_item": "medium",
    "kb_import_done": "low",
}


def build_surface_event(event_type: str, payload: dict | None = None, now=None) -> dict:
    """Build one normalized app-layer event for downstream routing."""
    return {
        "event_type": str(event_type or "").strip().lower(),
        "payload": dict(payload or {}),
        "event_at": _normalize_now(now).isoformat(),
    }


def resolve_surface_targets(event: dict, enabled_surfaces: list[str] | None = None) -> list[dict]:
    """Resolve suggested consumer surfaces for one app-layer event."""
    normalized_event = _normalize_event(event)
    allowed = _normalize_enabled_surfaces(enabled_surfaces)
    event_type = normalized_event["event_type"]
    priority_hint = PRIORITY_HINTS.get(event_type, "medium")

    targets: list[dict] = []
    for surface in ROUTABLE_SURFACES.get(event_type, []):
        if allowed and surface not in allowed:
            continue
        targets.append(
            {
                "surface": surface,
                "skill_name": surface,
                "event_type": event_type,
                "trigger_reason": f"surface-event:{event_type}" if event_type else "surface-event",
                "priority_hint": priority_hint,
            }
        )
    return targets


def build_event_dispatch_plan(event: dict, enabled_surfaces: list[str] | None = None) -> dict:
    """Build an explainable dispatch plan without executing any surface."""
    normalized_event = _normalize_event(event)
    allowed = _normalize_enabled_surfaces(enabled_surfaces)
    all_surfaces = ROUTABLE_SURFACES.get(normalized_event["event_type"], [])
    targets = resolve_surface_targets(normalized_event, enabled_surfaces=enabled_surfaces)
    skipped_surfaces = [
        surface
        for surface in all_surfaces
        if allowed and surface not in allowed
    ]

    return {
        "event": normalized_event,
        "targets": targets,
        "target_count": len(targets),
        "skipped_surfaces": skipped_surfaces,
        "explanation": f"事件 {normalized_event['event_type']} 建议投递到 {len(targets)} 个消费面。",
    }


def _normalize_event(event: dict | None) -> dict:
    payload = dict(event or {})
    return build_surface_event(
        str(payload.get("event_type", "") or ""),
        payload=payload.get("payload") if isinstance(payload.get("payload"), dict) else {},
        now=_parse_event_at(payload.get("event_at")),
    )


def _normalize_enabled_surfaces(enabled_surfaces: list[str] | None) -> set[str]:
    if not enabled_surfaces:
        return set()
    return {
        str(surface or "").strip().lower()
        for surface in enabled_surfaces
        if str(surface or "").strip()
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


def _normalize_now(now: datetime | None) -> datetime:
    if now is None:
        return datetime.now(UTC)
    if now.tzinfo is None:
        return now.replace(tzinfo=UTC)
    return now.astimezone(UTC)
