"""Read-only quality gate for the world intelligence frontdoor."""

from __future__ import annotations

import re
from typing import Any

from services.app.world_intelligence_models import normalize_title

_CJK_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff]")
_MACHINE_MARKERS = ("actor1=", "actor2=", "event_code=", "location=", "tone=", "source=")


def evaluate_world_intelligence_frontdoor(frontdoor: dict[str, Any]) -> dict[str, Any]:
    events = _collect_visible_events(frontdoor)
    raw_event_count = int(dict(frontdoor.get("quality_report") or {}).get("raw_event_count") or 0)
    suppressed_event_count = int(dict(frontdoor.get("quality_report") or {}).get("suppressed_event_count") or 0)

    non_cjk_title_events: list[dict[str, str]] = []
    machine_summary_events: list[dict[str, str]] = []
    empty_overview_events: list[dict[str, str]] = []
    duplicate_title_pairs: list[dict[str, str]] = []

    seen_titles: dict[str, dict[str, Any]] = {}
    for event in events:
        event_id = str(event.get("event_id") or "")
        title = _event_title(event)
        overview = _event_overview(event)
        normalized_title = normalize_title(title)
        is_watch_duplicate = str(event.get("suppression_reason") or "") == "duplicate_frontdoor"

        if title and not _contains_cjk(title):
            non_cjk_title_events.append({"event_id": event_id, "title": title})
        if overview and _is_machine_summary(overview):
            machine_summary_events.append({"event_id": event_id, "summary": overview})
        if not overview:
            empty_overview_events.append({"event_id": event_id, "title": title})
        if normalized_title and not is_watch_duplicate:
            previous = seen_titles.get(normalized_title)
            if previous is not None:
                duplicate_title_pairs.append(
                    {
                        "event_id": event_id,
                        "duplicate_of": str(previous.get("event_id") or ""),
                        "title": title,
                    }
                )
            else:
                seen_titles[normalized_title] = event

    error_codes: list[str] = []
    warnings: list[str] = []
    if raw_event_count >= 20 and len(events) < 5:
        error_codes.append("frontdoor_too_sparse")
    if non_cjk_title_events:
        error_codes.append("non_cjk_title_visible")
    if machine_summary_events:
        error_codes.append("machine_summary_visible")
    if duplicate_title_pairs:
        error_codes.append("duplicate_frontdoor_title")
    if empty_overview_events:
        warnings.append("frontdoor_event_without_overview")

    stats = {
        "visible_event_count": len(events),
        "raw_event_count": raw_event_count,
        "suppressed_event_count": suppressed_event_count,
        "non_cjk_title_count": len(non_cjk_title_events),
        "machine_summary_count": len(machine_summary_events),
        "duplicate_title_count": len(duplicate_title_pairs),
        "empty_overview_count": len(empty_overview_events),
    }
    status = "failed" if error_codes else "passed"
    return {
        "status": status,
        "error_codes": error_codes,
        "error_count": len(error_codes),
        "warnings": warnings,
        "warning_count": len(warnings),
        "stats": stats,
        "samples": {
            "non_cjk_titles": non_cjk_title_events[:5],
            "machine_summaries": machine_summary_events[:5],
            "duplicate_titles": duplicate_title_pairs[:5],
            "empty_overviews": empty_overview_events[:5],
        },
    }


def _collect_visible_events(frontdoor: dict[str, Any]) -> list[dict[str, Any]]:
    events_by_id: dict[str, dict[str, Any]] = {}
    candidate_lists = [
        list(frontdoor.get("top_events") or []),
        list(frontdoor.get("priority_queue") or []),
        list(frontdoor.get("watch_queue") or []),
        list(frontdoor.get("read_archive") or []),
    ]
    for category in list(frontdoor.get("category_views") or []):
        candidate_lists.append(list(dict(category).get("events") or []))
    for candidate_list in candidate_lists:
        for item in candidate_list:
            event = dict(item or {})
            event_id = str(event.get("event_id") or "")
            if not event_id or event_id in events_by_id:
                continue
            events_by_id[event_id] = event
    return list(events_by_id.values())


def _event_title(event: dict[str, Any]) -> str:
    return str(
        event.get("current_theme_title")
        or event.get("title_cn")
        or event.get("title_original")
        or ""
    ).strip()


def _event_overview(event: dict[str, Any]) -> str:
    return str(
        event.get("event_overview")
        or event.get("summary_cn")
        or event.get("why_included")
        or ""
    ).strip()


def _contains_cjk(text: str) -> bool:
    return bool(_CJK_RE.search(str(text or "")))


def _is_machine_summary(summary: str) -> bool:
    normalized = normalize_title(summary)
    return any(marker in normalized for marker in _MACHINE_MARKERS)
