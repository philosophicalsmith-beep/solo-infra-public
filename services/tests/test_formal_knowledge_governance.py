"""Tests for formal knowledge governance service surfaces."""

import json
import sqlite3
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import patch


def test_formal_knowledge_governance_review_summarizes_candidates(tmp_path):
    from services.app.formal_knowledge_governance import execute

    db_path = tmp_path / "knowledge_base.db"
    conn = _init_kb_like_db(str(db_path))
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

    result = execute(str(db_path), limit=5, now=datetime(2026, 4, 11, 18, 40, 0))

    assert result["status"] == "ok"
    assert result["summary"]["candidate_count"] == 2
    assert result["summary"]["pending_review_count"] == 2
    assert result["summary"]["promotable_count"] == 2
    assert result["items"][0]["authority_level"] == "compiled"
    assert result["items"][1]["authority_level"] == "raw"
    assert result["items"][0]["recommended_decision"] == "accept"


def test_formal_knowledge_governance_apply_returns_receipt(tmp_path):
    from services.app.formal_knowledge_governance import apply_decisions

    db_path = tmp_path / "knowledge_base.db"
    conn = _init_kb_like_db(str(db_path))
    _insert_document(
        conn,
        doc_id="wiki-1",
        title="Wiki page",
        source_type="wiki_compiled",
        metadata={"promotion_status": "published"},
    )

    result = apply_decisions(
        str(db_path),
        decisions=[{"document_id": "wiki-1", "decision": "accept", "review_note": "formalized"}],
        reviewed_by="operator",
        now=datetime(2026, 4, 11, 18, 45, 0),
    )

    assert result["status"] == "ok"
    assert result["summary"] == {
        "applied_count": 1,
        "accepted_count": 1,
        "rejected_count": 0,
    }
    assert result["items"][0]["document_id"] == "wiki-1"
    assert result["items"][0]["authority_level"] == "promoted"
    assert result["items"][0]["formal_knowledge_status"] == "accepted"


def test_formal_knowledge_governance_apply_rolls_back_entire_batch_on_invalid_decision(tmp_path):
    from services.app.formal_knowledge_governance import apply_decisions, execute

    db_path = tmp_path / "knowledge_base.db"
    conn = _init_kb_like_db(str(db_path))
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

    try:
        apply_decisions(
            str(db_path),
            decisions=[
                {"document_id": "wiki-1", "decision": "accept", "review_note": "promote"},
                {"document_id": "report-1", "decision": "bad-decision", "review_note": "should fail"},
            ],
            reviewed_by="operator",
            now=datetime(2026, 4, 11, 18, 46, 0),
        )
    except ValueError as exc:
        assert "unsupported formal knowledge decision" in str(exc)
    else:
        raise AssertionError("expected apply_decisions to reject the invalid batch")

    result = execute(str(db_path), limit=5, now=datetime(2026, 4, 11, 18, 47, 0))
    assert result["summary"]["pending_review_count"] == 2
    assert all(item["formal_knowledge_status"] == "pending_review" for item in result["items"])


def test_execute_delegates_to_knowledge_base_store(tmp_path):
    from services.app.formal_knowledge_governance import execute

    sample_items = [
        {
            "id": "wiki-delegated",
            "title": "Delegated wiki",
            "source_type": "wiki_compiled",
            "authority_level": "compiled",
            "formal_knowledge_status": "pending_review",
            "recommended_decision": "accept",
            "metadata": {"promotion_status": "published"},
            "created_at": "2026-04-11T18:00:00+08:00",
        },
    ]

    db_path = tmp_path / "kb.db"
    db_path.write_text("", encoding="utf-8")
    store = SimpleNamespace(
        list_formal_knowledge_candidates=lambda conn, limit=10: sample_items,
    )
    with patch("services.app.formal_knowledge_governance._load_knowledge_base_store_module", return_value=store) as mock_loader:
        result = execute(str(db_path), limit=3, now=datetime(2026, 4, 11, 18, 50, 0))

    assert result["summary"]["candidate_count"] == 1
    assert result["summary"]["pending_review_count"] == 1
    assert result["items"][0]["document_id"] == "wiki-delegated"
    assert mock_loader.call_count == 1


def test_execute_prefers_ckr_candidates_when_available(tmp_path):
    from services.app.formal_knowledge_governance import execute

    db_path = tmp_path / "kb.db"
    db_path.write_text("", encoding="utf-8")
    store = SimpleNamespace(
        list_ckr_review_candidates=lambda conn, limit=10: [
            {
                "id": "claim-1",
                "title": "CLI-first 更稳",
                "object_type": "claim",
                "authority_level": "compiled",
                "status": "review_pending",
                "recommended_decision": "promote",
                "reviewed_by": "",
                "review_note": "",
            }
        ],
        list_formal_knowledge_candidates=lambda conn, limit=10: [],
    )
    with patch("services.app.formal_knowledge_governance._load_knowledge_base_store_module", return_value=store):
        result = execute(str(db_path), limit=3, now=datetime(2026, 4, 12, 9, 0, 0))

    assert result["summary"]["candidate_count"] == 1
    assert result["summary"]["promotable_count"] == 1
    assert result["items"][0]["knowledge_id"] == "claim-1"
    assert result["items"][0]["object_type"] == "claim"


def test_apply_decisions_delegates_to_knowledge_base_store(tmp_path):
    from services.app.formal_knowledge_governance import apply_decisions

    payloads = [
        {"id": "wiki-1", "authority_level": "promoted", "formal_knowledge_status": "accepted"},
        {"id": "report-1", "authority_level": "promoted", "formal_knowledge_status": "accepted"},
    ]

    db_path = tmp_path / "kb.db"
    db_path.write_text("", encoding="utf-8")
    store = SimpleNamespace(
        apply_formal_knowledge_decision=lambda conn, **kwargs: payloads.pop(0),
    )
    with patch("services.app.formal_knowledge_governance._load_knowledge_base_store_module", return_value=store) as mock_loader:
        result = apply_decisions(
            str(db_path),
            decisions=[
                {"document_id": "wiki-1", "decision": "accept", "review_note": "promote"},
                {"document_id": "report-1", "decision": "accept", "review_note": "promote"},
            ],
            reviewed_by="operator",
            now=datetime(2026, 4, 11, 18, 55, 0),
        )

    assert result["summary"]["applied_count"] == 2
    assert result["items"][1]["document_id"] == "report-1"
    assert mock_loader.call_count == 1


def test_apply_decisions_prefers_ckr_review_api(tmp_path):
    from services.app.formal_knowledge_governance import apply_decisions

    db_path = tmp_path / "kb.db"
    db_path.write_text("", encoding="utf-8")
    store = SimpleNamespace(
        apply_ckr_review_decision=lambda conn, **kwargs: {
            "id": kwargs["knowledge_id"],
            "authority_level": "formal",
            "status": "promoted",
            "recommended_decision": "keep",
        }
    )
    with patch("services.app.formal_knowledge_governance._load_knowledge_base_store_module", return_value=store):
        result = apply_decisions(
            str(db_path),
            decisions=[{"knowledge_id": "claim-1", "decision": "promote", "review_note": "通过"}],
            reviewed_by="operator",
            now=datetime(2026, 4, 12, 9, 10, 0),
        )

    assert result["summary"]["applied_count"] == 1
    assert result["summary"]["accepted_count"] == 1
    assert result["items"][0]["knowledge_id"] == "claim-1"
    assert result["items"][0]["authority_level"] == "formal"


def test_apply_decisions_returns_governance_status_from_ckr_receipt(tmp_path):
    from services.app.formal_knowledge_governance import apply_decisions

    db_path = tmp_path / "kb.db"
    db_path.write_text("", encoding="utf-8")
    store = SimpleNamespace(
        apply_ckr_review_decision=lambda conn, **kwargs: {
            "id": kwargs["knowledge_id"],
            "authority_level": "compiled",
            "status": "shadow",
            "governance_status": "held",
            "index_sync_status": "pending",
            "recommended_decision": "hold",
        }
    )
    with patch("services.app.formal_knowledge_governance._load_knowledge_base_store_module", return_value=store):
        result = apply_decisions(
            str(db_path),
            decisions=[{"knowledge_id": "claim-held", "decision": "hold", "review_note": "还需观察"}],
            reviewed_by="operator",
            now=datetime(2026, 4, 12, 9, 12, 0),
        )

    assert result["summary"]["applied_count"] == 1
    assert result["items"][0]["knowledge_id"] == "claim-held"
    assert result["items"][0]["governance_status"] == "held"
    assert result["items"][0]["index_sync_status"] == "pending"


def test_apply_decisions_returns_unavailable_when_db_is_missing(tmp_path):
    from services.app.formal_knowledge_governance import apply_decisions

    result = apply_decisions(
        str(tmp_path / "missing.db"),
        decisions=[{"document_id": "wiki-1", "decision": "accept"}],
        reviewed_by="operator",
        now=datetime(2026, 4, 11, 18, 56, 0),
    )

    assert result == {
        "status": "unavailable",
        "applied_at": "2026-04-11T18:56:00",
        "reason": "knowledge_base_not_initialized",
        "summary": {
            "applied_count": 0,
            "accepted_count": 0,
            "rejected_count": 0,
        },
        "items": [],
    }


def test_preview_knowledge_governance_decisions_is_read_only(tmp_path):
    from knowledge_base.store import init_db, upsert_knowledge_object
    from services.app.formal_knowledge_governance import preview_decisions

    db_path = str(tmp_path / "knowledge.db")
    conn = init_db(db_path)
    knowledge_id = upsert_knowledge_object(
        conn,
        object_id="claim-1",
        object_type="claim",
        title="CLI-first 更稳定",
        canonical_text="CLI-first 更稳定。",
        authority_level="compiled",
        confidence="high",
        primary_topic="ops",
        source_refs=[{"document_id": "doc-1"}],
        status="review_pending",
    )
    conn.commit()
    conn.close()

    with sqlite3.connect(db_path) as raw_conn:
        receipt_count_before = raw_conn.execute(
            "SELECT COUNT(*) FROM knowledge_governance_receipts"
        ).fetchone()[0]

    payload = preview_decisions(
        db_path,
        decisions=[
            {"knowledge_id": knowledge_id, "decision": "promote", "review_note": "通过"},
            {"knowledge_id": "missing-claim", "decision": "reject", "review_note": "不存在"},
        ],
        now=datetime(2026, 4, 28, 9, 0, 0),
    )

    assert payload["status"] == "ok"
    assert payload["mode"] == "preview"
    assert payload["summary"]["ready_count"] == 1
    assert payload["summary"]["blocked_count"] == 1
    assert payload["items"][0]["status"] == "ready"
    assert payload["items"][0]["subject"]["knowledge_id"] == knowledge_id
    assert payload["items"][1]["reason"] == "knowledge_not_found"

    with sqlite3.connect(db_path) as raw_conn:
        receipt_count_after = raw_conn.execute(
            "SELECT COUNT(*) FROM knowledge_governance_receipts"
        ).fetchone()[0]

    assert receipt_count_after == receipt_count_before == 0


def test_preview_knowledge_governance_decisions_reports_already_promoted(tmp_path):
    from knowledge_base.store import init_db, upsert_knowledge_object
    from services.app.formal_knowledge_governance import preview_decisions

    db_path = str(tmp_path / "knowledge.db")
    conn = init_db(db_path)
    knowledge_id = upsert_knowledge_object(
        conn,
        object_id="claim-promoted",
        object_type="claim",
        title="已经正式化的结论",
        canonical_text="这条结论已经 promoted，不应再次进入 promote 执行路径。",
        authority_level="formal",
        confidence="high",
        primary_topic="ops",
        source_refs=[{"document_id": "doc-1"}],
        status="promoted",
        governance_status="promoted",
    )
    conn.commit()
    conn.close()

    payload = preview_decisions(
        db_path,
        decisions=[{"knowledge_id": knowledge_id, "decision": "promote", "review_note": "重复通过"}],
        now=datetime(2026, 4, 28, 9, 0, 0),
    )

    item = payload["items"][0]
    assert item["status"] == "blocked"
    assert item["reason"] == "already_promoted"
    assert item["status_not_reviewable"] == "promoted"


def test_execute_approved_knowledge_governance_decisions_writes_receipt_and_supports_replay(tmp_path):
    from knowledge_base.store import get_knowledge_object, init_db, upsert_knowledge_object
    from services.app.formal_knowledge_governance import (
        execute_approved_decisions,
        inspect_receipts,
    )

    db_path = str(tmp_path / "knowledge.db")
    conn = init_db(db_path)
    knowledge_id = upsert_knowledge_object(
        conn,
        object_id="claim-1",
        object_type="claim",
        title="CLI-first 更稳定",
        canonical_text="CLI-first 更稳定。",
        authority_level="compiled",
        confidence="high",
        primary_topic="ops",
        source_refs=[{"document_id": "doc-1"}],
        status="review_pending",
    )
    conn.commit()
    conn.close()

    decisions = [
        {"knowledge_id": knowledge_id, "decision": "promote", "review_note": "通过"},
        {"knowledge_id": "missing-claim", "decision": "reject", "review_note": "不存在"},
    ]
    payload = execute_approved_decisions(
        db_path,
        request_id="kgov-001",
        reviewed_by="workflow-operator",
        reason="nightly knowledge governance",
        decisions=decisions,
        now=datetime(2026, 4, 28, 9, 5, 0),
    )

    assert payload["status"] == "partial"
    assert payload["summary"] == {
        "decision_count": 2,
        "success_count": 1,
        "failed_count": 1,
    }
    assert payload["receipt"]["request_id"] == "kgov-001"
    assert payload["receipt"]["decision_fingerprint"]
    assert payload["receipt"]["requested_knowledge_ids"] == [knowledge_id, "missing-claim"]
    assert payload["diagnostics"]["normalized_request_id"] == "kgov-001"
    assert payload["diagnostics"]["decision_fingerprint"] == payload["receipt"]["decision_fingerprint"]
    assert payload["diagnostics"]["decision_count"] == 2
    assert payload["diagnostics"]["requested_knowledge_ids"] == [knowledge_id, "missing-claim"]
    assert payload["items"][0]["status"] == "applied"
    assert payload["items"][1]["status"] == "failed"
    assert payload["items"][1]["reason"] == "knowledge_not_found"

    with sqlite3.connect(db_path) as raw_conn:
        raw_conn.row_factory = sqlite3.Row
        updated = get_knowledge_object(raw_conn, knowledge_id)
        receipt_row = raw_conn.execute(
            "SELECT request_id, reviewed_by, reason FROM knowledge_governance_receipts WHERE request_id = ?",
            ("kgov-001",),
        ).fetchone()

    assert updated["authority_level"] == "formal"
    assert updated["governance_status"] == "promoted"
    assert dict(receipt_row) == {
        "request_id": "kgov-001",
        "reviewed_by": "workflow-operator",
        "reason": "nightly knowledge governance",
    }

    receipts = inspect_receipts(db_path, request_id="kgov-001")
    assert receipts["status"] == "ok"
    assert receipts["count"] == 1
    assert receipts["items"][0]["summary"]["success_count"] == 1

    replay = execute_approved_decisions(
        db_path,
        request_id="kgov-001",
        reviewed_by="workflow-operator",
        reason="nightly knowledge governance",
        decisions=decisions,
        now=datetime(2026, 4, 28, 9, 6, 0),
    )
    assert replay["idempotent_replay"] is True
    assert replay["receipt"]["request_id"] == "kgov-001"
    assert "diagnostics" in replay


def test_execute_different_request_id_no_replay(tmp_path):
    from knowledge_base.store import init_db, upsert_knowledge_object
    from services.app.formal_knowledge_governance import execute_approved_decisions

    db_path = str(tmp_path / "knowledge.db")
    conn = init_db(db_path)
    kid_a = upsert_knowledge_object(
        conn,
        object_id="claim-a",
        object_type="claim",
        title="Claim A",
        canonical_text="A。",
        authority_level="compiled",
        confidence="high",
        primary_topic="ops",
        source_refs=[{"document_id": "doc-1"}],
        status="review_pending",
    )
    kid_b = upsert_knowledge_object(
        conn,
        object_id="claim-b",
        object_type="claim",
        title="Claim B",
        canonical_text="B。",
        authority_level="compiled",
        confidence="high",
        primary_topic="ops",
        source_refs=[{"document_id": "doc-2"}],
        status="review_pending",
    )
    conn.commit()
    conn.close()

    r1 = execute_approved_decisions(
        db_path,
        request_id="req-a",
        reviewed_by="op",
        reason="promote A",
        decisions=[{"knowledge_id": kid_a, "decision": "promote", "review_note": "ok"}],
        now=datetime(2026, 4, 28, 10, 0, 0),
    )
    assert r1["status"] == "ok"
    assert r1["summary"]["success_count"] == 1
    assert r1["items"][0]["status"] == "applied"

    r2 = execute_approved_decisions(
        db_path,
        request_id="req-b",
        reviewed_by="op",
        reason="promote B",
        decisions=[{"knowledge_id": kid_b, "decision": "promote", "review_note": "ok"}],
        now=datetime(2026, 4, 28, 10, 1, 0),
    )
    assert r2.get("idempotent_replay") is not True
    assert r2["status"] == "ok"
    assert r2["summary"]["success_count"] == 1
    assert r2["items"][0]["status"] == "applied"
    assert r2["items"][0]["subject"]["knowledge_id"] == kid_b


def test_execute_same_request_id_different_decisions_conflict(tmp_path):
    from knowledge_base.store import init_db, upsert_knowledge_object
    from services.app.formal_knowledge_governance import execute_approved_decisions

    db_path = str(tmp_path / "knowledge.db")
    conn = init_db(db_path)
    kid_a = upsert_knowledge_object(
        conn,
        object_id="claim-a",
        object_type="claim",
        title="Claim A",
        canonical_text="A。",
        authority_level="compiled",
        confidence="high",
        primary_topic="ops",
        source_refs=[{"document_id": "doc-1"}],
        status="review_pending",
    )
    kid_b = upsert_knowledge_object(
        conn,
        object_id="claim-b",
        object_type="claim",
        title="Claim B",
        canonical_text="B。",
        authority_level="compiled",
        confidence="high",
        primary_topic="ops",
        source_refs=[{"document_id": "doc-2"}],
        status="review_pending",
    )
    conn.commit()
    conn.close()

    r1 = execute_approved_decisions(
        db_path,
        request_id="req-same",
        reviewed_by="op",
        reason="promote A",
        decisions=[{"knowledge_id": kid_a, "decision": "promote", "review_note": "ok"}],
        now=datetime(2026, 4, 28, 10, 0, 0),
    )
    assert r1["status"] == "ok"

    r2 = execute_approved_decisions(
        db_path,
        request_id="req-same",
        reviewed_by="op",
        reason="promote A",
        decisions=[{"knowledge_id": kid_b, "decision": "promote", "review_note": "ok"}],
        now=datetime(2026, 4, 28, 10, 1, 0),
    )
    assert r2["status"] == "request_id_conflict"
    assert r2["reason"] == "request_fingerprint_mismatch"
    assert "stored_receipt" in r2
    assert "diagnostics" in r2
    assert r2["diagnostics"]["stored_fingerprint"]


def test_execute_same_request_id_different_reason_conflict(tmp_path):
    from knowledge_base.store import init_db, upsert_knowledge_object
    from services.app.formal_knowledge_governance import execute_approved_decisions

    db_path = str(tmp_path / "knowledge.db")
    conn = init_db(db_path)
    kid = upsert_knowledge_object(
        conn,
        object_id="claim-x",
        object_type="claim",
        title="Claim X",
        canonical_text="X。",
        authority_level="compiled",
        confidence="high",
        primary_topic="ops",
        source_refs=[{"document_id": "doc-1"}],
        status="review_pending",
    )
    conn.commit()
    conn.close()

    decisions = [{"knowledge_id": kid, "decision": "promote", "review_note": "ok"}]
    r1 = execute_approved_decisions(
        db_path,
        request_id="req-reason",
        reviewed_by="op",
        reason="reason v1",
        decisions=decisions,
        now=datetime(2026, 4, 28, 10, 0, 0),
    )
    assert r1["status"] == "ok"

    r2 = execute_approved_decisions(
        db_path,
        request_id="req-reason",
        reviewed_by="op",
        reason="reason v2 different",
        decisions=decisions,
        now=datetime(2026, 4, 28, 10, 1, 0),
    )
    assert r2["status"] == "request_id_conflict"
    assert r2["reason"] == "request_fingerprint_mismatch"


def test_execute_same_request_id_different_reviewed_by_conflict(tmp_path):
    from knowledge_base.store import init_db, upsert_knowledge_object
    from services.app.formal_knowledge_governance import execute_approved_decisions

    db_path = str(tmp_path / "knowledge.db")
    conn = init_db(db_path)
    kid = upsert_knowledge_object(
        conn,
        object_id="claim-y",
        object_type="claim",
        title="Claim Y",
        canonical_text="Y。",
        authority_level="compiled",
        confidence="high",
        primary_topic="ops",
        source_refs=[{"document_id": "doc-1"}],
        status="review_pending",
    )
    conn.commit()
    conn.close()

    decisions = [{"knowledge_id": kid, "decision": "promote", "review_note": "ok"}]
    r1 = execute_approved_decisions(
        db_path,
        request_id="req-rb",
        reviewed_by="operator-alice",
        reason="governance run",
        decisions=decisions,
        now=datetime(2026, 4, 28, 10, 0, 0),
    )
    assert r1["status"] == "ok"

    r2 = execute_approved_decisions(
        db_path,
        request_id="req-rb",
        reviewed_by="operator-bob",
        reason="governance run",
        decisions=decisions,
        now=datetime(2026, 4, 28, 10, 1, 0),
    )
    assert r2["status"] == "request_id_conflict"
    assert r2["reason"] == "request_fingerprint_mismatch"


def test_execute_empty_request_id_invalid(tmp_path):
    from knowledge_base.store import init_db
    from services.app.formal_knowledge_governance import execute_approved_decisions

    db_path = str(tmp_path / "knowledge.db")
    conn = init_db(db_path)
    conn.close()

    r = execute_approved_decisions(
        db_path,
        request_id="",
        reviewed_by="op",
        reason="test",
        decisions=[{"knowledge_id": "c1", "decision": "promote"}],
    )
    assert r["status"] == "invalid_input"
    assert r["reason"] == "request_id_required"


def test_execute_empty_decisions_invalid(tmp_path):
    from knowledge_base.store import init_db
    from services.app.formal_knowledge_governance import execute_approved_decisions

    db_path = str(tmp_path / "knowledge.db")
    conn = init_db(db_path)
    conn.close()

    r = execute_approved_decisions(
        db_path,
        request_id="req-001",
        reviewed_by="op",
        reason="test",
        decisions=[],
    )
    assert r["status"] == "invalid_input"
    assert r["reason"] == "decisions_required"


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
            json.dumps(metadata, ensure_ascii=False),
            "2026-04-11T18:00:00+08:00",
        ),
    )
    conn.commit()


def _init_kb_like_db(db_path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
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
    conn.commit()
    return conn
