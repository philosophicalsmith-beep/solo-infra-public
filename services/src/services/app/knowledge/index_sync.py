"""Knowledge Index Sync — keeps Machine Retrieval Index consistent with CKR.

Design principle: CKR is the source of truth. Machine Index (FTS + vector)
is a derived, rebuildable layer. Consistency is achieved via dirty flag +
idempotent refresh, NOT cross-backend atomic transactions.

Any CKR mutation that affects retrieval must call mark_index_dirty() after
committing to CKR. The sync functions are idempotent and safe to retry.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
import sqlite3
from datetime import datetime, timezone
from typing import Any

from services.knowledge.index_api import (
    build_knowledge_object_fts_hash,
    chunk_text,
    embed_texts,
    init_vector_store,
    knowledge_object_fts_table_name,
    resolve_embedding_runtime_settings,
    sync_documents_fts_index,
    sync_knowledge_object_fts_index,
)

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Dirty flag management
# ---------------------------------------------------------------------------

_INDEX_DIRTY_TABLE = "knowledge_index_dirty"


def _ensure_dirty_table(conn: sqlite3.Connection) -> None:
    """Verify dirty flag table exists (created by knowledge_base.store.init_db)."""
    # Table DDL lives in knowledge-base/store.py (the declared schema root).
    # This is a no-op check — the table must already exist from init_db().
    pass


# ---------------------------------------------------------------------------
# Vector store health diagnostics
# ---------------------------------------------------------------------------

def check_vector_path_health(runtime_config: dict[str, Any] | None = None) -> dict[str, Any]:
    """Return a structured diagnostic about the vector store path.

    Does NOT open the Chroma store — only checks filesystem presence and
    config completeness.  Safe to call from monitoring or startup hooks.
    """
    config = dict(runtime_config or {})
    chroma_path = str(config.get("vector_store_path", "") or "").strip()
    if not chroma_path:
        return {
            "status": "not_configured",
            "path": "",
            "path_exists": False,
            "detail": "vector_store_path not set in runtime_config",
        }
    path_exists = Path(chroma_path).exists()
    return {
        "status": "ok" if path_exists else "path_not_found",
        "path": chroma_path,
        "path_exists": path_exists,
        "detail": "" if path_exists else f"configured path does not exist: {chroma_path}",
    }


def mark_index_dirty(
    conn: sqlite3.Connection,
    *,
    object_ids: list[str],
    mutation_type: str = "upsert",
    now: datetime | None = None,
) -> int:
    """Mark CKR objects as needing index refresh.

    Call this after any CKR mutation that affects retrieval:
    - process_wave1_knowledge (upsert)
    - apply_ckr_review_decision (promote/reject)
    - delete_knowledge_object (delete)
    - manual object edits
    """
    _ensure_dirty_table(conn)
    effective_now = (now or datetime.now(tz=timezone.utc)).isoformat()
    marked = 0
    normalized_ids: list[str] = []
    timestamp_column = _dirty_timestamp_column(conn)
    for oid in object_ids:
        oid = str(oid or "").strip()
        if not oid:
            continue
        normalized_ids.append(oid)
        conn.execute(
            f"""INSERT OR REPLACE INTO {_INDEX_DIRTY_TABLE}
                (object_id, {timestamp_column}, mutation_type)
                VALUES (?, ?, ?)""",
            (oid, effective_now, mutation_type),
        )
        marked += 1
    _update_index_sync_status(conn, object_ids=normalized_ids, status="pending")
    return marked


def get_dirty_objects(conn: sqlite3.Connection, limit: int = 500) -> list[dict]:
    """Return objects needing index refresh."""
    _ensure_dirty_table(conn)
    timestamp_column = _dirty_timestamp_column(conn)
    rows = conn.execute(
        f"SELECT object_id, {timestamp_column} AS dirty_since, mutation_type FROM {_INDEX_DIRTY_TABLE} LIMIT ?",
        (max(1, limit),),
    ).fetchall()
    return [
        {
            "object_id": r[0] if isinstance(r, (tuple, list)) else r["object_id"],
            "dirty_since": r[1] if isinstance(r, (tuple, list)) else r["dirty_since"],
            "mutation_type": r[2] if isinstance(r, (tuple, list)) else r["mutation_type"],
        }
        for r in rows
    ]


def clear_dirty_flags(conn: sqlite3.Connection, *, object_ids: list[str]) -> int:
    """Clear dirty flags after successful index refresh."""
    _ensure_dirty_table(conn)
    cleared = 0
    for oid in object_ids:
        oid = str(oid or "").strip()
        if not oid:
            continue
        conn.execute(
            f"DELETE FROM {_INDEX_DIRTY_TABLE} WHERE object_id = ?", (oid,)
        )
        cleared += 1
    return cleared


def inspect_index_sync_state(conn: sqlite3.Connection, *, limit: int = 500) -> dict[str, Any]:
    """Inspect pending KO index status rows that no longer have dirty flags."""

    _ensure_dirty_table(conn)
    normalized_limit = max(int(limit or 500), 1)
    pending_rows = _load_pending_without_dirty_rows(conn, limit=normalized_limit)
    matching_ids: list[str] = []
    missing_ids: list[str] = []
    stale_ids: list[str] = []
    for row in pending_rows:
        object_id = str(row["id"] or "").strip()
        expected_hash = build_knowledge_object_fts_hash(row)
        existing_hash = str(row["existing_hash"] or "").strip()
        if not existing_hash:
            missing_ids.append(object_id)
        elif existing_hash == expected_hash:
            matching_ids.append(object_id)
        else:
            stale_ids.append(object_id)
    return {
        "status": "ok",
        "pending_without_dirty_count": len(pending_rows),
        "matching_fts_count": len(matching_ids),
        "missing_fts_count": len(missing_ids),
        "stale_fts_count": len(stale_ids),
        "matching_object_ids": matching_ids,
        "missing_object_ids": missing_ids,
        "stale_object_ids": stale_ids,
    }


def reconcile_index_sync_state(conn: sqlite3.Connection, *, limit: int = 500) -> dict[str, Any]:
    """Mark only pending KOs with matching FTS content as synced."""

    inspection = inspect_index_sync_state(conn, limit=limit)
    matching_ids = list(inspection.get("matching_object_ids") or [])
    _update_index_sync_status(conn, object_ids=matching_ids, status="synced")
    return {
        **inspection,
        "reconciled_count": len(matching_ids),
        "reconciled_object_ids": matching_ids,
    }


# ---------------------------------------------------------------------------
# FTS sync
# ---------------------------------------------------------------------------

def sync_fts_for_objects(conn: sqlite3.Connection) -> int:
    """Sync knowledge_objects to FTS index.

    Delegates to existing sync_knowledge_object_fts_index() which already
    handles insert/update/delete via content_hash comparison.
    """
    return sync_knowledge_object_fts_index(conn)


def sync_vector_for_objects(
    conn: sqlite3.Connection,
    *,
    dirty_items: list[dict[str, Any]],
    runtime_config: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Sync dirty CKR objects to Chroma vector store.

    Returns a report instead of raising so refresh_index() can decide whether
    dirty flags should be cleared.
    """
    config = dict(runtime_config or {})
    chroma_path = str(config.get("vector_store_path", "") or "").strip()
    if not chroma_path:
        return {
            "status": "skipped",
            "reason": "vector_store_path_missing",
            "synced": 0,
            "deleted": 0,
            "errors": [],
        }

    # Guard against creating a brand-new empty Chroma store at the wrong path.
    # Check path before API key so a misconfigured path is surfaced immediately.
    if not Path(chroma_path).exists():
        logger.warning(
            "knowledge_vector_path_not_found path=%s — "
            "index sync skipped to avoid creating a stale empty vector store; "
            "check vector_store_path in runtime config",
            chroma_path,
        )
        return {
            "status": "skipped",
            "reason": "vector_store_path_not_found",
            "synced": 0,
            "deleted": 0,
            "errors": [],
        }

    embedding_settings = resolve_embedding_runtime_settings(config)
    api_key = str(embedding_settings.get("api_key", "") or "").strip()
    if not api_key:
        return {
            "status": "skipped",
            "reason": "embedding_api_key_missing",
            "synced": 0,
            "deleted": 0,
            "errors": [],
        }

    collection = init_vector_store(chroma_path)
    dirty_by_id = {
        str(item.get("object_id", "") or "").strip(): item
        for item in list(dirty_items or [])
        if str(item.get("object_id", "") or "").strip()
    }
    object_ids = list(dirty_by_id)
    if not object_ids:
        return {"status": "ok", "synced": 0, "deleted": 0, "errors": []}

    placeholders = ",".join("?" for _ in object_ids)
    rows = conn.execute(
        f"""
        SELECT id, object_type, title, canonical_text, authority_level,
               confidence, primary_topic, source_refs_json, status
        FROM knowledge_objects
        WHERE id IN ({placeholders})
        """,
        object_ids,
    ).fetchall()
    rows_by_id = {
        str(row["id"] if not isinstance(row, (tuple, list)) else row[0]): row
        for row in rows
    }

    report: dict[str, Any] = {
        "status": "ok",
        "synced": 0,
        "deleted": 0,
        "errors": [],
    }

    for object_id in object_ids:
        mutation_type = str(dirty_by_id.get(object_id, {}).get("mutation_type", "") or "").strip()
        row = rows_by_id.get(object_id)
        try:
            collection.delete(where={"knowledge_id": object_id})
        except Exception:
            logger.debug("Chroma delete by where failed for %s", object_id, exc_info=True)

        if row is None or mutation_type == "delete":
            report["deleted"] += 1
            continue

        title = str(row["title"] if not isinstance(row, (tuple, list)) else row[2] or "").strip()
        canonical_text = str(row["canonical_text"] if not isinstance(row, (tuple, list)) else row[3] or "").strip()
        object_type = str(row["object_type"] if not isinstance(row, (tuple, list)) else row[1] or "").strip()
        authority_level = str(row["authority_level"] if not isinstance(row, (tuple, list)) else row[4] or "").strip()
        primary_topic = str(row["primary_topic"] if not isinstance(row, (tuple, list)) else row[6] or "").strip()
        status = str(row["status"] if not isinstance(row, (tuple, list)) else row[8] or "").strip()
        try:
            source_refs_raw = row["source_refs_json"] if not isinstance(row, (tuple, list)) else row[7]
        except Exception:
            source_refs_raw = "[]"
        try:
            source_refs = json.loads(str(source_refs_raw or "[]"))
        except Exception:
            source_refs = []
        if not isinstance(source_refs, list):
            source_refs = []
        source_ref_count = len(source_refs)
        source_ref_document_ids = ",".join(
            sorted(
                {
                    str(item.get("document_id") or "").strip()
                    for item in source_refs
                    if isinstance(item, dict) and str(item.get("document_id") or "").strip()
                }
            )
        )
        source_refs_compact_json = json.dumps(source_refs, ensure_ascii=False, sort_keys=True)

        body = "\n\n".join(
            part for part in [
                f"{title}\n\n{canonical_text}".strip(),
                f"object_type: {object_type}",
                f"primary_topic: {primary_topic}" if primary_topic else "",
            ]
            if part
        )
        chunks = chunk_text(body, chunk_size=800, overlap=80) or [body]
        embeddings = embed_texts(
            chunks,
            api_key=api_key,
            model=str(embedding_settings.get("model", "") or ""),
            base_url=str(embedding_settings.get("base_url", "") or ""),
            provider=embedding_settings.get("provider"),
        )
        collection.add(
            ids=[f"knowledge::{object_id}::{i}" for i in range(len(chunks))],
            embeddings=embeddings,
            documents=chunks,
            metadatas=[
                {
                    "knowledge_id": object_id,
                    "document_id": "",
                    "title": title,
                    "chunk_index": i,
                    "object_type": object_type,
                    "authority_level": authority_level,
                    "primary_topic": primary_topic,
                    "source_type": "canonical_knowledge",
                    "status": status,
                    "source_ref_count": source_ref_count,
                    "source_ref_document_ids": source_ref_document_ids,
                    "source_refs_json": source_refs_compact_json,
                }
                for i in range(len(chunks))
            ],
        )
        report["synced"] += 1

    return report


# ---------------------------------------------------------------------------
# Full refresh pipeline
# ---------------------------------------------------------------------------

def refresh_index(
    conn: sqlite3.Connection,
    *,
    batch_size: int = 500,
    runtime_config: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Refresh Machine Index for all dirty CKR objects.

    Steps:
    1. Read dirty flags
    2. Sync FTS (idempotent, handles all objects)
    3. Clear dirty flags for successfully synced objects
    4. Return report

    Vector/embedding refresh is a future extension point.
    Currently only FTS is implemented as the primary machine retrieval surface.
    """
    report: dict[str, Any] = {
        "dirty_count": 0,
        "fts_synced": 0,
        "documents_fts_synced": 0,
        "pending_without_dirty_count": 0,
        "index_status_reconciled": 0,
        "vector_synced": 0,
        "vector_deleted": 0,
        "vector_status": "skipped",
        "vector_reason": "",
        "flags_cleared": 0,
        "errors": [],
    }

    try:
        # documents_fts 同步是独立轨道：无论 CKR 是否有 dirty 对象，
        # 只要 documents 表有新增/变更（content_hash 不一致），都需要同步。
        # 否则人类搜索 (FTS) 永远查不到入库的文档。
        try:
            documents_synced = sync_documents_fts_index(conn)
            conn.commit()
            report["documents_fts_synced"] = int(documents_synced)
        except Exception as exc:
            logger.warning("documents_fts sync failed: %s", exc)
            report["errors"].append(f"documents_fts_sync: {exc}")

        dirty = get_dirty_objects(conn, limit=batch_size)
        report["dirty_count"] = len(dirty)

        # FTS sync (idempotent — safe to run even without dirty objects)
        fts_synced = sync_fts_for_objects(conn)
        report["fts_synced"] = fts_synced
        reconcile_report = reconcile_index_sync_state(conn, limit=batch_size)
        report["pending_without_dirty_count"] = int(
            reconcile_report.get("pending_without_dirty_count", 0) or 0
        )
        report["index_status_reconciled"] = int(
            reconcile_report.get("reconciled_count", 0) or 0
        )

        if not dirty:
            conn.commit()
            return report

        vector_report = sync_vector_for_objects(
            conn,
            dirty_items=dirty,
            runtime_config=runtime_config,
        )
        report["vector_status"] = str(vector_report.get("status", "unknown") or "unknown")
        report["vector_reason"] = str(vector_report.get("reason", "") or "")
        report["vector_synced"] = int(vector_report.get("synced", 0) or 0)
        report["vector_deleted"] = int(vector_report.get("deleted", 0) or 0)
        for err in list(vector_report.get("errors", []) or []):
            report["errors"].append(str(err))
        vector_required = bool(str((runtime_config or {}).get("vector_store_path", "") or "").strip())
        vector_unavailable = (
            report["vector_status"] == "error"
            or (
                vector_required
                and report["vector_status"] == "skipped"
                and report["vector_reason"] != "vector_store_path_missing"
            )
        )
        if vector_unavailable:
            if report["vector_status"] == "skipped":
                report["errors"].append(f"vector_sync_skipped:{report['vector_reason']}")
            _update_index_sync_status(
                conn,
                object_ids=[d["object_id"] for d in dirty],
                status="failed",
            )
            conn.commit()
            return report

        # Clear dirty flags
        dirty_ids = [d["object_id"] for d in dirty]
        _update_index_sync_status(conn, object_ids=dirty_ids, status="synced")
        cleared = clear_dirty_flags(conn, object_ids=dirty_ids)
        conn.commit()
        report["flags_cleared"] = cleared

    except Exception as exc:
        logger.error("Index refresh failed: %s", exc)
        report["errors"].append(str(exc))
        try:
            _update_index_sync_status(
                conn,
                object_ids=[d["object_id"] for d in locals().get("dirty", [])],
                status="failed",
            )
            conn.commit()
        except Exception:
            logger.debug("failed to persist index_sync_status failure state", exc_info=True)

    return report


def _update_index_sync_status(
    conn: sqlite3.Connection,
    *,
    object_ids: list[str],
    status: str,
) -> None:
    normalized_ids = [str(object_id or "").strip() for object_id in list(object_ids or []) if str(object_id or "").strip()]
    if not normalized_ids:
        return
    placeholders = ",".join("?" for _ in normalized_ids)
    try:
        conn.execute(
            f"""
            UPDATE knowledge_objects
            SET index_sync_status = ?
            WHERE id IN ({placeholders})
            """,
            [str(status or "").strip() or "pending", *normalized_ids],
        )
    except sqlite3.OperationalError:
        logger.debug("knowledge_objects.index_sync_status is unavailable", exc_info=True)


def _load_pending_without_dirty_rows(conn: sqlite3.Connection, *, limit: int) -> list[sqlite3.Row]:
    if not _has_table(conn, "knowledge_objects"):
        return []
    fts_table = knowledge_object_fts_table_name()
    has_fts = _has_table(conn, fts_table)
    fts_join = (
        f"""
        LEFT JOIN {fts_table} AS f
          ON f.knowledge_id = k.id
        """
        if has_fts
        else ""
    )
    existing_hash_expr = "COALESCE(f.content_hash, '')" if has_fts else "''"
    needs_row_factory = conn.row_factory is None
    if needs_row_factory:
        conn.row_factory = sqlite3.Row
    try:
        return list(
            conn.execute(
                f"""
                SELECT
                    k.id,
                    k.object_type,
                    k.title,
                    k.canonical_text,
                    k.authority_level,
                    k.primary_topic,
                    k.facets_json,
                    k.source_refs_json,
                    k.status,
                    k.updated_at,
                    {existing_hash_expr} AS existing_hash
                FROM knowledge_objects AS k
                LEFT JOIN {_INDEX_DIRTY_TABLE} AS d
                  ON d.object_id = k.id
                {fts_join}
                WHERE COALESCE(k.index_sync_status, '') = 'pending'
                  AND d.object_id IS NULL
                ORDER BY k.updated_at ASC
                LIMIT ?
                """,
                (max(int(limit or 500), 1),),
            ).fetchall()
        )
    except sqlite3.OperationalError:
        logger.debug("index sync state inspection unavailable", exc_info=True)
        return []
    finally:
        if needs_row_factory:
            conn.row_factory = None


def _has_table(conn: sqlite3.Connection, table_name: str) -> bool:
    try:
        row = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name=?",
            (str(table_name or "").strip(),),
        ).fetchone()
    except sqlite3.OperationalError:
        return False
    return row is not None


def _dirty_timestamp_column(conn: sqlite3.Connection) -> str:
    try:
        rows = conn.execute(f"PRAGMA table_info({_INDEX_DIRTY_TABLE})").fetchall()
    except sqlite3.OperationalError:
        return "dirty_since"
    columns = {
        str(row["name"] if isinstance(row, sqlite3.Row) else row[1])
        for row in rows
    }
    if "dirty_since" in columns:
        return "dirty_since"
    if "changed_at" in columns:
        return "changed_at"
    return "dirty_since"
