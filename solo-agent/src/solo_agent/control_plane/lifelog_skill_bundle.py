"""Wave 5D read-only lifelog skill bundle."""

from __future__ import annotations

from services.app.lifelog_skill_status_bundle import build_lifelog_skill_status_bundle


def build_lifelog_skill_bundle(
    *,
    runtime_config: dict | None = None,
    target_date: str = "",
    status_builder=None,
) -> dict:
    """Build a read-only lifelog skill frontdoor bundle."""
    config = dict(runtime_config or {})
    state = dict(config.get("state", {}) or {})
    lifelog_skill_config = dict(config.get("lifelog_skill", {}) or {})
    return (status_builder or build_lifelog_skill_status_bundle)(
        db_path=str(state.get("fact_db", "") or ""),
        target_date=str(target_date or "").strip() or str(lifelog_skill_config.get("target_date", "") or ""),
    )
