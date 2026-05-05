"""Wave 5B preview-only mail triage bundle."""

from __future__ import annotations

from services.app.mail_triage_status_bundle import build_mail_triage_status_bundle


def build_mail_triage_bundle(
    *,
    runtime_config: dict | None = None,
    source: str = "fixture",
    fixture_dir: str = "",
    limit: int = 20,
    unread_only: bool = True,
    status_builder=None,
) -> dict:
    """Build a preview-only mail triage frontdoor bundle."""
    config = dict(runtime_config or {})
    state = dict(config.get("state", {}) or {})
    mail_triage_config = dict(config.get("mail_triage", {}) or {})
    resolved_source = str(source or "").strip() or str(mail_triage_config.get("source", "fixture") or "fixture")
    resolved_fixture_dir = str(fixture_dir or "").strip() or str(mail_triage_config.get("fixture_dir", "") or "")
    return (status_builder or build_mail_triage_status_bundle)(
        db_path=str(state.get("fact_db", "") or ""),
        source=resolved_source,
        fixture_dir=resolved_fixture_dir,
        interests_path=str(mail_triage_config.get("interests_path", "profiles/interests.yaml") or "profiles/interests.yaml"),
        unread_only=bool(unread_only),
        limit=max(int(limit or 20), 1),
    )
