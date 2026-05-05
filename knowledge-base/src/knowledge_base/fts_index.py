"""SQLite FTS5 全文检索支持。"""

import hashlib
import json
import re
import sqlite3
import time
from typing import TYPE_CHECKING

from services.sqlite_schema import (
    assert_supported_schema_version,
    ensure_schema_versions_table,
    record_schema_version,
)
from services.sqlite_runtime import connect_sqlite

if TYPE_CHECKING:
    from knowledge_base.retriever import SearchDiagnostics


FTS_TABLE_NAME = "documents_fts"
KNOWLEDGE_OBJECT_FTS_TABLE_NAME = "knowledge_objects_fts"
FTS_SCHEMA_NAME = "knowledge_base_fts"
FTS_SCHEMA_VERSION = 1
TOKEN_PATTERN = re.compile(r"\w+", re.UNICODE)

# trigram tokenizer needs at least 3 characters per token; shorter Chinese
# tokens (e.g. "苹果", "发布") fall back to LIKE %term% scans bounded by LIMIT.
_TRIGRAM_MIN_LEN = 3
_LIKE_FALLBACK_HARD_CAP = 200
# LIKE fallback safety: max number of LIKE tokens per query
_LIKE_MAX_TOKENS = 6
# LIKE fallback safety: max length of a single LIKE token
_LIKE_MAX_TOKEN_LENGTH = 20
# LIKE fallback safety: slow query threshold in seconds
_LIKE_SLOW_THRESHOLD_SEC = 2.0
# LIKE wildcard escape: TOKEN_PATTERN accepts `_`, but in SQL LIKE `_` matches
# any single character. We escape `\`, `%`, `_` and pair every LIKE with
# `ESCAPE '\'` so user-supplied tokens stay literal.
_LIKE_ESCAPE_CHAR = "\\"


def _escape_like_token(token: str) -> str:
    """Escape SQL LIKE metacharacters so the token is matched literally."""
    return (
        token.replace(_LIKE_ESCAPE_CHAR, _LIKE_ESCAPE_CHAR + _LIKE_ESCAPE_CHAR)
        .replace("%", _LIKE_ESCAPE_CHAR + "%")
        .replace("_", _LIKE_ESCAPE_CHAR + "_")
    )


def ensure_fts_index(db_path: str) -> None:
    """确保 FTS5 虚拟表存在。"""
    with connect_sqlite(db_path, wal=True, busy_timeout_ms=5000) as conn:
        _ensure_fts_index(conn)
        conn.commit()


def fts_search(db_path: str, query: str, limit: int = 20, *, diagnostics: "SearchDiagnostics | None" = None) -> list[dict]:
    """执行 FTS5 查询，并返回按 BM25 排序的结果。

    短中文 query（含 <3 字符 token）走 LIKE %tok% 兜底，与 readonly 路径保持一致，
    避免 retriever / RAG 路径在 trigram 漏词时返回空。
    """
    info = _classify_query(query)
    if info["mode"] == "empty":
        return []

    with connect_sqlite(db_path, row_factory=True, wal=True, busy_timeout_ms=5000) as conn:
        if info["mode"] == "like":
            if not _has_table(conn, "documents"):
                if diagnostics is not None:
                    diagnostics.fts_status = "error"
                    diagnostics.fts_error = "documents table not found"
                return []
            return _like_search_documents(conn, info["tokens"], limit, diagnostics=diagnostics)

        try:
            sync_documents_fts_index(conn)
        except Exception as exc:
            if diagnostics is not None:
                diagnostics.fts_status = "error"
                diagnostics.fts_error = _sanitize_fts_error(str(exc))
                return []
            # 不传 diagnostics 时让异常上抛，保持旧行为
            raise

        normalized_query = " OR ".join(f'"{tok}"' for tok in info["tokens"])
        try:
            rows = conn.execute(
                f"""
                SELECT
                    d.id AS document_id,
                    d.title AS title,
                    d.source_type AS source_type,
                    d.created_at AS created_at,
                    bm25({FTS_TABLE_NAME}) AS bm25_rank
                FROM {FTS_TABLE_NAME}
                JOIN documents AS d
                  ON d.id = {FTS_TABLE_NAME}.document_id
                WHERE {FTS_TABLE_NAME} MATCH ?
                ORDER BY bm25_rank ASC, d.created_at DESC
                LIMIT ?
                """,
                (normalized_query, max(1, int(limit))),
            ).fetchall()
        except sqlite3.OperationalError as exc:
            if diagnostics is not None:
                diagnostics.fts_status = "error"
                diagnostics.fts_error = _sanitize_fts_error(str(exc))
                return []
            # 不传 diagnostics 时让异常上抛，保持旧行为
            raise

    if diagnostics is not None and diagnostics.fts_status == "unknown":
        diagnostics.fts_status = "ok"

    return [
        {
            "document_id": row["document_id"],
            "title": row["title"],
            "source_type": row["source_type"],
            "created_at": row["created_at"],
            "score": round(float(-row["bm25_rank"]), 4),
        }
        for row in rows
    ]


def sync_fts_index(db_path: str) -> int:
    """同步 documents 表到 FTS 虚拟表，返回本次同步数量（按 db_path 打开连接的版本）。"""
    with connect_sqlite(db_path, row_factory=True, wal=True, busy_timeout_ms=5000) as conn:
        synced = sync_documents_fts_index(conn)
        conn.commit()
        return synced


def sync_documents_fts_index(conn: sqlite3.Connection) -> int:
    """同步 documents 表到 FTS 虚拟表（接受现有连接的版本），返回本次同步数量。

    与 ``sync_fts_index(db_path)`` 等价，但允许调用方在已有事务中复用连接，
    避免 indexer 同时持有两个连接造成 WAL/锁竞争。调用方负责 ``commit()``。
    """
    _ensure_fts_index(conn)

    if not _has_table(conn, "documents"):
        return 0

    _ensure_sha256_body(conn)
    has_documents_body = _has_table(conn, "documents_body")
    body_expr = "COALESCE(db.body, '')" if has_documents_body else "''"
    body_join = (
        """
            LEFT JOIN documents_body AS db
              ON db.document_id = d.id
        """
        if has_documents_body
        else ""
    )

    needs_row_factory = conn.row_factory is None
    if needs_row_factory:
        conn.row_factory = sqlite3.Row
    try:
        stale_rows = conn.execute(
            f"""
            SELECT f.document_id
            FROM {FTS_TABLE_NAME} AS f
            LEFT JOIN documents AS d
              ON d.id = f.document_id
            WHERE d.id IS NULL
            """
        ).fetchall()
        for row in stale_rows:
            conn.execute(
                f"DELETE FROM {FTS_TABLE_NAME} WHERE document_id = ?",
                (row["document_id"],),
            )

        changed_rows = conn.execute(
            f"""
            SELECT
                d.id,
                d.title,
                d.source_type,
                d.tags,
                d.metadata_json,
                (d.content_hash || '|' || sha256_body({body_expr})) AS content_hash,
                {body_expr} AS body_text
            FROM documents AS d
            LEFT JOIN {FTS_TABLE_NAME} AS f
              ON f.document_id = d.id
            {body_join}
            WHERE f.document_id IS NULL
               OR COALESCE(f.content_hash, '') != (d.content_hash || '|' || sha256_body({body_expr}))
            ORDER BY d.created_at ASC
            """
        ).fetchall()

        synced = 0
        for row in changed_rows:
            conn.execute(
                f"DELETE FROM {FTS_TABLE_NAME} WHERE document_id = ?",
                (row["id"],),
            )
            conn.execute(
                f"""
                INSERT INTO {FTS_TABLE_NAME} (
                    document_id,
                    content_hash,
                    title,
                    body
                )
                VALUES (?, ?, ?, ?)
                """,
                (
                    row["id"],
                    row["content_hash"],
                    row["title"],
                    _build_document_body(row),
                ),
            )
            synced += 1

        return synced
    finally:
        if needs_row_factory:
            conn.row_factory = None


def fts_search_readonly(conn: sqlite3.Connection, query: str, limit: int = 20, *, diagnostics: "SearchDiagnostics | None" = None) -> list[dict]:
    """只读版本的 documents FTS 检索：不调用 ensure/sync，FTS 表缺失即返回 []。

    与 ``fts_search(db_path)`` 不同，这个 API 不会创建表也不会做惰性同步，
    适合 GET 请求里的人类搜索面（不写状态、不抢 SQLite 写锁）。同步责任
    由 indexer worker 在 refresh_index 时完成。

    短中文 query（含 <3 字符 token，例如 "苹果"、"发布"）走 LIKE %tok% 兜底，
    避免 trigram 分词器漏掉短中文词。
    """
    info = _classify_query(query)
    if info["mode"] == "empty":
        return []
    if not _has_table(conn, "documents"):
        if diagnostics is not None:
            diagnostics.fts_status = "error"
            diagnostics.fts_error = "documents table not found"
        return []

    needs_row_factory = conn.row_factory is None
    if needs_row_factory:
        conn.row_factory = sqlite3.Row
    try:
        if info["mode"] == "like":
            return _like_search_documents(conn, info["tokens"], limit, diagnostics=diagnostics)
        if not _has_table(conn, FTS_TABLE_NAME):
            if diagnostics is not None:
                diagnostics.fts_status = "error"
                diagnostics.fts_error = "FTS table not found (read-only path cannot create it)"
            return []
        normalized_query = " OR ".join(f'"{tok}"' for tok in info["tokens"])
        try:
            rows = conn.execute(
                f"""
                SELECT
                    d.id AS document_id,
                    d.title AS title,
                    d.source_type AS source_type,
                    d.created_at AS created_at,
                    snippet({FTS_TABLE_NAME}, 3, '<mark>', '</mark>', '…', 24) AS snippet,
                    bm25({FTS_TABLE_NAME}) AS bm25_rank
                FROM {FTS_TABLE_NAME}
                JOIN documents AS d
                  ON d.id = {FTS_TABLE_NAME}.document_id
                WHERE {FTS_TABLE_NAME} MATCH ?
                ORDER BY bm25_rank ASC, d.created_at DESC
                LIMIT ?
                """,
                (normalized_query, max(1, int(limit))),
            ).fetchall()
        except sqlite3.OperationalError as exc:
            if diagnostics is not None:
                diagnostics.fts_status = "error"
                diagnostics.fts_error = _sanitize_fts_error(str(exc))
                return []
            # 不传 diagnostics 时让异常上抛，保持旧行为
            raise
    finally:
        if needs_row_factory:
            conn.row_factory = None

    if diagnostics is not None and diagnostics.fts_status == "unknown":
        diagnostics.fts_status = "ok"

    return [
        {
            "document_id": row["document_id"],
            "title": row["title"],
            "source_type": row["source_type"],
            "created_at": row["created_at"],
            "snippet": row["snippet"] or "",
            "score": round(float(-row["bm25_rank"]), 4),
        }
        for row in rows
    ]


def search_knowledge_object_fts_readonly(
    conn: sqlite3.Connection, query: str, limit: int = 20, *, diagnostics: "SearchDiagnostics | None" = None
) -> list[dict]:
    """只读版本的 KO FTS 检索：不调用 ensure/sync，FTS 表缺失即返回 []。

    GET 请求专用。同步责任由 indexer worker 完成。短中文 query 走 LIKE %tok% 兜底。
    """
    info = _classify_query(query)
    if info["mode"] == "empty":
        return []
    if not _has_table(conn, "knowledge_objects"):
        if diagnostics is not None:
            diagnostics.fts_status = "error"
            diagnostics.fts_error = "knowledge_objects table not found"
        return []

    needs_row_factory = conn.row_factory is None
    if needs_row_factory:
        conn.row_factory = sqlite3.Row
    try:
        if info["mode"] == "like":
            return _like_search_knowledge_objects(conn, info["tokens"], limit, diagnostics=diagnostics)
        if not _has_table(conn, KNOWLEDGE_OBJECT_FTS_TABLE_NAME):
            if diagnostics is not None:
                diagnostics.fts_status = "error"
                diagnostics.fts_error = "KO FTS table not found (read-only path cannot create it)"
            return []
        normalized_query = " OR ".join(f'"{tok}"' for tok in info["tokens"])
        try:
            rows = conn.execute(
                f"""
                SELECT
                    k.id AS knowledge_id,
                    k.object_type AS object_type,
                    k.title AS title,
                    k.canonical_text AS canonical_text,
                    k.authority_level AS authority_level,
                    k.primary_topic AS primary_topic,
                    k.source_refs_json AS source_refs_json,
                    k.status AS status,
                    k.updated_at AS updated_at,
                    snippet({KNOWLEDGE_OBJECT_FTS_TABLE_NAME}, 3, '<mark>', '</mark>', '…', 24) AS snippet,
                    bm25({KNOWLEDGE_OBJECT_FTS_TABLE_NAME}) AS bm25_rank
                FROM {KNOWLEDGE_OBJECT_FTS_TABLE_NAME}
                JOIN knowledge_objects AS k
                  ON k.id = {KNOWLEDGE_OBJECT_FTS_TABLE_NAME}.knowledge_id
                WHERE {KNOWLEDGE_OBJECT_FTS_TABLE_NAME} MATCH ?
                ORDER BY bm25_rank ASC, k.updated_at DESC
                LIMIT ?
                """,
                (normalized_query, max(1, int(limit))),
            ).fetchall()
        except sqlite3.OperationalError as exc:
            if diagnostics is not None:
                diagnostics.fts_status = "error"
                diagnostics.fts_error = _sanitize_fts_error(str(exc))
                return []
            # 不传 diagnostics 时让异常上抛，保持旧行为
            raise
    finally:
        if needs_row_factory:
            conn.row_factory = None

    if diagnostics is not None and diagnostics.fts_status == "unknown":
        diagnostics.fts_status = "ok"

    return [
        {
            "knowledge_id": row["knowledge_id"],
            "title": row["title"],
            "text": row["canonical_text"],
            "snippet": row["snippet"] or "",
            "document_id": "",
            "score": round(float(-row["bm25_rank"]), 4),
            "source_type": "canonical_knowledge",
            "authority_level": str(row["authority_level"] or ""),
            "object_type": str(row["object_type"] or ""),
            "source_refs": _safe_json_loads(row["source_refs_json"], []),
            "metadata": {
                "knowledge_id": row["knowledge_id"],
                "primary_topic": str(row["primary_topic"] or ""),
                "status": str(row["status"] or ""),
                "updated_at": str(row["updated_at"] or ""),
            },
            "fts_score": round(float(-row["bm25_rank"]), 4),
            "vector_score": 0.0,
            "sources": ["ckr_fts"],
        }
        for row in rows
    ]


def _ensure_sha256_body(conn: sqlite3.Connection) -> None:
    """Register sha256_body() SQLite function for FTS content hash change detection."""
    try:
        conn.create_function(
            "sha256_body", 1,
            lambda x: hashlib.sha256(str(x or "").encode("utf-8")).hexdigest(),
        )
    except sqlite3.OperationalError:
        pass  # already registered on this connection


def _has_table(conn: sqlite3.Connection, name: str) -> bool:
    row = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name=?",
        (name,),
    ).fetchone()
    return row is not None


def _ensure_fts_index(conn: sqlite3.Connection) -> None:
    ensure_schema_versions_table(conn)
    assert_supported_schema_version(conn, FTS_SCHEMA_NAME, FTS_SCHEMA_VERSION)
    _ensure_documents_fts_table(conn)
    _ensure_knowledge_objects_fts_table(conn)
    record_schema_version(conn, FTS_SCHEMA_NAME, FTS_SCHEMA_VERSION)


def _ensure_documents_fts_table(conn: sqlite3.Connection) -> None:
    conn.execute(
        f"""
        CREATE VIRTUAL TABLE IF NOT EXISTS {FTS_TABLE_NAME}
        USING fts5(
            document_id UNINDEXED,
            content_hash UNINDEXED,
            title,
            body,
            tokenize = 'trigram'
        )
        """
    )


def _ensure_knowledge_objects_fts_table(conn: sqlite3.Connection) -> None:
    conn.execute(
        f"""
        CREATE VIRTUAL TABLE IF NOT EXISTS {KNOWLEDGE_OBJECT_FTS_TABLE_NAME}
        USING fts5(
            knowledge_id UNINDEXED,
            content_hash UNINDEXED,
            title,
            body,
            tokenize = 'trigram'
        )
        """
    )


def rebuild_fts_indexes_with_current_tokenizer(conn: sqlite3.Connection) -> dict:
    """Drop and recreate both FTS virtual tables so the current tokenizer
    declared in this module takes effect, then re-sync from base tables.

    SQLite FTS5 does NOT change the tokenizer of an existing virtual table
    via ``INSERT INTO fts(fts) VALUES('rebuild')`` — that only re-runs the
    *original* tokenizer. To switch tokenizers (e.g. unicode61 → trigram)
    we must drop the virtual table and recreate it; base tables are not
    touched.

    Returns counts of synced rows for documents and knowledge_objects FTS.
    """

    conn.execute(f"DROP TABLE IF EXISTS {FTS_TABLE_NAME}")
    conn.execute(f"DROP TABLE IF EXISTS {KNOWLEDGE_OBJECT_FTS_TABLE_NAME}")
    _ensure_fts_index(conn)
    documents_synced = sync_documents_fts_index(conn)
    knowledge_synced = sync_knowledge_object_fts_index(conn)
    conn.commit()
    return {
        "documents_fts_synced": int(documents_synced),
        "knowledge_objects_fts_synced": int(knowledge_synced),
    }


def sync_knowledge_object_fts_index(conn: sqlite3.Connection) -> int:
    """同步 knowledge_objects 表到 FTS 虚拟表，返回本次同步数量。"""
    _ensure_fts_index(conn)
    table_row = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name='knowledge_objects'"
    ).fetchone()
    if table_row is None:
        return 0

    stale_rows = conn.execute(
        f"""
        SELECT f.knowledge_id
        FROM {KNOWLEDGE_OBJECT_FTS_TABLE_NAME} AS f
        LEFT JOIN knowledge_objects AS k
          ON k.id = f.knowledge_id
        WHERE k.id IS NULL
        """
    ).fetchall()
    for row in stale_rows:
        conn.execute(
            f"DELETE FROM {KNOWLEDGE_OBJECT_FTS_TABLE_NAME} WHERE knowledge_id = ?",
            (row["knowledge_id"],),
        )

    changed_rows = conn.execute(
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
            COALESCE(f.content_hash, '') AS existing_hash
        FROM knowledge_objects AS k
        LEFT JOIN {KNOWLEDGE_OBJECT_FTS_TABLE_NAME} AS f
          ON f.knowledge_id = k.id
        ORDER BY k.updated_at ASC
        """
    ).fetchall()

    synced = 0
    for row in changed_rows:
        content_hash = _build_knowledge_object_hash(row)
        if str(row["existing_hash"] or "") == content_hash:
            continue
        conn.execute(
            f"DELETE FROM {KNOWLEDGE_OBJECT_FTS_TABLE_NAME} WHERE knowledge_id = ?",
            (row["id"],),
        )
        conn.execute(
            f"""
            INSERT INTO {KNOWLEDGE_OBJECT_FTS_TABLE_NAME} (
                knowledge_id,
                content_hash,
                title,
                body
            )
            VALUES (?, ?, ?, ?)
            """,
            (
                row["id"],
                content_hash,
                row["title"],
                _build_knowledge_object_body(row),
            ),
        )
        synced += 1

    conn.commit()
    return synced


def search_knowledge_object_fts(conn: sqlite3.Connection, query: str, limit: int = 20, *, diagnostics: "SearchDiagnostics | None" = None) -> list[dict]:
    """执行 knowledge_objects 的 FTS5 查询。

    短中文 query（含 <3 字符 token）走 LIKE %tok% 兜底，与 readonly 路径保持一致，
    保证 retriever / RAG 路径在 trigram 漏词时仍能召回。
    """
    info = _classify_query(query)
    if info["mode"] == "empty":
        return []
    if not _has_table(conn, "knowledge_objects"):
        if diagnostics is not None:
            diagnostics.fts_status = "error"
            diagnostics.fts_error = "knowledge_objects table not found"
        return []

    if info["mode"] == "like":
        return _like_search_knowledge_objects(conn, info["tokens"], limit, diagnostics=diagnostics)

    try:
        _ensure_fts_index(conn)
        sync_knowledge_object_fts_index(conn)
    except Exception as exc:
        if diagnostics is not None:
            diagnostics.fts_status = "error"
            diagnostics.fts_error = _sanitize_fts_error(str(exc))
            return []
        # 不传 diagnostics 时让异常上抛，保持旧行为
        raise

    normalized_query = " OR ".join(f'"{tok}"' for tok in info["tokens"])

    try:
        rows = conn.execute(
            f"""
            SELECT
                k.id AS knowledge_id,
                k.object_type AS object_type,
                k.title AS title,
                k.canonical_text AS canonical_text,
                k.authority_level AS authority_level,
                k.primary_topic AS primary_topic,
                k.source_refs_json AS source_refs_json,
                k.status AS status,
                k.updated_at AS updated_at,
                bm25({KNOWLEDGE_OBJECT_FTS_TABLE_NAME}) AS bm25_rank
            FROM {KNOWLEDGE_OBJECT_FTS_TABLE_NAME}
            JOIN knowledge_objects AS k
              ON k.id = {KNOWLEDGE_OBJECT_FTS_TABLE_NAME}.knowledge_id
            WHERE {KNOWLEDGE_OBJECT_FTS_TABLE_NAME} MATCH ?
            ORDER BY bm25_rank ASC, k.updated_at DESC
            LIMIT ?
            """,
            (normalized_query, max(1, int(limit))),
        ).fetchall()
    except sqlite3.OperationalError as exc:
        if diagnostics is not None:
            diagnostics.fts_status = "error"
            diagnostics.fts_error = _sanitize_fts_error(str(exc))
            return []
        # 不传 diagnostics 时让异常上抛，保持旧行为
        raise

    if diagnostics is not None and diagnostics.fts_status == "unknown":
        diagnostics.fts_status = "ok"

    results: list[dict] = []
    for row in rows:
        results.append(
            {
                "knowledge_id": row["knowledge_id"],
                "title": row["title"],
                "text": row["canonical_text"],
                "document_id": "",
                "score": round(float(-row["bm25_rank"]), 4),
                "source_type": "canonical_knowledge",
                "authority_level": str(row["authority_level"] or ""),
                "object_type": str(row["object_type"] or ""),
                "source_refs": _safe_json_loads(row["source_refs_json"], []),
                "metadata": {
                    "knowledge_id": row["knowledge_id"],
                    "primary_topic": str(row["primary_topic"] or ""),
                    "status": str(row["status"] or ""),
                    "updated_at": str(row["updated_at"] or ""),
                },
                "fts_score": round(float(-row["bm25_rank"]), 4),
                "vector_score": 0.0,
                "sources": ["ckr_fts"],
            }
        )
    return results


def _build_document_body(row: sqlite3.Row) -> str:
    metadata_text = _flatten_value(_safe_json_loads(row["metadata_json"], {}))
    tags_text = _flatten_value(_safe_json_loads(row["tags"], []))
    real_body = str(row["body_text"] or "").strip() if "body_text" in row.keys() else ""
    parts = [
        str(row["title"] or "").strip(),
        str(row["source_type"] or "").strip(),
        tags_text,
        metadata_text,
        real_body,
    ]
    return "\n".join(part for part in parts if part)


def _build_knowledge_object_body(row: sqlite3.Row) -> str:
    parts = [
        str(row["object_type"] or "").strip(),
        str(row["title"] or "").strip(),
        str(row["canonical_text"] or "").strip(),
        str(row["authority_level"] or "").strip(),
        str(row["primary_topic"] or "").strip(),
        str(row["status"] or "").strip(),
        _flatten_value(_safe_json_loads(row["facets_json"], {})),
        _flatten_value(_safe_json_loads(row["source_refs_json"], [])),
    ]
    return "\n".join(part for part in parts if part)


def _build_knowledge_object_hash(row: sqlite3.Row) -> str:
    payload = "\n".join(
        [
            str(row["object_type"] or ""),
            str(row["title"] or ""),
            str(row["canonical_text"] or ""),
            str(row["authority_level"] or ""),
            str(row["primary_topic"] or ""),
            str(row["facets_json"] or ""),
            str(row["source_refs_json"] or ""),
            str(row["status"] or ""),
            str(row["updated_at"] or ""),
        ]
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _safe_json_loads(raw: str | None, fallback):
    if not raw:
        return fallback
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return fallback


def _flatten_value(value) -> str:
    if isinstance(value, dict):
        return " ".join(
            part
            for part in (_flatten_value(item) for item in value.values())
            if part
        )
    if isinstance(value, list):
        return " ".join(part for part in (_flatten_value(item) for item in value) if part)
    if value is None:
        return ""
    return str(value).strip()


def _classify_query(query: str) -> dict:
    """Classify a user query for the trigram FTS path.

    Returns a dict with:
      - ``mode``: ``"empty"`` (no usable tokens),
                  ``"fts"`` (every token is ≥3 chars → safe for trigram MATCH),
                  ``"like"`` (at least one token is shorter than 3 chars,
                              e.g. 2-char Chinese like "苹果"; we fall back
                              to LIKE %tok% on base tables).
      - ``tokens``: normalized list of tokens (deduped, original order).
    """

    raw_tokens = TOKEN_PATTERN.findall(str(query or "").strip())
    seen: set[str] = set()
    tokens: list[str] = []
    for tok in raw_tokens:
        if not tok:
            continue
        if tok in seen:
            continue
        seen.add(tok)
        tokens.append(tok)
    if not tokens:
        return {"mode": "empty", "tokens": []}
    if any(len(tok) < _TRIGRAM_MIN_LEN for tok in tokens):
        return {"mode": "like", "tokens": tokens}
    return {"mode": "fts", "tokens": tokens}


def _build_match_query(query: str) -> str:
    """Backward-compatible FTS MATCH builder.

    Only emits a MATCH expression when every token is safe for the trigram
    tokenizer (≥3 chars). Short-token queries return ``""`` so callers
    that don't yet run a LIKE fallback simply degrade to "no FTS hits"
    instead of raising.
    """

    info = _classify_query(query)
    if info["mode"] != "fts":
        return ""
    return " OR ".join(f'"{token}"' for token in info["tokens"])


def _like_fallback_limit(limit: int) -> int:
    return max(1, min(int(limit), _LIKE_FALLBACK_HARD_CAP))


def _like_search_documents(
    conn: sqlite3.Connection, tokens: list[str], limit: int,
    *, diagnostics: "SearchDiagnostics | None" = None,
) -> list[dict]:
    if not tokens:
        return []
    if diagnostics is not None:
        diagnostics.like_fallback_used = True

    # Block LIKE fallback if too many tokens or any token is too long
    if len(tokens) > _LIKE_MAX_TOKENS:
        if diagnostics is not None:
            diagnostics.like_fallback_blocked = True
            diagnostics.warnings.append(
                f"LIKE fallback blocked: {len(tokens)} tokens exceed limit ({_LIKE_MAX_TOKENS})"
            )
        return []
    for tok in tokens:
        if len(tok) > _LIKE_MAX_TOKEN_LENGTH:
            if diagnostics is not None:
                diagnostics.like_fallback_blocked = True
                diagnostics.warnings.append(
                    f"LIKE fallback blocked: token length {len(tok)} exceeds limit ({_LIKE_MAX_TOKEN_LENGTH})"
                )
            return []

    where_clauses = []
    params: list[object] = []
    for tok in tokens:
        # Match any of: title, source_type, tags, metadata_json — same surface
        # the FTS body is built from in ``_build_document_body``.
        where_clauses.append(
            "(d.title LIKE ? ESCAPE '\\' OR d.source_type LIKE ? ESCAPE '\\'"
            " OR COALESCE(d.tags,'') LIKE ? ESCAPE '\\'"
            " OR COALESCE(d.metadata_json,'') LIKE ? ESCAPE '\\')"
        )
        like_pattern = f"%{_escape_like_token(tok)}%"
        params.extend([like_pattern, like_pattern, like_pattern, like_pattern])
    sql = f"""
        SELECT
            d.id AS document_id,
            d.title AS title,
            d.source_type AS source_type,
            d.created_at AS created_at
        FROM documents AS d
        WHERE {' AND '.join(where_clauses)}
        ORDER BY d.created_at DESC
        LIMIT ?
    """
    params.append(_like_fallback_limit(limit))
    start = time.monotonic()
    try:
        rows = conn.execute(sql, params).fetchall()
    except Exception:
        if diagnostics is not None:
            diagnostics.fts_status = "error"
            diagnostics.fts_error = _sanitize_fts_error("LIKE fallback SQL failed on documents")
            return []
        raise
    elapsed = time.monotonic() - start
    if diagnostics is not None:
        if diagnostics.fts_status == "unknown":
            diagnostics.fts_status = "ok"
        diagnostics.like_fallback_elapsed_ms = round(elapsed * 1000, 1)
        if elapsed > _LIKE_SLOW_THRESHOLD_SEC:
            diagnostics.like_fallback_slow = True
            diagnostics.warnings.append(
                f"LIKE fallback slow: {diagnostics.like_fallback_elapsed_ms}ms exceeds threshold ({_LIKE_SLOW_THRESHOLD_SEC * 1000:.0f}ms)"
            )
    return [
        {
            "document_id": row["document_id"],
            "title": row["title"],
            "source_type": row["source_type"],
            "created_at": row["created_at"],
            "snippet": _make_like_snippet(str(row["title"] or ""), tokens),
            "score": 0.0,
        }
        for row in rows
    ]


def _like_search_knowledge_objects(
    conn: sqlite3.Connection, tokens: list[str], limit: int,
    *, diagnostics: "SearchDiagnostics | None" = None,
) -> list[dict]:
    if not tokens:
        return []
    if diagnostics is not None:
        diagnostics.like_fallback_used = True

    # Block LIKE fallback if too many tokens or any token is too long
    if len(tokens) > _LIKE_MAX_TOKENS:
        if diagnostics is not None:
            diagnostics.like_fallback_blocked = True
            diagnostics.warnings.append(
                f"LIKE fallback blocked: {len(tokens)} tokens exceed limit ({_LIKE_MAX_TOKENS})"
            )
        return []
    for tok in tokens:
        if len(tok) > _LIKE_MAX_TOKEN_LENGTH:
            if diagnostics is not None:
                diagnostics.like_fallback_blocked = True
                diagnostics.warnings.append(
                    f"LIKE fallback blocked: token length {len(tok)} exceeds limit ({_LIKE_MAX_TOKEN_LENGTH})"
                )
            return []

    where_clauses = []
    params: list[object] = []
    for tok in tokens:
        where_clauses.append(
            "(k.title LIKE ? ESCAPE '\\' OR k.canonical_text LIKE ? ESCAPE '\\'"
            " OR COALESCE(k.primary_topic,'') LIKE ? ESCAPE '\\'"
            " OR COALESCE(k.facets_json,'') LIKE ? ESCAPE '\\'"
            " OR COALESCE(k.source_refs_json,'') LIKE ? ESCAPE '\\')"
        )
        like_pattern = f"%{_escape_like_token(tok)}%"
        params.extend(
            [like_pattern, like_pattern, like_pattern, like_pattern, like_pattern]
        )
    sql = f"""
        SELECT
            k.id AS knowledge_id,
            k.object_type AS object_type,
            k.title AS title,
            k.canonical_text AS canonical_text,
            k.authority_level AS authority_level,
            k.primary_topic AS primary_topic,
            k.source_refs_json AS source_refs_json,
            k.status AS status,
            k.updated_at AS updated_at
        FROM knowledge_objects AS k
        WHERE {' AND '.join(where_clauses)}
        ORDER BY k.updated_at DESC
        LIMIT ?
    """
    params.append(_like_fallback_limit(limit))
    start = time.monotonic()
    try:
        rows = conn.execute(sql, params).fetchall()
    except Exception:
        if diagnostics is not None:
            diagnostics.fts_status = "error"
            diagnostics.fts_error = _sanitize_fts_error("LIKE fallback SQL failed on knowledge_objects")
            return []
        raise
    elapsed = time.monotonic() - start
    if diagnostics is not None:
        if diagnostics.fts_status == "unknown":
            diagnostics.fts_status = "ok"
        diagnostics.like_fallback_elapsed_ms = round(elapsed * 1000, 1)
        if elapsed > _LIKE_SLOW_THRESHOLD_SEC:
            diagnostics.like_fallback_slow = True
            diagnostics.warnings.append(
                f"LIKE fallback slow: {diagnostics.like_fallback_elapsed_ms}ms exceeds threshold ({_LIKE_SLOW_THRESHOLD_SEC * 1000:.0f}ms)"
            )
    results: list[dict] = []
    for row in rows:
        snippet_seed = (
            str(row["title"] or "") or str(row["canonical_text"] or "")[:120]
        )
        results.append(
            {
                "knowledge_id": row["knowledge_id"],
                "title": row["title"],
                "text": row["canonical_text"],
                "snippet": _make_like_snippet(snippet_seed, tokens),
                "document_id": "",
                "score": 0.0,
                "source_type": "canonical_knowledge",
                "authority_level": str(row["authority_level"] or ""),
                "object_type": str(row["object_type"] or ""),
                "source_refs": _safe_json_loads(row["source_refs_json"], []),
                "metadata": {
                    "knowledge_id": row["knowledge_id"],
                    "primary_topic": str(row["primary_topic"] or ""),
                    "status": str(row["status"] or ""),
                    "updated_at": str(row["updated_at"] or ""),
                },
                "fts_score": 0.0,
                "vector_score": 0.0,
                "sources": ["ckr_like_fallback"],
            }
        )
    return results


def _make_like_snippet(text: str, tokens: list[str]) -> str:
    if not text:
        return ""
    snippet = text
    for tok in tokens:
        if not tok:
            continue
        idx = snippet.find(tok)
        if idx >= 0:
            snippet = (
                snippet[:idx] + "<mark>" + tok + "</mark>" + snippet[idx + len(tok):]
            )
    return snippet[:240]


_SENSITIVE_PATTERN = re.compile(
    r"(api[_-]?key|token|secret|password|credential)[\s:=]+[^\s,;]+",
    re.IGNORECASE,
)


def _sanitize_fts_error(msg: str, max_length: int = 300) -> str:
    """去除错误消息中的密钥等敏感信息，截断过长消息。"""
    sanitized = _SENSITIVE_PATTERN.sub(r"\1=***", msg)
    if len(sanitized) > max_length:
        sanitized = sanitized[:max_length] + "..."
    return sanitized
