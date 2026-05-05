from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
import sqlite3

from services.app.knowledge.wiki_compile import (
    compile_event_dossier,
    compile_period_index,
    compile_topic_chronicle,
    compile_topic_wiki,
)
from services.knowledge.store_api import (
    get_registered_view,
    init_db,
    list_registered_views,
    update_registered_view_state,
)


SUPPORTED_VIEW_TYPES = frozenset({"event_dossier", "topic_chronicle", "period_index", "topic_wiki", "filtered_period_view"})
SYSTEM_BEGIN = "<!-- BEGIN SYSTEM GENERATED -->"
SYSTEM_END = "<!-- END SYSTEM GENERATED -->"
USER_BEGIN = "<!-- BEGIN USER NOTES -->"
USER_END = "<!-- END USER NOTES -->"


def compile_registered_view(
    *,
    db_path: str,
    view_id: str,
    runtime_config: dict | None = None,
    llm_runner=None,
) -> dict:
    conn = init_db(db_path)
    try:
        view = get_registered_view(conn, view_id)
        if view is None:
            return {"status": "missing", "view_id": str(view_id or "").strip()}
        compiled = _compile_view(db_path=db_path, view=view, runtime_config=runtime_config, llm_runner=llm_runner)
        if compiled.get("status") != "ok":
            return dict(compiled, view_id=view["view_id"], view_type=view["view_type"])
        output_path = Path(str(view["output_path"] or "").strip()).expanduser()
        output_path.parent.mkdir(parents=True, exist_ok=True)
        existing_text = output_path.read_text(encoding="utf-8") if output_path.exists() else ""
        output_path.write_text(
            _render_managed_view(
                existing_text=existing_text,
                generated_text=str(compiled["content"] or ""),
            ),
            encoding="utf-8",
        )
        depends_on = sorted(
            {
                str(item).strip()
                for item in list(compiled.get("dependency_ids") or _resolve_dependency_ids(conn, view=view))
                if str(item).strip()
            }
        )
        dependency_state = _resolve_dependency_state(conn, dependency_ids=depends_on)
        compiled_at = datetime.now(UTC).isoformat()
        update_registered_view_state(
            conn,
            view_id=view["view_id"],
            depends_on=depends_on,
            dependency_state=dependency_state,
            last_compiled_at=compiled_at,
        )
        return {
            "status": "ok",
            "view_id": view["view_id"],
            "view_type": view["view_type"],
            "title": compiled.get("title", ""),
            "slug": compiled.get("slug", ""),
            "output_path": str(output_path),
            "depends_on": depends_on,
            "dependency_state": dependency_state,
            "object_count": compiled.get("object_count", 0),
            "last_compiled_at": compiled_at,
        }
    finally:
        conn.close()


def refresh_stale_views(
    *,
    db_path: str,
    limit: int = 50,
    runtime_config: dict | None = None,
    llm_runner=None,
) -> dict:
    conn = init_db(db_path)
    try:
        candidates = list_registered_views(conn, limit=limit)
        refreshed: list[str] = []
        skipped: list[str] = []
        for view in candidates:
            if not view.get("allow_auto_refresh", True):
                skipped.append(str(view["view_id"]))
                continue
            if not _view_is_stale(conn, view=view):
                skipped.append(str(view["view_id"]))
                continue
            result = compile_registered_view(
                db_path=db_path,
                view_id=str(view["view_id"]),
                runtime_config=runtime_config,
                llm_runner=llm_runner,
            )
            if result.get("status") == "ok":
                refreshed.append(str(view["view_id"]))
            else:
                skipped.append(str(view["view_id"]))
        return {
            "status": "ok",
            "scanned": len(candidates),
            "refreshed": len(refreshed),
            "refreshed_view_ids": refreshed,
            "skipped": len(skipped),
            "skipped_view_ids": skipped,
        }
    finally:
        conn.close()


def _compile_view(*, db_path: str, view: dict, runtime_config: dict | None = None, llm_runner=None) -> dict:
    view_type = str(view.get("view_type", "") or "").strip()
    params = dict(view.get("generation_params") or {})
    if view_type not in SUPPORTED_VIEW_TYPES:
        raise ValueError(f"unsupported view_type: {view_type}")
    if view_type == "event_dossier":
        return compile_event_dossier(
            db_path=db_path,
            knowledge_id=str(params.get("knowledge_id", "") or "").strip(),
            runtime_config=runtime_config,
            llm_runner=llm_runner,
        )
    if view_type == "topic_chronicle":
        return compile_topic_chronicle(
            db_path=db_path,
            topic_key=str(params.get("topic", "") or "").strip(),
            runtime_config=runtime_config,
            llm_runner=llm_runner,
        )
    if view_type == "topic_wiki":
        return compile_topic_wiki(
            db_path=db_path,
            topic_key=str(params.get("topic", "") or "").strip(),
            min_authority=str(params.get("min_authority", "") or "").strip() or None,
        )
    if view_type == "filtered_period_view":
        return compile_period_index(
            db_path=db_path,
            period=str(params.get("period", "weekly") or "weekly").strip(),
            year=params.get("year"),
            week=params.get("week"),
            month=params.get("month"),
            topic_key=str(params.get("topic", "") or "").strip() or None,
            min_authority=str(params.get("min_authority", "") or "").strip() or None,
            runtime_config=runtime_config,
            llm_runner=llm_runner,
        )
    return compile_period_index(
        db_path=db_path,
        period=str(params.get("period", "weekly") or "weekly").strip(),
        year=params.get("year"),
        week=params.get("week"),
        month=params.get("month"),
        runtime_config=runtime_config,
        llm_runner=llm_runner,
    )


def _view_is_stale(conn: sqlite3.Connection, *, view: dict) -> bool:
    last_compiled_at = str(view.get("last_compiled_at", "") or "").strip()
    current_ids = _resolve_dependency_ids(conn, view=view)
    stored_ids = [str(item).strip() for item in list(view.get("depends_on") or []) if str(item).strip()]
    current_state = _resolve_dependency_state(conn, dependency_ids=current_ids)
    stored_state = dict(view.get("dependency_state") or {})
    if not last_compiled_at:
        return True
    if current_ids != stored_ids:
        return True
    return current_state != stored_state


def _resolve_dependency_ids(conn: sqlite3.Connection, *, view: dict) -> list[str]:
    view_type = str(view.get("view_type", "") or "").strip()
    params = dict(view.get("generation_params") or {})
    if view_type == "event_dossier":
        knowledge_id = str(params.get("knowledge_id", "") or "").strip()
        if not knowledge_id:
            return []
        rows = conn.execute(
            """
            SELECT DISTINCT id
            FROM (
                SELECT k.id
                FROM knowledge_objects AS k
                WHERE k.id = ?
                UNION
                SELECT k.id
                FROM knowledge_relations AS r
                JOIN knowledge_objects AS k
                  ON k.id = r.object_id
                WHERE r.subject_id = ?
                UNION
                SELECT k.id
                FROM knowledge_relations AS r
                JOIN knowledge_objects AS k
                  ON k.id = r.subject_id
                WHERE r.object_id = ?
            )
            ORDER BY id
            """,
            (knowledge_id, knowledge_id, knowledge_id),
        ).fetchall()
        return [str(row["id"]) for row in rows]
    if view_type == "topic_chronicle":
        return _resolve_topic_dependency_ids(conn, topic=str(params.get("topic", "") or "").strip())
    if view_type == "topic_wiki":
        return _resolve_topic_dependency_ids(
            conn,
            topic=str(params.get("topic", "") or "").strip(),
            allowed_object_types=("topic", "event", "claim", "procedure"),
            min_authority=str(params.get("min_authority", "") or "").strip(),
        )
    if view_type in {"period_index", "filtered_period_view"}:
        return _resolve_period_dependency_ids(
            conn,
            period=str(params.get("period", "weekly") or "weekly").strip().lower(),
            year=params.get("year"),
            week=params.get("week"),
            month=params.get("month"),
            topic=str(params.get("topic", "") or "").strip(),
            min_authority=str(params.get("min_authority", "") or "").strip(),
        )
    return []


def _resolve_topic_dependency_ids(
    conn: sqlite3.Connection,
    *,
    topic: str,
    allowed_object_types: tuple[str, ...] | None = None,
    min_authority: str = "",
) -> list[str]:
    normalized_topic = str(topic or "").strip()
    if not normalized_topic:
        return []
    query = """
        SELECT id, authority_level
        FROM knowledge_objects
        WHERE primary_topic = ?
          AND status != 'rejected'
    """
    params: list[object] = [normalized_topic]
    if allowed_object_types:
        query += f" AND object_type IN ({','.join('?' for _ in allowed_object_types)})"
        params.extend(allowed_object_types)
    query += " ORDER BY id"
    rows = conn.execute(query, params).fetchall()
    return [
        str(row["id"])
        for row in rows
        if _authority_rank(str(row["authority_level"] or "").strip()) >= _authority_rank(str(min_authority or "").strip())
    ]


def _resolve_period_dependency_ids(
    conn: sqlite3.Connection,
    *,
    period: str,
    year: int | None,
    week: int | None,
    month: int | None,
    topic: str = "",
    min_authority: str = "",
) -> list[str]:
    current = datetime.now(UTC)
    effective_year = int(year or (current.isocalendar().year if period == "weekly" else current.year))
    effective_week = int(week or current.isocalendar().week) if period == "weekly" else None
    effective_month = int(month or current.month) if period == "monthly" else None
    normalized_topic = str(topic or "").strip()
    normalized_min_authority = str(min_authority or "").strip()
    rows = conn.execute(
        """
        SELECT id, updated_at, primary_topic, authority_level
        FROM knowledge_objects
        WHERE status != 'rejected'
        ORDER BY id
        """
    ).fetchall()
    matched: list[str] = []
    for row in rows:
        if normalized_topic and str(row["primary_topic"] or "").strip() != normalized_topic:
            continue
        if _authority_rank(str(row["authority_level"] or "").strip()) < _authority_rank(normalized_min_authority):
            continue
        updated_at = datetime.fromisoformat(str(row["updated_at"]).replace("Z", "+00:00"))
        if period == "weekly":
            iso = updated_at.isocalendar()
            if iso.year == effective_year and iso.week == int(effective_week):
                matched.append(str(row["id"]))
        elif period == "monthly":
            if updated_at.year == effective_year and updated_at.month == int(effective_month):
                matched.append(str(row["id"]))
        elif updated_at.year == effective_year:
            matched.append(str(row["id"]))
    return matched


def _resolve_dependency_state(conn: sqlite3.Connection, *, dependency_ids: list[str]) -> dict:
    normalized_ids = [str(item).strip() for item in list(dependency_ids or []) if str(item).strip()]
    if not normalized_ids:
        return {
            "object_count": 0,
            "feedback_count": 0,
            "latest_object_updated_at": "",
            "latest_feedback_created_at": "",
        }
    placeholders = ",".join("?" for _ in normalized_ids)
    object_row = conn.execute(
        f"""
        SELECT COUNT(*) AS object_count, MAX(updated_at) AS latest_object_updated_at
        FROM knowledge_objects
        WHERE id IN ({placeholders})
        """,
        normalized_ids,
    ).fetchone()
    feedback_row = conn.execute(
        f"""
        SELECT COUNT(*) AS feedback_count, MAX(created_at) AS latest_feedback_created_at
        FROM knowledge_feedback
        WHERE knowledge_id IN ({placeholders})
        """,
        normalized_ids,
    ).fetchone()
    return {
        "object_count": int((object_row["object_count"] if object_row is not None else 0) or 0),
        "feedback_count": int((feedback_row["feedback_count"] if feedback_row is not None else 0) or 0),
        "latest_object_updated_at": str((object_row["latest_object_updated_at"] if object_row is not None else "") or "").strip(),
        "latest_feedback_created_at": str((feedback_row["latest_feedback_created_at"] if feedback_row is not None else "") or "").strip(),
    }


def _authority_rank(authority_level: str) -> int:
    return {
        "formal": 3,
        "promoted": 3,
        "compiled": 2,
        "raw": 1,
        "": 0,
    }.get(str(authority_level or "").strip(), 0)


def _render_managed_view(*, existing_text: str, generated_text: str) -> str:
    user_notes = _extract_user_notes(existing_text)
    generated_block = str(generated_text or "").strip()
    note_block = str(user_notes or "").strip()
    lines = [
        SYSTEM_BEGIN,
        generated_block,
        SYSTEM_END,
        "",
        USER_BEGIN,
    ]
    if note_block:
        lines.extend([note_block, USER_END])
    else:
        lines.extend(["", USER_END])
    return "\n".join(lines).strip() + "\n"


def _extract_user_notes(existing_text: str) -> str:
    text = str(existing_text or "")
    stripped = text.strip()
    if not stripped:
        return ""
    working = text
    if SYSTEM_BEGIN in working and SYSTEM_END in working:
        start = working.index(SYSTEM_BEGIN)
        end = working.index(SYSTEM_END, start) + len(SYSTEM_END)
        working = f"{working[:start]}\n{working[end:]}"
    working = working.replace(USER_BEGIN, "").replace(USER_END, "")
    return working.strip()
