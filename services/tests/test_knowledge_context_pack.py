from __future__ import annotations

from datetime import datetime

from knowledge_base.store import init_db, insert_knowledge_relation, upsert_knowledge_object, upsert_registered_view


def test_knowledge_context_pack_returns_structured_materials_and_degrades_vector(tmp_path):
    from services.app.knowledge_consumption import (
        KNOWLEDGE_CONTEXT_PACK_CONTRACT_NAME,
        build_knowledge_context_pack,
    )

    db_path = tmp_path / "knowledge.db"
    conn = init_db(str(db_path))
    conn.execute(
        """
        INSERT INTO documents (id, title, url, source_type, content_hash, metadata_json, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (
            "doc-1",
            "Agent control-plane note",
            "https://example.test/agent",
            "manual_note",
            "hash-1",
            '{"provenance":"manual"}',
            "2026-04-28T08:00:00+00:00",
        ),
    )
    topic_id = upsert_knowledge_object(
        conn,
        object_id="topic-agent",
        object_type="topic",
        title="Agent OS",
        canonical_text="Agent OS 是围绕受控工具和审计合同组织的个人基础设施。",
        authority_level="compiled",
        confidence="mid",
        primary_topic="agent-os",
        source_refs=[{"document_id": "doc-1", "url": "https://example.test/agent"}],
        status="review_pending",
    )
    claim_id = upsert_knowledge_object(
        conn,
        object_id="claim-agent",
        object_type="claim",
        title="Agent tools need contracts",
        canonical_text="Agent 面向长期系统能力时，应通过稳定合同消费材料，而不是直接读内部表。",
        authority_level="formal",
        confidence="high",
        primary_topic="agent-os",
        source_refs=[{"document_id": "doc-1", "url": "https://example.test/agent"}],
        status="promoted",
        governance_status="promoted",
    )
    counter_id = upsert_knowledge_object(
        conn,
        object_id="claim-counter",
        object_type="claim",
        title="Ad-hoc search is enough",
        canonical_text="临时搜索可以覆盖所有知识消费场景。",
        authority_level="compiled",
        confidence="low",
        primary_topic="agent-os",
        source_refs=[{"document_id": "doc-1"}],
        status="review_pending",
    )
    for index in range(25):
        upsert_knowledge_object(
            conn,
            object_id=f"claim-rejected-{index}",
            object_type="claim",
            title=f"Rejected agent contract claim {index}",
            canonical_text="这条 formal 结论已经被治理拒绝，不应进入消费包。",
            authority_level="formal",
            confidence="high",
            primary_topic="agent-os",
            source_refs=[{"document_id": "doc-1"}],
            status="review_pending",
            governance_status="rejected",
        )
    conn.execute("UPDATE knowledge_objects SET index_sync_status = 'synced' WHERE id = ?", (claim_id,))
    insert_knowledge_relation(conn, subject_id=claim_id, relation_type="contradicts", object_id=counter_id)
    upsert_registered_view(
        conn,
        view_id="view-agent-topic",
        view_type="topic_wiki",
        generation_params={"topic": "agent-os", "title": "Agent OS"},
        depends_on=[topic_id, claim_id],
        dependency_state={"object_count": 2},
        output_path=str(tmp_path / "wiki" / "agent-os.md"),
        last_compiled_at="2026-04-29T00:00:00+00:00",
    )
    conn.commit()
    conn.close()

    result = build_knowledge_context_pack(
        runtime_config={"knowledge_base": {"db_path": str(db_path)}},
        query="contracts",
        topic="agent-os",
        use_case="writing",
        limit=5,
        authority_floor="compiled",
        now=datetime(2026, 4, 30, 8, 0, 0),
        vector_search_handler=lambda *args, **kwargs: {
            "status": "disabled",
            "error": "embedding_api_key_missing",
            "result_count": 0,
            "results": [],
        },
    )

    assert result["status"] == "ok"
    assert result["contract_name"] == KNOWLEDGE_CONTEXT_PACK_CONTRACT_NAME
    assert result["query"] == "contracts"
    assert result["topic"] == "agent-os"
    assert result["use_case"] == "writing"
    assert result["vector_status"] == {"status": "disabled", "reason": "embedding_api_key_missing"}
    assert {item["knowledge_id"] for item in result["context_items"]} >= {"claim-agent", "topic-agent"}
    assert not {item["knowledge_id"] for item in result["context_items"] if item["knowledge_id"].startswith("claim-rejected")}
    assert not {item["knowledge_id"] for item in result["evidence_items"] if item["knowledge_id"].startswith("claim-rejected")}
    claim = next(item for item in result["context_items"] if item["knowledge_id"] == "claim-agent")
    assert claim["authority_level"] == "formal"
    assert claim["governance_status"] == "promoted"
    assert claim["document_id"] == "doc-1"
    assert claim["source_refs"][0]["document_id"] == "doc-1"
    assert claim["provenance"][0]["source_type"] == "manual_note"
    assert claim["index_status"]["status"] == "synced"
    assert claim["wiki_status"]["status"] == "available"
    assert "canonical_text" not in claim
    assert result["wiki_refs"][0]["view_id"] == "view-agent-topic"
    assert result["counterpoints"][0]["relation_type"] == "contradicts"
    assert any(action["tool_access"] == "preview_only" for action in result["suggested_next_actions"])


def test_knowledge_context_pack_missing_db_keeps_required_fields(tmp_path):
    from services.app.knowledge_consumption import build_knowledge_context_pack

    result = build_knowledge_context_pack(
        runtime_config={"knowledge_base": {"db_path": str(tmp_path / "missing.db")}},
        topic="missing",
    )

    assert result["status"] == "degraded"
    assert result["contract_name"] == "knowledge_context_pack_v1"
    assert result["context_items"] == []
    assert result["evidence_items"] == []
    assert result["vector_status"]["status"] == "unavailable"


def test_knowledge_context_pack_explains_missing_wiki_status(tmp_path):
    from services.app.knowledge_consumption import build_knowledge_context_pack

    db_path = tmp_path / "knowledge.db"
    conn = init_db(str(db_path))
    upsert_knowledge_object(
        conn,
        object_id="claim-no-wiki",
        object_type="claim",
        title="缺少 wiki 不影响 context pack",
        canonical_text="即使 CKR 对象暂未注册 wiki view，context pack 仍可返回该对象。",
        authority_level="formal",
        confidence="high",
        primary_topic="wiki-missing",
        source_refs=[{"document_id": "doc-1"}],
        status="promoted",
        governance_status="promoted",
    )
    conn.commit()
    conn.close()

    result = build_knowledge_context_pack(
        runtime_config={"knowledge_base": {"db_path": str(db_path)}},
        query="wiki",
        topic="wiki-missing",
        limit=3,
        vector_search_handler=lambda *args, **kwargs: {
            "status": "disabled",
            "error": "embedding_api_key_missing",
            "result_count": 0,
            "results": [],
        },
    )

    item = next(item for item in result["context_items"] if item["knowledge_id"] == "claim-no-wiki")
    assert item["wiki_status"]["status"] == "missing"
    assert "不影响 context_pack" in item["wiki_status"]["explanation"]
