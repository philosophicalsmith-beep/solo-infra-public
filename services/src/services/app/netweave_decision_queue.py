"""NetWeave decision queue surface."""

from __future__ import annotations

from datetime import datetime

from services.app.netweave_contact_brief import execute as build_contact_brief
from services.netweave.store import get_relationship_review_session, list_relationship_decisions


DECISION_BUCKET_ORDER = ("now", "this_week", "watch", "pause", "archive_candidate")


def execute(
    db_path: str,
    *,
    session_id: str,
    now: datetime | None = None,
) -> dict:
    """Build one structured decision queue for a review session."""
    current = (now or datetime.now()).replace(microsecond=0)
    session = get_relationship_review_session(db_path, session_id)
    decisions = list_relationship_decisions(db_path, session_id=session["id"])
    snapshot_by_contact = {
        str(item.get("contact_id", "") or ""): {"rank": index, "item": item}
        for index, item in enumerate(list(session.get("queue_snapshot", []) or []))
    }

    buckets: dict[str, list[dict]] = {bucket: [] for bucket in DECISION_BUCKET_ORDER}
    for decision in decisions:
        brief = build_contact_brief(
            db_path,
            contact_id=decision["contact_id"],
            now=current,
            history_limit=5,
        )
        snapshot = snapshot_by_contact.get(decision["contact_id"], {"rank": 9999, "item": {}})
        bucket_item = {
            "decision": decision,
            "contact": brief["contact"],
            "brief": brief,
            "snapshot": snapshot["item"],
            "queue_rank": int(snapshot["rank"]),
        }
        buckets.setdefault(decision["decision"], []).append(bucket_item)

    for bucket in DECISION_BUCKET_ORDER:
        buckets[bucket].sort(
            key=lambda item: (
                int(item.get("queue_rank", 9999) or 9999),
                -int(item.get("brief", {}).get("health", {}).get("relationship_health_score", 0) or 0),
                str(item.get("contact", {}).get("full_name", "") or ""),
            )
        )

    summary = {"total_decisions": len(decisions)}
    for bucket in DECISION_BUCKET_ORDER:
        summary[f"{bucket}_count"] = len(buckets[bucket])

    payload = {
        "generated_at": current.isoformat(),
        "session": session,
        "summary": summary,
        "buckets": buckets,
    }
    payload["markdown"] = render_netweave_decision_queue(payload)
    return payload


def render_netweave_decision_queue(payload: dict) -> str:
    """Render one human-readable decision queue."""
    summary = dict(payload.get("summary", {}) or {})
    buckets = dict(payload.get("buckets", {}) or {})

    lines = [
        "# NetWeave Decision Queue",
        "",
        f"- 生成时间：{payload.get('generated_at', '')}",
        f"- 决策总数：{summary.get('total_decisions', 0)}",
    ]
    for bucket in DECISION_BUCKET_ORDER:
        items = list(buckets.get(bucket, []) or [])
        if not items:
            continue
        lines.extend(["", f"## {bucket}", ""])
        for item in items:
            contact = dict(item.get("contact", {}) or {})
            decision = dict(item.get("decision", {}) or {})
            brief = dict(item.get("brief", {}) or {})
            lines.append(
                f"- {contact.get('full_name', '')} | note={decision.get('note', '') or '无'} | next={brief.get('recommended_next_step', '')}"
            )
    return "\n".join(lines).strip()
