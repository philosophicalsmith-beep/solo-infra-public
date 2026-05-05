"""Wave 7 read-only NetWeave operator review bundle."""

from __future__ import annotations

from services.app.netweave_decision_queue import execute as build_netweave_decision_queue
from services.app.netweave_operator_review import execute as build_netweave_operator_review

from solo_agent.control_plane.session_scope import resolve_fact_db_path


def build_netweave_operator_review_bundle(
    *,
    runtime_config: dict | None = None,
    session_id: str = "",
    limit: int = 10,
    due_within_days: int = 7,
    review_handler=None,
    decision_queue_handler=None,
) -> dict:
    """Build a read-only NetWeave operator review bundle."""
    config = dict(runtime_config or {})
    fact_db_path = resolve_fact_db_path(config)
    if not fact_db_path:
        return {
            "status": "unavailable",
            "surface": "netweave_operator_review",
            "write_mode": "read_only",
            "summary": {},
            "reason": "fact_db_not_configured",
            "operator_review": {},
            "decision_queue": {"status": "unavailable", "reason": "fact_db_not_configured"},
            "recommended_next_steps": [],
        }

    operator_review = dict(
        (review_handler or build_netweave_operator_review)(
            fact_db_path,
            limit=max(int(limit or 10), 1),
            due_within_days=max(int(due_within_days or 7), 1),
        )
        or {}
    )
    normalized_session_id = str(session_id or "").strip()
    if normalized_session_id:
        queue_payload = dict(
            (decision_queue_handler or build_netweave_decision_queue)(
                fact_db_path,
                session_id=normalized_session_id,
            )
            or {}
        )
        decision_queue = {
            "status": "ok",
            **queue_payload,
        }
    else:
        decision_queue = {
            "status": "unavailable",
            "reason": "session_id_not_provided",
            "summary": {"total_decisions": 0},
            "buckets": {},
        }

    return {
        "status": "ok",
        "surface": "netweave_operator_review",
        "write_mode": "read_only",
        "generated_at": str(operator_review.get("generated_at", "") or ""),
        "summary": {
            **dict(operator_review.get("summary", {}) or {}),
            "decision_count": int(dict(decision_queue.get("summary", {}) or {}).get("total_decisions", 0) or 0),
        },
        "operator_review": operator_review,
        "decision_queue": decision_queue,
        "recommended_next_steps": [
            {
                "tool_name": "netweave_operator_review_bundle",
                "reason": "inspect_netweave_operator_review",
            }
        ],
    }
