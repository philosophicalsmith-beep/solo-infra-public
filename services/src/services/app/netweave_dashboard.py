"""NetWeave dashboard read surface."""

from __future__ import annotations

from datetime import datetime

from services.app.netweave_followups import execute as build_follow_up_queue
from services.app.netweave_review import execute as build_maintenance_review
from services.netweave.store import list_contacts, list_interactions


def execute(
    db_path: str,
    *,
    limit: int = 10,
    due_within_days: int = 7,
    now: datetime | None = None,
) -> dict:
    """Aggregate NetWeave review surfaces into one dashboard payload."""
    current = (now or datetime.now()).replace(microsecond=0)
    maintenance_review = build_maintenance_review(
        db_path,
        limit=limit,
        due_within_days=due_within_days,
        now=current,
    )
    follow_up_queue = build_follow_up_queue(
        db_path,
        due_within_days=due_within_days,
        limit=limit,
        now=current,
    )
    contacts = list_contacts(db_path, status="all", limit=max(int(limit or 10) * 10, 50))
    high_importance_contacts = [item for item in contacts if item.get("importance") == "high"][: max(int(limit or 10), 1)]
    recent_interactions = _build_recent_interactions(
        db_path=db_path,
        contacts=contacts,
        limit=max(int(limit or 10), 1),
    )
    payload = {
        "generated_at": current.isoformat(),
        "summary": {
            "total_contacts": len(contacts),
            "due_count": int(maintenance_review.get("summary", {}).get("due_count", 0) or 0),
            "overdue_count": int(maintenance_review.get("summary", {}).get("overdue_count", 0) or 0),
            "follow_up_queue_count": int(follow_up_queue.get("summary", {}).get("queue_count", 0) or 0),
            "overdue_follow_up_count": int(follow_up_queue.get("summary", {}).get("overdue_count", 0) or 0),
            "high_importance_count": len([item for item in contacts if item.get("importance") == "high"]),
        },
        "maintenance_review": maintenance_review,
        "follow_up_queue": follow_up_queue,
        "high_importance_contacts": high_importance_contacts,
        "recent_interactions": recent_interactions,
    }
    payload["message"] = render_netweave_dashboard(payload)
    return payload


def render_netweave_dashboard(payload: dict) -> str:
    """Render one human-readable NetWeave dashboard."""
    summary = dict(payload.get("summary", {}) or {})
    maintenance_review = dict(payload.get("maintenance_review", {}) or {})
    follow_up_queue = dict(payload.get("follow_up_queue", {}) or {})
    high_importance_contacts = list(payload.get("high_importance_contacts", []) or [])
    recent_interactions = list(payload.get("recent_interactions", []) or [])

    lines = [
        "# NetWeave Dashboard",
        "",
        f"- 生成时间：{payload.get('generated_at', '')}",
        (
            f"- 联系人总数：{summary.get('total_contacts', 0)}"
            f" | 高重要度：{summary.get('high_importance_count', 0)}"
        ),
        (
            f"- 关系维护待处理：{summary.get('due_count', 0)}"
            f" | 已逾期：{summary.get('overdue_count', 0)}"
        ),
        (
            f"- Follow-up queue：{summary.get('follow_up_queue_count', 0)}"
            f" | 已逾期跟进：{summary.get('overdue_follow_up_count', 0)}"
        ),
    ]
    maintenance_items = list(maintenance_review.get("items", []) or [])
    if maintenance_items:
        lines.extend(["", "## Maintenance Review", ""])
        for item in maintenance_items[:5]:
            lines.append(
                f"- [{item['maintenance_status']}] {item['full_name']} | 渠道: {item['primary_channel'] or '待补充'} | 建议: {item['suggested_action']}"
            )
    follow_up_items = list(follow_up_queue.get("items", []) or [])
    if follow_up_items:
        lines.extend(["", "## Follow-up Queue", ""])
        for item in follow_up_items[:5]:
            lines.append(
                f"- [{item['follow_up_status']}] {item['full_name']} | 截止: {item['follow_up_date']} | 建议: {item['suggested_action']}"
            )
    if high_importance_contacts:
        lines.extend(["", "## High Importance Contacts", ""])
        for item in high_importance_contacts[:5]:
            lines.append(
                f"- {item['full_name']} | 类型: {item['relationship_type']} | 最近互动: {item['last_interaction_at'] or '无'}"
            )
    if recent_interactions:
        lines.extend(["", "## Recent Interactions", ""])
        for item in recent_interactions[:5]:
            lines.append(
                f"- {item['occurred_at']} | {item['full_name']} | {item['channel'] or '未记录渠道'} | {item['summary']}"
            )
    return "\n".join(lines).strip()


def _build_recent_interactions(*, db_path: str, contacts: list[dict], limit: int) -> list[dict]:
    timeline: list[dict] = []
    for contact in contacts:
        for interaction in list_interactions(db_path, contact_id=contact["id"], limit=max(limit, 1)):
            timeline.append(
                {
                    **interaction,
                    "full_name": contact["full_name"],
                    "relationship_type": contact["relationship_type"],
                    "importance": contact["importance"],
                }
            )
    timeline.sort(
        key=lambda item: (
            str(item.get("occurred_at", "") or ""),
            str(item.get("created_at", "") or ""),
            str(item.get("id", "") or ""),
        ),
        reverse=True,
    )
    return timeline[: max(limit, 1)]
