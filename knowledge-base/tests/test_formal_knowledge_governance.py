"""Tests for formal knowledge governance helpers."""

import sqlite3
from datetime import datetime

from knowledge_base.store import (
    apply_formal_knowledge_decision,
    init_db,
    list_formal_knowledge_candidates,
)


def test_list_formal_knowledge_candidates_returns_reviewable_items(tmp_path):
    db_path = tmp_path / "knowledge_base.db"
    conn = init_db(str(db_path))
    _insert_document(
        conn,
        doc_id="wiki-1",
        title="Wiki page",
        source_type="wiki_compiled",
        metadata={"promotion_status": "published"},
    )
    _insert_document(
        conn,
        doc_id="report-1",
        title="Research report",
        source_type="topic_research_report",
        metadata={"promotion_status": "formalized"},
    )
    _insert_document(
        conn,
        doc_id="briefing-1",
        title="Briefing note",
        source_type="daily_briefing_archive",
        metadata={},
    )
    _insert_document(
        conn,
        doc_id="wiki-accepted",
        title="Accepted wiki",
        source_type="wiki_compiled",
        metadata={"promotion_status": "published", "authority_level": "promoted", "formal_knowledge_status": "accepted"},
    )

    items = list_formal_knowledge_candidates(conn, limit=10)

    assert [item["id"] for item in items] == ["wiki-1", "report-1", "wiki-accepted"]
    assert items[0]["authority_level"] == "compiled"
    assert items[0]["formal_knowledge_status"] == "pending_review"
    assert items[0]["recommended_decision"] == "accept"
    assert items[1]["authority_level"] == "raw"
    assert items[1]["recommended_decision"] == "accept"
    assert items[2]["formal_knowledge_status"] == "accepted"
    assert items[2]["authority_level"] == "promoted"


def test_apply_formal_knowledge_decision_updates_metadata_and_authority(tmp_path):
    db_path = tmp_path / "knowledge_base.db"
    conn = init_db(str(db_path))
    _insert_document(
        conn,
        doc_id="wiki-1",
        title="Wiki page",
        source_type="wiki_compiled",
        metadata={"promotion_status": "published"},
    )

    updated = apply_formal_knowledge_decision(
        conn,
        "wiki-1",
        decision="accept",
        reviewed_by="operator",
        review_note="promote to formal knowledge",
        now=datetime(2026, 4, 11, 18, 30, 0),
    )

    assert updated["authority_level"] == "promoted"
    assert updated["formal_knowledge_status"] == "accepted"
    assert updated["metadata"]["formal_reviewed_by"] == "operator"
    assert updated["metadata"]["formal_review_note"] == "promote to formal knowledge"
    assert updated["metadata"]["formal_promoted_at"] == "2026-04-11T18:30:00"


def test_apply_formal_knowledge_reject_downgrades_authority_without_losing_review_state(tmp_path):
    db_path = tmp_path / "knowledge_base.db"
    conn = init_db(str(db_path))
    _insert_document(
        conn,
        doc_id="wiki-1",
        title="Wiki page",
        source_type="wiki_compiled",
        metadata={
            "promotion_status": "published",
            "authority_level": "promoted",
            "formal_knowledge_status": "accepted",
            "formal_promoted_at": "2026-04-10T10:00:00",
        },
    )

    updated = apply_formal_knowledge_decision(
        conn,
        "wiki-1",
        decision="reject",
        reviewed_by="operator",
        review_note="needs more curation",
        now=datetime(2026, 4, 11, 18, 31, 0),
    )

    assert updated["authority_level"] == "compiled"
    assert updated["formal_knowledge_status"] == "rejected"
    assert "formal_promoted_at" not in updated["metadata"]


def _insert_document(
    conn: sqlite3.Connection,
    *,
    doc_id: str,
    title: str,
    source_type: str,
    metadata: dict,
) -> None:
    conn.execute(
        """
        INSERT INTO documents (
            id, title, url, source_type, content_hash, tags, metadata_json, chunk_count, created_at
        )
        VALUES (?, ?, '', ?, ?, '[]', ?, 1, ?)
        """,
        (
            doc_id,
            title,
            source_type,
            f"hash-{doc_id}",
            __import__("json").dumps(metadata, ensure_ascii=False),
            "2026-04-11T18:00:00+08:00",
        ),
    )
    conn.commit()
