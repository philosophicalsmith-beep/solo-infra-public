"""NetWeave review closeout surface."""

from __future__ import annotations

from datetime import datetime

from services.app.netweave_decision_queue import DECISION_BUCKET_ORDER
from services.app.netweave_decision_queue import execute as build_decision_queue
from services.netweave.store import close_relationship_review_session
from services.netweave.store import get_relationship_review_session


def execute(
    db_path: str,
    *,
    session_id: str,
    now: datetime | None = None,
) -> dict:
    """Close one review session and render a closeout summary."""
    current = (now or datetime.now()).replace(microsecond=0)
    session = get_relationship_review_session(db_path, session_id)
    decision_queue = build_decision_queue(
        db_path,
        session_id=session["id"],
        now=current,
    )
    closed_session = close_relationship_review_session(
        db_path,
        session_id=session["id"],
        now=current,
    )
    queue_snapshot = list(closed_session.get("queue_snapshot", []) or [])
    total_decisions = int(decision_queue.get("summary", {}).get("total_decisions", 0) or 0)
    summary = {
        "total_contacts_in_scope": len(queue_snapshot),
        "total_decisions": total_decisions,
        "undecided_contacts": max(len(queue_snapshot) - total_decisions, 0),
    }
    for bucket in DECISION_BUCKET_ORDER:
        summary[f"{bucket}_count"] = int(decision_queue.get("summary", {}).get(f"{bucket}_count", 0) or 0)

    payload = {
        "generated_at": current.isoformat(),
        "session": closed_session,
        "summary": summary,
        "decision_queue": decision_queue,
    }
    payload["markdown"] = render_netweave_review_closeout(payload)
    return payload


def render_netweave_review_closeout(payload: dict) -> str:
    """Render one human-readable review closeout."""
    session = dict(payload.get("session", {}) or {})
    summary = dict(payload.get("summary", {}) or {})

    lines = [
        "# NetWeave Review Closeout",
        "",
        f"- 生成时间：{payload.get('generated_at', '')}",
        f"- Session ID：{session.get('id', '')}",
        (
            f"- 已决策：{summary.get('total_decisions', 0)}"
            f" / 范围内联系人：{summary.get('total_contacts_in_scope', 0)}"
            f" / 未决策：{summary.get('undecided_contacts', 0)}"
        ),
    ]
    lines.extend(["", "## Bucket Counts", ""])
    for bucket in DECISION_BUCKET_ORDER:
        lines.append(f"- {bucket}: {summary.get(f'{bucket}_count', 0)}")
    return "\n".join(lines).strip()
