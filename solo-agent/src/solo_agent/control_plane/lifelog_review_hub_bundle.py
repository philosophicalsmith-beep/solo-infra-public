"""Wave 7 read-only LifeLog review hub bundle."""

from __future__ import annotations

from services.app.lifelog_review_hub import execute as build_lifelog_review_hub

from solo_agent.control_plane.session_scope import resolve_fact_db_path


def build_lifelog_review_hub_bundle(
    *,
    runtime_config: dict | None = None,
    bundle_handler=None,
) -> dict:
    """Build a read-only LifeLog review hub payload."""
    config = dict(runtime_config or {})
    fact_db_path = resolve_fact_db_path(config)
    human_notes_path = str(((config.get("state", {}) or {}).get("human_notes", "") or "")).strip()
    if not fact_db_path or not human_notes_path:
        return {
            "status": "unavailable",
            "surface": "lifelog_review_hub",
            "write_mode": "read_only",
            "summary": {},
            "reason": "fact_db_or_human_notes_not_configured",
            "recommended_next_steps": [],
        }

    review = dict(
        (bundle_handler or build_lifelog_review_hub)(
            fact_db_path,
            human_notes_path=human_notes_path,
            write_artifact=False,
        )
        or {}
    )
    return {
        "status": "ok",
        "surface": "lifelog_review_hub",
        "write_mode": "read_only",
        "generated_at": str(review.get("generated_at", "") or ""),
        "summary": dict(review.get("summary", {}) or {}),
        "weekly": dict(review.get("weekly", {}) or {}),
        "monthly": dict(review.get("monthly", {}) or {}),
        "calendar": dict(review.get("calendar", {}) or {}),
        "skill_log": dict(review.get("skill_log", {}) or {}),
        "time_allocation": dict(review.get("time_allocation", {}) or {}),
        "recommended_next_steps": [
            {
                "tool_name": "lifelog_review_hub_bundle",
                "reason": "inspect_lifelog_review_hub",
            }
        ],
    }
