"""NetWeave single-contact operating brief."""

from __future__ import annotations

from datetime import datetime

from services.netweave.store import build_contact_brief as build_store_contact_brief


def execute(
    db_path: str,
    *,
    contact_id: str,
    now: datetime | None = None,
    history_limit: int = 5,
) -> dict:
    """Build one human-readable NetWeave contact brief."""
    payload = build_store_contact_brief(
        db_path,
        contact_id=contact_id,
        now=now,
        history_limit=history_limit,
    )
    payload["markdown"] = render_netweave_contact_brief(payload)
    return payload


def render_netweave_contact_brief(payload: dict) -> str:
    """Render one single-contact operating brief."""
    contact = dict(payload.get("contact", {}) or {})
    health = dict(payload.get("health", {}) or {})
    latest_follow_up = dict(payload.get("latest_follow_up", {}) or {})
    recent_interactions = list(payload.get("recent_interactions", []) or [])

    lines = [
        "# NetWeave Contact Brief",
        "",
        f"- 生成时间：{payload.get('generated_at', '')}",
        f"- 联系人：{contact.get('full_name', '')}",
        (
            f"- 关系类型：{contact.get('relationship_type', '')}"
            f" | 重要度：{contact.get('importance', '')}"
            f" | 渠道：{contact.get('primary_channel', '') or '待确认'}"
        ),
        (
            f"- 健康等级：{health.get('relationship_health_level', '')}"
            f" | 分数：{health.get('relationship_health_score', 0)}"
        ),
        f"- 下一步：{payload.get('recommended_next_step', '')}",
    ]
    if contact.get("relationship_goal"):
        lines.append(f"- 关系目标：{contact['relationship_goal']}")
    reasons = list(health.get("reasons", []) or [])
    if reasons:
        lines.extend(["", "## Health Reasons", ""])
        for item in reasons:
            lines.append(f"- {item}")
    if latest_follow_up:
        lines.extend(["", "## Latest Follow-up", ""])
        lines.append(
            f"- [{latest_follow_up.get('follow_up_status', '')}] 截止 {latest_follow_up.get('follow_up_date', '')} | {latest_follow_up.get('summary', '')}"
        )
    if recent_interactions:
        lines.extend(["", "## Recent Interactions", ""])
        for item in recent_interactions[:5]:
            lines.append(
                f"- {item['occurred_at']} | {item['channel'] or '待补充渠道'} | {item['summary']}"
            )
    return "\n".join(lines).strip()
