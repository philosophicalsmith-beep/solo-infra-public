"""Unified NetWeave operator review surface."""

from __future__ import annotations

from datetime import datetime

from services.app.netweave_contact_brief import execute as build_contact_brief
from services.app.netweave_dashboard import execute as build_dashboard
from services.app.netweave_outreach_queue import execute as build_outreach_queue
from services.netweave.store import list_relationship_health_queue


def execute(
    db_path: str,
    *,
    limit: int = 10,
    due_within_days: int = 7,
    now: datetime | None = None,
) -> dict:
    """Build a unified NetWeave operator review bundle."""
    current = (now or datetime.now()).replace(microsecond=0)
    dashboard = build_dashboard(
        db_path,
        limit=limit,
        due_within_days=due_within_days,
        now=current,
    )
    health_queue = list_relationship_health_queue(
        db_path,
        now=current,
        limit=max(int(limit or 10), 1),
    )
    top_contact_briefs = [
        build_contact_brief(
            db_path,
            contact_id=item["contact_id"],
            now=current,
            history_limit=5,
        )
        for item in health_queue[: max(int(limit or 10), 1)]
    ]
    outreach_queue = build_outreach_queue(
        db_path,
        due_within_days=due_within_days,
        limit=limit,
        now=current,
    )
    payload = {
        "generated_at": current.isoformat(),
        "summary": {
            "total_contacts": int(dashboard.get("summary", {}).get("total_contacts", 0) or 0),
            "critical_contacts": sum(
                1 for item in health_queue if item.get("relationship_health_level") == "critical"
            ),
            "outreach_queue_count": int(outreach_queue.get("summary", {}).get("queue_count", 0) or 0),
        },
        "dashboard": dashboard,
        "health_queue": health_queue,
        "top_contact_briefs": top_contact_briefs,
        "outreach_queue": outreach_queue,
    }
    payload["markdown"] = render_netweave_operator_review(payload)
    return payload


def render_netweave_operator_review(payload: dict) -> str:
    """Render one human-readable NetWeave operator review."""
    summary = dict(payload.get("summary", {}) or {})
    health_queue = list(payload.get("health_queue", []) or [])
    top_contact_briefs = list(payload.get("top_contact_briefs", []) or [])
    outreach_items = list(payload.get("outreach_queue", {}).get("items", []) or [])

    lines = [
        "# NetWeave Operator Review",
        "",
        f"- 生成时间：{payload.get('generated_at', '')}",
        (
            f"- 联系人总数：{summary.get('total_contacts', 0)}"
            f" | critical：{summary.get('critical_contacts', 0)}"
            f" | outreach drafts：{summary.get('outreach_queue_count', 0)}"
        ),
    ]
    if health_queue:
        lines.extend(["", "## Health Queue", ""])
        for item in health_queue[:5]:
            lines.append(
                f"- [{item['relationship_health_level']}] {item['full_name']} | score={item['relationship_health_score']} | next={item['recommended_next_step']}"
            )
    if top_contact_briefs:
        lines.extend(["", "## Top Contact Briefs", ""])
        for brief in top_contact_briefs[:3]:
            contact = dict(brief.get("contact", {}) or {})
            lines.append(
                f"- {contact.get('full_name', '')} | next={brief.get('recommended_next_step', '')}"
            )
    if outreach_items:
        lines.extend(["", "## Outreach Drafts", ""])
        for item in outreach_items[:5]:
            lines.append(
                f"- {item['full_name']} | channel={item['suggested_channel']} | why={item['why_now']}"
            )
    return "\n".join(lines).strip()
