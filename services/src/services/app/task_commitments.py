"""Commitment ledger helpers for TaskForge."""

from __future__ import annotations

from datetime import datetime

from services.taskforge.store import record_task_commitments, summarize_commitments


def build_commitment_period_key(scope: str, *, now: datetime | None = None) -> str:
    """Build one deterministic commitment period key."""
    current = (now or datetime.now().astimezone()).replace(microsecond=0)
    normalized_scope = str(scope or "").strip() or "daily"
    if normalized_scope == "weekly":
        iso = current.isocalendar()
        return f"{iso.year}-W{iso.week:02d}"
    return current.date().isoformat()


def record_today_plan_commitments(
    db_path: str,
    *,
    execution_queue: list[dict],
    source_run_id: str = "",
    note: str = "",
    now: datetime | None = None,
) -> dict:
    """Persist today's execution queue into the commitment ledger."""
    task_ids = [str(item.get("id", "") or "").strip() for item in execution_queue if str(item.get("id", "") or "").strip()]
    period_key = build_commitment_period_key("daily", now=now)
    return record_task_commitments(
        db_path,
        scope="daily",
        period_key=period_key,
        task_ids=task_ids,
        commitment_type="today_plan",
        source_run_id=source_run_id,
        note=note,
        now=now,
    )


def record_weekly_commitments(
    db_path: str,
    *,
    task_ids: list[str],
    source_run_id: str = "",
    note: str = "",
    now: datetime | None = None,
) -> dict:
    """Persist weekly commitments into the ledger."""
    period_key = build_commitment_period_key("weekly", now=now)
    return record_task_commitments(
        db_path,
        scope="weekly",
        period_key=period_key,
        task_ids=task_ids,
        commitment_type="weekly_focus",
        source_run_id=source_run_id,
        note=note,
        now=now,
    )


def summarize_today_commitments(db_path: str, *, now: datetime | None = None) -> dict:
    """Summarize the current day's commitments."""
    period_key = build_commitment_period_key("daily", now=now)
    return summarize_commitments(db_path, scope="daily", period_key=period_key, reference_now=now)


def summarize_weekly_commitments(db_path: str, *, now: datetime | None = None) -> dict:
    """Summarize the current week's commitments."""
    period_key = build_commitment_period_key("weekly", now=now)
    return summarize_commitments(db_path, scope="weekly", period_key=period_key, reference_now=now)
