"""NetWeave outreach draft queue."""

from __future__ import annotations

from datetime import datetime

from services.netweave.store import build_contact_brief, list_relationship_health_queue


def execute(
    db_path: str,
    *,
    due_within_days: int = 7,
    limit: int = 10,
    now: datetime | None = None,
) -> dict:
    """Build a read-only outreach draft queue for NetWeave."""
    current = (now or datetime.now()).replace(microsecond=0)
    health_queue = list_relationship_health_queue(
        db_path,
        now=current,
        limit=max(int(limit or 10) * 3, 10),
    )
    items: list[dict] = []
    for item in health_queue:
        latest_follow_up = dict(item.get("latest_follow_up") or {})
        follow_up_status = str(latest_follow_up.get("follow_up_status", "") or "")
        maintenance_due = item.get("days_until_maintenance_due")
        due_soon = isinstance(maintenance_due, int) and maintenance_due <= max(int(due_within_days or 7), 0)
        if follow_up_status not in {"overdue", "due"} and not due_soon:
            continue
        brief = build_contact_brief(
            db_path,
            contact_id=item["contact_id"],
            now=current,
            history_limit=5,
        )
        items.append(
            {
                "contact_id": item["contact_id"],
                "full_name": item["full_name"],
                "relationship_health_level": item["relationship_health_level"],
                "relationship_health_score": item["relationship_health_score"],
                "why_now": _build_why_now(item),
                "suggested_channel": _choose_channel(item, brief),
                "draft_message": _build_draft_message(item, brief),
                "safety_note": "这是只读 outreach 草案；发送前应先人工确认语气、事实和时机。",
                "recommended_next_step": brief["recommended_next_step"],
            }
        )
    trimmed_items = items[: max(int(limit or 10), 1)]
    payload = {
        "generated_at": current.isoformat(),
        "summary": {
            "queue_count": len(trimmed_items),
            "critical_count": sum(1 for item in trimmed_items if item["relationship_health_level"] == "critical"),
        },
        "items": trimmed_items,
    }
    payload["markdown"] = render_netweave_outreach_queue(payload)
    return payload


def render_netweave_outreach_queue(payload: dict) -> str:
    """Render one human-readable outreach draft queue."""
    items = list(payload.get("items", []) or [])
    lines = [
        "# NetWeave Outreach Queue",
        "",
        f"- 生成时间：{payload.get('generated_at', '')}",
        f"- 草案数量：{len(items)}",
    ]
    if not items:
        lines.extend(["", "- 当前没有需要起草的触达对象。"])
        return "\n".join(lines).strip()
    lines.extend(["", "## Drafts", ""])
    for item in items:
        lines.append(
            f"- {item['full_name']} | level={item['relationship_health_level']} | channel={item['suggested_channel']} | why={item['why_now']}"
        )
        lines.append(f"  draft: {item['draft_message']}")
        lines.append(f"  safety: {item['safety_note']}")
    return "\n".join(lines).strip()


def _build_why_now(item: dict) -> str:
    reasons = list(item.get("reasons", []) or [])
    if not reasons:
        return "关系维护窗口已到，可以主动恢复连接。"
    return "，".join(reasons[:3])


def _choose_channel(item: dict, brief: dict) -> str:
    latest_follow_up = dict(brief.get("latest_follow_up", {}) or {})
    return str(
        latest_follow_up.get("channel", "")
        or item.get("primary_channel", "")
        or brief.get("contact", {}).get("primary_channel", "")
        or "待确认"
    )


def _build_draft_message(item: dict, brief: dict) -> str:
    contact = dict(brief.get("contact", {}) or {})
    latest_follow_up = dict(brief.get("latest_follow_up", {}) or {})
    full_name = str(contact.get("full_name", "") or item.get("full_name", "") or "你")
    goal = str(contact.get("relationship_goal", "") or "").strip()
    summary = str(latest_follow_up.get("summary", "") or "").strip()
    if summary:
        return f"{full_name}，上次提到“{summary}”，我这边想继续跟进一下，看看这周是否方便对齐下一步。"
    if goal:
        return f"{full_name}，最近想围绕“{goal}”和你补一次同步，如果你方便，我这周可以先发一个简短更新。"
    return f"{full_name}，想和你补一次近况同步。如果你这周方便，我可以发一个简短更新，看看下一步怎么接上。"
