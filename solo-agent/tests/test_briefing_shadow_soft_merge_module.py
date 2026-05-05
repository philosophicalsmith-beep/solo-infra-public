"""Compatibility checks for extracted shadow soft-merge helpers."""

from solo_agent.tools import briefing_shadow, briefing_shadow_soft_merge


def test_briefing_shadow_soft_merge_module_exports_core_helpers():
    assert callable(briefing_shadow_soft_merge._build_shadow_soft_merge_groups)
    assert callable(briefing_shadow_soft_merge._build_shadow_soft_merge_judgements)
    assert callable(briefing_shadow_soft_merge._judge_shadow_soft_merge_pair)
    assert callable(briefing_shadow_soft_merge._normalize_soft_merge_title)


def test_briefing_shadow_soft_merge_module_preserves_high_lexical_overlap_judgement():
    decision, reason = briefing_shadow_soft_merge._judge_shadow_soft_merge_pair(
        {
            "title_similarity": 0.3478,
            "distinct_shared_anchor_count": 1,
            "substantive_shared_anchor_count": 1,
            "left_action_hint": "generic",
            "right_action_hint": "litigation",
            "left_topic_hint": "science_research",
            "right_topic_hint": "other",
            "shared_focus_hints": ["华人神探"],
            "shared_shadow_lexical_tokens": ["华人", "参与", "李昌钰", "神探"],
            "shadow_lexical_overlap": 0.5,
        }
    )

    assert (decision, reason) == ("would_merge", "shared_shadow_lexical_overlap")


def test_briefing_shadow_delegates_soft_merge_helpers_to_module(monkeypatch):
    captured = {}

    def fake_build_shadow_soft_merge_groups(clusters, articles_by_id, max_cluster_size=3, max_time_gap_hours=12):
        captured["clusters"] = list(clusters)
        captured["articles_by_id"] = dict(articles_by_id)
        captured["max_cluster_size"] = max_cluster_size
        captured["max_time_gap_hours"] = max_time_gap_hours
        return ([{"group_id": "soft-merge-001"}], [{"pair_id": "event-1::event-2"}])

    def fake_build_shadow_soft_merge_judgements(groups, embedding_config=None):
        captured["groups"] = list(groups)
        captured["embedding_config"] = dict(embedding_config or {})
        return [{"group_id": "soft-merge-001", "group_decision": "would_merge"}]

    monkeypatch.setattr(briefing_shadow_soft_merge, "_build_shadow_soft_merge_groups", fake_build_shadow_soft_merge_groups)
    monkeypatch.setattr(briefing_shadow_soft_merge, "_build_shadow_soft_merge_judgements", fake_build_shadow_soft_merge_judgements)

    groups, near_misses = briefing_shadow._build_shadow_soft_merge_groups(
        [{"event_id": "event-1"}],
        {"a1": {"id": "a1"}},
    )
    judgements = briefing_shadow._build_shadow_soft_merge_judgements(
        [{"group_id": "soft-merge-001"}],
        embedding_config={"enabled": False},
    )

    assert groups == [{"group_id": "soft-merge-001"}]
    assert near_misses == [{"pair_id": "event-1::event-2"}]
    assert judgements == [{"group_id": "soft-merge-001", "group_decision": "would_merge"}]
    assert captured["clusters"] == [{"event_id": "event-1"}]
    assert captured["embedding_config"] == {"enabled": False}