"""NetWeave contact merge surface."""

from __future__ import annotations

from datetime import datetime

from services.netweave.store import confirm_contact_merge


def execute(
    db_path: str,
    *,
    source_contact_id: str,
    target_contact_id: str,
    now: datetime | None = None,
) -> dict:
    """Confirm one duplicate-contact merge."""
    current = (now or datetime.now()).replace(microsecond=0)
    merge = confirm_contact_merge(
        db_path,
        source_contact_id=source_contact_id,
        target_contact_id=target_contact_id,
        now=current,
    )
    payload = {"generated_at": current.isoformat(), "merge": merge}
    payload["markdown"] = render_netweave_contact_merge(payload)
    return payload


def render_netweave_contact_merge(payload: dict) -> str:
    """Render one human-readable contact merge closeout."""
    merge = dict(payload.get("merge", {}) or {})
    target_contact = dict(merge.get("target_contact", {}) or {})
    source_contact = dict(merge.get("source_contact", {}) or {})

    lines = [
        "# NetWeave Contact Merge",
        "",
        f"- 生成时间：{payload.get('generated_at', '')}",
        f"- target：{target_contact.get('full_name', '')}",
        f"- source：{source_contact.get('full_name', '')}",
        f"- moved interactions：{merge.get('moved_interaction_count', 0)}",
    ]
    return "\n".join(lines).strip()
