from __future__ import annotations

from datetime import datetime

from knowledge_base.store import (
    init_db,
    insert_knowledge_relation,
    record_knowledge_feedback,
    upsert_knowledge_object,
    upsert_registered_view,
)


def test_knowledge_object_decision_card_explains_trust_and_safe_actions(tmp_path):
    from services.app.knowledge_consumption import build_knowledge_object_decision_card

    db_path = tmp_path / "knowledge.db"
    conn = init_db(str(db_path))
    topic_id = upsert_knowledge_object(
        conn,
        object_id="topic-agent",
        object_type="topic",
        title="Agent OS",
        canonical_text="Agent OS topic",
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
        governance_status="candidate",
    )
    insert_knowledge_relation(conn, subject_id=claim_id, relation_type="belongs_to", object_id=topic_id)
    record_knowledge_feedback(
        conn,
        knowledge_id=claim_id,
        feedback_type="needs_source_check",
        feedback_text="需要补充来源解释。",
        created_by="operator",
        now=datetime(2026, 4, 29, 8, 0, 0),
    )
    upsert_registered_view(
        conn,
        view_id="view-agent",
        view_type="event_dossier",
        generation_params={"knowledge_id": claim_id, "title": "Contracts beat ad-hoc reads"},
        depends_on=[claim_id],
        dependency_state={"object_count": 1},
        output_path=str(tmp_path / "wiki" / "claim.md"),
        last_compiled_at="2026-04-29T09:00:00+00:00",
    )
    conn.commit()
    conn.close()

    result = build_knowledge_object_decision_card(
        runtime_config={"knowledge_base": {"db_path": str(db_path)}},
        knowledge_id=claim_id,
    )

    assert result["status"] == "ok"
    assert result["contract_name"] == "knowledge_object_decision_card_v1"
    assert result["knowledge_id"] == claim_id
    assert result["title"] == "Contracts beat ad-hoc reads"
    assert result["canonical_text"] == "稳定合同比直接读内部表更适合 agent 消费。"
    assert result["authority_level"] == "compiled"
    assert result["governance_status"] == "candidate"
    assert result["feedback_summary"]["feedback_count"] == 1
    assert result["relations"][0]["relation_type"] == "belongs_to"
    assert result["index_status"]["status"] == "pending"
    assert result["wiki_status"]["status"] == "available"
    assert result["trust_explanation"]["level"] == "medium"
    assert result["usage_recommendation"]["recommendation"] == "usable_with_caution"
    read_action = next(action for action in result["safe_actions"] if action["action_type"] == "read_object")
    assert read_action["contract_name"] == "knowledge_object_decision_card_v1"
    feedback_action = next(action for action in result["safe_actions"] if action["action_type"] == "record_feedback")
    assert feedback_action["risk_tier"] == "L1"
    assert feedback_action["tool_access"] == "append_only_write"
    assert feedback_action["contract_name"] == "knowledge_feedback_v1"
    governance_action = next(action for action in result["safe_actions"] if action["action_type"] == "preview_governance_decision")
    assert governance_action["requires_approval"] is True
    assert governance_action["contract_name"] == "preview_knowledge_governance_decisions_v1"


def test_knowledge_object_decision_card_missing_id_returns_missing_input(tmp_path):
    from services.app.knowledge_consumption import build_knowledge_object_decision_card

    result = build_knowledge_object_decision_card(
        runtime_config={"knowledge_base": {"db_path": str(tmp_path / "knowledge.db")}},
        knowledge_id="",
    )

    assert result["status"] == "missing_input"
    assert result["contract_name"] == "knowledge_object_decision_card_v1"
