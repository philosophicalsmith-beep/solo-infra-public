"""知识库存储：view registry 领域逻辑。"""

import json
import sqlite3
import uuid
from datetime import datetime

from knowledge_base.store_common import _view_registry_row_to_dict

def upsert_registered_view(
    conn: sqlite3.Connection,
    *,
    view_type: str,
    generation_params: dict | None,
    depends_on: list[str] | None,
    dependency_state: dict | None,
    output_path: str,
    allow_auto_refresh: bool = True,
    view_id: str | None = None,
    last_compiled_at: str = "",
) -> dict:
    normalized_view_id = str(view_id or uuid.uuid4())
    created_at = datetime.now().astimezone().isoformat()
    conn.execute(
        """
        INSERT INTO knowledge_view_registry (
            view_id, view_type, generation_params_json, depends_on_json, dependency_state_json,
            output_path, allow_auto_refresh, last_compiled_at, created_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(view_id) DO UPDATE SET
            view_type = excluded.view_type,
            generation_params_json = excluded.generation_params_json,
            depends_on_json = excluded.depends_on_json,
            dependency_state_json = CASE
                WHEN excluded.dependency_state_json != '' THEN excluded.dependency_state_json
                ELSE knowledge_view_registry.dependency_state_json
            END,
            output_path = excluded.output_path,
            allow_auto_refresh = excluded.allow_auto_refresh,
            last_compiled_at = CASE
                WHEN excluded.last_compiled_at != '' THEN excluded.last_compiled_at
                ELSE knowledge_view_registry.last_compiled_at
            END
        """,
        (
            normalized_view_id,
            str(view_type or "").strip(),
            json.dumps(dict(generation_params or {}), ensure_ascii=False, sort_keys=True),
            json.dumps([str(item).strip() for item in list(depends_on or []) if str(item).strip()], ensure_ascii=False),
            json.dumps(dict(dependency_state or {}), ensure_ascii=False, sort_keys=True) if dependency_state is not None else "",
            str(output_path or "").strip(),
            1 if allow_auto_refresh else 0,
            str(last_compiled_at or "").strip(),
            created_at,
        ),
    )
    conn.commit()
    return get_registered_view(conn, normalized_view_id) or {"view_id": normalized_view_id}

def get_registered_view(conn: sqlite3.Connection, view_id: str) -> dict | None:
    row = conn.execute(
        "SELECT * FROM knowledge_view_registry WHERE view_id = ?",
        (str(view_id or "").strip(),),
    ).fetchone()
    if row is None:
        return None
    return _view_registry_row_to_dict(row)

def list_registered_views(
    conn: sqlite3.Connection,
    *,
    view_type: str | None = None,
    limit: int = 50,
) -> list[dict]:
    query = "SELECT * FROM knowledge_view_registry"
    params: list[object] = []
    if str(view_type or "").strip():
        query += " WHERE view_type = ?"
        params.append(str(view_type).strip())
    query += " ORDER BY created_at DESC"
    if limit is None or str(limit).strip() == "":
        normalized_limit = 50
    else:
        normalized_limit = int(limit)
    if normalized_limit > 0:
        query += " LIMIT ?"
        params.append(normalized_limit)
    rows = conn.execute(query, params).fetchall()
    return [_view_registry_row_to_dict(row) for row in rows]

def update_registered_view_state(
    conn: sqlite3.Connection,
    *,
    view_id: str,
    depends_on: list[str] | None = None,
    dependency_state: dict | None = None,
    last_compiled_at: str | None = None,
) -> dict | None:
    assignments: list[str] = []
    params: list[object] = []
    if depends_on is not None:
        assignments.append("depends_on_json = ?")
        params.append(
            json.dumps(
                [str(item).strip() for item in list(depends_on or []) if str(item).strip()],
                ensure_ascii=False,
            )
        )
    if dependency_state is not None:
        assignments.append("dependency_state_json = ?")
        params.append(json.dumps(dict(dependency_state or {}), ensure_ascii=False, sort_keys=True))
    if last_compiled_at is not None:
        assignments.append("last_compiled_at = ?")
        params.append(str(last_compiled_at or "").strip())
    if not assignments:
        return get_registered_view(conn, view_id)
    params.append(str(view_id or "").strip())
    conn.execute(
        f"UPDATE knowledge_view_registry SET {', '.join(assignments)} WHERE view_id = ?",
        params,
    )
    conn.commit()
    return get_registered_view(conn, view_id)

__all__ = ['upsert_registered_view', 'get_registered_view', 'list_registered_views', 'update_registered_view_state']
