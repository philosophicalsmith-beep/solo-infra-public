"""Resume policy helpers owned by Spine."""

from __future__ import annotations

from datetime import UTC, datetime


RECOVERABLE_STATUSES = frozenset({"incomplete", "failed", "timeout", "interrupted", "blocked"})
DECISION_PRIORITY = {"resume_now": 0, "cooldown": 1, "manual_review": 2}


def scan_resume_candidates(candidates: list[dict]) -> list[dict]:
    """Filter terminal states and keep the latest candidate per resume key."""
    latest_by_key: dict[str, dict] = {}
    for item in candidates:
        status = str(item.get("status", "") or "").strip().lower()
        if status not in RECOVERABLE_STATUSES:
            continue
        run_id = str(item.get("run_id", "") or "").strip()
        if not run_id:
            continue
        updated_at = _parse_datetime(item.get("updated_at"))
        candidate: dict[str, object] = {
            "run_id": run_id,
            "resume_key": str(item.get("resume_key", "") or run_id).strip() or run_id,
            "status": status,
            "updated_at": updated_at.isoformat(),
            "retry_count": max(int(item.get("retry_count", 0) or 0), 0),
            "recovery_point": str(item.get("recovery_point", "") or "").strip(),
            "resume_context": dict(item.get("resume_context", {}) or {}),
        }
        dedupe_key = str(candidate["resume_key"])
        existing = latest_by_key.get(dedupe_key)
        if existing is None or _parse_datetime(existing["updated_at"]) < updated_at:
            latest_by_key[dedupe_key] = candidate
    return sorted(
        latest_by_key.values(),
        key=lambda item: _parse_datetime(item["updated_at"]),
        reverse=True,
    )


def classify_resume_candidates(
    candidates: list[dict],
    *,
    now: datetime | None = None,
    cooldown_minutes: int = 30,
    max_retry_count: int = 3,
) -> list[dict]:
    """Classify deduped resume candidates into ready/cooldown/manual review."""
    current = _normalize_now(now)
    cooldown_limit = max(int(cooldown_minutes), 0)
    retry_limit = max(int(max_retry_count), 1)
    items: list[dict] = []
    for item in scan_resume_candidates(candidates):
        updated_at = _parse_datetime(item.get("updated_at"))
        age_minutes = max(int((current - updated_at).total_seconds() // 60), 0)
        retry_count = max(int(item.get("retry_count", 0) or 0), 0)
        decision = "resume_now"
        reason_codes = ["eligible_resume"]
        cooldown_remaining_minutes = 0
        if retry_count >= retry_limit:
            decision = "manual_review"
            reason_codes = ["retry_limit_reached"]
        elif age_minutes < cooldown_limit:
            decision = "cooldown"
            cooldown_remaining_minutes = cooldown_limit - age_minutes
            reason_codes = ["cooldown_active"]
        items.append(
            {
                **item,
                "decision": decision,
                "reason_codes": reason_codes,
                "cooldown_remaining_minutes": cooldown_remaining_minutes,
                "age_minutes": age_minutes,
            }
        )
    return sorted(
        items,
        key=lambda item: (
            DECISION_PRIORITY.get(str(item.get("decision", "") or ""), 99),
            _parse_datetime(item["updated_at"]),
        ),
    )


def build_resume_wake_request(candidate: dict, *, now: datetime | None = None) -> dict:
    """Build one Heart-facing wake request from a resume candidate."""
    if str(candidate.get("decision", "") or "resume_now") != "resume_now":
        raise ValueError("only resume_now candidates can build wake requests")
    current = _normalize_now(now)
    run_id = str(candidate.get("run_id", "") or "").strip()
    resume_key = str(candidate.get("resume_key", "") or run_id).strip() or run_id
    status = str(candidate.get("status", "") or "").strip().lower()
    return {
        "event_source": "resume_recovery",
        "event_name": "resume_candidate",
        "event_ref": run_id,
        "event_context": {
            "resume_key": resume_key,
            "status": status,
            "recovery_point": str(candidate.get("recovery_point", "") or "").strip(),
            "retry_count": max(int(candidate.get("retry_count", 0) or 0), 0),
            "reason_codes": list(candidate.get("reason_codes", []) or []),
            "resume_context": dict(candidate.get("resume_context", {}) or {}),
        },
        "wake_profile": "resume-recovery",
        "wake_reason": f"resume:{resume_key}",
        "wake_priority": "high" if status in {"failed", "timeout"} else "normal",
        "allowed_sources": ["resume_recovery"],
        "wake_at": current.isoformat(),
        "wake_context": {
            "run_id": run_id,
            "resume_key": resume_key,
            "resume_context": dict(candidate.get("resume_context", {}) or {}),
            "recovery_point": str(candidate.get("recovery_point", "") or "").strip(),
        },
    }


def _parse_datetime(value: object) -> datetime:
    text = str(value or "").strip()
    if not text:
        return datetime(1970, 1, 1, tzinfo=UTC)
    normalized = text.replace("Z", "+00:00")
    parsed = datetime.fromisoformat(normalized)
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def _normalize_now(now: datetime | None) -> datetime:
    if now is None:
        return datetime.now(UTC).replace(microsecond=0)
    if now.tzinfo is None:
        return now.replace(tzinfo=UTC, microsecond=0)
    return now.astimezone(UTC).replace(microsecond=0)
