"""Read-only LifeLog skill status bundle."""

from __future__ import annotations

from datetime import UTC, datetime

from services.lifelog.skill_log import summarize_skill_window


def build_lifelog_skill_status_bundle(
    *,
    db_path: str,
    target_date: str = "",
    limit: int = 10,
    now: datetime | None = None,
    summary_handler=None,
) -> dict:
    """Build a read-only skill-log surface for one target date."""
    current = (now or datetime.now(UTC)).replace(microsecond=0)
    resolved_target_date = str(target_date or "").strip() or current.date().isoformat()
    normalized_limit = max(int(limit or 10), 1)
    if not str(db_path or "").strip():
        return _build_unavailable_payload(
            generated_at=current.isoformat(),
            target_date=resolved_target_date,
            reason="fact_db_not_configured",
        )

    skill_window = (summary_handler or summarize_skill_window)(
        db_path,
        start_date=resolved_target_date,
        end_date=resolved_target_date,
        limit=normalized_limit,
    )
    skill_degraded = skill_window.get("status") == "unavailable"
    summary = dict(skill_window.get("summary", {}) or {})
    overall_status = "degraded" if skill_degraded else "ok"
    return {
        "status": overall_status,
        "surface": "lifelog_skill",
        "write_mode": "read_only",
        "generated_at": current.isoformat(),
        "target_date": resolved_target_date,
        "window": dict(skill_window.get("window", {}) or {}),
        "summary": {
            "entry_count": int(summary.get("entry_count", 0) or 0),
            "learning_count": int(summary.get("learning_count", 0) or 0),
            "practice_count": int(summary.get("practice_count", 0) or 0),
            "blocker_count": int(summary.get("blocker_count", 0) or 0),
        },
        "items": list(skill_window.get("items", []) or []),
        "top_topics": list(skill_window.get("top_topics", []) or []),
        "recommended_next_steps": _build_lifelog_skill_recommendations(summary=summary),
    }


def _build_unavailable_payload(*, generated_at: str, target_date: str, reason: str) -> dict:
    return {
        "status": "unavailable",
        "reason": reason,
        "surface": "lifelog_skill",
        "write_mode": "read_only",
        "generated_at": generated_at,
        "target_date": target_date,
        "window": {"start_date": target_date, "end_date": target_date},
        "summary": {
            "entry_count": 0,
            "learning_count": 0,
            "practice_count": 0,
            "blocker_count": 0,
        },
        "items": [],
        "top_topics": [],
        "recommended_next_steps": [{"tool_name": "lifelog_skill_status_bundle", "reason": reason}],
    }


def _build_lifelog_skill_recommendations(*, summary: dict) -> list[dict]:
    if int(summary.get("blocker_count", 0) or 0) > 0:
        return [{"tool_name": "lifelog_skill_status_bundle", "reason": "blocker_present", "recommended_action": "review_skill_blockers"}]
    if int(summary.get("practice_count", 0) or 0) > 0:
        return [{"tool_name": "lifelog_skill_status_bundle", "reason": "practice_logged", "recommended_action": "distill_practice_takeaways"}]
    if int(summary.get("learning_count", 0) or 0) > 0:
        return [{"tool_name": "lifelog_skill_status_bundle", "reason": "learning_logged", "recommended_action": "keep_learning_log_fresh"}]
    return [{"tool_name": "lifelog_skill_status_bundle", "reason": "skill_window_clear", "recommended_action": "continue_logging"}]
