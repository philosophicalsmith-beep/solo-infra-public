"""Persisted NetWeave review session surface."""

from __future__ import annotations

from datetime import datetime

from services.app.netweave_operator_review import execute as build_operator_review
from services.netweave.store import create_relationship_review_session


def execute(
    db_path: str,
    *,
    limit: int = 10,
    due_within_days: int = 7,
    now: datetime | None = None,
) -> dict:
    """Freeze one operator review into a persisted session."""
    current = (now or datetime.now()).replace(microsecond=0)
    review = build_operator_review(
        db_path,
        limit=limit,
        due_within_days=due_within_days,
        now=current,
    )
    session = create_relationship_review_session(
        db_path,
        review_type="operator_review",
        summary=review["summary"],
        queue_snapshot=review["health_queue"],
        review_markdown=review["markdown"],
        now=current,
    )
    payload = {
        "generated_at": current.isoformat(),
        "session": session,
        "review": review,
    }
    payload["markdown"] = render_netweave_review_session(payload)
    return payload


def render_netweave_review_session(payload: dict) -> str:
    """Render one human-readable review session snapshot."""
    session = dict(payload.get("session", {}) or {})
    summary = dict(session.get("summary", {}) or {})
    queue_snapshot = list(session.get("queue_snapshot", []) or [])

    lines = [
        "# NetWeave Review Session",
        "",
        f"- 生成时间：{payload.get('generated_at', '')}",
        f"- Session ID：{session.get('id', '')}",
        (
            f"- 联系人总数：{summary.get('total_contacts', 0)}"
            f" | critical：{summary.get('critical_contacts', 0)}"
            f" | outreach drafts：{summary.get('outreach_queue_count', 0)}"
        ),
    ]
    if queue_snapshot:
        lines.extend(["", "## Frozen Queue", ""])
        for item in queue_snapshot[:5]:
            lines.append(
                f"- [{item.get('relationship_health_level', '')}] {item.get('full_name', '')} | next={item.get('recommended_next_step', '')}"
            )
    return "\n".join(lines).strip()
