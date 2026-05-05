"""Focused tests for A1 documents_body side table + backfill + FTS integration."""

import sqlite3

import pytest


def _db_with_tables() -> sqlite3.Connection:
    """In-memory DB with documents, knowledge_inbox, and documents_body tables."""
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("""
        CREATE TABLE documents (
            id TEXT PRIMARY KEY, title TEXT NOT NULL, url TEXT DEFAULT '',
            source_type TEXT NOT NULL, content_hash TEXT NOT NULL,
            file_path TEXT DEFAULT '', tags TEXT DEFAULT '[]',
            metadata_json TEXT DEFAULT '{}', chunk_count INTEGER DEFAULT 0,
            created_at TEXT NOT NULL
        )
    """)
    conn.execute("""
        CREATE TABLE knowledge_inbox (
            id TEXT PRIMARY KEY, source_type TEXT NOT NULL,
            source_channel TEXT DEFAULT '', source_item_id TEXT DEFAULT '',
            title TEXT NOT NULL, url TEXT DEFAULT '',
            content_hash TEXT DEFAULT '', raw_content TEXT DEFAULT '',
            raw_payload_json TEXT DEFAULT '{}', provenance_json TEXT DEFAULT '{}',
            document_id TEXT DEFAULT '', route_hint TEXT DEFAULT '',
            route_decision TEXT DEFAULT '', triage_payload_json TEXT DEFAULT '{}',
            priority INTEGER NOT NULL DEFAULT 100, lane TEXT NOT NULL DEFAULT 'routine',
            ingest_status TEXT NOT NULL DEFAULT 'received',
            extract_status TEXT NOT NULL DEFAULT 'pending',
            triage_status TEXT NOT NULL DEFAULT 'pending',
            write_status TEXT NOT NULL DEFAULT 'pending',
            attempt_count INTEGER NOT NULL DEFAULT 0, next_retry_at TEXT DEFAULT '',
            claimed_by TEXT DEFAULT '', claimed_at TEXT DEFAULT '',
            last_error TEXT DEFAULT '', created_at TEXT NOT NULL, updated_at TEXT NOT NULL
        )
    """)
    conn.execute("""
        CREATE TABLE documents_body (
            document_id TEXT PRIMARY KEY,
            body TEXT DEFAULT '',
            FOREIGN KEY (document_id) REFERENCES documents(id) ON DELETE CASCADE
        )
    """)
    return conn


def _seed_document(conn, doc_id: str, title: str, **kwargs) -> None:
    tags = kwargs.get("tags", "[]")
    metadata_json = kwargs.get("metadata_json", "{}")
    conn.execute(
        """INSERT INTO documents (id, title, url, source_type, content_hash, file_path, tags, metadata_json, chunk_count, created_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0, ?)""",
        (doc_id, title, kwargs.get("url", ""), kwargs.get("source_type", "freshrss_knowledge"),
         kwargs.get("content_hash", f"hash-{doc_id}"), kwargs.get("file_path", ""),
         tags, metadata_json,
         kwargs.get("created_at", "2026-04-01T00:00:00+00:00")),
    )


def _seed_inbox(conn, inbox_id: str, raw_content: str, document_id: str) -> None:
    conn.execute(
        """INSERT INTO knowledge_inbox (id, source_type, title, raw_content, document_id, created_at, updated_at)
           VALUES (?, 'freshrss_knowledge', ?, ?, ?, '2026-04-01T00:00:00+00:00', '2026-04-01T00:00:00+00:00')""",
        (inbox_id, f"title-{inbox_id}", raw_content, document_id),
    )


# ── schema ────────────────────────────────────────────────────────────

def test_documents_body_table_exists():
    conn = _db_with_tables()
    row = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name='documents_body'"
    ).fetchone()
    conn.close()
    assert row is not None


def test_documents_body_has_document_id_and_body_columns():
    conn = _db_with_tables()
    cols = {row[1] for row in conn.execute("PRAGMA table_info(documents_body)")}
    conn.close()
    assert "document_id" in cols
    assert "body" in cols


# ── backfill from knowledge_inbox ──────────────────────────────────────

def test_backfill_from_inbox_raw_content():
    """INSERT OR IGNORE from knowledge_inbox.raw_content into documents_body."""
    conn = _db_with_tables()
    _seed_document(conn, "doc-1", "一篇关于 MCP 的文章")
    _seed_document(conn, "doc-2", "另一篇没有 inbox 的文档")
    _seed_inbox(conn, "inbox-1", "MCP 协议详细说明了工具调用的标准化方法。", "doc-1")

    # Simulate the backfill SQL from init_db
    conn.execute("""
        INSERT OR IGNORE INTO documents_body (document_id, body)
        SELECT d.id, i.raw_content
        FROM documents d
        JOIN knowledge_inbox i ON i.document_id = d.id
        WHERE COALESCE(i.raw_content, '') != ''
    """)
    conn.commit()

    row = conn.execute(
        "SELECT body FROM documents_body WHERE document_id = 'doc-1'"
    ).fetchone()
    assert row is not None
    assert "MCP 协议" in row["body"]

    # doc-2 has no inbox match — should not have a row
    row2 = conn.execute(
        "SELECT body FROM documents_body WHERE document_id = 'doc-2'"
    ).fetchone()
    assert row2 is None
    conn.close()


def test_backfill_skips_empty_raw_content():
    """Inbox rows with empty raw_content should not be backfilled."""
    conn = _db_with_tables()
    _seed_document(conn, "doc-1", "空内容文档")
    _seed_inbox(conn, "inbox-1", "", "doc-1")  # empty raw_content

    conn.execute("""
        INSERT OR IGNORE INTO documents_body (document_id, body)
        SELECT d.id, i.raw_content
        FROM documents d
        JOIN knowledge_inbox i ON i.document_id = d.id
        WHERE COALESCE(i.raw_content, '') != ''
    """)
    conn.commit()

    row = conn.execute(
        "SELECT body FROM documents_body WHERE document_id = 'doc-1'"
    ).fetchone()
    # Should be None — WHERE clause excluded empty raw_content
    assert row is None
    conn.close()


def test_backfill_idempotent():
    """Backfill should not duplicate rows."""
    conn = _db_with_tables()
    _seed_document(conn, "doc-1", "文章")
    _seed_inbox(conn, "inbox-1", "正文内容", "doc-1")

    for _ in range(2):
        conn.execute("""
            INSERT OR IGNORE INTO documents_body (document_id, body)
            SELECT d.id, i.raw_content
            FROM documents d
            JOIN knowledge_inbox i ON i.document_id = d.id
            WHERE COALESCE(i.raw_content, '') != ''
        """)
        conn.commit()

    count = conn.execute(
        "SELECT COUNT(*) AS cnt FROM documents_body WHERE document_id = 'doc-1'"
    ).fetchone()["cnt"]
    assert count == 1
    conn.close()


# ── FTS body includes real content ────────────────────────────────────

def test_fts_body_includes_documents_body():
    """_build_document_body should include text from documents_body.body."""
    from knowledge_base.fts_index import _build_document_body

    conn = _db_with_tables()
    _seed_document(conn, "doc-1", "Docker 容器化指南",
                   metadata_json='{"summary": "讲解了容器化的核心概念"}')
    conn.execute(
        "INSERT OR REPLACE INTO documents_body (document_id, body) VALUES (?, ?)",
        ("doc-1", "Docker 是目前最流行的容器运行时之一，广泛应用于微服务部署。"),
    )
    conn.commit()

    row = conn.execute(
        """SELECT d.id, d.title, d.source_type, d.tags, d.metadata_json, d.content_hash,
                  COALESCE(db.body, '') AS body_text
           FROM documents d
           LEFT JOIN documents_body db ON db.document_id = d.id
           WHERE d.id = 'doc-1'"""
    ).fetchone()

    body_text = _build_document_body(row)
    assert "Docker 容器化指南" in body_text  # title
    assert "讲解了容器化的核心概念" in body_text  # metadata
    assert "最流行的容器运行时" in body_text  # actual body from documents_body
    conn.close()


def test_fts_body_without_documents_body_still_has_metadata():
    """Old document without documents_body row should still be searchable by metadata."""
    from knowledge_base.fts_index import _build_document_body

    conn = _db_with_tables()
    _seed_document(conn, "doc-1", "Rust 入门", tags='["编程语言", "Rust"]')

    row = conn.execute(
        """SELECT d.id, d.title, d.source_type, d.tags, d.metadata_json, d.content_hash,
                  COALESCE(db.body, '') AS body_text
           FROM documents d
           LEFT JOIN documents_body db ON db.document_id = d.id
           WHERE d.id = 'doc-1'"""
    ).fetchone()

    body_text = _build_document_body(row)
    assert "Rust 入门" in body_text
    assert "编程语言" in body_text
    conn.close()


# ── write path ─────────────────────────────────────────────────────────

def test_archive_material_document_writes_documents_body():
    """archive_material_document should INSERT OR REPLACE into documents_body."""
    from services.app.knowledge.process import archive_material_document

    conn = _db_with_tables()
    result = archive_material_document(
        conn=conn,
        title="测试文档",
        body="这是文档的完整正文内容。",
        source_type="telegram_note",
        provenance={"url": "https://t.me/test"},
        archive_path="/tmp/test-archive",
        document_id="doc-test-1",
    )
    assert result["status"] == "created"

    row = conn.execute(
        "SELECT body FROM documents_body WHERE document_id = 'doc-test-1'"
    ).fetchone()
    assert row is not None
    assert "完整正文内容" in row["body"]
    conn.close()


def test_save_document_writes_documents_body():
    """save_document should write original_content to documents_body."""
    from unittest.mock import MagicMock
    from knowledge_base.store import save_document

    conn = _db_with_tables()
    save_document(
        conn,
        MagicMock(),
        {
            "title": "Python 协程",
            "url": "https://example.com/coroutine",
            "source_type": "url",
            "content_hash": "coroutine-hash",
            "tags": ["Python"],
            "metadata": {},
        },
        chunks=["分块1", "分块2"],
        embeddings=[[0.1], [0.2]],
        original_content="Python asyncio 协程的完整教程正文。",
    )

    row = conn.execute(
        "SELECT body FROM documents_body WHERE body LIKE '%asyncio%'"
    ).fetchone()
    assert row is not None
    assert "完整教程正文" in row["body"]
    conn.close()


def test_save_document_skips_empty_original_content():
    """Empty original_content should not write to documents_body."""
    from unittest.mock import MagicMock
    from knowledge_base.store import save_document

    conn = _db_with_tables()
    save_document(
        conn,
        MagicMock(),
        {
            "title": "无内容文档",
            "url": "https://example.com/empty",
            "source_type": "url",
            "content_hash": "empty-hash",
            "tags": [],
            "metadata": {},
        },
        chunks=[],
        embeddings=[],
        original_content="",
    )

    row = conn.execute(
        "SELECT COUNT(*) AS cnt FROM documents_body"
    ).fetchone()
    assert row["cnt"] == 0
    conn.close()


# ── FTS sync ───────────────────────────────────────────────────────────

def test_sync_documents_fts_indexes_body_from_side_table():
    """sync_documents_fts_index should include body from documents_body in FTS."""
    from knowledge_base.fts_index import _ensure_documents_fts_table, sync_documents_fts_index

    conn = _db_with_tables()
    _ensure_documents_fts_table(conn)
    _seed_document(conn, "doc-1", "Kubernetes 运维指南", content_hash="k8s-hash")
    conn.execute(
        "INSERT OR REPLACE INTO documents_body (document_id, body) VALUES (?, ?)",
        ("doc-1", "Pod 是 K8s 的最小调度单元，一个 Pod 可以包含多个容器。"),
    )
    conn.commit()

    synced = sync_documents_fts_index(conn)
    conn.commit()
    assert synced == 1

    # Search FTS for content that only appears in documents_body.body
    fts_row = conn.execute(
        "SELECT body FROM documents_fts WHERE documents_fts MATCH ?", ("Pod",)
    ).fetchone()
    assert fts_row is not None
    conn.close()


def test_sync_documents_fts_works_without_documents_body_rows():
    """FTS sync should not break when a document has no documents_body row."""
    from knowledge_base.fts_index import _ensure_documents_fts_table, sync_documents_fts_index

    conn = _db_with_tables()
    _ensure_documents_fts_table(conn)
    _seed_document(conn, "doc-1", "无正文的文档", content_hash="no-body-hash")
    conn.commit()

    synced = sync_documents_fts_index(conn)
    conn.commit()
    assert synced == 1

    # Should still be searchable by title
    fts_row = conn.execute(
        "SELECT body FROM documents_fts WHERE documents_fts MATCH ?", ("无正文",)
    ).fetchone()
    assert fts_row is not None
    conn.close()


def test_sync_documents_fts_tolerates_missing_documents_body_table():
    """Legacy/test DB without documents_body table should still sync FTS."""
    from knowledge_base.fts_index import _ensure_documents_fts_table, sync_documents_fts_index

    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute(
        """
        CREATE TABLE documents (
            id TEXT PRIMARY KEY,
            title TEXT NOT NULL,
            source_type TEXT NOT NULL,
            content_hash TEXT NOT NULL,
            tags TEXT DEFAULT '[]',
            metadata_json TEXT DEFAULT '{}',
            created_at TEXT NOT NULL
        )
        """
    )
    _ensure_documents_fts_table(conn)
    conn.execute(
        "INSERT INTO documents (id, title, source_type, content_hash, created_at) VALUES (?, ?, ?, ?, ?)",
        ("doc-legacy", "Legacy Python 文档", "url", "legacy-hash", "2026-04-18T10:00:00Z"),
    )
    conn.commit()

    synced = sync_documents_fts_index(conn)
    conn.commit()

    assert synced == 1
    fts_row = conn.execute(
        "SELECT body FROM documents_fts WHERE documents_fts MATCH ?",
        ("Legacy",),
    ).fetchone()
    assert fts_row is not None
    conn.close()


def test_sync_fts_detects_body_backfill():
    """After backfill adds body to documents_body, FTS sync should detect the change."""
    from knowledge_base.fts_index import _ensure_documents_fts_table, sync_documents_fts_index

    conn = _db_with_tables()
    _ensure_documents_fts_table(conn)
    _seed_document(conn, "doc-1", "回填检测测试", content_hash="detect-hash")
    conn.commit()

    # First sync: no body yet
    synced = sync_documents_fts_index(conn)
    conn.commit()
    assert synced == 1

    # Search for body-only content should not find it yet
    before = conn.execute(
        "SELECT body FROM documents_fts WHERE documents_fts MATCH ?", ("回填正文",)
    ).fetchone()
    assert before is None

    # Simulate later backfill: body text added to documents_body
    conn.execute(
        "INSERT OR REPLACE INTO documents_body (document_id, body) VALUES (?, ?)",
        ("doc-1", "这是后来回填的正文，包含关键词回填正文。"),
    )
    conn.commit()

    # Second sync: should detect body length change and re-sync
    synced = sync_documents_fts_index(conn)
    conn.commit()
    assert synced == 1, "FTS sync should detect body backfill as a change"

    # Now the body content should be searchable
    after = conn.execute(
        "SELECT body FROM documents_fts WHERE documents_fts MATCH ?", ("回填正文",)
    ).fetchone()
    assert after is not None, "backfilled body text should be in FTS index"

    # Same-length body replacement should also trigger re-sync (sha256 detects content change)
    # "回填正文" = 4 chars, "替换内容" = 4 chars — same length, different content
    conn.execute(
        "UPDATE documents_body SET body = ? WHERE document_id = ?",
        ("这是替换后的正文，包含关键词替换内容。", "doc-1"),
    )
    conn.commit()

    synced = sync_documents_fts_index(conn)
    conn.commit()
    assert synced == 1, "same-length body replacement should trigger FTS re-sync (sha256)"

    # Old keyword should be gone, new keyword should be found
    old_gone = conn.execute(
        "SELECT body FROM documents_fts WHERE documents_fts MATCH ?", ("回填正文",)
    ).fetchone()
    assert old_gone is None, "old body keyword should be gone after replacement"

    new_found = conn.execute(
        "SELECT body FROM documents_fts WHERE documents_fts MATCH ?", ("替换内容",)
    ).fetchone()
    assert new_found is not None, "new body keyword should be in FTS after same-length replacement"
    conn.close()


# ── real init_db tests (catches ordering / upgrade regressions) ──────────

def test_init_db_fresh_creates_documents_body(tmp_path):
    """Fresh init_db() must create documents_body table without errors."""
    import sqlite3 as _sqlite3

    from knowledge_base.store import init_db

    db_path = tmp_path / "fresh_kb.db"
    conn = init_db(str(db_path))

    row = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name='documents_body'"
    ).fetchone()
    assert row is not None, "documents_body table should exist after init_db"

    from knowledge_base.store import KNOWLEDGE_BASE_SCHEMA_VERSION

    # schema version should track the live knowledge-base schema
    ver_row = conn.execute(
        "SELECT version FROM schema_versions WHERE schema_name='knowledge_base.store'"
    ).fetchone()
    assert ver_row is not None
    assert ver_row["version"] == KNOWLEDGE_BASE_SCHEMA_VERSION

    conn.close()


def test_init_db_upgrade_backfills_existing_inbox(tmp_path):
    """Old DB without documents_body: init_db upgrades and backfills from knowledge_inbox."""
    import json
    import sqlite3 as _real_sqlite3

    from knowledge_base.store import KNOWLEDGE_BASE_SCHEMA_VERSION, init_db

    db_path = tmp_path / "upgrade_kb.db"

    # Simulate an old v8 DB: documents + knowledge_inbox tables, but no documents_body
    old_conn = _real_sqlite3.connect(str(db_path))
    old_conn.row_factory = _real_sqlite3.Row
    old_conn.executescript("""
        CREATE TABLE IF NOT EXISTS documents (
            id TEXT PRIMARY KEY, title TEXT NOT NULL, url TEXT DEFAULT '',
            source_type TEXT NOT NULL, content_hash TEXT NOT NULL,
            file_path TEXT DEFAULT '', tags TEXT DEFAULT '[]',
            metadata_json TEXT DEFAULT '{}', chunk_count INTEGER DEFAULT 0,
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS knowledge_inbox (
            id TEXT PRIMARY KEY, source_type TEXT NOT NULL,
            source_channel TEXT DEFAULT '', source_item_id TEXT DEFAULT '',
            title TEXT NOT NULL, url TEXT DEFAULT '',
            content_hash TEXT DEFAULT '', raw_content TEXT DEFAULT '',
            raw_payload_json TEXT DEFAULT '{}', provenance_json TEXT DEFAULT '{}',
            document_id TEXT DEFAULT '',
            route_hint TEXT DEFAULT '', route_decision TEXT DEFAULT '',
            triage_payload_json TEXT DEFAULT '{}',
            priority INTEGER NOT NULL DEFAULT 100, lane TEXT NOT NULL DEFAULT 'routine',
            ingest_status TEXT NOT NULL DEFAULT 'received',
            extract_status TEXT NOT NULL DEFAULT 'pending',
            triage_status TEXT NOT NULL DEFAULT 'pending',
            write_status TEXT NOT NULL DEFAULT 'pending',
            attempt_count INTEGER NOT NULL DEFAULT 0,
            next_retry_at TEXT DEFAULT '',
            claimed_by TEXT DEFAULT '',
            claimed_at TEXT DEFAULT '',
            last_error TEXT DEFAULT '',
            created_at TEXT NOT NULL, updated_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS schema_versions (
            schema_name TEXT PRIMARY KEY, version INTEGER NOT NULL,
            updated_at TEXT DEFAULT CURRENT_TIMESTAMP
        );
        INSERT OR REPLACE INTO schema_versions (schema_name, version)
        VALUES ('knowledge_base.store', 8);
    """)
    old_conn.commit()
    # Seed a document + inbox pair that should be backfilled
    old_conn.execute(
        "INSERT INTO documents (id, title, source_type, content_hash, created_at) "
        "VALUES ('doc-old', '老文档', 'freshrss_knowledge', 'old-hash', '2025-01-01T00:00:00+00:00')"
    )
    old_conn.execute(
        "INSERT INTO knowledge_inbox (id, source_type, title, raw_content, document_id, "
        "ingest_status, extract_status, triage_status, write_status, "
        "created_at, updated_at) "
        "VALUES ('inbox-old', 'freshrss_knowledge', '老文档', '这是需要被回填的正文内容。', 'doc-old', "
        "'done', 'done', 'done', 'done', "
        "'2025-01-01T00:00:00+00:00', '2025-01-01T00:00:00+00:00')"
    )
    old_conn.commit()
    old_conn.close()

    # Run init_db — should upgrade schema v8→v9 and backfill
    conn = init_db(str(db_path))

    # documents_body should now exist with backfilled data
    row = conn.execute(
        "SELECT body FROM documents_body WHERE document_id = 'doc-old'"
    ).fetchone()
    assert row is not None, "backfill should have populated documents_body for doc-old"
    assert "回填的正文内容" in row["body"]

    # Verify schema version bumped to 9
    ver_row = conn.execute(
        "SELECT version FROM schema_versions WHERE schema_name='knowledge_base.store'"
    ).fetchone()
    assert ver_row["version"] == KNOWLEDGE_BASE_SCHEMA_VERSION

    conn.close()
