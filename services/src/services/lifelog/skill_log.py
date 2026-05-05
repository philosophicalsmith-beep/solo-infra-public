"""LifeLog skill learning / practice / blocker log store."""

from __future__ import annotations

from datetime import date, datetime
from pathlib import Path
import sqlite3
from uuid import uuid4

from services.sqlite_schema import (
    assert_supported_schema_version,
    ensure_schema_versions_table,
    record_schema_version,
)


SKILL_LOG_SCHEMA_NAME = "services.lifelog.skill_log"
SKILL_LOG_SCHEMA_VERSION = 1
ACTIVITY_TYPES = {"learning", "practice", "blocker"}
INTENSITY_LEVELS = {"low", "medium", "high"}


def init_skill_log_tables(db_path: str) -> None:
    """Initialize skill log tables."""
    path = Path(db_path).expanduser()
    path.parent.mkdir(parents=True, exist_ok=True)

    with sqlite3.connect(path) as conn:
        ensure_schema_versions_table(conn)
        assert_supported_schema_version(conn, SKILL_LOG_SCHEMA_NAME, SKILL_LOG_SCHEMA_VERSION)
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS lifelog_skill_entries (
                id TEXT PRIMARY KEY,
                topic TEXT NOT NULL,
                activity_type TEXT NOT NULL DEFAULT 'learning',
                note TEXT NOT NULL DEFAULT '',
                project TEXT NOT NULL DEFAULT '',
                intensity TEXT NOT NULL DEFAULT 'medium',
                recorded_at TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_lifelog_skill_entries_recorded
            ON lifelog_skill_entries(recorded_at DESC, topic ASC)
            """
        )
        record_schema_version(conn, SKILL_LOG_SCHEMA_NAME, SKILL_LOG_SCHEMA_VERSION)
        conn.commit()


def create_skill_entry(
    db_path: str,
    *,
    topic: str,
    activity_type: str,
    note: str,
    project: str = "",
    intensity: str = "medium",
    recorded_at: datetime | None = None,
    now: datetime | None = None,
) -> dict:
    """Create one skill log entry."""
    init_skill_log_tables(db_path)
    normalized_topic = str(topic or "").strip()
    normalized_note = str(note or "").strip()
    if not normalized_topic:
        raise ValueError("topic 不能为空")
    if not normalized_note:
        raise ValueError("note 不能为空")

    entry_id = str(uuid4())
    resolved_recorded_at = _normalize_datetime(recorded_at or now)
    created_at = _normalize_datetime(now or recorded_at)

    with sqlite3.connect(Path(db_path).expanduser()) as conn:
        conn.execute(
            """
            INSERT INTO lifelog_skill_entries (
                id, topic, activity_type, note, project, intensity, recorded_at, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                entry_id,
                normalized_topic,
                _normalize_choice(activity_type, ACTIVITY_TYPES, default="learning"),
                normalized_note,
                str(project or "").strip(),
                _normalize_choice(intensity, INTENSITY_LEVELS, default="medium"),
                resolved_recorded_at,
                created_at,
            ),
        )
        conn.commit()
        conn.row_factory = sqlite3.Row
        row = conn.execute(
            """
            SELECT id, topic, activity_type, note, project, intensity, recorded_at, created_at
            FROM lifelog_skill_entries
            WHERE id = ?
            """,
            (entry_id,),
        ).fetchone()
    return _entry_row_to_dict(row)


def list_skill_entries(
    db_path: str,
    *,
    limit: int = 20,
) -> list[dict]:
    """List skill entries by latest recorded time."""
    try:
        with sqlite3.connect(Path(db_path).expanduser()) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                """
                SELECT id, topic, activity_type, note, project, intensity, recorded_at, created_at
                FROM lifelog_skill_entries
                ORDER BY recorded_at DESC, created_at DESC, id DESC
                LIMIT ?
                """,
                (max(int(limit or 20), 1),),
            ).fetchall()
        return [_entry_row_to_dict(row) for row in rows]
    except sqlite3.OperationalError as exc:
        if "no such table" not in str(exc):
            raise
        return []


def summarize_skill_window(
    db_path: str,
    *,
    start_date: str,
    end_date: str,
    limit: int = 10,
) -> dict:
    """Summarize skill entries in a date window."""
    start = date.fromisoformat(str(start_date))
    end = date.fromisoformat(str(end_date))
    if not _skill_log_table_exists(db_path):
        return {
            "status": "unavailable",
            "reason": "skill_log_schema_not_ready",
            "window": {"start_date": start.isoformat(), "end_date": end.isoformat()},
            "summary": {"entry_count": 0, "learning_count": 0, "practice_count": 0, "blocker_count": 0},
            "items": [],
            "top_topics": [],
        }
    try:
        items = [
            item
            for item in list_skill_entries(db_path, limit=max(int(limit or 10) * 10, 50))
            if start <= date.fromisoformat(item["recorded_at"][:10]) <= end
        ]
    except sqlite3.OperationalError as exc:
        if "no such table" not in str(exc):
            raise
        return {
            "status": "unavailable",
            "reason": "skill_log_schema_not_ready",
            "window": {"start_date": start.isoformat(), "end_date": end.isoformat()},
            "summary": {"entry_count": 0, "learning_count": 0, "practice_count": 0, "blocker_count": 0},
            "items": [],
            "top_topics": [],
        }
    topic_counts: dict[str, int] = {}
    for item in items:
        topic_counts[item["topic"]] = topic_counts.get(item["topic"], 0) + 1
    top_topics = [
        {"topic": topic, "count": count}
        for topic, count in sorted(topic_counts.items(), key=lambda pair: (-pair[1], pair[0]))
    ][: max(int(limit or 10), 1)]
    return {
        "window": {"start_date": start.isoformat(), "end_date": end.isoformat()},
        "summary": {
            "entry_count": len(items),
            "learning_count": len([item for item in items if item["activity_type"] == "learning"]),
            "practice_count": len([item for item in items if item["activity_type"] == "practice"]),
            "blocker_count": len([item for item in items if item["activity_type"] == "blocker"]),
        },
        "items": items[: max(int(limit or 10), 1)],
        "top_topics": top_topics,
    }


def _entry_row_to_dict(row: sqlite3.Row) -> dict:
    return {
        "id": str(row["id"] or ""),
        "topic": str(row["topic"] or ""),
        "activity_type": str(row["activity_type"] or "learning"),
        "note": str(row["note"] or ""),
        "project": str(row["project"] or ""),
        "intensity": str(row["intensity"] or "medium"),
        "recorded_at": str(row["recorded_at"] or ""),
        "created_at": str(row["created_at"] or ""),
    }


def _normalize_datetime(value: datetime | None) -> str:
    return (value or datetime.now()).replace(microsecond=0).isoformat()


def _skill_log_table_exists(db_path: str) -> bool:
    try:
        with sqlite3.connect(Path(db_path).expanduser()) as conn:
            row = conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name='lifelog_skill_entries'"
            ).fetchone()
        return row is not None
    except sqlite3.OperationalError:
        return False


def _normalize_choice(value: str, allowed: set[str], *, default: str) -> str:
    normalized = str(value or "").strip()
    return normalized if normalized in allowed else default
