"""Control-plane read-only bundle for world intelligence."""

from __future__ import annotations

from solo_agent.control_plane.catalog import (
    WORLD_INTELLIGENCE_BUNDLE_CONTRACT_NAME,
    build_operator_surface_metadata,
    build_shared_contract_payload,
)
from services.app.world_intelligence_frontdoor import build_world_intelligence_frontdoor_from_db


def world_intelligence_bundle_data(
    fact_db_path: str,
    *,
    since_hours: int = 24,
    bundle_builder=None,
) -> dict:
    builder = bundle_builder or build_world_intelligence_frontdoor_from_db
    try:
        bundle = dict(builder(fact_db_path, since_hours=since_hours))
    except TypeError:
        bundle = dict(builder(fact_db_path))
    return {
        "status": str(bundle.get("status") or "ok"),
        "shared_contract": build_shared_contract_payload(WORLD_INTELLIGENCE_BUNDLE_CONTRACT_NAME),
        "operator_surface": {
            **build_operator_surface_metadata(fact_db_path=fact_db_path),
            "tool_name": "world_intelligence_bundle",
            "surface_kind": "read_only_bundle",
            "lane": "world_intelligence",
        },
        "data": bundle,
        "headline": str(bundle.get("headline") or ""),
        "categories": list(bundle.get("category_views") or bundle.get("categories") or []),
        "quality_report": dict(bundle.get("quality_report") or {}),
        "classification_review_queue": list(bundle.get("classification_review_queue") or bundle.get("weak_signals") or []),
    }
