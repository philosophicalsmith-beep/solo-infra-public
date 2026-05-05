"""Compatibility checks for extracted fact_store soft-merge audit helpers."""

from solo_agent.core import fact_store_shadow, fact_store_shadow_soft_merge_audit
from solo_agent.core.fact_store import (
    init_fact_tables,
    record_event_clusters,
    record_shadow_soft_merge_groups,
    record_shadow_soft_merge_judgements,
    record_shadow_soft_merge_near_misses,
)


def test_fact_store_shadow_soft_merge_audit_module_builds_soft_merge_payloads(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_fact_tables(db_path)
    record_event_clusters(
        db_path,
        "run-soft-merge",
        "daily-briefing",
        [
            {
                "event_id": "event-001",
                "title": "OpenAI 发布 Sora 视频模型",
                "representative_article_id": "a1",
                "cluster_size": 1,
                "duplicate_count": 0,
                "incremental_count": 0,
                "members": [
                    {"article_id": "a1", "role": "representative", "title": "t1", "published": 2, "title_similarity": 1.0},
                ],
            },
            {
                "event_id": "event-002",
                "title": "OpenAI 向更多用户开放 Sora",
                "representative_article_id": "a2",
                "cluster_size": 1,
                "duplicate_count": 0,
                "incremental_count": 0,
                "members": [
                    {"article_id": "a2", "role": "representative", "title": "t2", "published": 1, "title_similarity": 1.0},
                ],
            },
        ],
    )
    record_shadow_soft_merge_groups(
        db_path,
        "run-soft-merge",
        "daily-briefing",
        [
            {
                "group_id": "soft-merge-001",
                "candidate_reason": "shared_anchor_tokens",
                "event_count": 2,
                "candidate_pair_count": 1,
                "max_title_similarity": 0.74,
                "shared_anchor_hints": ["openai", "sora"],
                "members": [
                    {
                        "event_id": "event-001",
                        "event_title": "OpenAI 发布 Sora 视频模型",
                        "representative_article_id": "a1",
                        "cluster_size": 1,
                        "source_count": 1,
                        "published": 2,
                    },
                    {
                        "event_id": "event-002",
                        "event_title": "OpenAI 向更多用户开放 Sora",
                        "representative_article_id": "a2",
                        "cluster_size": 1,
                        "source_count": 1,
                        "published": 1,
                    },
                ],
            }
        ],
    )
    record_shadow_soft_merge_near_misses(
        db_path,
        "run-soft-merge",
        "daily-briefing",
        [
            {
                "pair_id": "event-001::event-002",
                "left_event_id": "event-001",
                "right_event_id": "event-002",
                "block_reason": "topic_lane_conflict",
                "title_similarity": 0.67,
                "distinct_shared_anchor_count": 2,
                "substantive_shared_anchor_count": 2,
                "shared_anchor_tokens": ["openai", "sora"],
                "shared_focus_hints": ["sora"],
            }
        ],
    )
    record_shadow_soft_merge_judgements(
        db_path,
        "run-soft-merge",
        "daily-briefing",
        [
            {
                "group_id": "soft-merge-001",
                "group_decision": "needs_review",
                "event_count": 2,
                "pair_count": 1,
                "would_merge_pair_count": 0,
                "keep_separate_pair_count": 0,
                "needs_review_pair_count": 1,
                "pairs": [
                    {
                        "pair_id": "event-001::event-002",
                        "left_event_id": "event-001",
                        "right_event_id": "event-002",
                        "merge_decision": "needs_review",
                        "decision_reason": "shared_subject_with_diverging_titles",
                        "title_similarity": 0.67,
                        "shared_anchor_hints": ["openai", "sora"],
                    }
                ],
            }
        ],
    )

    runs = fact_store_shadow_soft_merge_audit.list_recent_soft_merge_runs(db_path, limit=5)
    soft_merge_audit = fact_store_shadow_soft_merge_audit.get_soft_merge_run_audit(db_path, "run-soft-merge")
    near_miss_audit = fact_store_shadow_soft_merge_audit.get_soft_merge_near_miss_run_audit(db_path, "run-soft-merge")
    judgement_audit = fact_store_shadow_soft_merge_audit.get_soft_merge_judgement_run_audit(db_path, "run-soft-merge")

    assert runs[0]["run_id"] == "run-soft-merge"
    assert soft_merge_audit is not None
    assert soft_merge_audit["groups"][0]["members"][0]["event_id"] == "event-001"
    assert near_miss_audit is not None
    assert near_miss_audit["pairs"][0]["shared_anchor_hints"] == ["openai", "sora"]
    assert judgement_audit is not None
    assert judgement_audit["groups"][0]["pairs"][0]["left_event_title"] == "OpenAI 发布 Sora 视频模型"


def test_fact_store_shadow_delegates_soft_merge_audits_to_module(monkeypatch):
    monkeypatch.setattr(
        fact_store_shadow_soft_merge_audit,
        "list_recent_soft_merge_runs",
        lambda db_path, limit=10: [{"db_path": db_path, "limit": limit, "kind": "runs"}],
    )
    monkeypatch.setattr(
        fact_store_shadow_soft_merge_audit,
        "get_soft_merge_run_audit",
        lambda db_path, run_id: {"db_path": db_path, "run_id": run_id, "kind": "summary"},
    )
    monkeypatch.setattr(
        fact_store_shadow_soft_merge_audit,
        "list_recent_soft_merge_judgement_runs",
        lambda db_path, limit=10: [{"db_path": db_path, "limit": limit, "kind": "judgement-runs"}],
    )
    monkeypatch.setattr(
        fact_store_shadow_soft_merge_audit,
        "list_recent_soft_merge_near_miss_runs",
        lambda db_path, limit=10: [{"db_path": db_path, "limit": limit, "kind": "near-miss-runs"}],
    )
    monkeypatch.setattr(
        fact_store_shadow_soft_merge_audit,
        "get_soft_merge_near_miss_run_audit",
        lambda db_path, run_id: {"db_path": db_path, "run_id": run_id, "kind": "near-miss"},
    )
    monkeypatch.setattr(
        fact_store_shadow_soft_merge_audit,
        "get_soft_merge_judgement_run_audit",
        lambda db_path, run_id: {"db_path": db_path, "run_id": run_id, "kind": "judgement"},
    )

    assert fact_store_shadow.list_recent_soft_merge_runs("/tmp/fact.db", limit=4) == [
        {"db_path": "/tmp/fact.db", "limit": 4, "kind": "runs"}
    ]
    assert fact_store_shadow.get_soft_merge_run_audit("/tmp/fact.db", "run-1") == {
        "db_path": "/tmp/fact.db",
        "run_id": "run-1",
        "kind": "summary",
    }
    assert fact_store_shadow.list_recent_soft_merge_judgement_runs("/tmp/fact.db", limit=3) == [
        {"db_path": "/tmp/fact.db", "limit": 3, "kind": "judgement-runs"}
    ]
    assert fact_store_shadow.list_recent_soft_merge_near_miss_runs("/tmp/fact.db", limit=2) == [
        {"db_path": "/tmp/fact.db", "limit": 2, "kind": "near-miss-runs"}
    ]
    assert fact_store_shadow.get_soft_merge_near_miss_run_audit("/tmp/fact.db", "run-2") == {
        "db_path": "/tmp/fact.db",
        "run_id": "run-2",
        "kind": "near-miss",
    }
    assert fact_store_shadow.get_soft_merge_judgement_run_audit("/tmp/fact.db", "run-3") == {
        "db_path": "/tmp/fact.db",
        "run_id": "run-3",
        "kind": "judgement",
    }