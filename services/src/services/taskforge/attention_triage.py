"""Deterministic storage for attention triage items."""

from __future__ import annotations

from datetime import datetime
import json
from pathlib import Path
import sqlite3

from services.sqlite_schema import (
    assert_supported_schema_version,
    ensure_schema_versions_table,
    ensure_table_column,
    record_schema_version,
)


ATTENTION_TRIAGE_SCHEMA_NAME = "services.taskforge.attention_triage"
ATTENTION_TRIAGE_SCHEMA_VERSION = 1
TRIAGE_SOURCE_TYPES = ("briefing", "telegram", "manual", "email")
TRIAGE_DECISIONS = ("pending", "promote", "park", "discard")
TRIAGE_SELECT_SQL = """
    id,
    source_type,
    source_ref,
    title,
    snippet,
    signal_strength,
    decision,
    decided_at,
    promoted_task_id,
    created_at,
    metadata_json
"""


def init_attention_triage_tables(db_path: str) -> None:
    """Initialize attention triage tables in the shared fact database."""
    path = Path(db_path).expanduser()
    path.parent.mkdir(parents=True, exist_ok=True)

    with sqlite3.connect(path) as conn:
        ensure_schema_versions_table(conn)
        assert_supported_schema_version(
            conn,
            ATTENTION_TRIAGE_SCHEMA_NAME,
            ATTENTION_TRIAGE_SCHEMA_VERSION,
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS attention_triage_items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                source_type TEXT NOT NULL,
                source_ref TEXT DEFAULT '',
                title TEXT NOT NULL,
                snippet TEXT DEFAULT '',
                signal_strength REAL DEFAULT 0.0,
                decision TEXT NOT NULL DEFAULT 'pending',
                decided_at TEXT DEFAULT '',
                promoted_task_id TEXT DEFAULT '',
                created_at TEXT NOT NULL,
                metadata_json TEXT DEFAULT '{}'
            )
            """
        )
        ensure_table_column(conn, "attention_triage_items", "source_ref", "TEXT DEFAULT ''")
        ensure_table_column(conn, "attention_triage_items", "snippet", "TEXT DEFAULT ''")
        ensure_table_column(conn, "attention_triage_items", "signal_strength", "REAL DEFAULT 0.0")
        ensure_table_column(conn, "attention_triage_items", "decision", "TEXT NOT NULL DEFAULT 'pending'")
        ensure_table_column(conn, "attention_triage_items", "decided_at", "TEXT DEFAULT ''")
        ensure_table_column(conn, "attention_triage_items", "promoted_task_id", "TEXT DEFAULT ''")
        ensure_table_column(conn, "attention_triage_items", "metadata_json", "TEXT DEFAULT '{}'")
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_attention_triage_decision_created
            ON attention_triage_items(decision, created_at DESC, id DESC)
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_attention_triage_source_created
            ON attention_triage_items(source_type, created_at DESC, id DESC)
            """
        )
        record_schema_version(conn, ATTENTION_TRIAGE_SCHEMA_NAME, ATTENTION_TRIAGE_SCHEMA_VERSION)
        conn.commit()


def record_triage_item(
    db_path: str,
    source_type: str,
    title: str,
    snippet: str | None = None,
    source_ref: str | None = None,
    signal_strength: float = 0.0,
    metadata: dict | None = None,
    now: datetime | None = None,
) -> dict:
    """Persist one attention triage item."""
    init_attention_triage_tables(db_path)
    normalized_source_type = _normalize_source_type(source_type)
    normalized_title = str(title or "").strip()
    if not normalized_title:
        raise ValueError("title 不能为空")

    created_at = _normalize_timestamp(now)
    normalized_snippet = str(snippet or "").strip()[:200]
    normalized_source_ref = str(source_ref or "").strip()
    normalized_signal_strength = _normalize_signal_strength(signal_strength)
    normalized_metadata = _normalize_metadata(metadata)

    with _connect(db_path) as conn:
        cursor = conn.execute(
            """
            INSERT INTO attention_triage_items (
                source_type,
                source_ref,
                title,
                snippet,
                signal_strength,
                decision,
                decided_at,
                promoted_task_id,
                created_at,
                metadata_json
            ) VALUES (?, ?, ?, ?, ?, 'pending', '', '', ?, ?)
            """,
            (
                normalized_source_type,
                normalized_source_ref,
                normalized_title,
                normalized_snippet,
                normalized_signal_strength,
                created_at,
                _json_dumps(normalized_metadata),
            ),
        )
        conn.commit()
        item_id = int(cursor.lastrowid)
    return _get_triage_item_or_raise(db_path, item_id)


def get_pending_triage(db_path: str, limit: int = 50) -> list[dict]:
    """Return pending triage items ordered by newest first."""
    return list_triage_items(db_path, decision="pending", limit=limit)


def decide_triage_item(
    db_path: str,
    item_id: int,
    decision: str,
    promoted_task_id: str | None = None,
    now: datetime | None = None,
) -> dict:
    """Apply a triage decision to an existing item."""
    init_attention_triage_tables(db_path)
    normalized_decision = _normalize_decision(decision)
    normalized_item_id = _normalize_item_id(item_id)

    decided_at = _normalize_timestamp(now) if normalized_decision != "pending" else ""
    normalized_promoted_task_id = (
        str(promoted_task_id or "").strip() if normalized_decision == "promote" else ""
    )

    with _connect(db_path) as conn:
        cursor = conn.execute(
            """
            UPDATE attention_triage_items
            SET decision = ?, decided_at = ?, promoted_task_id = ?
            WHERE id = ?
            """,
            (
                normalized_decision,
                decided_at,
                normalized_promoted_task_id,
                normalized_item_id,
            ),
        )
        conn.commit()
    if cursor.rowcount == 0:
        raise ValueError(f"triage item 不存在: {normalized_item_id}")
    return _get_triage_item_or_raise(db_path, normalized_item_id)


def get_triage_stats(db_path: str, since: str | datetime | None = None) -> dict:
    """Return decision counts for attention triage items."""
    init_attention_triage_tables(db_path)
    clauses: list[str] = []
    values: list[object] = []
    normalized_since = _normalize_since(since)
    if normalized_since:
        clauses.append("created_at >= ?")
        values.append(normalized_since)
    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""

    with _connect(db_path) as conn:
        rows = conn.execute(
            f"""
            SELECT decision, COUNT(*) AS count
            FROM attention_triage_items
            {where_sql}
            GROUP BY decision
            """,
            tuple(values),
        ).fetchall()

    stats = {decision_name: 0 for decision_name in TRIAGE_DECISIONS}
    for row in rows:
        stats[row["decision"]] = int(row["count"] or 0)
    stats["total_count"] = sum(stats[decision_name] for decision_name in TRIAGE_DECISIONS)
    return stats


def list_triage_items(
    db_path: str,
    decision: str | None = None,
    source_type: str | None = None,
    limit: int = 100,
) -> list[dict]:
    """List triage items with optional filters."""
    init_attention_triage_tables(db_path)
    clauses: list[str] = []
    values: list[object] = []
    if decision is not None:
        clauses.append("decision = ?")
        values.append(_normalize_decision(decision))
    if source_type is not None:
        clauses.append("source_type = ?")
        values.append(_normalize_source_type(source_type))

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    values.append(max(int(limit or 100), 1))

    with _connect(db_path) as conn:
        rows = conn.execute(
            f"""
            SELECT
                {TRIAGE_SELECT_SQL}
            FROM attention_triage_items
            {where_sql}
            ORDER BY created_at DESC, id DESC
            LIMIT ?
            """,
            tuple(values),
        ).fetchall()
    return [_row_to_triage_item(row) for row in rows]


def _get_triage_item_or_raise(db_path: str, item_id: int) -> dict:
    with _connect(db_path) as conn:
        row = conn.execute(
            f"""
            SELECT
                {TRIAGE_SELECT_SQL}
            FROM attention_triage_items
            WHERE id = ?
            """,
            (_normalize_item_id(item_id),),
        ).fetchone()
    if row is None:
        raise ValueError(f"triage item 不存在: {item_id}")
    return _row_to_triage_item(row)


def _connect(db_path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(Path(db_path).expanduser())
    conn.row_factory = sqlite3.Row
    return conn


def _normalize_item_id(value: int) -> int:
    normalized = int(value)
    if normalized <= 0:
        raise ValueError(f"无效的 triage item id: {value}")
    return normalized


def _normalize_source_type(value: str) -> str:
    normalized = str(value or "").strip().lower()
    if normalized not in TRIAGE_SOURCE_TYPES:
        raise ValueError(f"不支持的 source_type: {value}")
    return normalized


def _normalize_decision(value: str) -> str:
    normalized = str(value or "").strip().lower()
    if normalized not in TRIAGE_DECISIONS:
        raise ValueError(f"不支持的 triage decision: {value}")
    return normalized


def _normalize_signal_strength(value: float | int) -> float:
    normalized = float(value or 0.0)
    if normalized < 0.0 or normalized > 1.0:
        raise ValueError(f"signal_strength 必须在 0.0 到 1.0 之间: {value}")
    return normalized


def _normalize_metadata(metadata: dict | None) -> dict:
    if metadata is None:
        return {}
    if not isinstance(metadata, dict):
        raise ValueError("metadata 必须是 dict")
    return metadata


def _normalize_since(value: str | datetime | None) -> str:
    if value is None:
        return ""
    if isinstance(value, datetime):
        return value.isoformat()
    normalized = str(value).strip()
    if not normalized:
        return ""
    try:
        datetime.fromisoformat(normalized)
    except ValueError as exc:
        raise ValueError(f"无效的 since 时间: {value}") from exc
    return normalized


def _normalize_timestamp(value: datetime | None) -> str:
    return (value or datetime.utcnow()).isoformat()


def _json_dumps(payload: dict) -> str:
    return json.dumps(payload, ensure_ascii=False)


def _json_loads(payload_text: str | None) -> dict:
    if not payload_text:
        return {}
    return json.loads(payload_text)


def _row_to_triage_item(row: sqlite3.Row) -> dict:
    return {
        "id": int(row["id"]),
        "source_type": row["source_type"],
        "source_ref": row["source_ref"],
        "title": row["title"],
        "snippet": row["snippet"],
        "signal_strength": float(row["signal_strength"] or 0.0),
        "decision": row["decision"],
        "decided_at": row["decided_at"],
        "promoted_task_id": row["promoted_task_id"],
        "created_at": row["created_at"],
        "metadata": _json_loads(row["metadata_json"]),
    }
