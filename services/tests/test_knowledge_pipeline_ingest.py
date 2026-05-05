"""Tests for CKR auto-ingest helpers."""

from __future__ import annotations

import sqlite3

from services.app.knowledge_pipeline.ingest import ingest_documents_to_ckr, sync_normalized_items_to_ckr


def test_sync_normalized_items_to_ckr_writes_wave1_objects(tmp_path):
    conn = _init_kb_like_db(tmp_path / "knowledge_base.db")

    result = sync_normalized_items_to_ckr(
        conn=conn,
        normalized_items=[
            {
                "document_id": "doc-1",
                "title": "OpenAI 发布新模型",
                "content": "OpenAI 发布了新的 agent 模型，并强调 CLI-first workflow。",
                "source_type": "daily_briefing_archive",
                "run_id": "run-1",
                "status": "imported",
                "metadata": {"run_id": "run-1"},
            }
        ],
    )

    rows = conn.execute("SELECT object_type, authority_level, status FROM knowledge_objects ORDER BY object_type").fetchall()

    assert result["ingested_documents"] == 1
    assert result["written_objects"] == 4
    assert result["routes"]["knowledge"] == 1
    assert {row["object_type"] for row in rows} == {"claim", "event", "procedure", "topic"}
    assert {row["status"] for row in rows} == {"review_pending"}


def test_ingest_documents_to_ckr_can_mark_topic_research_candidates(tmp_path):
    conn = _init_kb_like_db(tmp_path / "knowledge_base.db")
    conn.execute(
        """
        INSERT INTO documents (
            id, title, url, source_type, content_hash, tags, metadata_json, chunk_count, created_at
        )
        VALUES (?, ?, '', ?, ?, '[]', ?, 1, ?)
        """,
        (
            "doc-topic-1",
            "Research finding",
            "topic_research",
            "hash-topic-1",
            '{"run_id":"run-topic","finding_id":"finding-1"}',
            "2026-04-12T09:00:00+08:00",
        ),
    )
    conn.commit()
    calls = {}

    result = ingest_documents_to_ckr(
        conn=conn,
        documents=[
            {
                "document_id": "doc-topic-1",
                "title": "Research finding",
                "content": "一条值得沉淀的研究发现。",
                "source_type": "topic_research",
                "run_id": "run-topic",
                "metadata": {"finding_id": "finding-1"},
            }
        ],
        fact_db_path=str(tmp_path / "fact.db"),
        topic_research_status_updater=lambda fact_db_path, *, candidate_ids, status, staging_path="": calls.update(
            {
                "fact_db_path": fact_db_path,
                "candidate_ids": candidate_ids,
                "status": status,
                "staging_path": staging_path,
            }
        )
        or len(candidate_ids),
    )

    assert result["candidate_updates"] == 1
    assert calls["candidate_ids"] == ["run-topic:finding-1"]
    assert calls["status"] == "imported_to_ckr"
    assert result["topic_research_backwrite"]["status"] == "applied"
    assert result["topic_research_backwrite"]["updated_count"] == 1


def test_sync_normalized_items_to_ckr_reports_missing_updater_for_topic_research(tmp_path):
    conn = _init_kb_like_db(tmp_path / "knowledge_base.db")

    result = sync_normalized_items_to_ckr(
        conn=conn,
        normalized_items=[
            {
                "document_id": "doc-topic-1",
                "title": "Research finding",
                "content": "一条值得沉淀的研究发现。",
                "source_type": "topic_research",
                "run_id": "run-topic",
                "status": "imported",
                "metadata": {"finding_id": "finding-1"},
            }
        ],
        fact_db_path=str(tmp_path / "fact.db"),
        topic_research_status_updater=None,
    )

    assert result["candidate_updates"] == 0
    assert result["topic_research_backwrite"]["status"] == "skipped_missing_updater"
    assert result["topic_research_backwrite"]["candidate_count"] == 1


def _init_kb_like_db(db_path):
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute(
        """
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
            reviewed_by TEXT DEFAULT '',
            reviewed_at TEXT DEFAULT '',
            review_note TEXT DEFAULT '',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE knowledge_relations (
            id TEXT PRIMARY KEY,
            subject_id TEXT NOT NULL,
            relation_type TEXT NOT NULL,
            object_id TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE documents (
            id TEXT PRIMARY KEY,
            title TEXT NOT NULL,
            url TEXT DEFAULT '',
            source_type TEXT NOT NULL,
            content_hash TEXT NOT NULL,
            tags TEXT DEFAULT '[]',
            metadata_json TEXT DEFAULT '{}',
            chunk_count INTEGER DEFAULT 0,
            created_at TEXT NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE knowledge_index_dirty (
            object_id TEXT PRIMARY KEY,
            mutation_type TEXT NOT NULL,
            changed_at TEXT NOT NULL,
            retry_count INTEGER NOT NULL DEFAULT 0,
            last_error TEXT DEFAULT ''
        )
        """
    )
    conn.commit()
    return conn
