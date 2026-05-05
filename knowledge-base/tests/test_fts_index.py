import importlib.util
from pathlib import Path
import sqlite3
from unittest.mock import MagicMock


def _seed_document(conn, title: str, content_hash: str, metadata: dict | None = None) -> str:
    from knowledge_base.store import save_document

    return save_document(
        conn,
        MagicMock(),
        {
            "title": title,
            "url": f"https://example.com/{content_hash}",
            "source_type": "url",
            "content_hash": content_hash,
            "tags": ["kb"],
            "metadata": metadata or {},
        },
        [title],
        [[0.1, 0.2, 0.3]],
    )


def test_ensure_fts_creates_virtual_table(tmp_path):
    from knowledge_base.fts_index import ensure_fts_index
    from knowledge_base.store import init_db

    db_path = str(tmp_path / "knowledge.db")
    conn = init_db(db_path)
    conn.close()

    ensure_fts_index(db_path)

    with sqlite3.connect(db_path) as check_conn:
        row = check_conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name = 'documents_fts'"
        ).fetchone()

    assert row is not None


def test_fts_search_finds_keyword_match(tmp_path):
    from knowledge_base.fts_index import ensure_fts_index, fts_search, sync_fts_index
    from knowledge_base.store import init_db

    db_path = str(tmp_path / "knowledge.db")
    conn = init_db(db_path)
    python_doc_id = _seed_document(conn, "Python 异步指南", "python-guide")
    _seed_document(conn, "Go 并发入门", "go-guide")
    conn.close()

    ensure_fts_index(db_path)
    sync_fts_index(db_path)
    results = fts_search(db_path, "Python")

    assert results
    assert results[0]["document_id"] == python_doc_id
    assert results[0]["title"] == "Python 异步指南"


def test_fts_search_returns_bm25_ranked(tmp_path):
    from knowledge_base.fts_index import ensure_fts_index, fts_search, sync_fts_index
    from knowledge_base.store import init_db

    db_path = str(tmp_path / "knowledge.db")
    conn = init_db(db_path)
    _seed_document(
        conn,
        "Python Python 实战",
        "python-strong",
        metadata={"summary": "Python 关键字重复出现 Python"},
    )
    _seed_document(conn, "Python 入门", "python-basic")
    conn.close()

    ensure_fts_index(db_path)
    sync_fts_index(db_path)
    results = fts_search(db_path, "Python")

    assert len(results) == 2
    assert results[0]["title"] == "Python Python 实战"
    assert results[0]["score"] >= results[1]["score"]


def test_sync_fts_index_counts(tmp_path):
    from knowledge_base.fts_index import ensure_fts_index, sync_fts_index
    from knowledge_base.store import init_db

    db_path = str(tmp_path / "knowledge.db")
    conn = init_db(db_path)
    _seed_document(conn, "Alpha", "alpha")
    _seed_document(conn, "Beta", "beta")
    conn.close()

    ensure_fts_index(db_path)

    assert sync_fts_index(db_path) == 2
    assert sync_fts_index(db_path) == 0


# ── trigram tokenizer + LIKE fallback for CJK queries ────────────────


def _seed_document_with_metadata(conn, title: str, content_hash: str, summary: str) -> str:
    from knowledge_base.store import save_document

    return save_document(
        conn,
        MagicMock(),
        {
            "title": title,
            "url": f"https://example.com/{content_hash}",
            "source_type": "url",
            "content_hash": content_hash,
            "tags": ["news"],
            "metadata": {"summary": summary},
        },
        [title, summary],
        [[0.1, 0.2, 0.3], [0.4, 0.5, 0.6]],
    )


def test_fts_search_readonly_long_chinese_token_via_trigram(tmp_path):
    """≥3 字符中文 query (e.g. '马斯克') 走 trigram FTS。"""
    import sqlite3

    from knowledge_base.fts_index import (
        ensure_fts_index,
        fts_search_readonly,
        sync_fts_index,
    )
    from knowledge_base.store import init_db

    db_path = str(tmp_path / "knowledge.db")
    conn = init_db(db_path)
    target_id = _seed_document_with_metadata(
        conn, "马斯克起诉 OpenAI", "musk-openai", "案件最新进展与法律分析"
    )
    _seed_document_with_metadata(conn, "Go 并发入门", "go-guide", "concurrency primer")
    conn.close()

    ensure_fts_index(db_path)
    sync_fts_index(db_path)

    with sqlite3.connect(db_path) as check:
        check.row_factory = sqlite3.Row
        results = fts_search_readonly(check, "马斯克")

    assert any(r["document_id"] == target_id for r in results), results


def test_fts_search_readonly_short_chinese_token_via_like_fallback(tmp_path):
    """<3 字符中文 query (e.g. '苹果') 走 LIKE %tok% 兜底。"""
    import sqlite3

    from knowledge_base.fts_index import (
        ensure_fts_index,
        fts_search_readonly,
        sync_fts_index,
    )
    from knowledge_base.store import init_db

    db_path = str(tmp_path / "knowledge.db")
    conn = init_db(db_path)
    target_id = _seed_document_with_metadata(
        conn, "苹果公司发布新 App", "apple-app", "Apple 发布新产品"
    )
    _seed_document_with_metadata(conn, "Tesla earnings", "tesla", "earnings call")
    conn.close()

    ensure_fts_index(db_path)
    sync_fts_index(db_path)

    with sqlite3.connect(db_path) as check:
        check.row_factory = sqlite3.Row
        for q in ("苹果", "发布"):
            results = fts_search_readonly(check, q)
            assert any(r["document_id"] == target_id for r in results), (q, results)


def test_fts_search_readonly_ascii_token_via_trigram(tmp_path):
    """≥3 字符 ASCII query (e.g. 'OpenAI') 走 trigram FTS。"""
    import sqlite3

    from knowledge_base.fts_index import (
        ensure_fts_index,
        fts_search_readonly,
        sync_fts_index,
    )
    from knowledge_base.store import init_db

    db_path = str(tmp_path / "knowledge.db")
    conn = init_db(db_path)
    target_id = _seed_document_with_metadata(
        conn, "马斯克起诉 OpenAI", "musk-openai", "details"
    )
    _seed_document_with_metadata(conn, "Tesla earnings", "tesla", "earnings call")
    conn.close()

    ensure_fts_index(db_path)
    sync_fts_index(db_path)

    with sqlite3.connect(db_path) as check:
        check.row_factory = sqlite3.Row
        results = fts_search_readonly(check, "OpenAI")

    assert any(r["document_id"] == target_id for r in results), results


def test_search_knowledge_object_fts_readonly_short_chinese_token(tmp_path):
    """KO FTS 短中文 query 也走 LIKE 兜底。"""
    import sqlite3
    import uuid

    from knowledge_base.fts_index import (
        ensure_fts_index,
        search_knowledge_object_fts_readonly,
        sync_fts_index,
    )
    from knowledge_base.store import init_db

    db_path = str(tmp_path / "knowledge.db")
    conn = init_db(db_path)
    conn.close()

    # Insert one promoted KO directly via SQL — no need to spin up the full
    # extract/triage/write pipeline for a search-layer test.
    with sqlite3.connect(db_path) as conn:
        target_id = str(uuid.uuid4())
        conn.execute(
            """
            INSERT INTO knowledge_objects (
                id, object_type, title, canonical_text,
                authority_level, confidence, primary_topic,
                facets_json, source_refs_json, status,
                created_at, updated_at, processing_status,
                governance_status, index_sync_status
            ) VALUES (?, 'topic', ?, ?, 'compiled', 'high', ?,
                      '{}', '[]', 'active',
                      '2026-04-28T00:00:00+00:00',
                      '2026-04-28T00:00:00+00:00',
                      'completed', 'promoted', 'pending')
            """,
            (target_id, "苹果发布新 iPhone", "苹果公司今日发布新一代手机", "Apple"),
        )
        conn.commit()

    ensure_fts_index(db_path)
    # sync KO FTS so trigram-eligible queries still work; but '苹果' goes via LIKE.
    from knowledge_base.fts_index import sync_knowledge_object_fts_index

    with sqlite3.connect(db_path) as conn:
        conn.row_factory = sqlite3.Row
        sync_knowledge_object_fts_index(conn)
        conn.commit()

    with sqlite3.connect(db_path) as check:
        check.row_factory = sqlite3.Row
        results = search_knowledge_object_fts_readonly(check, "苹果")

    assert any(r["knowledge_id"] == target_id for r in results), results


def test_rebuild_fts_indexes_switches_tokenizer(tmp_path):
    """Migration helper drops legacy FTS table and recreates with trigram."""
    import sqlite3

    from knowledge_base.fts_index import (
        FTS_TABLE_NAME,
        rebuild_fts_indexes_with_current_tokenizer,
    )
    from knowledge_base.store import init_db

    db_path = str(tmp_path / "knowledge.db")
    conn = init_db(db_path)
    _seed_document_with_metadata(conn, "苹果发布新 App", "apple", "summary")
    conn.close()

    # Manually create a *legacy* unicode61 FTS table to simulate pre-migration state.
    with sqlite3.connect(db_path) as setup:
        setup.execute(
            f"""
            CREATE VIRTUAL TABLE {FTS_TABLE_NAME} USING fts5(
                document_id UNINDEXED,
                content_hash UNINDEXED,
                title,
                body,
                tokenize='unicode61'
            )
            """
        )
        setup.commit()
        # Confirm legacy tokenizer
        sql_row = setup.execute(
            f"SELECT sql FROM sqlite_master WHERE name='{FTS_TABLE_NAME}'"
        ).fetchone()
        assert "unicode61" in sql_row[0]

    with sqlite3.connect(db_path) as conn:
        conn.row_factory = sqlite3.Row
        report = rebuild_fts_indexes_with_current_tokenizer(conn)

    assert report["documents_fts_synced"] >= 1

    with sqlite3.connect(db_path) as check:
        sql_row = check.execute(
            f"SELECT sql FROM sqlite_master WHERE name='{FTS_TABLE_NAME}'"
        ).fetchone()
        assert "trigram" in sql_row[0]
        assert "unicode61" not in sql_row[0]


def test_fts_trigram_migration_script_uses_row_backed_connection(tmp_path):
    """Script-level regression: KO sync requires sqlite3.Row-style access."""
    from knowledge_base.store import init_db, upsert_knowledge_object

    db_path = str(tmp_path / "knowledge.db")
    conn = init_db(db_path)
    upsert_knowledge_object(
        conn,
        object_type="claim",
        title="苹果发布新模型",
        canonical_text="苹果模型摘要",
        authority_level="compiled",
        primary_topic="technology",
        source_refs=[{"document_id": "doc-1"}],
        status="review_pending",
    )
    conn.close()

    script_path = Path(__file__).resolve().parents[2] / "scripts" / "migrations" / "2026_04_fts_trigram_rebuild.py"
    spec = importlib.util.spec_from_file_location("fts_trigram_rebuild_migration", script_path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    assert module.main([db_path]) == 0

    with sqlite3.connect(db_path) as check:
        synced = check.execute("SELECT COUNT(*) FROM knowledge_objects_fts").fetchone()[0]
    assert synced == 1



def test_fts_search_write_path_short_chinese_token_via_like_fallback(tmp_path):
    """write-path fts_search(db_path, ...) 也必须对短中文走 LIKE 兜底，
    保证 retriever / RAG 路径与 WebUI 只读路径行为一致。"""
    from knowledge_base.fts_index import ensure_fts_index, fts_search, sync_fts_index
    from knowledge_base.store import init_db

    db_path = str(tmp_path / "knowledge.db")
    conn = init_db(db_path)
    target_id = _seed_document_with_metadata(
        conn, "苹果公司发布新 App", "apple-app", "Apple 发布"
    )
    _seed_document_with_metadata(conn, "Tesla earnings", "tesla", "earnings")
    conn.close()

    ensure_fts_index(db_path)
    sync_fts_index(db_path)

    for q in ("苹果", "发布"):
        results = fts_search(db_path, q)
        assert any(r["document_id"] == target_id for r in results), (q, results)


def test_search_knowledge_object_fts_write_path_short_chinese_token(tmp_path):
    """KO 写路径短中文 query 也必须走 LIKE 兜底（retriever 入口用的就是这个版本）。"""
    import sqlite3
    import uuid

    from knowledge_base.fts_index import (
        ensure_fts_index,
        search_knowledge_object_fts,
        sync_knowledge_object_fts_index,
    )
    from knowledge_base.store import init_db

    db_path = str(tmp_path / "knowledge.db")
    conn = init_db(db_path)
    conn.close()

    with sqlite3.connect(db_path) as conn:
        target_id = str(uuid.uuid4())
        conn.execute(
            """
            INSERT INTO knowledge_objects (
                id, object_type, title, canonical_text,
                authority_level, confidence, primary_topic,
                facets_json, source_refs_json, status,
                created_at, updated_at, processing_status,
                governance_status, index_sync_status
            ) VALUES (?, 'topic', ?, ?, 'compiled', 'high', ?,
                      '{}', '[]', 'active',
                      '2026-04-28T00:00:00+00:00',
                      '2026-04-28T00:00:00+00:00',
                      'completed', 'promoted', 'pending')
            """,
            (target_id, "苹果发布新 iPhone", "苹果公司今日发布新一代手机", "Apple"),
        )
        conn.commit()

    ensure_fts_index(db_path)
    with sqlite3.connect(db_path) as conn:
        conn.row_factory = sqlite3.Row
        sync_knowledge_object_fts_index(conn)
        conn.commit()

    with sqlite3.connect(db_path) as check:
        check.row_factory = sqlite3.Row
        results = search_knowledge_object_fts(check, "苹果")

    assert any(r["knowledge_id"] == target_id for r in results), results


def test_like_fallback_escapes_sql_wildcards(tmp_path):
    """LIKE 兜底必须 escape `_` 和 `%`，否则 token 'a_b' 会匹配 'aXb' 等无关行。"""
    import sqlite3

    from knowledge_base.fts_index import (
        ensure_fts_index,
        fts_search_readonly,
        sync_fts_index,
    )
    from knowledge_base.store import init_db

    db_path = str(tmp_path / "knowledge.db")
    conn = init_db(db_path)
    literal_id = _seed_document_with_metadata(conn, "a_b", "literal-underscore", "x")
    decoy_id = _seed_document_with_metadata(conn, "aXb", "decoy-underscore", "x")
    conn.close()

    ensure_fts_index(db_path)
    sync_fts_index(db_path)

    with sqlite3.connect(db_path) as check:
        check.row_factory = sqlite3.Row
        # 'a_b' is 3 chars → would normally go via trigram. Force LIKE path by
        # querying a token that includes a 2-char piece via mixed query.
        # Simpler: query the literal 2-char fragment 'a_' which contains the
        # SQL wildcard — must NOT match decoy 'aXb'.
        results = fts_search_readonly(check, "a_")
        ids = {r["document_id"] for r in results}

    assert literal_id in ids, f"literal 'a_' should match: {ids}"
    assert decoy_id not in ids, f"decoy 'aXb' must NOT match (escape failure): {ids}"
