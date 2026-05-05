"""Tests for Wave 1 knowledge pipeline."""

import json
import sqlite3

import services.app.knowledge_pipeline.pipeline as pipeline_module
from services.app.knowledge_pipeline.pipeline import process_wave1_knowledge
from services.app.knowledge_pipeline.schemas import TriageCandidate, TriageResult


def _init_ckr_test_db(db_path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute(
        """
        CREATE TABLE knowledge_objects (
            id TEXT PRIMARY KEY,
            object_type TEXT NOT NULL,
            title TEXT NOT NULL,
            canonical_text TEXT NOT NULL,
            authority_level TEXT NOT NULL,
            confidence TEXT NOT NULL,
            primary_topic TEXT DEFAULT '',
            facets_json TEXT DEFAULT '{}',
            source_refs_json TEXT DEFAULT '[]',
            status TEXT NOT NULL,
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
    conn.commit()
    return conn


def test_wave1_pipeline_writes_event_topic_claim_procedure(tmp_path):
    db_path = str(tmp_path / "kb.db")
    conn = _init_ckr_test_db(db_path)

    result = process_wave1_knowledge(
        conn=conn,
        triage_result=TriageResult(
            route="knowledge",
            primary_topic="ai-agents",
            object_candidates=[
                TriageCandidate(object_type="event", title="事件", canonical_text="事件摘要", confidence="mid"),
                TriageCandidate(object_type="topic", title="AI Agents", canonical_text="长期主题", confidence="mid"),
                TriageCandidate(object_type="claim", title="结论", canonical_text="CLI-first 仍重要", confidence="mid"),
                TriageCandidate(object_type="procedure", title="操作步骤", canonical_text="先部署再验证", confidence="mid"),
            ],
        ),
        source_refs=[{"document_id": "doc-1"}],
    )

    assert result["written_count"] == 4
    assert result["relation_count"] >= 2
    saved_event = conn.execute(
        "SELECT * FROM knowledge_objects WHERE id = ?",
        (result["object_ids_by_type"]["event"],),
    ).fetchone()
    saved_claim = conn.execute(
        "SELECT * FROM knowledge_objects WHERE id = ?",
        (result["object_ids_by_type"]["claim"],),
    ).fetchone()
    assert saved_event["object_type"] == "event"
    assert saved_claim["object_type"] == "claim"
    assert json.loads(saved_claim["source_refs_json"]) == [{"document_id": "doc-1"}]


def test_wave1_pipeline_uses_candidate_specific_primary_topics(tmp_path):
    db_path = str(tmp_path / "kb.db")
    conn = _init_ckr_test_db(db_path)

    result = process_wave1_knowledge(
        conn=conn,
        triage_result=TriageResult(
            route="knowledge",
            primary_topic=(
                "该研究包括实时研究管理器、ARA编译器和原生评审系统三大支撑组件，"
                "并在基准上验证效果，因此置信度为high。"
            ),
            object_candidates=[
                TriageCandidate(
                    object_type="topic",
                    title="ARA框架",
                    canonical_text="主题聚合：ARA框架",
                    confidence="high",
                    facets={"topics": ["ARA框架"]},
                ),
                TriageCandidate(
                    object_type="procedure",
                    title="实时研究管理器",
                    canonical_text="实时研究管理器负责研究过程编排。",
                    confidence="high",
                    facets={"topics": ["实时研究管理器"]},
                ),
                TriageCandidate(
                    object_type="procedure",
                    title="ARA编译器",
                    canonical_text="ARA编译器负责把研究制品编译为可审查结构。",
                    confidence="high",
                    facets={"topics": ["ARA编译器"]},
                ),
            ],
        ),
        source_refs=[{"document_id": "doc-ara"}],
    )

    rows = conn.execute(
        "SELECT title, primary_topic FROM knowledge_objects ORDER BY title"
    ).fetchall()
    topics_by_title = {str(row["title"]): str(row["primary_topic"]) for row in rows}

    assert result["written_count"] == 2
    assert topics_by_title["ARA框架"] == "ARA框架"
    assert topics_by_title["ARA编译器"] == "ARA编译器"
    assert "置信度" not in topics_by_title["ARA编译器"]


def test_wave1_pipeline_keeps_orphan_claim_in_shadow(tmp_path):
    db_path = str(tmp_path / "kb.db")
    conn = _init_ckr_test_db(db_path)

    result = process_wave1_knowledge(
        conn=conn,
        triage_result=TriageResult(
            route="knowledge",
            object_candidates=[
                TriageCandidate(object_type="claim", title="孤立结论", canonical_text="一句没有上下文的话", confidence="mid"),
            ],
        ),
        source_refs=[],
    )

    assert result["shadow_only_count"] == 1
    saved_claim = conn.execute(
        "SELECT * FROM knowledge_objects WHERE id = ?",
        (result["object_ids_by_type"]["claim"],),
    ).fetchone()
    assert saved_claim["status"] == "shadow"


def test_wave1_pipeline_repeated_sync_is_idempotent(tmp_path):
    db_path = str(tmp_path / "kb.db")
    conn = _init_ckr_test_db(db_path)
    triage_result = TriageResult(
        route="knowledge",
        primary_topic="ai-agents",
        object_candidates=[
            TriageCandidate(object_type="event", title="事件", canonical_text="事件摘要", confidence="mid"),
            TriageCandidate(object_type="topic", title="AI Agents", canonical_text="长期主题", confidence="mid"),
            TriageCandidate(object_type="claim", title="结论", canonical_text="CLI-first 仍重要", confidence="mid"),
            TriageCandidate(object_type="procedure", title="操作步骤", canonical_text="先部署再验证", confidence="mid"),
        ],
    )
    source_refs = [{"document_id": "doc-1", "run_id": "run-1"}]

    first = process_wave1_knowledge(
        conn=conn,
        triage_result=triage_result,
        source_refs=source_refs,
        lane="review_pending",
    )
    second = process_wave1_knowledge(
        conn=conn,
        triage_result=triage_result,
        source_refs=source_refs,
        lane="review_pending",
    )

    object_count = conn.execute("SELECT COUNT(*) FROM knowledge_objects").fetchone()[0]
    relation_count = conn.execute("SELECT COUNT(*) FROM knowledge_relations").fetchone()[0]

    assert object_count == 4
    assert relation_count == 4
    assert first["object_ids_by_type"] == second["object_ids_by_type"]


def test_wave1_pipeline_reads_object_columns_once_per_wave(tmp_path, monkeypatch):
    db_path = str(tmp_path / "kb.db")
    conn = _init_ckr_test_db(db_path)
    observed = {"count": 0}
    original = pipeline_module._knowledge_object_columns

    def _counting_columns(db_conn):
        observed["count"] += 1
        return original(db_conn)

    monkeypatch.setattr(pipeline_module, "_knowledge_object_columns", _counting_columns)

    result = process_wave1_knowledge(
        conn=conn,
        triage_result=TriageResult(
            route="knowledge",
            primary_topic="ai-agents",
            object_candidates=[
                TriageCandidate(object_type="event", title="事件", canonical_text="事件摘要", confidence="mid"),
                TriageCandidate(object_type="topic", title="AI Agents", canonical_text="长期主题", confidence="mid"),
                TriageCandidate(object_type="claim", title="结论", canonical_text="CLI-first 仍重要", confidence="mid"),
                TriageCandidate(object_type="procedure", title="操作步骤", canonical_text="先部署再验证", confidence="mid"),
            ],
        ),
        source_refs=[{"document_id": "doc-1"}],
    )

    assert result["written_count"] == 4
    assert observed["count"] == 1
