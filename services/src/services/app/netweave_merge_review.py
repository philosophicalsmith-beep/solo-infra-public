"""NetWeave merge review surface."""

from __future__ import annotations

from datetime import datetime

from services.netweave.store import list_contact_merge_candidates


def execute(
    db_path: str,
    *,
    limit: int = 10,
    now: datetime | None = None,
) -> dict:
    """Build one merge review queue."""
    current = (now or datetime.now()).replace(microsecond=0)
    items = list_contact_merge_candidates(db_path, limit=limit)
    payload = {
        "generated_at": current.isoformat(),
        "summary": {"candidate_count": len(items)},
        "items": items,
    }
    payload["markdown"] = render_netweave_merge_review(payload)
    return payload


def render_netweave_merge_review(payload: dict) -> str:
    """Render one human-readable merge review."""
    items = list(payload.get("items", []) or [])
    lines = [
        "# NetWeave Merge Review",
        "",
        f"- 生成时间：{payload.get('generated_at', '')}",
        f"- 候选数量：{len(items)}",
    ]
    for item in items[:10]:
        names = " / ".join(contact["full_name"] for contact in item.get("contacts", []))
        lines.append(f"- {names} | reasons={','.join(item.get('reason_codes', []))}")
    return "\n".join(lines).strip()
