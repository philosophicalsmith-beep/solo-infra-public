"""Cross-module weekly data aggregation for weekly review surfaces."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from pathlib import Path
import sqlite3

from services.lifelog.habits import summarize_habits_window


def aggregate_weekly_data(db_path: str, week_start: str, week_end: str) -> dict:
    """Aggregate one calendar week's data across InfoStream, TaskForge, and LifeLog."""
    start_date = _coerce_date(week_start, field_name="week_start")
    end_date = _coerce_date(week_end, field_name="week_end")
    if end_date < start_date:
        raise ValueError("week_end 不能早于 week_start")

    window_start = f"{start_date.isoformat()}T00:00:00"
    window_end_exclusive = f"{(end_date + timedelta(days=1)).isoformat()}T00:00:00"

    return {
        "infostream": _aggregate_infostream(db_path, start_at=window_start, end_before=window_end_exclusive),
        "taskforge": _aggregate_taskforge(
            db_path,
            start_at=window_start,
            end_before=window_end_exclusive,
            week_end=end_date.isoformat(),
        ),
        "triage": _aggregate_triage(db_path, start_at=window_start, end_before=window_end_exclusive),
        "lifelog": _aggregate_lifelog(db_path, start_date=start_date, end_date=end_date),
        "period": {"start": start_date.isoformat(), "end": end_date.isoformat()},
    }


def _aggregate_infostream(db_path: str, *, start_at: str, end_before: str) -> dict:
    defaults = {
        "articles_processed": 0,
        "top_topics": [],
        "high_score_count": 0,
    }
    try:
        with _connect(db_path) as conn:
            summary_row = conn.execute(
                """
                SELECT
                    COUNT(*) AS articles_processed,
                    SUM(CASE WHEN COALESCE(score, 0) >= 80 THEN 1 ELSE 0 END) AS high_score_count
                FROM archive_decisions
                WHERE datetime(created_at) >= datetime(?)
                  AND datetime(created_at) < datetime(?)
                """,
                (start_at, end_before),
            ).fetchone()
            topic_rows = conn.execute(
                """
                SELECT
                    COALESCE(NULLIF(TRIM(ai_category), ''), 'uncategorized') AS topic,
                    COUNT(*) AS topic_count
                FROM archive_decisions
                WHERE datetime(created_at) >= datetime(?)
                  AND datetime(created_at) < datetime(?)
                GROUP BY topic
                ORDER BY topic_count DESC, topic ASC
                LIMIT 5
                """,
                (start_at, end_before),
            ).fetchall()
    except sqlite3.OperationalError as exc:
        if "no such table" not in str(exc).lower():
            raise
        return dict(defaults)

    summary = dict(summary_row or {})
    return {
        "articles_processed": int(summary.get("articles_processed") or 0),
        "top_topics": [
            {
                "topic": str(row["topic"] or ""),
                "count": int(row["topic_count"] or 0),
            }
            for row in topic_rows
        ],
        "high_score_count": int(summary.get("high_score_count") or 0),
    }


def _aggregate_taskforge(db_path: str, *, start_at: str, end_before: str, week_end: str) -> dict:
    defaults = {
        "tasks_created": 0,
        "tasks_completed": 0,
        "overdue_count": 0,
        "blockers": [],
    }
    try:
        with _connect(db_path) as conn:
            summary_row = conn.execute(
                """
                SELECT
                    SUM(
                        CASE
                            WHEN datetime(created_at) >= datetime(?)
                             AND datetime(created_at) < datetime(?)
                            THEN 1 ELSE 0
                        END
                    ) AS tasks_created,
                    SUM(
                        CASE
                            WHEN COALESCE(completed_at, '') != ''
                             AND datetime(completed_at) >= datetime(?)
                             AND datetime(completed_at) < datetime(?)
                            THEN 1 ELSE 0
                        END
                    ) AS tasks_completed,
                    SUM(
                        CASE
                            WHEN status NOT IN ('done', 'cancelled')
                             AND COALESCE(due_date, '') != ''
                             AND due_date <= ?
                             AND datetime(created_at) < datetime(?)
                            THEN 1 ELSE 0
                        END
                    ) AS overdue_count
                FROM tasks
                """,
                (start_at, end_before, start_at, end_before, week_end, end_before),
            ).fetchone()
            blocker_rows = conn.execute(
                """
                SELECT
                    id,
                    title,
                    priority,
                    due_date,
                    blocked_reason
                FROM tasks
                WHERE status NOT IN ('done', 'cancelled')
                  AND COALESCE(blocked_reason, '') != ''
                  AND datetime(created_at) < datetime(?)
                ORDER BY
                    CASE priority
                        WHEN 'P0' THEN 0
                        WHEN 'P1' THEN 1
                        WHEN 'P2' THEN 2
                        ELSE 3
                    END,
                    CASE
                        WHEN COALESCE(due_date, '') = '' THEN '9999-12-31'
                        ELSE due_date
                    END,
                    datetime(created_at) ASC,
                    id ASC
                LIMIT 10
                """,
                (end_before,),
            ).fetchall()
    except sqlite3.OperationalError as exc:
        if "no such table" not in str(exc).lower():
            raise
        return dict(defaults)

    summary = dict(summary_row or {})
    return {
        "tasks_created": int(summary.get("tasks_created") or 0),
        "tasks_completed": int(summary.get("tasks_completed") or 0),
        "overdue_count": int(summary.get("overdue_count") or 0),
        "blockers": [
            {
                "task_id": str(row["id"] or ""),
                "title": str(row["title"] or ""),
                "priority": str(row["priority"] or ""),
                "due_date": str(row["due_date"] or ""),
                "blocked_reason": str(row["blocked_reason"] or ""),
            }
            for row in blocker_rows
        ],
    }


def _aggregate_triage(db_path: str, *, start_at: str, end_before: str) -> dict:
    defaults = {"items_triaged": 0, "promote_rate": 0.0}
    try:
        with _connect(db_path) as conn:
            row = conn.execute(
                """
                SELECT
                    COUNT(*) AS items_triaged,
                    SUM(CASE WHEN decision = 'promote' THEN 1 ELSE 0 END) AS promote_count
                FROM attention_triage_items
                WHERE decision != 'pending'
                  AND datetime(COALESCE(NULLIF(decided_at, ''), created_at)) >= datetime(?)
                  AND datetime(COALESCE(NULLIF(decided_at, ''), created_at)) < datetime(?)
                """,
                (start_at, end_before),
            ).fetchone()
    except sqlite3.OperationalError as exc:
        if "no such table" not in str(exc).lower():
            raise
        return dict(defaults)

    summary = dict(row or {})
    items_triaged = int(summary.get("items_triaged") or 0)
    promote_count = int(summary.get("promote_count") or 0)
    promote_rate = 0.0 if items_triaged == 0 else round(promote_count / items_triaged, 3)
    return {"items_triaged": items_triaged, "promote_rate": promote_rate}


def _aggregate_lifelog(db_path: str, *, start_date: date, end_date: date) -> dict:
    habits = summarize_habits_window(
        db_path,
        start_date=start_date,
        end_date=end_date,
        now=datetime.combine(end_date, datetime.max.time()).replace(microsecond=0),
        limit=5,
    )
    summary = dict(habits.get("summary", {}) or {})
    return {
        "active_habit_count": int(summary.get("active_habit_count", 0) or 0),
        "total_checkins": int(summary.get("total_checkins", 0) or 0),
        "completion_rate": float(summary.get("completion_rate", 0.0) or 0.0),
        "best_streak_days": int(summary.get("best_streak_days", 0) or 0),
        "checked_habit_count": int(summary.get("checked_habit_count", 0) or 0),
    }


def _coerce_date(value: str | date | datetime, *, field_name: str) -> date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    normalized = str(value or "").strip()
    if not normalized:
        raise ValueError(f"{field_name} 不能为空")
    try:
        return date.fromisoformat(normalized)
    except ValueError as exc:
        raise ValueError(f"{field_name} 必须是 YYYY-MM-DD") from exc


def _connect(db_path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(Path(db_path).expanduser())
    conn.row_factory = sqlite3.Row
    return conn
