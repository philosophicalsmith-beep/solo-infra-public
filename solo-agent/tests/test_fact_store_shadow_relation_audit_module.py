"""Compatibility checks for extracted fact_store relation audit helpers."""

from solo_agent.core import fact_store_shadow, fact_store_shadow_relation_audit
from solo_agent.core.fact_store import (
    init_fact_tables,
    record_shadow_relation_judgements,
    record_shadow_relation_llm_judgements,
)


def test_fact_store_shadow_relation_audit_module_builds_relation_payloads(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_fact_tables(db_path)
    record_shadow_relation_judgements(
        db_path,
        "run-relation",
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
                "relation_recommendation": "incremental",
                "relation_reason": "new_detail_hints",
                "title_similarity": 0.79,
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
    record_shadow_relation_llm_judgements(
        db_path,
        "run-relation",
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
                "rule_relation_recommendation": "needs_review",
                "rule_relation_reason": "relation_boundary_uncertain",
                "title_similarity": 0.79,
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
                "llm_status": "scored",
                "llm_model": "qwen-test",
                "llm_prompt_version": "relation_shadow_v2",
                "llm_relation_recommendation": "incremental",
                "llm_confidence": "high",
                "llm_reason": "新增了开放范围，属于同一事件的新进展。",
                "llm_evidence_summary": ["new_progress_detail"],
                "input_payload": {"member_title": "OpenAI 向更多用户开放 Sora"},
                "response_payload": {"raw_content": "{\"label\":\"incremental\"}"},
            }
        ],
    )

    relation_runs = fact_store_shadow_relation_audit.list_recent_shadow_relation_runs(db_path, limit=5)
    relation_audit = fact_store_shadow_relation_audit.get_shadow_relation_run_audit(db_path, "run-relation")
    llm_runs = fact_store_shadow_relation_audit.list_recent_shadow_relation_llm_runs(db_path, limit=5)
    llm_audit = fact_store_shadow_relation_audit.get_shadow_relation_llm_run_audit(db_path, "run-relation")

    assert relation_runs[0]["run_id"] == "run-relation"
    assert relation_audit is not None
    assert relation_audit["pairs"][0]["new_detail_hints"] == ["开放"]
    assert llm_runs[0]["run_id"] == "run-relation"
    assert llm_audit is not None
    assert llm_audit["pairs"][0]["llm_evidence_summary"] == ["new_progress_detail"]
    assert llm_audit["pairs"][0]["input_payload"]["member_title"] == "OpenAI 向更多用户开放 Sora"


def test_fact_store_shadow_delegates_relation_audits_to_module(monkeypatch):
    monkeypatch.setattr(
        fact_store_shadow_relation_audit,
        "list_recent_shadow_relation_runs",
        lambda db_path, limit=10: [{"db_path": db_path, "limit": limit, "kind": "relation-runs"}],
    )
    monkeypatch.setattr(
        fact_store_shadow_relation_audit,
        "list_recent_shadow_relation_llm_runs",
        lambda db_path, limit=10: [{"db_path": db_path, "limit": limit, "kind": "llm-runs"}],
    )
    monkeypatch.setattr(
        fact_store_shadow_relation_audit,
        "get_shadow_relation_run_audit",
        lambda db_path, run_id: {"db_path": db_path, "run_id": run_id, "kind": "relation"},
    )
    monkeypatch.setattr(
        fact_store_shadow_relation_audit,
        "get_shadow_relation_llm_run_audit",
        lambda db_path, run_id: {"db_path": db_path, "run_id": run_id, "kind": "relation-llm"},
    )

    assert fact_store_shadow.list_recent_shadow_relation_runs("/tmp/fact.db", limit=6) == [
        {"db_path": "/tmp/fact.db", "limit": 6, "kind": "relation-runs"}
    ]
    assert fact_store_shadow.list_recent_shadow_relation_llm_runs("/tmp/fact.db", limit=7) == [
        {"db_path": "/tmp/fact.db", "limit": 7, "kind": "llm-runs"}
    ]
    assert fact_store_shadow.get_shadow_relation_run_audit("/tmp/fact.db", "run-1") == {
        "db_path": "/tmp/fact.db",
        "run_id": "run-1",
        "kind": "relation",
    }
    assert fact_store_shadow.get_shadow_relation_llm_run_audit("/tmp/fact.db", "run-2") == {
        "db_path": "/tmp/fact.db",
        "run_id": "run-2",
        "kind": "relation-llm",
    }