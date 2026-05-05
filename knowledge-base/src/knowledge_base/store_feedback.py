"""知识库存储：feedback 领域逻辑。"""

import sqlite3
import uuid
from datetime import datetime

from knowledge_base.store_ckr import get_knowledge_object

def record_knowledge_feedback(
    conn: sqlite3.Connection,
    *,
    knowledge_id: str,
    feedback_type: str,
    feedback_text: str,
    created_by: str,
    source_run_id: str | None = None,
    now: datetime | None = None,
) -> str:
    if get_knowledge_object(conn, knowledge_id) is None:
        raise ValueError(f"knowledge object not found: {knowledge_id}")
    feedback_id = str(uuid.uuid4())
    created_at = (now or datetime.now().astimezone()).replace(microsecond=0).isoformat()
    conn.execute(
        """
        INSERT INTO knowledge_feedback (
            id,
            knowledge_id,
            feedback_type,
            feedback_text,
            source_run_id,
            created_by,
            created_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (
            feedback_id,
            knowledge_id,
            str(feedback_type or "").strip(),
            str(feedback_text or "").strip(),
            str(source_run_id or "").strip(),
            str(created_by or "").strip(),
            created_at,
        ),
    )
    conn.commit()
    return feedback_id

def list_knowledge_feedback(
    conn: sqlite3.Connection,
    *,
    knowledge_id: str,
    limit: int = 20,
    source_run_id: str = "",
) -> list[dict]:
    table_row = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name='knowledge_feedback'"
    ).fetchone()
    if table_row is None:
        return []
    if source_run_id:
        rows = conn.execute(
            """
            SELECT *
            FROM knowledge_feedback
            WHERE source_run_id = ?
            ORDER BY created_at DESC
            LIMIT ?
            """,
            (source_run_id, max(int(limit or 20), 1)),
        ).fetchall()
    else:
        rows = conn.execute(
            """
            SELECT *
            FROM knowledge_feedback
            WHERE knowledge_id = ?
            ORDER BY created_at DESC
            LIMIT ?
            """,
            (knowledge_id, max(int(limit or 20), 1)),
        ).fetchall()
    return [dict(row) for row in rows]

__all__ = ['record_knowledge_feedback', 'list_knowledge_feedback']
