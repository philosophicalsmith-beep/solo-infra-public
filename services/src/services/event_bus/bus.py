"""Minimal event bus backed by SQLite."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
from typing import Any

from services.spine.schema_lifecycle import (
    assert_supported_schema_version,
    ensure_schema_versions_table,
    record_schema_version,
)


EVENT_BUS_SCHEMA_NAME = "services.event_bus"
EVENT_BUS_SCHEMA_VERSION = 1


@dataclass(frozen=True, slots=True)
class Event:
    event_type: str
    source_module: str
    payload: dict[str, Any]
    created_at: str


def emit_event(db_path: str, event: Event) -> dict[str, Any]:
    """Persist one event into the event bus."""
    with _connect(db_path) as conn:
        _ensure_event_bus_schema(conn)
        cursor = conn.execute(
            """
            INSERT INTO events (
                event_type,
                source_module,
                payload_json,
                created_at
            ) VALUES (?, ?, ?, ?)
            """,
            (
                str(event.event_type or "").strip(),
                str(event.source_module or "").strip(),
                json.dumps(dict(event.payload or {}), ensure_ascii=False),
                str(event.created_at or ""),
            ),
        )
        conn.commit()
        event_id = int(cursor.lastrowid)
    return {
        "event_id": event_id,
        "event_type": event.event_type,
        "source_module": event.source_module,
        "payload": dict(event.payload),
        "created_at": event.created_at,
    }


def consume_events(
    db_path: str,
    consumer_module: str,
    event_types: list[str] | tuple[str, ...] | None = None,
    *,
    limit: int = 100,
) -> list[dict[str, Any]]:
    """Fetch events not yet consumed by one consumer."""
    normalized_consumer_module = str(consumer_module or "").strip()
    if not normalized_consumer_module:
        raise ValueError("consumer_module cannot be empty")

    normalized_event_types = [str(item or "").strip() for item in list(event_types or []) if str(item or "").strip()]
    with _connect(db_path) as conn:
        _ensure_event_bus_schema(conn)
        params: list[Any] = [normalized_consumer_module]
        clauses = [
            """
            NOT EXISTS (
                SELECT 1
                FROM event_consumptions AS c
                WHERE c.event_id = e.id AND c.consumer_module = ?
            )
            """
        ]
        if normalized_event_types:
            placeholders = ", ".join(["?"] * len(normalized_event_types))
            clauses.append(f"e.event_type IN ({placeholders})")
            params.extend(normalized_event_types)
        params.append(max(1, int(limit or 100)))

        rows = conn.execute(
            f"""
            SELECT e.id, e.event_type, e.source_module, e.payload_json, e.created_at
            FROM events AS e
            WHERE {' AND '.join(clauses)}
            ORDER BY e.id ASC
            LIMIT ?
            """,
            tuple(params),
        ).fetchall()
    return [_decode_event_row(row) for row in rows]


def mark_consumed(db_path: str, event_id: int, consumer_module: str) -> dict[str, Any]:
    """Mark one event as consumed by one consumer."""
    normalized_consumer_module = str(consumer_module or "").strip()
    if not normalized_consumer_module:
        raise ValueError("consumer_module cannot be empty")

    consumed_at = _now_isoformat()
    with _connect(db_path) as conn:
        _ensure_event_bus_schema(conn)
        conn.execute(
            """
            INSERT INTO event_consumptions (
                event_id,
                consumer_module,
                consumed_at,
                dead_lettered_at,
                error
            ) VALUES (?, ?, ?, NULL, '')
            ON CONFLICT(event_id, consumer_module) DO UPDATE SET
                consumed_at = excluded.consumed_at,
                dead_lettered_at = NULL,
                error = ''
            """,
            (
                int(event_id),
                normalized_consumer_module,
                consumed_at,
            ),
        )
        conn.commit()
    return {
        "event_id": int(event_id),
        "consumer_module": normalized_consumer_module,
        "consumed_at": consumed_at,
        "status": "consumed",
    }


def dead_letter(db_path: str, event_id: int, consumer_module: str, error: str) -> dict[str, Any]:
    """Record one failed consumption attempt into the dead letter ledger."""
    normalized_consumer_module = str(consumer_module or "").strip()
    if not normalized_consumer_module:
        raise ValueError("consumer_module cannot be empty")

    dead_lettered_at = _now_isoformat()
    with _connect(db_path) as conn:
        _ensure_event_bus_schema(conn)
        conn.execute(
            """
            INSERT INTO event_consumptions (
                event_id,
                consumer_module,
                consumed_at,
                dead_lettered_at,
                error
            ) VALUES (?, ?, NULL, ?, ?)
            ON CONFLICT(event_id, consumer_module) DO UPDATE SET
                consumed_at = NULL,
                dead_lettered_at = excluded.dead_lettered_at,
                error = excluded.error
            """,
            (
                int(event_id),
                normalized_consumer_module,
                dead_lettered_at,
                str(error or "").strip(),
            ),
        )
        conn.commit()
    return {
        "event_id": int(event_id),
        "consumer_module": normalized_consumer_module,
        "dead_lettered_at": dead_lettered_at,
        "error": str(error or "").strip(),
        "status": "dead_lettered",
    }


def _connect(db_path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(Path(db_path).expanduser())
    conn.row_factory = sqlite3.Row
    return conn


def _ensure_event_bus_schema(conn: sqlite3.Connection) -> None:
    ensure_schema_versions_table(conn)
    assert_supported_schema_version(
        conn,
        EVENT_BUS_SCHEMA_NAME,
        EVENT_BUS_SCHEMA_VERSION,
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            event_type TEXT NOT NULL,
            source_module TEXT NOT NULL,
            payload_json TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS event_consumptions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            event_id INTEGER NOT NULL,
            consumer_module TEXT NOT NULL,
            consumed_at TEXT,
            dead_lettered_at TEXT,
            error TEXT NOT NULL DEFAULT '',
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(event_id, consumer_module),
            FOREIGN KEY(event_id) REFERENCES events(id)
        )
        """
    )
    conn.commit()
    record_schema_version(
        conn,
        EVENT_BUS_SCHEMA_NAME,
        EVENT_BUS_SCHEMA_VERSION,
    )
    conn.commit()


def _decode_event_row(row: sqlite3.Row | dict[str, Any]) -> dict[str, Any]:
    payload: dict[str, Any]
    try:
        payload = json.loads(str(row["payload_json"] or "{}"))
    except (json.JSONDecodeError, KeyError, TypeError):
        payload = {}
    if not isinstance(payload, dict):
        payload = {}
    return {
        "event_id": int(row["id"]),
        "event_type": str(row["event_type"] or ""),
        "source_module": str(row["source_module"] or ""),
        "payload": payload,
        "created_at": str(row["created_at"] or ""),
    }


def _now_isoformat() -> str:
    return datetime.now(timezone.utc).isoformat()


__all__ = [
    "EVENT_BUS_SCHEMA_NAME",
    "EVENT_BUS_SCHEMA_VERSION",
    "Event",
    "consume_events",
    "dead_letter",
    "emit_event",
    "mark_consumed",
]
