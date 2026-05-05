"""存储模块：统一管理 ChromaDB 向量存储 + SQLite 元数据"""

import sqlite3
from pathlib import Path
from typing import Any

from services.sqlite_schema import (
    assert_supported_schema_version,
    ensure_table_column,
    ensure_schema_versions_table,
    record_schema_version,
)
from services.sqlite_runtime import connect_sqlite

from knowledge_base.store_ckr import (
    _ckr_status_priority,
    _derive_ckr_recommended_decision,
    _knowledge_object_priority,
    apply_ckr_review_decision,
    delete_knowledge_object,
    get_knowledge_object,
    get_knowledge_objects_by_document_ids,
    insert_knowledge_relation,
    count_ckr_review_candidates,
    list_ckr_review_candidates,
    list_ckr_review_candidates_v2,
    list_knowledge_object_lightweight,
    list_knowledge_objects,
    upsert_knowledge_object,
)
from knowledge_base.store_common import (
    _coerce_optional_bool,
    _governance_to_legacy_status,
    _json_to_dict,
    _json_to_string,
    _knowledge_object_row_to_dict,
    _normalize_governance_status,
    _normalize_legacy_status,
    _normalize_provenance_tags,
    _row_to_dict,
    _view_registry_row_to_dict,
)
from knowledge_base.store_documents import (
    FORMAL_KNOWLEDGE_ACCEPT_STATUSES,
    FORMAL_KNOWLEDGE_SOURCE_TYPES,
    _archive_document,
    _cleanup_failed_save,
    _derive_formal_knowledge_recommended_decision,
    _formal_knowledge_status_priority,
    _matches_filters,
    _update_document_metadata,
    apply_formal_knowledge_decision,
    delete_document,
    derive_document_authority_level,
    derive_formal_knowledge_status,
    document_exists,
    document_matches_filters,
    get_document,
    get_documents_by_ids,
    list_all_documents,
    list_documents,
    list_formal_knowledge_candidates,
    save_document,
    update_document_chunk_count,
)
from knowledge_base.store_feedback import list_knowledge_feedback, record_knowledge_feedback
from knowledge_base.store_inbox import (
    DEFAULT_KNOWLEDGE_STALE_CLAIM_MINUTES,
    _default_knowledge_inbox_lane,
    _default_knowledge_inbox_priority,
    _find_existing_inbox_item,
    _knowledge_inbox_effective_lane_sql,
    _knowledge_inbox_order_sql,
    _knowledge_inbox_youtube_url_sql,
    _merge_knowledge_inbox_provenance,
    _normalize_cleanup_provenance,
    _normalize_inbox_item,
    _resolve_inbox_stage,
    claim_knowledge_inbox_items,
    enqueue_knowledge_inbox_item,
    get_knowledge_inbox_item,
    list_knowledge_inbox_backlog,
    list_knowledge_inbox_dead_letters,
    count_knowledge_inbox_dead_letters,
    mark_knowledge_inbox_extract_done,
    mark_knowledge_inbox_failed,
    mark_knowledge_inbox_triage_done,
    mark_knowledge_inbox_write_done,
    patch_knowledge_inbox_provenance,
    requeue_stale_knowledge_inbox_claims,
)
from knowledge_base.store_state import (
    get_freshrss_state,
    get_telegram_state,
    set_freshrss_state,
    set_telegram_state,
)
from knowledge_base.store_views import (
    get_registered_view,
    list_registered_views,
    update_registered_view_state,
    upsert_registered_view,
)

KNOWLEDGE_BASE_SCHEMA_NAME = "knowledge_base.store"
KNOWLEDGE_BASE_SCHEMA_VERSION = 10


def init_db(db_path: str) -> sqlite3.Connection:
    """
    初始化 SQLite 数据库：创建表结构，开启 WAL 模式。

    参数：
        db_path: 数据库文件路径

    返回：
        数据库连接对象
    """
    # 确保目录存在
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)

    conn = connect_sqlite(
        db_path,
        row_factory=True,
        wal=True,
        busy_timeout_ms=5000,
    )
    ensure_schema_versions_table(conn)
    assert_supported_schema_version(conn, KNOWLEDGE_BASE_SCHEMA_NAME, KNOWLEDGE_BASE_SCHEMA_VERSION)

    # 创建文档元数据表
    conn.execute("""
        CREATE TABLE IF NOT EXISTS documents (
            id TEXT PRIMARY KEY,
            title TEXT NOT NULL,
            url TEXT DEFAULT '',
            source_type TEXT NOT NULL,
            content_hash TEXT NOT NULL,
            file_path TEXT DEFAULT '',
            tags TEXT DEFAULT '[]',
            metadata_json TEXT DEFAULT '{}',
            chunk_count INTEGER DEFAULT 0,
            created_at TEXT NOT NULL
        )
    """)

    ensure_table_column(conn, "documents", "metadata_json", "TEXT DEFAULT '{}'")
    ensure_table_column(conn, "documents", "file_path", "TEXT DEFAULT ''")

    # A1: 文档正文副表，解决 documents 无 body 列无法全文检索的问题
    conn.execute("""
        CREATE TABLE IF NOT EXISTS documents_body (
            document_id TEXT PRIMARY KEY,
            body TEXT DEFAULT '',
            FOREIGN KEY (document_id) REFERENCES documents(id) ON DELETE CASCADE
        )
    """)
    conn.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS idx_documents_body_document_id ON documents_body(document_id)"
    )

    conn.execute("""
        CREATE TABLE IF NOT EXISTS knowledge_inbox (
            id TEXT PRIMARY KEY,
            source_type TEXT NOT NULL,
            source_channel TEXT DEFAULT '',
            source_item_id TEXT DEFAULT '',
            title TEXT NOT NULL,
            url TEXT DEFAULT '',
            content_hash TEXT DEFAULT '',
            raw_content TEXT DEFAULT '',
            raw_payload_json TEXT DEFAULT '{}',
            provenance_json TEXT DEFAULT '{}',
            document_id TEXT DEFAULT '',
            route_hint TEXT DEFAULT '',
            route_decision TEXT DEFAULT '',
            triage_payload_json TEXT DEFAULT '{}',
            priority INTEGER NOT NULL DEFAULT 100,
            lane TEXT NOT NULL DEFAULT 'routine',
            ingest_status TEXT NOT NULL DEFAULT 'received',
            extract_status TEXT NOT NULL DEFAULT 'pending',
            triage_status TEXT NOT NULL DEFAULT 'pending',
            write_status TEXT NOT NULL DEFAULT 'pending',
            attempt_count INTEGER NOT NULL DEFAULT 0,
            next_retry_at TEXT DEFAULT '',
            claimed_by TEXT DEFAULT '',
            claimed_at TEXT DEFAULT '',
            last_error TEXT DEFAULT '',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
    """)
    ensure_table_column(conn, "knowledge_inbox", "lane", "TEXT DEFAULT 'routine'")
    conn.execute(
        f"""
        UPDATE knowledge_inbox
        SET lane = CASE
            WHEN source_type IN ('youtube_url', 'youtube_transcript', 'longform_video', 'podcast_audio')
                 OR {_knowledge_inbox_youtube_url_sql()} THEN 'longform_video'
            WHEN source_type = 'wiki_bridge' THEN 'system_bridge'
            WHEN source_type IN ('telegram_url', 'telegram_longtext', 'telegram_note', 'telegram_text', 'telegram_image', 'telegram_attachment') THEN 'interactive'
            WHEN lower(COALESCE(source_channel, '')) IN ('webui', 'manual', 'cli') THEN 'interactive'
            ELSE 'routine'
        END
        WHERE COALESCE(lane, '') = ''
           OR (
               lane = 'routine'
                AND (
                    source_type IN (
                        'telegram_url',
                        'telegram_longtext',
                        'telegram_note',
                        'telegram_text',
                        'telegram_image',
                        'telegram_attachment',
                        'wiki_bridge',
                        'youtube_url',
                        'youtube_transcript',
                        'longform_video',
                        'podcast_audio'
                    )
                    OR {_knowledge_inbox_youtube_url_sql()}
                    OR lower(COALESCE(source_channel, '')) IN ('webui', 'manual', 'cli')
                )
            )
        """
    )

    # A1 回填：从 knowledge_inbox.raw_content 捞正文（在 knowledge_inbox 建表之后执行）
    if conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name='knowledge_inbox'"
    ).fetchone():
        conn.execute("""
            INSERT OR IGNORE INTO documents_body (document_id, body)
            SELECT
                d.id,
                i.raw_content
            FROM documents d
            JOIN knowledge_inbox i ON i.document_id = d.id
            WHERE COALESCE(i.raw_content, '') != ''
        """)

    conn.execute("""
        CREATE TABLE IF NOT EXISTS knowledge_objects (
            id TEXT PRIMARY KEY,
            object_type TEXT NOT NULL,
            title TEXT NOT NULL,
            canonical_text TEXT NOT NULL,
            authority_level TEXT NOT NULL DEFAULT 'compiled',
            confidence TEXT NOT NULL DEFAULT 'mid',
            primary_topic TEXT DEFAULT '',
            facets_json TEXT DEFAULT '{}',
            source_refs_json TEXT DEFAULT '[]',
            status TEXT NOT NULL DEFAULT 'shadow',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
    """)
    ensure_table_column(conn, "knowledge_objects", "processing_status", "TEXT DEFAULT 'written'")
    ensure_table_column(conn, "knowledge_objects", "governance_status", "TEXT DEFAULT ''")
    ensure_table_column(conn, "knowledge_objects", "index_sync_status", "TEXT DEFAULT 'pending'")
    ensure_table_column(conn, "knowledge_objects", "reviewed_by", "TEXT DEFAULT ''")
    ensure_table_column(conn, "knowledge_objects", "reviewed_at", "TEXT DEFAULT ''")
    ensure_table_column(conn, "knowledge_objects", "review_note", "TEXT DEFAULT ''")
    conn.execute(
        """
        UPDATE knowledge_objects
        SET processing_status = 'written'
        WHERE COALESCE(processing_status, '') = ''
        """
    )
    conn.execute(
        """
        UPDATE knowledge_objects
        SET governance_status = CASE
            WHEN status = 'review_pending' THEN 'candidate'
            WHEN status = 'shadow' THEN 'held'
            WHEN status = 'promoted' THEN 'promoted'
            WHEN status = 'rejected' THEN 'rejected'
            WHEN authority_level = 'formal' THEN 'promoted'
            ELSE 'candidate'
        END
        WHERE COALESCE(governance_status, '') = ''
        """
    )
    conn.execute(
        """
        UPDATE knowledge_objects
        SET index_sync_status = 'pending'
        WHERE COALESCE(index_sync_status, '') = ''
        """
    )

    conn.execute("""
        CREATE TABLE IF NOT EXISTS knowledge_relations (
            id TEXT PRIMARY KEY,
            subject_id TEXT NOT NULL,
            relation_type TEXT NOT NULL,
            object_id TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
    """)

    conn.execute("""
        CREATE TABLE IF NOT EXISTS knowledge_feedback (
            id TEXT PRIMARY KEY,
            knowledge_id TEXT NOT NULL,
            feedback_type TEXT NOT NULL,
            feedback_text TEXT NOT NULL,
            source_run_id TEXT DEFAULT '',
            created_by TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
    """)

    # 创建 Telegram 轮询游标表
    conn.execute("""
        CREATE TABLE IF NOT EXISTS telegram_state (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS freshrss_state (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS knowledge_freshrss_consumption (
            source_item_id TEXT PRIMARY KEY,
            inbox_id TEXT DEFAULT '',
            article_id TEXT NOT NULL,
            source_type TEXT NOT NULL,
            title TEXT DEFAULT '',
            url TEXT DEFAULT '',
            route_decision TEXT DEFAULT '',
            stage TEXT DEFAULT '',
            worker_name TEXT DEFAULT '',
            mark_status TEXT NOT NULL DEFAULT 'failed',
            marked_read_at TEXT DEFAULT '',
            last_error TEXT DEFAULT '',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS knowledge_governance_receipts (
            receipt_id TEXT PRIMARY KEY,
            request_id TEXT NOT NULL UNIQUE,
            reviewed_by TEXT NOT NULL,
            reason TEXT NOT NULL,
            status TEXT NOT NULL,
            decision_count INTEGER NOT NULL DEFAULT 0,
            success_count INTEGER NOT NULL DEFAULT 0,
            failed_count INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL,
            payload_json TEXT NOT NULL,
            decision_fingerprint TEXT NOT NULL DEFAULT '',
            requested_knowledge_ids TEXT NOT NULL DEFAULT '[]'
        )
    """)

    # 创建索引（加速去重查询）
    conn.execute("CREATE INDEX IF NOT EXISTS idx_documents_url ON documents(url)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_documents_hash ON documents(content_hash)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_knowledge_inbox_source_item ON knowledge_inbox(source_type, source_item_id)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_knowledge_inbox_hash ON knowledge_inbox(content_hash)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_knowledge_inbox_extract ON knowledge_inbox(extract_status, next_retry_at)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_knowledge_inbox_triage ON knowledge_inbox(triage_status, next_retry_at)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_knowledge_inbox_write ON knowledge_inbox(write_status, next_retry_at)")
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_knowledge_freshrss_consumption_status "
        "ON knowledge_freshrss_consumption(mark_status, updated_at)"
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_knowledge_objects_type ON knowledge_objects(object_type)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_knowledge_objects_topic ON knowledge_objects(primary_topic)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_knowledge_objects_status ON knowledge_objects(status)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_knowledge_relations_subject ON knowledge_relations(subject_id)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_knowledge_relations_object ON knowledge_relations(object_id)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_knowledge_feedback_object ON knowledge_feedback(knowledge_id)")
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_knowledge_governance_receipts_created_at "
        "ON knowledge_governance_receipts(created_at DESC)"
    )
    conn.execute("""
        CREATE TABLE IF NOT EXISTS knowledge_dead_letter_action_receipts (
            receipt_id TEXT PRIMARY KEY,
            request_id TEXT NOT NULL,
            reviewed_by TEXT NOT NULL,
            reason TEXT NOT NULL,
            executed_at TEXT NOT NULL,
            status TEXT NOT NULL,
            success_count INTEGER NOT NULL DEFAULT 0,
            failed_count INTEGER NOT NULL DEFAULT 0,
            payload_json TEXT DEFAULT '{}',
            created_at TEXT NOT NULL
        )
    """)
    _migrate_knowledge_governance_receipts_schema(conn)

    # Knowledge index dirty flag table (for CKR → Machine Index sync)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS knowledge_index_dirty (
            object_id TEXT PRIMARY KEY,
            dirty_since TEXT NOT NULL,
            mutation_type TEXT NOT NULL DEFAULT 'upsert'
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS knowledge_view_registry (
            view_id TEXT PRIMARY KEY,
            view_type TEXT NOT NULL,
            generation_params_json TEXT DEFAULT '{}',
            depends_on_json TEXT DEFAULT '[]',
            dependency_state_json TEXT DEFAULT '{}',
            output_path TEXT NOT NULL,
            allow_auto_refresh INTEGER NOT NULL DEFAULT 1,
            last_compiled_at TEXT DEFAULT '',
            created_at TEXT NOT NULL
        )
    """)
    ensure_table_column(conn, "knowledge_view_registry", "dependency_state_json", "TEXT DEFAULT '{}'")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_knowledge_view_registry_type ON knowledge_view_registry(view_type)")

    record_schema_version(conn, KNOWLEDGE_BASE_SCHEMA_NAME, KNOWLEDGE_BASE_SCHEMA_VERSION)
    conn.commit()
    print(f"[存储] SQLite 数据库已初始化: {db_path}")
    return conn


def init_vector_store(persist_path: str, collection_name: str = "knowledge_base") -> Any:
    """
    初始化 ChromaDB 向量存储。

    参数：
        persist_path: ChromaDB 持久化目录
        collection_name: 集合名称

    返回：
        ChromaDB Collection 对象
    """
    import chromadb

    Path(persist_path).mkdir(parents=True, exist_ok=True)

    client = chromadb.PersistentClient(path=persist_path)
    collection = client.get_or_create_collection(
        name=collection_name,
        metadata={"hnsw:space": "cosine"},  # 使用余弦相似度
    )

    print(f"[存储] ChromaDB 已初始化: {persist_path} | 集合: {collection_name}")
    return collection


def _migrate_knowledge_governance_receipts_schema(conn: sqlite3.Connection) -> None:
    try:
        conn.execute(
            "ALTER TABLE knowledge_governance_receipts ADD COLUMN decision_fingerprint TEXT NOT NULL DEFAULT ''"
        )
    except sqlite3.OperationalError:
        pass
    try:
        conn.execute(
            "ALTER TABLE knowledge_governance_receipts ADD COLUMN requested_knowledge_ids TEXT NOT NULL DEFAULT '[]'"
        )
    except sqlite3.OperationalError:
        pass


__all__ = ['KNOWLEDGE_BASE_SCHEMA_NAME', 'KNOWLEDGE_BASE_SCHEMA_VERSION', 'FORMAL_KNOWLEDGE_SOURCE_TYPES', 'FORMAL_KNOWLEDGE_ACCEPT_STATUSES', 'DEFAULT_KNOWLEDGE_STALE_CLAIM_MINUTES', 'init_db', 'init_vector_store', 'enqueue_knowledge_inbox_item', 'claim_knowledge_inbox_items', 'requeue_stale_knowledge_inbox_claims', 'mark_knowledge_inbox_extract_done', 'mark_knowledge_inbox_triage_done', 'mark_knowledge_inbox_write_done', 'mark_knowledge_inbox_failed', 'list_knowledge_inbox_backlog', 'list_knowledge_inbox_dead_letters', 'count_knowledge_inbox_dead_letters', 'get_knowledge_inbox_item', 'patch_knowledge_inbox_provenance', '_normalize_inbox_item', '_normalize_cleanup_provenance', '_find_existing_inbox_item', '_resolve_inbox_stage', '_default_knowledge_inbox_lane', '_default_knowledge_inbox_priority', '_knowledge_inbox_youtube_url_sql', '_knowledge_inbox_effective_lane_sql', '_knowledge_inbox_order_sql', '_merge_knowledge_inbox_provenance', 'save_document', 'document_exists', 'get_document', 'delete_document', 'get_documents_by_ids', 'list_documents', 'list_all_documents', 'update_document_chunk_count', 'document_matches_filters', 'derive_document_authority_level', 'derive_formal_knowledge_status', 'list_formal_knowledge_candidates', 'apply_formal_knowledge_decision', '_matches_filters', '_update_document_metadata', '_derive_formal_knowledge_recommended_decision', '_formal_knowledge_status_priority', '_archive_document', '_cleanup_failed_save', 'upsert_knowledge_object', 'get_knowledge_object', 'list_knowledge_objects', 'insert_knowledge_relation', 'get_knowledge_objects_by_document_ids', 'list_ckr_review_candidates', 'list_ckr_review_candidates_v2', 'count_ckr_review_candidates', 'list_knowledge_object_lightweight', 'apply_ckr_review_decision', 'delete_knowledge_object', '_knowledge_object_priority', '_ckr_status_priority', '_derive_ckr_recommended_decision', 'upsert_registered_view', 'get_registered_view', 'list_registered_views', 'update_registered_view_state', 'record_knowledge_feedback', 'list_knowledge_feedback', 'get_telegram_state', 'set_telegram_state', 'get_freshrss_state', 'set_freshrss_state', '_json_to_string', '_json_to_dict', '_normalize_provenance_tags', '_coerce_optional_bool', '_row_to_dict', '_knowledge_object_row_to_dict', '_view_registry_row_to_dict', '_normalize_legacy_status', '_normalize_governance_status', '_governance_to_legacy_status']
