"""Tests for CKR feedback lane adapters."""

from datetime import datetime
import sqlite3


def test_feedback_lane_records_and_lists_ckr_feedback(tmp_path):
    from services.app.knowledge_feedback_lane import list_feedback, record_feedback

    db_path = tmp_path / "knowledge_base.db"
    conn = _init_kb_like_db(str(db_path))
    conn.execute(
        """
        INSERT INTO knowledge_objects (
            id, object_type, title, canonical_text, authority_level, confidence,
            primary_topic, facets_json, source_refs_json, status, created_at, updated_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            "claim-1",
            "claim",
            "CLI-first 更稳",
            "CLI-first agent 在可控性上更稳。",
            "compiled",
            "mid",
            "ai-agents",
            "{}",
            '[{"document_id":"doc-1"}]',
            "review_pending",
            "2026-04-12T09:00:00+08:00",
            "2026-04-12T09:00:00+08:00",
        ),
    )
    conn.commit()

    receipt = record_feedback(
        str(db_path),
        knowledge_id="claim-1",
        feedback_type="wrong_summary",
        feedback_text="摘要太弱",
        created_by="human",
        now=datetime(2026, 4, 12, 9, 30, 0),
    )
    listing = list_feedback(str(db_path), knowledge_id="claim-1", limit=5, now=datetime(2026, 4, 12, 9, 31, 0))

    assert receipt["status"] == "ok"
    assert receipt["feedback"]["knowledge_id"] == "claim-1"
    assert listing["summary"]["feedback_count"] == 1
    assert listing["items"][0]["feedback_type"] == "wrong_summary"


def test_feedback_lane_missing_db_returns_unavailable(tmp_path):
    from services.app.knowledge_feedback_lane import list_feedback

    result = list_feedback(
        str(tmp_path / "missing.db"),
        knowledge_id="claim-1",
        limit=5,
        now=datetime(2026, 4, 12, 9, 35, 0),
    )

    assert result["status"] == "unavailable"
    assert result["summary"]["feedback_count"] == 0


def test_knowledge_feedback_contract_is_append_only_l1_receipt(tmp_path):
    from services.app.knowledge_consumption import record_knowledge_feedback_contract

    db_path = tmp_path / "knowledge_base.db"
    conn = _init_kb_like_db(str(db_path))
    conn.execute(
        """
        INSERT INTO knowledge_objects (
            id, object_type, title, canonical_text, authority_level, confidence,
            primary_topic, facets_json, source_refs_json, status, created_at, updated_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            "claim-1",
            "claim",
            "CLI-first 更稳",
            "CLI-first agent 在可控性上更稳。",
            "compiled",
            "mid",
            "ai-agents",
            "{}",
            '[{"document_id":"doc-1"}]',
            "review_pending",
            "2026-04-12T09:00:00+08:00",
            "2026-04-12T09:00:00+08:00",
        ),
    )
    conn.commit()

    result = record_knowledge_feedback_contract(
        runtime_config={"knowledge_base": {"db_path": str(db_path)}},
        knowledge_id="claim-1",
        feedback_type="useful_for_writing",
        feedback_text="适合进入改稿上下文。",
        request_id="req-knowledge-1",
        actor="human",
        now=datetime(2026, 4, 12, 9, 40, 0),
    )
    count = conn.execute("SELECT COUNT(*) FROM knowledge_feedback WHERE knowledge_id = ?", ("claim-1",)).fetchone()[0]
    stored = conn.execute("SELECT * FROM knowledge_feedback WHERE knowledge_id = ?", ("claim-1",)).fetchone()

    assert result["status"] == "ok"
    assert result["contract_name"] == "knowledge_feedback_v1"
    assert result["risk_tier"] == "L1"
    assert result["tool_access"] == "append_only_write"
    assert result["request_id"] == "req-knowledge-1"
    assert result["receipt"]["knowledge_id"] == "claim-1"
    assert result["receipt"]["effect"] == {
        "append_only": True,
        "ranking_changed": False,
        "governance_status_changed": False,
        "ckr_content_changed": False,
    }
    assert count == 1
    assert stored["feedback_type"] == "useful_for_writing"


def test_knowledge_feedback_contract_replays_same_request_id_idempotently(tmp_path):
    from services.app.knowledge_consumption import record_knowledge_feedback_contract

    db_path = tmp_path / "knowledge_base.db"
    conn = _init_kb_like_db(str(db_path))
    conn.execute(
        """
        INSERT INTO knowledge_objects (
            id, object_type, title, canonical_text, authority_level, confidence,
            primary_topic, facets_json, source_refs_json, status, created_at, updated_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            "claim-1",
            "claim",
            "CLI-first 更稳",
            "CLI-first agent 在可控性上更稳。",
            "compiled",
            "mid",
            "ai-agents",
            "{}",
            '[{"document_id":"doc-1"}]',
            "review_pending",
            "2026-04-12T09:00:00+08:00",
            "2026-04-12T09:00:00+08:00",
        ),
    )
    conn.commit()

    first = record_knowledge_feedback_contract(
        runtime_config={"knowledge_base": {"db_path": str(db_path)}},
        knowledge_id="claim-1",
        feedback_type="useful_for_writing",
        feedback_text="适合进入改稿上下文。",
        request_id="req-knowledge-1",
        actor="human",
        now=datetime(2026, 4, 12, 9, 40, 0),
    )
    replay = record_knowledge_feedback_contract(
        runtime_config={"knowledge_base": {"db_path": str(db_path)}},
        knowledge_id="claim-1",
        feedback_type="useful_for_writing",
        feedback_text="适合进入改稿上下文。",
        request_id="req-knowledge-1",
        actor="human",
        now=datetime(2026, 4, 12, 9, 41, 0),
    )
    count = conn.execute("SELECT COUNT(*) FROM knowledge_feedback WHERE source_run_id = ?", ("req-knowledge-1",)).fetchone()[0]

    assert first["status"] == "ok"
    assert first["idempotent_replay"] is False
    assert replay["status"] == "ok"
    assert replay["idempotent_replay"] is True
    assert replay["receipt"] == first["receipt"]
    assert count == 1


def test_knowledge_feedback_contract_conflicts_on_changed_payload_replay(tmp_path):
    from services.app.knowledge_consumption import record_knowledge_feedback_contract

    db_path = tmp_path / "knowledge_base.db"
    conn = _init_kb_like_db(str(db_path))
    conn.execute(
        """
        INSERT INTO knowledge_objects (
            id, object_type, title, canonical_text, authority_level, confidence,
            primary_topic, facets_json, source_refs_json, status, created_at, updated_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            "claim-1",
            "claim",
            "CLI-first 更稳",
            "CLI-first agent 在可控性上更稳。",
            "compiled",
            "mid",
            "ai-agents",
            "{}",
            '[{"document_id":"doc-1"}]',
            "review_pending",
            "2026-04-12T09:00:00+08:00",
            "2026-04-12T09:00:00+08:00",
        ),
    )
    conn.commit()

    first = record_knowledge_feedback_contract(
        runtime_config={"knowledge_base": {"db_path": str(db_path)}},
        knowledge_id="claim-1",
        feedback_type="useful_for_writing",
        feedback_text="适合进入改稿上下文。",
        request_id="req-knowledge-1",
        actor="human",
        now=datetime(2026, 4, 12, 9, 40, 0),
    )
    conflict = record_knowledge_feedback_contract(
        runtime_config={"knowledge_base": {"db_path": str(db_path)}},
        knowledge_id="claim-1",
        feedback_type="useful_for_writing",
        feedback_text="改成另一条反馈。",
        request_id="req-knowledge-1",
        actor="human",
        now=datetime(2026, 4, 12, 9, 41, 0),
    )
    count = conn.execute("SELECT COUNT(*) FROM knowledge_feedback WHERE source_run_id = ?", ("req-knowledge-1",)).fetchone()[0]

    assert first["status"] == "ok"
    assert conflict["status"] == "conflict"
    assert conflict["reason"] == "request_id_conflict"
    assert conflict["existing_receipt_id"] == first["receipt"]["receipt_id"]
    assert conflict["conflict_fields"] == ["feedback_text"]
    assert count == 1


def test_knowledge_feedback_contract_requires_request_id_and_actor(tmp_path):
    from services.app.knowledge_consumption import record_knowledge_feedback_contract

    db_path = tmp_path / "knowledge_base.db"
    conn = _init_kb_like_db(str(db_path))
    conn.execute(
        """
        INSERT INTO knowledge_objects (
            id, object_type, title, canonical_text, authority_level, confidence,
            primary_topic, facets_json, source_refs_json, status, created_at, updated_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            "claim-1",
            "claim",
            "CLI-first 更稳",
            "CLI-first agent 在可控性上更稳。",
            "compiled",
            "mid",
            "ai-agents",
            "{}",
            '[{"document_id":"doc-1"}]',
            "review_pending",
            "2026-04-12T09:00:00+08:00",
            "2026-04-12T09:00:00+08:00",
        ),
    )
    conn.commit()

    missing_request = record_knowledge_feedback_contract(
        runtime_config={"knowledge_base": {"db_path": str(db_path)}},
        knowledge_id="claim-1",
        feedback_type="useful_for_writing",
        feedback_text="适合进入改稿上下文。",
        actor="human",
        now=datetime(2026, 4, 12, 9, 40, 0),
    )
    missing_actor = record_knowledge_feedback_contract(
        runtime_config={"knowledge_base": {"db_path": str(db_path)}},
        knowledge_id="claim-1",
        feedback_type="useful_for_writing",
        feedback_text="适合进入改稿上下文。",
        request_id="req-knowledge-1",
        now=datetime(2026, 4, 12, 9, 41, 0),
    )
    count = conn.execute("SELECT COUNT(*) FROM knowledge_feedback WHERE knowledge_id = ?", ("claim-1",)).fetchone()[0]

    assert missing_request["status"] == "invalid_input"
    assert missing_request["reason"] == "request_id_required"
    assert missing_actor["status"] == "invalid_input"
    assert missing_actor["reason"] == "actor_required"
    assert count == 0


def _init_kb_like_db(db_path: str) -> sqlite3.Connection:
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
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE knowledge_feedback (
            id TEXT PRIMARY KEY,
            knowledge_id TEXT NOT NULL,
            feedback_type TEXT NOT NULL,
            feedback_text TEXT NOT NULL,
            source_run_id TEXT DEFAULT '',
            created_by TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
        """
    )
    conn.commit()
    return conn
