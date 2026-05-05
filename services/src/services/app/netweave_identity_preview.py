"""NetWeave identity preview surface."""

from __future__ import annotations

from datetime import datetime

from services.netweave.store import preview_contact_identity


def execute(
    db_path: str,
    *,
    full_name: str,
    primary_channel: str = "",
    nickname: str = "",
    now: datetime | None = None,
) -> dict:
    """Render one identity preview before intake."""
    current = (now or datetime.now()).replace(microsecond=0)
    preview = preview_contact_identity(
        db_path,
        full_name=full_name,
        primary_channel=primary_channel,
        nickname=nickname,
    )
    payload = {"generated_at": current.isoformat(), "preview": preview}
    payload["markdown"] = render_netweave_identity_preview(payload)
    return payload


def render_netweave_identity_preview(payload: dict) -> str:
    """Render one human-readable identity preview."""
    preview = dict(payload.get("preview", {}) or {})
    resolved_contact = dict(preview.get("resolved_contact", {}) or {})
    merge_candidates = list(preview.get("merge_candidates", []) or [])

    lines = [
        "# NetWeave Identity Preview",
        "",
        f"- 生成时间：{payload.get('generated_at', '')}",
        f"- resolution：{preview.get('resolution', '')}",
    ]
    if resolved_contact:
        lines.append(
            f"- 命中联系人：{resolved_contact.get('full_name', '')} | channel={resolved_contact.get('primary_channel', '') or '待确认'}"
        )
    if merge_candidates:
        lines.extend(["", "## Merge Candidates", ""])
        for item in merge_candidates[:5]:
            names = " / ".join(contact["full_name"] for contact in item.get("contacts", []))
            lines.append(f"- {names} | reasons={','.join(item.get('reason_codes', []))}")
    return "\n".join(lines).strip()
