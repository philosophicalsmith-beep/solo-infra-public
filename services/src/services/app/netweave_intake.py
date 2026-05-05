"""NetWeave relationship intake surface."""

from __future__ import annotations

from datetime import datetime

from services.netweave.store import create_contact, get_contact, preview_contact_identity, record_interaction, update_contact


def execute(
    db_path: str,
    *,
    full_name: str,
    summary: str,
    channel: str = "",
    follow_up_date: str = "",
    occurred_at: datetime | None = None,
    relationship_type: str = "friend",
    importance: str = "medium",
    primary_channel: str = "",
    relationship_goal: str = "",
    nickname: str = "",
    notes: str = "",
    maintenance_interval_days: int = 30,
    now: datetime | None = None,
) -> dict:
    """Upsert one relationship signal into NetWeave."""
    current = (now or occurred_at or datetime.now()).replace(microsecond=0)
    effective_primary_channel = str(primary_channel or channel or "").strip()
    identity_preview = preview_contact_identity(
        db_path,
        full_name=full_name,
        primary_channel=effective_primary_channel,
        nickname=nickname,
    )

    if identity_preview["resolution"] == "create_new":
        contact = create_contact(
            db_path,
            full_name=full_name,
            nickname=nickname,
            relationship_type=relationship_type,
            importance=importance,
            primary_channel=effective_primary_channel,
            relationship_goal=relationship_goal,
            notes=notes,
            maintenance_interval_days=maintenance_interval_days,
            now=current,
        )
    else:
        resolved = dict(identity_preview.get("resolved_contact", {}) or {})
        merged_importance = _choose_higher_importance(
            str(resolved.get("importance", "") or "medium"),
            importance,
        )
        contact = update_contact(
            db_path,
            contact_id=resolved["id"],
            nickname=str(resolved.get("nickname", "") or "").strip() or nickname or None,
            relationship_type=(
                relationship_type
                if relationship_type and str(resolved.get("relationship_type", "") or "") == "friend"
                else None
            ),
            importance=merged_importance,
            primary_channel=str(resolved.get("primary_channel", "") or "").strip() or effective_primary_channel or None,
            relationship_goal=str(resolved.get("relationship_goal", "") or "").strip() or relationship_goal or None,
            notes=str(resolved.get("notes", "") or "").strip() or notes or None,
            maintenance_interval_days=min(
                int(resolved.get("maintenance_interval_days", maintenance_interval_days) or maintenance_interval_days),
                max(int(maintenance_interval_days or 30), 1),
            ),
            now=current,
        )

    interaction = record_interaction(
        db_path,
        contact_id=contact["id"],
        channel=str(channel or effective_primary_channel or "").strip(),
        summary=summary,
        follow_up_date=follow_up_date,
        occurred_at=occurred_at or current,
    )
    contact = get_contact(db_path, contact["id"])
    payload = {
        "generated_at": current.isoformat(),
        "identity_preview": identity_preview,
        "contact": contact,
        "interaction": interaction,
    }
    payload["markdown"] = render_netweave_intake(payload)
    return payload


def render_netweave_intake(payload: dict) -> str:
    """Render one human-readable intake result."""
    contact = dict(payload.get("contact", {}) or {})
    interaction = dict(payload.get("interaction", {}) or {})
    identity_preview = dict(payload.get("identity_preview", {}) or {})

    lines = [
        "# NetWeave Intake Result",
        "",
        f"- 生成时间：{payload.get('generated_at', '')}",
        f"- resolution：{identity_preview.get('resolution', '')}",
        f"- 联系人：{contact.get('full_name', '')} | channel={contact.get('primary_channel', '') or '待确认'}",
        f"- 最新互动：{interaction.get('summary', '')}",
    ]
    return "\n".join(lines).strip()


def _choose_higher_importance(current: str, incoming: str) -> str:
    priority = {"high": 0, "medium": 1, "low": 2}
    current_normalized = str(current or "medium").strip().lower() or "medium"
    incoming_normalized = str(incoming or "medium").strip().lower() or "medium"
    if priority.get(incoming_normalized, 9) < priority.get(current_normalized, 9):
        return incoming_normalized
    return current_normalized
