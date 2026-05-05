"""relation shadow 抽离后的结构护栏测试。"""

from solo_agent.tools import briefing_shadow
from solo_agent.tools import briefing_shadow_relation


def test_briefing_shadow_relation_module_exports_core_helpers():
    """确认新模块暴露出 relation shadow 的核心 helper。"""
    assert callable(briefing_shadow_relation._build_shadow_relation_judgements)
    assert callable(briefing_shadow_relation._build_shadow_relation_llm_judgements)
    assert callable(briefing_shadow_relation._extract_relation_quality_hints)
    assert callable(briefing_shadow_relation._judge_shadow_relation_pair)


def test_briefing_shadow_relation_module_preserves_incremental_detail_judgement():
    """确认抽离后仍保留基于 detail hints 的 incremental 判定。"""
    decision, reason, details = briefing_shadow_relation._judge_shadow_relation_pair(
        representative_hints={
            "action_hint": "launch",
            "topic_hint": "ai_tech",
            "focus_hints": ["sora"],
            "numeric_hints": [],
            "detail_hints": [],
            "entity_hints": {"orgs": ["openai"], "products": ["sora"]},
            "primary_entity": "openai",
        },
        member_hints={
            "action_hint": "launch",
            "topic_hint": "ai_tech",
            "focus_hints": ["sora", "更多用户"],
            "numeric_hints": [],
            "detail_hints": ["开放"],
            "entity_hints": {"orgs": ["openai"], "products": ["sora"]},
            "primary_entity": "openai",
        },
        title_similarity=0.81,
        current_member_role="incremental",
    )

    assert (decision, reason) == ("incremental", "new_detail_hints")
    assert details["new_detail_hints"] == ["开放"]


def test_briefing_shadow_delegates_relation_helpers_to_module(monkeypatch):
    """确认 briefing_shadow 仍作为 façade 把 relation shadow 调到新模块。"""
    captured = {}

    def fake_build_shadow_relation_judgements(clusters, articles_by_id, *, mode="shadow"):
        captured["clusters"] = list(clusters)
        captured["articles_by_id"] = dict(articles_by_id)
        captured["mode"] = mode
        return [{"pair_id": "event-1::a1::a2", "relation_recommendation": "incremental"}]

    def fake_build_shadow_relation_llm_judgements(relation_pairs, relation_llm_config=None):
        captured["relation_pairs"] = list(relation_pairs)
        captured["relation_llm_config"] = dict(relation_llm_config or {})
        return [{"pair_id": relation_pairs[0]["pair_id"], "llm_relation_recommendation": "incremental"}]

    monkeypatch.setattr(
        briefing_shadow_relation,
        "_build_shadow_relation_judgements",
        fake_build_shadow_relation_judgements,
    )
    monkeypatch.setattr(
        briefing_shadow_relation,
        "_build_shadow_relation_llm_judgements",
        fake_build_shadow_relation_llm_judgements,
    )

    relation_pairs = briefing_shadow._build_shadow_relation_judgements(
        [{"event_id": "event-1"}],
        {"a1": {"id": "a1"}},
    )
    llm_pairs = briefing_shadow._build_shadow_relation_llm_judgements(
        relation_pairs,
        relation_llm_config={"enabled": True},
    )

    assert relation_pairs == [{"pair_id": "event-1::a1::a2", "relation_recommendation": "incremental"}]
    assert llm_pairs == [{"pair_id": "event-1::a1::a2", "llm_relation_recommendation": "incremental"}]
    assert captured["clusters"] == [{"event_id": "event-1"}]
    assert captured["articles_by_id"] == {"a1": {"id": "a1"}}
    assert captured["mode"] == "shadow"
    assert captured["relation_pairs"] == relation_pairs
    assert captured["relation_llm_config"] == {"enabled": True}