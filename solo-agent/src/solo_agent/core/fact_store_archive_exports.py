"""Archive export persistence helpers for fact_store."""

import json
from pathlib import Path
import sqlite3

from solo_agent.core.fact_db import connect_fact_db


def record_archive_decisions(db_path: str, run_id: str, decisions: list[dict]) -> None:
    """Persist deterministic archive decisions for one run."""
    if not decisions:
        return
    conn = connect_fact_db(str(Path(db_path).expanduser()))
    conn.executemany(
        """
        INSERT OR REPLACE INTO archive_decisions (
            run_id, article_id, decision, archive_reason, score, ai_category, representative_id
        ) VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        [
            (
                run_id,
                item["article_id"],
                item["decision"],
                item["archive_reason"],
                int(item.get("score", 0) or 0),
                item.get("ai_category", ""),
                item.get("representative_id", "") or "",
            )
            for item in decisions
        ],
    )
    conn.commit()
    conn.close()


def record_archive_exports(db_path: str, run_id: str, exports: list[dict]) -> None:
    """Persist staging export results for one run."""
    if not exports:
        return
    conn = connect_fact_db(str(Path(db_path).expanduser()))
    conn.executemany(
        """
        INSERT OR REPLACE INTO archive_exports (
            run_id, article_id, staging_path, status, payload_json, error_message
        ) VALUES (?, ?, ?, ?, ?, ?)
        """,
        [
            (
                run_id,
                item["article_id"],
                item["staging_path"],
                item["status"],
                json.dumps(item.get("payload", {}), ensure_ascii=False),
                item.get("error_message", ""),
            )
            for item in exports
        ],
    )
    conn.commit()
    conn.close()


def get_failed_archive_exports(db_path: str, run_id: str | None = None) -> list[dict]:
    """Return failed archive exports with preserved payloads for replay."""
    conn = connect_fact_db(str(Path(db_path).expanduser()))
    conn.row_factory = sqlite3.Row
    if run_id:
        rows = conn.execute(
            """
            SELECT run_id, article_id, staging_path, status, payload_json, error_message, created_at
            FROM archive_exports
            WHERE status != 'exported' AND run_id = ?
            ORDER BY created_at ASC
            """,
            (run_id,),
        ).fetchall()
    else:
        rows = conn.execute(
            """
            SELECT run_id, article_id, staging_path, status, payload_json, error_message, created_at
            FROM archive_exports
            WHERE status != 'exported'
            ORDER BY created_at ASC
            """
        ).fetchall()
    conn.close()

    exports: list[dict] = []
    for row in rows:
        item = dict(row)
        payload_json = item.pop("payload_json", "{}")
        try:
            item["payload"] = json.loads(payload_json) if payload_json else {}
        except json.JSONDecodeError:
            item["payload"] = {}
        exports.append(item)
    return exports
