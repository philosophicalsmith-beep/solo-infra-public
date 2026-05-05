from __future__ import annotations

import json

from knowledge_base.store import init_db
from services.app.world_intelligence_ingest import connect_world_intelligence_db, init_world_intelligence_tables
from services.app.world_intelligence_entities import link_entity_to_event, upsert_entity


def _seed_world_event(db_path: str) -> None:
    init_world_intelligence_tables(db_path)
    with connect_world_intelligence_db(db_path) as conn:
        conn.execute(
            """
            INSERT INTO world_intel_events (
                event_id, run_id, story_key, window_start, window_end,
                title_cn, title_original, summary_cn, main_category,
                topic_tags_json, source_count, importance_judgement,
                created_at, active_in_window, primary_geo,
                first_seen_at, last_seen_at
            ) VALUES (?, 'run-1', 'story-openai', '2026-04-25', '2026-04-25',
                      ?, ?, ?, '科技', ?, 1, 'high',
                      '2026-04-25T00:00:00Z', 1, 'world',
                      '2026-04-25T00:00:00Z', '2026-04-25T00:00:00Z')
            """,
            (
                "wi_openai",
                "OpenAI 发布新智能体工具",
                "OpenAI launches new agent tooling",
                "OpenAI 推出新工具链。",
                json.dumps(["AI", "Agent"], ensure_ascii=False),
            ),
        )
        conn.execute(
            """
            INSERT INTO world_intel_event_sources (
                event_id, publisher, url, source_type, published_at, title_original
            ) VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                "wi_openai",
                "Reuters",
                "https://example.test/openai",
                "rss",
                "2026-04-25T00:00:00Z",
                "OpenAI launches new agent tooling",
            ),
        )
        conn.commit()
    entity_id = upsert_entity(db_path, name="OpenAI", entity_type="organization", now="2026-04-25T00:00:00Z")
    link_entity_to_event(db_path, entity_id=entity_id, event_id="wi_openai", now="2026-04-25T00:00:00Z")


def _seed_ckr(db_path: str) -> None:
    conn = init_db(db_path)
    conn.execute(
        """
        INSERT INTO knowledge_objects (
            id, object_type, title, canonical_text, authority_level, confidence,
            primary_topic, facets_json, source_refs_json, status, created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            "topic-ai",
            "topic",
            "AI Agents",
            "主题聚合：AI Agents",
            "compiled",
            "mid",
            "ai-agents",
            "{}",
            "[]",
            "shadow",
            "2026-04-25T00:00:00Z",
            "2026-04-25T00:00:00Z",
        ),
    )
    conn.execute(
        """
        INSERT INTO knowledge_objects (
            id, object_type, title, canonical_text, authority_level, confidence,
            primary_topic, facets_json, source_refs_json, status, created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            "claim-cli",
            "claim",
            "CLI-first 仍重要",
            "CLI-first 更利于生产控制。",
            "compiled",
            "mid",
            "ai-agents",
            "{}",
            json.dumps([{"document_id": "doc-1"}]),
            "shadow",
            "2026-04-25T00:00:00Z",
            "2026-04-25T00:00:00Z",
        ),
    )
    conn.execute(
        "INSERT INTO knowledge_relations (id, subject_id, relation_type, object_id, created_at) VALUES (?, ?, ?, ?, ?)",
        ("rel-claim-topic", "claim-cli", "belongs_to", "topic-ai", "2026-04-25T00:00:00Z"),
    )
    conn.commit()
    conn.close()


def test_sync_world_intel_event_to_knowledge_graph_creates_event_entity_source_and_topic(tmp_path):
    from services.app.knowledge_graph import build_knowledge_graph_neighborhood, sync_world_intel_event_to_knowledge_graph

    db_path = str(tmp_path / "fact.db")
    _seed_world_event(db_path)

    result = sync_world_intel_event_to_knowledge_graph(db_path, event_id="wi_openai")
    neighborhood = build_knowledge_graph_neighborhood(db_path, node_id=result["event_node_id"], depth=1)

    labels = {node["label"] for node in neighborhood["nodes"]}
    edge_types = {edge["edge_type"] for edge in neighborhood["edges"]}
    assert result["status"] == "ok"
    assert "OpenAI 发布新智能体工具" in labels
    assert "OpenAI" in labels
    assert "Reuters" in labels
    assert "科技" in labels
    assert {"mentions", "published_by", "belongs_to"}.issubset(edge_types)


def test_sync_ckr_object_to_knowledge_graph_preserves_relations_and_summary_evidence(tmp_path):
    from services.app.knowledge_graph import (
        build_knowledge_graph_neighborhood,
        summarize_knowledge_graph_community,
        sync_ckr_object_to_knowledge_graph,
    )

    db_path = str(tmp_path / "knowledge.db")
    _seed_ckr(db_path)

    result = sync_ckr_object_to_knowledge_graph(db_path, knowledge_id="claim-cli")
    neighborhood = build_knowledge_graph_neighborhood(db_path, node_id=result["node_id"], depth=1)
    summary = summarize_knowledge_graph_community(db_path, scope_key="ai-agents")

    labels = {node["label"] for node in neighborhood["nodes"]}
    assert result["status"] == "ok"
    assert "CLI-first 仍重要" in labels
    assert "AI Agents" in labels
    assert any(edge["edge_type"] == "belongs_to" for edge in neighborhood["edges"])
    assert summary["status"] == "ok"
    assert summary["source_edge_ids"]
    assert "ai-agents" in summary["summary_text"]
