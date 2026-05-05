# -*- coding: utf-8 -*-
from solo_agent.core.soft_merge_auto_verdict import auto_verdict_soft_merge_pair


def test_auto_merge_on_high_similarity_shared_anchor():
    pair = {
        "embedding_score": 0.90,
        "distinct_shared_anchor_count": 2,
        "title_similarity": 0.78,
        "left_action_hint": "response",
        "right_action_hint": "response",
        "left_topic_hint": "geopolitics",
        "right_topic_hint": "geopolitics",
    }
    result = auto_verdict_soft_merge_pair(pair)
    assert result["verdict"] == "would_merge"
    assert result["reason"] == "high_similarity_confirmed"


def test_auto_separate_on_low_similarity():
    pair = {
        "embedding_score": 0.50,
        "distinct_shared_anchor_count": 0,
        "title_similarity": 0.45,
        "left_action_hint": "launch",
        "right_action_hint": "partnership",
        "left_topic_hint": "consumer_device",
        "right_topic_hint": "other",
    }
    result = auto_verdict_soft_merge_pair(pair)
    assert result["verdict"] == "keep_separate"
    assert result["reason"] == "low_similarity_no_anchor"


def test_stays_needs_review_on_conflicting_signals():
    pair = {
        "embedding_score": 0.75,
        "distinct_shared_anchor_count": 1,
        "title_similarity": 0.70,
        "left_action_hint": "launch",
        "right_action_hint": "response",
        "left_topic_hint": "consumer_device",
        "right_topic_hint": "consumer_device",
    }
    result = auto_verdict_soft_merge_pair(pair)
    assert result["verdict"] == "needs_review"


def test_topic_incompatible_separate():
    pair = {
        "embedding_score": 0.75,
        "distinct_shared_anchor_count": 1,
        "title_similarity": 0.70,
        "left_action_hint": "launch",
        "right_action_hint": "response",
        "left_topic_hint": "sports",
        "right_topic_hint": "finance_results",
    }
    result = auto_verdict_soft_merge_pair(pair)
    assert result["verdict"] == "keep_separate"
    assert result["reason"] == "topic_incompatible"
