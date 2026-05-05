"""Compatibility checks for extracted fact_store shadow eval helpers."""

import sqlite3

from solo_agent.core import fact_store_shadow, fact_store_shadow_eval
from solo_agent.core.fact_store import init_fact_tables, record_event_clusters, record_shadow_relation_judgements


def test_fact_store_shadow_eval_module_builds_eval_sample(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_fact_tables(db_path)

    record_event_clusters(
        db_path,
        "run-eval",
        "daily-briefing",
        [
            {
                "event_id": "event-001",
                "title": "OpenAI 发布 Sora",
                "representative_article_id": "a1",
                "cluster_size": 2,
                "duplicate_count": 0,
                "incremental_count": 1,
                "members": [
                    {"article_id": "a1", "role": "representative", "title": "OpenAI 发布 Sora", "published": 1, "title_similarity": 1.0},
                    {"article_id": "a2", "role": "incremental", "title": "OpenAI 向更多用户开放 Sora", "published": 2, "title_similarity": 0.72},
                ],
            }
        ],
    )
    record_shadow_relation_judgements(
        db_path,
        "run-eval",
        "daily-briefing",
        [
            {
                "event_id": "event-001",
                "pair_id": "event-001::a1::a2",
                "representative_article_id": "a1",
                "member_article_id": "a2",
                "representative_title": "OpenAI 发布 Sora",
                "member_title": "OpenAI 向更多用户开放 Sora",
                "current_member_role": "incremental",
                "same_event_basis": "cluster_membership_shadow",
                "relation_recommendation": "needs_review",
                "relation_reason": "relation_boundary_uncertain",
                "title_similarity": 0.72,
                "left_action_hint": "launch",
                "right_action_hint": "launch",
                "left_topic_hint": "ai_tech",
                "right_topic_hint": "ai_tech",
                "left_primary_entity": "openai",
                "right_primary_entity": "openai",
                "shared_entity_hints": {"orgs": ["openai"]},
                "new_numeric_hints": [],
                "new_detail_hints": ["开放"],
                "new_focus_hints": ["更多用户"],
            }
        ],
    )

    result = fact_store_shadow_eval.build_event_cluster_eval_sample(db_path, limit=5)

    assert result["status"] == "ok"
    assert result["sample_count"] == 1
    assert result["samples"][0]["source_kind"] == "relation_shadow_pair"
    assert result["samples"][0]["label"] == ""


def test_fact_store_shadow_delegates_eval_sample_builder_to_module(monkeypatch):
    monkeypatch.setattr(
        fact_store_shadow_eval,
        "build_event_cluster_eval_sample",
        lambda db_path, limit=40: {"status": "ok", "db_path": db_path, "limit": limit},
    )

    result = fact_store_shadow.build_event_cluster_eval_sample("/tmp/fact.db", limit=9)

    assert result == {"status": "ok", "db_path": "/tmp/fact.db", "limit": 9}