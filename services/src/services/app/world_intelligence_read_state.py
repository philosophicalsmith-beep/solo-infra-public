"""Read-state write lane and frontdoor state projection for world intelligence."""

from __future__ import annotations


from services.app.world_intelligence_config import (
    ATTENTION_STATE_FRESH,
    ATTENTION_STATE_SETTLED,
    ATTENTION_STATE_UPDATED,
    READ_STATE_READ,
    READ_STATE_UNREAD,
)
from services.app.world_intelligence_models import format_dt
from services.app.world_intelligence_ingest import connect_world_intelligence_db, init_world_intelligence_tables


def mark_event_read(db_path: str, *, event_id: str, read_at: str = "") -> dict:
    init_world_intelligence_tables(db_path)
    timestamp = read_at or format_dt()
    with connect_world_intelligence_db(db_path) as conn:
        cursor = conn.execute(
            """
            UPDATE world_intel_events
            SET
                read_state = ?,
                attention_state = ?,
                last_read_at = ?,
                read_version = COALESCE(read_version, 0) + 1
            WHERE event_id = ?
            """,
            (
                READ_STATE_READ,
                ATTENTION_STATE_SETTLED,
                timestamp,
                event_id,
            ),
        )
        conn.commit()
    if int(cursor.rowcount or 0) <= 0:
        return {"status": "not_found", "event_id": event_id, "read_at": timestamp}
    return {"status": "ok", "event_id": event_id, "read_at": timestamp}


def mark_event_unread(db_path: str, *, event_id: str) -> dict:
    init_world_intelligence_tables(db_path)
    with connect_world_intelligence_db(db_path) as conn:
        cursor = conn.execute(
            """
            UPDATE world_intel_events
            SET read_state = ?, attention_state = ?, last_read_at = '', read_version = COALESCE(read_version, 0) + 1
            WHERE event_id = ?
            """,
            (READ_STATE_UNREAD, ATTENTION_STATE_FRESH, event_id),
        )
        conn.commit()
    if int(cursor.rowcount or 0) <= 0:
        return {"status": "not_found", "event_id": event_id}
    return {"status": "ok", "event_id": event_id}


def project_frontdoor_state(event: dict) -> str:
    read_state = str(event.get("read_state") or READ_STATE_UNREAD)
    attention_state = str(event.get("attention_state") or ATTENTION_STATE_FRESH)
    if read_state != READ_STATE_READ:
        return "未读"
    if attention_state == ATTENTION_STATE_UPDATED:
        return "增量"
    return "已读"
