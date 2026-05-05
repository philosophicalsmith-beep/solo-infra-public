"""Read-first adapter for CKR feedback lane."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
import sqlite3

from services.knowledge.runtime import open_existing_knowledge_db
from services.knowledge.store_api import list_knowledge_feedback, record_knowledge_feedback
from services.sqlite_runtime import connect_sqlite


def record_feedback(
    db_path: str,
    *,
    knowledge_id: str,
    feedback_type: str,
    feedback_text: str,
    created_by: str,
    source_run_id: str | None = None,
    now: datetime | None = None,
) -> dict:
    current = (now or datetime.now().astimezone()).replace(microsecond=0)
    normalized_db_path = str(Path(str(db_path or "")).expanduser())
    if not normalized_db_path or not Path(normalized_db_path).exists():
        return {
            "status": "unavailable",
            "recorded_at": current.isoformat(),
            "reason": "knowledge_base_not_initialized",
            "feedback": {},
        }

    with _open_write_db(normalized_db_path) as conn:
        feedback_id = record_knowledge_feedback(
            conn,
            knowledge_id=knowledge_id,
            feedback_type=feedback_type,
            feedback_text=feedback_text,
            created_by=created_by,
            source_run_id=source_run_id,
            now=current,
        )
        feedback = list_knowledge_feedback(conn, knowledge_id=knowledge_id, limit=1)[0]

    return {
        "status": "ok",
        "recorded_at": current.isoformat(),
        "feedback_id": feedback_id,
        "feedback": feedback,
    }


def list_feedback(
    db_path: str,
    *,
    knowledge_id: str,
    limit: int = 20,
    request_id: str = "",
    now: datetime | None = None,
) -> dict:
    current = (now or datetime.now().astimezone()).replace(microsecond=0)
    normalized_db_path = str(Path(str(db_path or "")).expanduser())
    if not normalized_db_path or not Path(normalized_db_path).exists():
        return {
            "status": "unavailable",
            "generated_at": current.isoformat(),
            "reason": "knowledge_base_not_initialized",
            "summary": {"feedback_count": 0},
            "items": [],
        }

    with _open_db(normalized_db_path) as conn:
        items = list_knowledge_feedback(
            conn,
            knowledge_id=knowledge_id,
            limit=max(int(limit or 20), 1),
            source_run_id=str(request_id or "").strip(),
        )

    return {
        "status": "ok",
        "generated_at": current.isoformat(),
        "summary": {"feedback_count": len(items)},
        "items": items,
    }


def _open_db(db_path: str) -> sqlite3.Connection:
    return open_existing_knowledge_db(db_path)


def _open_write_db(db_path: str) -> sqlite3.Connection:
    return connect_sqlite(db_path, row_factory=True, wal=True)
