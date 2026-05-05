"""LifeLog time allocation / interruption store."""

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


TIME_ALLOCATION_SCHEMA_NAME = "services.lifelog.time_allocation"
TIME_ALLOCATION_SCHEMA_VERSION = 1
CATEGORIES = {"focus", "consumption", "interruption"}
ENERGY_LEVELS = {"low", "medium", "high"}


def init_time_allocation_tables(db_path: str) -> None:
    """Initialize time allocation tables."""
    path = Path(db_path).expanduser()
    path.parent.mkdir(parents=True, exist_ok=True)

    with sqlite3.connect(path) as conn:
        ensure_schema_versions_table(conn)
        assert_supported_schema_version(conn, TIME_ALLOCATION_SCHEMA_NAME, TIME_ALLOCATION_SCHEMA_VERSION)
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS lifelog_time_blocks (
                id TEXT PRIMARY KEY,
                category TEXT NOT NULL DEFAULT 'focus',
                label TEXT NOT NULL,
                duration_minutes INTEGER NOT NULL DEFAULT 0,
                energy TEXT NOT NULL DEFAULT 'medium',
                recorded_at TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_lifelog_time_blocks_recorded
            ON lifelog_time_blocks(recorded_at DESC, category ASC)
            """
        )
        record_schema_version(conn, TIME_ALLOCATION_SCHEMA_NAME, TIME_ALLOCATION_SCHEMA_VERSION)
        conn.commit()


def record_time_block(
    db_path: str,
    *,
    category: str,
    label: str,
    duration_minutes: int,
    energy: str = "medium",
    recorded_at: datetime | None = None,
    now: datetime | None = None,
) -> dict:
    """Record one time block."""
    init_time_allocation_tables(db_path)
    normalized_label = str(label or "").strip()
    if not normalized_label:
        raise ValueError("label 不能为空")
    normalized_duration = max(int(duration_minutes or 0), 1)
    block_id = str(uuid4())
    resolved_recorded_at = _normalize_datetime(recorded_at or now)
    created_at = _normalize_datetime(now or recorded_at)

    with sqlite3.connect(Path(db_path).expanduser()) as conn:
        conn.execute(
            """
            INSERT INTO lifelog_time_blocks (
                id, category, label, duration_minutes, energy, recorded_at, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                block_id,
                _normalize_choice(category, CATEGORIES, default="focus"),
                normalized_label,
                normalized_duration,
                _normalize_choice(energy, ENERGY_LEVELS, default="medium"),
                resolved_recorded_at,
                created_at,
            ),
        )
        conn.commit()
        conn.row_factory = sqlite3.Row
        row = conn.execute(
            """
            SELECT id, category, label, duration_minutes, energy, recorded_at, created_at
            FROM lifelog_time_blocks
            WHERE id = ?
            """,
            (block_id,),
        ).fetchone()
    return _block_row_to_dict(row)


def list_time_blocks(
    db_path: str,
    *,
    limit: int = 20,
) -> list[dict]:
    """List latest time blocks."""
    try:
        with sqlite3.connect(Path(db_path).expanduser()) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                """
                SELECT id, category, label, duration_minutes, energy, recorded_at, created_at
                FROM lifelog_time_blocks
                ORDER BY recorded_at DESC, created_at DESC, id DESC
                LIMIT ?
                """,
                (max(int(limit or 20), 1),),
            ).fetchall()
        return [_block_row_to_dict(row) for row in rows]
    except sqlite3.OperationalError as exc:
        if "no such table" not in str(exc):
            raise
        return []


def summarize_time_allocation(
    db_path: str,
    *,
    start_date: str,
    end_date: str,
    limit: int = 10,
) -> dict:
    """Summarize time blocks in a date window."""
    start = date.fromisoformat(str(start_date))
    end = date.fromisoformat(str(end_date))
    if not _time_allocation_table_exists(db_path):
        return {
            "status": "unavailable",
            "reason": "time_allocation_schema_not_ready",
            "window": {"start_date": start.isoformat(), "end_date": end.isoformat()},
            "summary": {"block_count": 0, "focus_minutes": 0, "consumption_minutes": 0, "interruption_minutes": 0},
            "items": [],
        }
    try:
        items = [
            item
            for item in list_time_blocks(db_path, limit=max(int(limit or 10) * 10, 50))
            if start <= date.fromisoformat(item["recorded_at"][:10]) <= end
        ]
    except sqlite3.OperationalError as exc:
        if "no such table" not in str(exc):
            raise
        return {
            "status": "unavailable",
            "reason": "time_allocation_schema_not_ready",
            "window": {"start_date": start.isoformat(), "end_date": end.isoformat()},
            "summary": {"block_count": 0, "focus_minutes": 0, "consumption_minutes": 0, "interruption_minutes": 0},
            "items": [],
        }
    return {
        "window": {"start_date": start.isoformat(), "end_date": end.isoformat()},
        "summary": {
            "block_count": len(items),
            "focus_minutes": sum(item["duration_minutes"] for item in items if item["category"] == "focus"),
            "consumption_minutes": sum(item["duration_minutes"] for item in items if item["category"] == "consumption"),
            "interruption_minutes": sum(item["duration_minutes"] for item in items if item["category"] == "interruption"),
        },
        "items": items[: max(int(limit or 10), 1)],
    }


def _block_row_to_dict(row: sqlite3.Row) -> dict:
    return {
        "id": str(row["id"] or ""),
        "category": str(row["category"] or "focus"),
        "label": str(row["label"] or ""),
        "duration_minutes": int(row["duration_minutes"] or 0),
        "energy": str(row["energy"] or "medium"),
        "recorded_at": str(row["recorded_at"] or ""),
        "created_at": str(row["created_at"] or ""),
    }


def _normalize_datetime(value: datetime | None) -> str:
    return (value or datetime.now()).replace(microsecond=0).isoformat()


def _time_allocation_table_exists(db_path: str) -> bool:
    try:
        with sqlite3.connect(Path(db_path).expanduser()) as conn:
            row = conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name='lifelog_time_blocks'"
            ).fetchone()
        return row is not None
    except sqlite3.OperationalError:
        return False


def _normalize_choice(value: str, allowed: set[str], *, default: str) -> str:
    normalized = str(value or "").strip()
    return normalized if normalized in allowed else default
