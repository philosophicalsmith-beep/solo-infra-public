from __future__ import annotations

from datetime import datetime

from knowledge_base.store import init_db, insert_knowledge_relation, upsert_knowledge_object, upsert_registered_view


def test_knowledge_learning_pack_groups_topic_materials_and_views(tmp_path):
    from services.app.knowledge_consumption import build_knowledge_learning_pack

    db_path = tmp_path / "knowledge.db"
    conn = init_db(str(db_path))
    topic_id = upsert_knowledge_object(
        conn,
        object_id="topic-agent",
        object_type="topic",
        title="Agent OS",
        canonical_text="Agent OS 是个人基础设施的 agent 驾驶舱主题。",
        authority_level="formal",
        confidence="high",
        primary_topic="agent-os",
        source_refs=[{"document_id": "doc-topic"}],
        status="promoted",
        governance_status="promoted",
    )
    claim_id = upsert_knowledge_object(
        conn,
        object_id="claim-agent",
        object_type="claim",
        title="Contracts beat ad-hoc reads",
        canonical_text="稳定合同比直接读内部表更适合 agent 消费。",
        authority_level="compiled",
        confidence="mid",
        primary_topic="agent-os",
        source_refs=[{"document_id": "doc-1"}],
        status="review_pending",
    )
    procedure_id = upsert_knowledge_object(
        conn,
        object_id="procedure-agent",
        object_type="procedure",
        title="Use context pack",
        canonical_text="先取 context pack，再由 skill 组织正文。",
        authority_level="compiled",
        confidence="mid",
        primary_topic="agent-os",
        source_refs=[{"document_id": "doc-2"}],
        status="review_pending",
    )
    event_id = upsert_knowledge_object(
        conn,
        object_id="event-agent",
        object_type="event",
        title="Control plane contract added",
        canonical_text="控制面新增知识消费合同。",
        authority_level="compiled",
        confidence="mid",
        primary_topic="agent-os",
        source_refs=[{"document_id": "doc-3"}],
        status="review_pending",
    )
    counter_id = upsert_knowledge_object(
        conn,
        object_id="claim-counter",
        object_type="claim",
        title="Direct DB reads are fine",
        canonical_text="外部 agent 可以直接读内部表。",
        authority_level="raw",
        confidence="low",
        primary_topic="agent-os",
        source_refs=[],
        status="shadow",
    )
    for index in range(25):
        upsert_knowledge_object(
            conn,
            object_id=f"claim-rejected-{index}",
            object_type="claim",
            title=f"Rejected direct DB reads claim {index}",
            canonical_text="这条 rejected claim 不应进入学习主列表。",
            authority_level="formal",
            confidence="high",
            primary_topic="agent-os",
            source_refs=[{"document_id": "doc-4"}],
            status="review_pending",
            governance_status="rejected",
        )
    insert_knowledge_relation(conn, subject_id=claim_id, relation_type="contradicts", object_id=counter_id)
    upsert_registered_view(
        conn,
        view_id="view-agent-topic",
        view_type="topic_wiki",
        generation_params={"topic": "agent-os", "title": "Agent OS"},
        depends_on=[topic_id, claim_id, procedure_id, event_id],
        dependency_state={"object_count": 4},
        output_path=str(tmp_path / "wiki" / "agent-os.md"),
        last_compiled_at="2026-04-29T00:00:00+00:00",
    )
    conn.commit()
    conn.close()

    result = build_knowledge_learning_pack(
        runtime_config={"knowledge_base": {"db_path": str(db_path)}},
        topic="agent-os",
        limit=10,
        min_authority="raw",
        now=datetime(2026, 4, 30, 8, 0, 0),
    )

    assert result["status"] == "ok"
    assert result["contract_name"] == "knowledge_learning_pack_v1"
    assert result["topic"] == "agent-os"
    assert [item["knowledge_id"] for item in result["core_claims"]] == ["claim-agent", "claim-counter"]
    assert not {item["knowledge_id"] for item in result["core_claims"] if item["knowledge_id"].startswith("claim-rejected")}
    assert result["procedures"][0]["knowledge_id"] == "procedure-agent"
    assert result["events"][0]["knowledge_id"] == "event-agent"
    assert result["related_topics"][0]["knowledge_id"] == "topic-agent"
    assert result["contradictions"][0]["relation_type"] == "contradicts"
    assert result["recommended_views"][0]["view_id"] == "view-agent-topic"
    assert any(target["view_type"] == "topic_chronicle" for target in result["wiki_targets"])
    assert result["study_order"][0]["kind"] == "view"
    assert any(item["knowledge_id"] == "claim-counter" for item in result["outdated_or_weak_items"])
    rejected = next(item for item in result["outdated_or_weak_items"] if item["knowledge_id"].startswith("claim-rejected"))
    assert "governance_rejected" in rejected["reasons"]


def test_knowledge_learning_pack_requires_topic(tmp_path):
    from services.app.knowledge_consumption import build_knowledge_learning_pack

    result = build_knowledge_learning_pack(
        runtime_config={"knowledge_base": {"db_path": str(tmp_path / "knowledge.db")}},
        topic="",
    )

    assert result["status"] == "missing_input"
    assert result["contract_name"] == "knowledge_learning_pack_v1"
    assert result["core_claims"] == []
