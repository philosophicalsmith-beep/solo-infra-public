"""Tests for knowledge_index_sync — dirty flag + FTS refresh."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone

import pytest

from services.app.knowledge_index_sync import (
    mark_index_dirty,
    get_dirty_objects,
    clear_dirty_flags,
    inspect_index_sync_state,
    reconcile_index_sync_state,
    refresh_index,
    _ensure_dirty_table,
)


@pytest.fixture
def conn():
    """In-memory SQLite with knowledge_objects + dirty flag tables."""
    c = sqlite3.connect(":memory:")
    c.row_factory = sqlite3.Row
    c.execute("""
        CREATE TABLE knowledge_objects (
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
            index_sync_status TEXT NOT NULL DEFAULT 'pending',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
    """)
    # Dirty flag table (normally created by knowledge_base.store.init_db)
    c.execute("""
        CREATE TABLE knowledge_index_dirty (
            object_id TEXT PRIMARY KEY,
            dirty_since TEXT NOT NULL,
            mutation_type TEXT NOT NULL DEFAULT 'upsert'
        )
    """)
    c.commit()
    return c


def test_mark_and_get_dirty(conn):
    now = datetime(2026, 4, 18, 10, 0, tzinfo=timezone.utc)
    marked = mark_index_dirty(conn, object_ids=["obj-1", "obj-2"], now=now)
    conn.commit()
    assert marked == 2

    dirty = get_dirty_objects(conn)
    assert len(dirty) == 2
    ids = {d["object_id"] for d in dirty}
    assert ids == {"obj-1", "obj-2"}


def test_mark_dirty_replaces_on_conflict(conn):
    now1 = datetime(2026, 4, 18, 10, 0, tzinfo=timezone.utc)
    now2 = datetime(2026, 4, 18, 11, 0, tzinfo=timezone.utc)
    mark_index_dirty(conn, object_ids=["obj-1"], mutation_type="upsert", now=now1)
    mark_index_dirty(conn, object_ids=["obj-1"], mutation_type="delete", now=now2)
    conn.commit()

    dirty = get_dirty_objects(conn)
    assert len(dirty) == 1
    assert dirty[0]["mutation_type"] == "delete"
    assert "2026-04-18T11" in dirty[0]["dirty_since"]


def test_clear_dirty_flags(conn):
    mark_index_dirty(conn, object_ids=["obj-1", "obj-2", "obj-3"])
    conn.commit()

    cleared = clear_dirty_flags(conn, object_ids=["obj-1", "obj-3"])
    conn.commit()
    assert cleared == 2

    remaining = get_dirty_objects(conn)
    assert len(remaining) == 1
    assert remaining[0]["object_id"] == "obj-2"


def test_mark_dirty_skips_empty_ids(conn):
    marked = mark_index_dirty(conn, object_ids=["", None, "obj-1"])
    assert marked == 1


def test_get_dirty_objects_empty(conn):
    dirty = get_dirty_objects(conn)
    assert dirty == []


def test_refresh_index_no_dirty_objects(conn):
    report = refresh_index(conn)
    assert report["dirty_count"] == 0
    assert report["fts_synced"] == 0
    assert report["errors"] == []


def test_refresh_index_with_dirty_objects(conn):
    # Insert a real knowledge_object
    conn.execute("""
        INSERT INTO knowledge_objects (id, object_type, title, canonical_text,
            status, created_at, updated_at)
        VALUES ('ko-1', 'claim', 'Test Claim', 'This is a test claim body.',
            'shadow', '2026-04-18T10:00:00Z', '2026-04-18T10:00:00Z')
    """)
    conn.commit()

    mark_index_dirty(conn, object_ids=["ko-1"])
    conn.commit()

    report = refresh_index(conn)
    assert report["dirty_count"] == 1
    assert report["fts_synced"] >= 1
    assert report["flags_cleared"] == 1
    assert report["errors"] == []

    # Dirty flags should be cleared
    remaining = get_dirty_objects(conn)
    assert len(remaining) == 0


def test_refresh_index_idempotent(conn):
    conn.execute("""
        INSERT INTO knowledge_objects (id, object_type, title, canonical_text,
            status, created_at, updated_at)
        VALUES ('ko-2', 'topic', 'Test Topic', 'Topic body.',
            'shadow', '2026-04-18T10:00:00Z', '2026-04-18T10:00:00Z')
    """)
    conn.commit()

    mark_index_dirty(conn, object_ids=["ko-2"])
    conn.commit()

    r1 = refresh_index(conn)
    r2 = refresh_index(conn)

    assert r1["dirty_count"] == 1
    assert r2["dirty_count"] == 0  # flags cleared after first refresh


def test_refresh_index_syncs_vector_surface_when_runtime_config_present(conn, monkeypatch, tmp_path):
    vector_path = tmp_path / "vectors"
    vector_path.mkdir()  # must exist so path-existence guard passes
    conn.execute("""
        INSERT INTO knowledge_objects (id, object_type, title, canonical_text,
            authority_level, source_refs_json, status, created_at, updated_at)
        VALUES ('ko-vec-1', 'claim', 'Vector Claim', 'This is vector synced.',
            'compiled', '[{\"document_id\":\"doc-1\",\"source_type\":\"freshrss_knowledge\"}]',
            'shadow', '2026-04-18T10:00:00Z', '2026-04-18T10:00:00Z')
    """)
    conn.commit()
    mark_index_dirty(conn, object_ids=["ko-vec-1"])
    conn.commit()

    added: dict = {}

    class _Collection:
        def delete(self, *, where):
            assert where == {"knowledge_id": "ko-vec-1"}

        def add(self, *, ids, embeddings, documents, metadatas):
            added["ids"] = ids
            added["embeddings"] = embeddings
            added["documents"] = documents
            added["metadatas"] = metadatas

    monkeypatch.setattr(
        "knowledge_base.store.init_vector_store",
        lambda persist_path: _Collection(),
    )
    monkeypatch.setattr(
        "knowledge_base.embedder.embed_texts",
        lambda texts, api_key, model, base_url, provider=None: [[0.1, 0.2] for _ in texts],
    )

    report = refresh_index(
        conn,
        runtime_config={
            "vector_store_path": str(vector_path),
            "embedding_api_key": "sk-test",
            "embedding_model": "test-embed",
            "embedding_base_url": "https://example.test/v1",
        },
    )

    assert report["vector_status"] == "ok"
    assert report["vector_synced"] == 1
    assert report["flags_cleared"] == 1
    assert added["metadatas"][0]["knowledge_id"] == "ko-vec-1"
    assert added["metadatas"][0]["object_type"] == "claim"
    assert added["metadatas"][0]["source_ref_count"] == 1
    assert added["metadatas"][0]["source_ref_document_ids"] == "doc-1"
    assert json.loads(added["metadatas"][0]["source_refs_json"])[0]["document_id"] == "doc-1"


def test_refresh_index_skips_vector_without_embedding_key(conn, tmp_path):
    vector_path = tmp_path / "vectors"
    vector_path.mkdir()  # path must exist so path check passes, API key check fires
    conn.execute("""
        INSERT INTO knowledge_objects (id, object_type, title, canonical_text,
            status, created_at, updated_at)
        VALUES ('ko-skip-1', 'claim', 'Skip Vector', 'Body',
            'shadow', '2026-04-18T10:00:00Z', '2026-04-18T10:00:00Z')
    """)
    conn.commit()
    mark_index_dirty(conn, object_ids=["ko-skip-1"])
    conn.commit()

    report = refresh_index(
        conn,
        runtime_config={"vector_store_path": str(vector_path)},
    )

    assert report["vector_status"] == "skipped"
    assert report["vector_reason"] == "embedding_api_key_missing"
    assert report["vector_synced"] == 0
    assert report["flags_cleared"] == 0
    assert report["errors"] == ["vector_sync_skipped:embedding_api_key_missing"]
    row = conn.execute(
        "SELECT index_sync_status FROM knowledge_objects WHERE id = ?",
        ("ko-skip-1",),
    ).fetchone()
    assert row["index_sync_status"] == "failed"
    assert get_dirty_objects(conn)[0]["object_id"] == "ko-skip-1"


def test_refresh_index_syncs_documents_fts_even_without_dirty_objects(conn):
    """P0-1 回归：documents 表更新但无 CKR dirty 时，refresh_index 仍应同步 documents_fts。

    历史 bug：refresh_index 只在 dirty 列表非空时跑 FTS sync，导致 568 文档全部漏入
    documents_fts，人类搜索全空。本测试锁住 documents 同步是 indexer worker 的独立轨道。
    """
    # 构造最小 documents 表与 documents_fts 虚拟表
    conn.execute(
        """
        CREATE TABLE documents (
            id TEXT PRIMARY KEY,
            title TEXT NOT NULL,
            url TEXT,
            source_type TEXT,
            content_hash TEXT,
            tags TEXT DEFAULT '[]',
            metadata_json TEXT DEFAULT '{}',
            created_at TEXT NOT NULL
        )
        """
    )
    conn.execute(
        """
        INSERT INTO documents (id, title, source_type, content_hash, created_at)
        VALUES
            ('doc-1', 'Alpha 文档', 'url', 'hash-1', '2026-04-18T10:00:00Z'),
            ('doc-2', 'Beta 文档', 'url', 'hash-2', '2026-04-18T10:01:00Z')
        """
    )
    conn.commit()

    report = refresh_index(conn)

    assert report["dirty_count"] == 0, "本场景无 CKR dirty"
    assert report["documents_fts_synced"] == 2, "两条 document 应被同步入 documents_fts"
    assert report["errors"] == []

    # documents_fts 表应已建立并入库 2 条
    fts_count = conn.execute("SELECT COUNT(*) FROM documents_fts").fetchone()[0]
    assert fts_count == 2

    # 再跑一次应当幂等（无改动 → 0 条）
    report2 = refresh_index(conn)
    assert report2["documents_fts_synced"] == 0


def test_refresh_index_updates_object_index_sync_status(conn):
    conn.execute("""
        INSERT INTO knowledge_objects (id, object_type, title, canonical_text,
            status, index_sync_status, created_at, updated_at)
        VALUES ('ko-sync-1', 'claim', 'Sync Claim', 'Body',
            'shadow', 'pending', '2026-04-18T10:00:00Z', '2026-04-18T10:00:00Z')
    """)
    conn.commit()

    mark_index_dirty(conn, object_ids=["ko-sync-1"])
    conn.commit()

    report = refresh_index(conn)
    row = conn.execute(
        "SELECT index_sync_status FROM knowledge_objects WHERE id = ?",
        ("ko-sync-1",),
    ).fetchone()

    assert report["flags_cleared"] == 1
    assert row is not None
    assert row["index_sync_status"] == "synced"


def test_inspect_index_sync_state_reports_pending_without_dirty_missing_fts(conn):
    conn.execute("""
        INSERT INTO knowledge_objects (id, object_type, title, canonical_text,
            status, index_sync_status, created_at, updated_at)
        VALUES ('ko-orphan-pending', 'claim', 'Orphan Pending', 'Body',
            'shadow', 'pending', '2026-04-18T10:00:00Z', '2026-04-18T10:00:00Z')
    """)
    conn.commit()

    report = inspect_index_sync_state(conn)
    reconcile_report = reconcile_index_sync_state(conn)
    row = conn.execute(
        "SELECT index_sync_status FROM knowledge_objects WHERE id = ?",
        ("ko-orphan-pending",),
    ).fetchone()

    assert report["pending_without_dirty_count"] == 1
    assert report["missing_fts_count"] == 1
    assert report["matching_fts_count"] == 0
    assert reconcile_report["reconciled_count"] == 0
    assert row["index_sync_status"] == "pending"


def test_refresh_index_reconciles_pending_without_dirty_after_verified_fts_sync(conn):
    """Worker 漏扫场景：KO 状态 pending，但 dirty queue 为空。

    refresh_index 先同步 KO FTS，再只把 FTS content_hash 已匹配的 pending KO
    标记为 synced，避免粗暴 pending -> synced。
    """
    conn.execute("""
        INSERT INTO knowledge_objects (id, object_type, title, canonical_text,
            status, index_sync_status, created_at, updated_at)
        VALUES ('ko-reconcile-1', 'claim', 'Reconcile Claim', 'Body',
            'shadow', 'pending', '2026-04-18T10:00:00Z', '2026-04-18T10:00:00Z')
    """)
    conn.commit()

    assert get_dirty_objects(conn) == []
    report = refresh_index(conn)
    row = conn.execute(
        "SELECT index_sync_status FROM knowledge_objects WHERE id = ?",
        ("ko-reconcile-1",),
    ).fetchone()

    assert report["dirty_count"] == 0
    assert report["fts_synced"] == 1
    assert report["pending_without_dirty_count"] == 1
    assert report["index_status_reconciled"] == 1
    assert row["index_sync_status"] == "synced"


# ---------------------------------------------------------------------------
# P1-2: vector path health / missing-path tests
# ---------------------------------------------------------------------------

from services.app.knowledge_index_sync import (
    check_vector_path_health,
    sync_vector_for_objects,
)


def test_sync_vector_skips_and_warns_when_path_not_found(conn, caplog, tmp_path):
    """sync_vector_for_objects must warn and return skipped when configured path doesn't exist."""
    import logging

    missing = str(tmp_path / "nonexistent_vectors")
    config = {"vector_store_path": missing, "embedding_api_key": "sk-test"}

    with caplog.at_level(logging.WARNING, logger="services.app.knowledge.index_sync"):
        report = sync_vector_for_objects(conn, dirty_items=[], runtime_config=config)

    assert report["status"] == "skipped"
    assert report["reason"] == "vector_store_path_not_found"
    warnings = [r.message for r in caplog.records if "vector_path_not_found" in r.message]
    assert warnings, "expected a vector_path_not_found warning"
    assert missing in warnings[0]


def test_refresh_index_marks_failed_when_vector_path_not_found(conn):
    """When vector_store_path is configured but missing, refresh must mark KO as failed."""
    conn.execute("""
        INSERT INTO knowledge_objects (id, object_type, title, canonical_text,
            status, index_sync_status, created_at, updated_at)
        VALUES ('ko-v1', 'claim', 'C', 'body',
            'shadow', 'pending', '2026-04-18T10:00:00Z', '2026-04-18T10:00:00Z')
    """)
    conn.commit()
    mark_index_dirty(conn, object_ids=["ko-v1"])
    conn.commit()

    report = refresh_index(
        conn,
        runtime_config={"vector_store_path": "/tmp/does_not_exist_for_test_xyz"},
    )

    assert report["vector_status"] == "skipped"
    assert report["vector_reason"] == "vector_store_path_not_found"
    # Dirty flags must NOT be cleared (item stays dirty)
    assert get_dirty_objects(conn), "dirty flags should remain when vector path missing"
    # index_sync_status must be 'failed'
    row = conn.execute(
        "SELECT index_sync_status FROM knowledge_objects WHERE id = ?",
        ("ko-v1",),
    ).fetchone()
    assert row["index_sync_status"] == "failed"


def test_refresh_index_success_clears_dirty_and_marks_synced(conn):
    """When no vector_store_path is required, a successful refresh marks synced + clears dirty."""
    conn.execute("""
        INSERT INTO knowledge_objects (id, object_type, title, canonical_text,
            status, index_sync_status, created_at, updated_at)
        VALUES ('ko-fts1', 'topic', 'T', 'body',
            'shadow', 'pending', '2026-04-18T10:00:00Z', '2026-04-18T10:00:00Z')
    """)
    conn.commit()
    mark_index_dirty(conn, object_ids=["ko-fts1"])
    conn.commit()

    report = refresh_index(conn)  # no vector_store_path → FTS-only

    assert report["dirty_count"] == 1
    assert report["flags_cleared"] == 1
    assert get_dirty_objects(conn) == []
    row = conn.execute(
        "SELECT index_sync_status FROM knowledge_objects WHERE id = ?",
        ("ko-fts1",),
    ).fetchone()
    assert row["index_sync_status"] == "synced"


def test_check_vector_path_health_not_configured():
    health = check_vector_path_health({})
    assert health["status"] == "not_configured"
    assert not health["path_exists"]


def test_check_vector_path_health_path_not_found(tmp_path):
    missing = str(tmp_path / "no_such_dir")
    health = check_vector_path_health({"vector_store_path": missing})
    assert health["status"] == "path_not_found"
    assert not health["path_exists"]
    assert missing in health["detail"]


def test_check_vector_path_health_ok(tmp_path):
    (tmp_path / "vectors").mkdir()
    health = check_vector_path_health({"vector_store_path": str(tmp_path / "vectors")})
    assert health["status"] == "ok"
    assert health["path_exists"]
