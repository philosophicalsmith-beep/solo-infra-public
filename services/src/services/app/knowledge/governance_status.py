"""Shared governance status normalization for knowledge-layer surfaces."""

from __future__ import annotations


def effective_governance_status(
    item: dict,
    *,
    legacy_status: str | None = None,
    authority_level: str | None = None,
) -> str:
    normalized = str(item.get("governance_status", "") or "").strip()
    if normalized in {"candidate", "under_review", "promoted", "held", "rejected"}:
        return normalized
    resolved_legacy_status = str(legacy_status if legacy_status is not None else item.get("status", "") or "").strip()
    if resolved_legacy_status == "review_pending":
        return "candidate"
    if resolved_legacy_status == "shadow":
        return "held"
    if resolved_legacy_status in {"promoted", "rejected"}:
        return resolved_legacy_status
    resolved_authority_level = str(
        authority_level if authority_level is not None else item.get("authority_level", "") or ""
    ).strip()
    if resolved_authority_level == "formal":
        return "promoted"
    return "candidate"
