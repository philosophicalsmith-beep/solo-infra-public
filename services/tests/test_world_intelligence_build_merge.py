from __future__ import annotations

from services.app.intelligence.build_merge import (
    _candidate_recall_keywords,
    _compute_merge_title_overlap,
    _event_recall_keywords,
    _keyword_overlap_score,
    _score_merge_candidate,
    _select_deterministic_merge_fast_path,
)


RELATED_EVENT = {
    "title_cn": "中国央行发布绿色金融支持工具实施细则征求意见稿",
    "title_original": "",
    "main_category": "经济",
    "topic_tags": [],
    "story_key": "story-a",
    "source_count": 1,
}

RELATED_CANDIDATE = {
    "event_id": "evt-related",
    "title_cn": "专家解读绿色金融支持工具实施细则影响",
    "title_original": "",
    "main_category": "经济",
    "topic_tags": [],
    "story_key": "story-b",
    "source_count": 1,
    "is_near_field": True,
    "alias_story_hit": False,
    "alias_title_hit": False,
}


def test_keyword_overlap_score_for_cjk_can_cross_fast_path_threshold():
    score = _keyword_overlap_score({"绿色", "金融", "支持"})

    assert score >= 6.0


def test_keyword_overlap_score_returns_zero_for_empty_overlap():
    assert _keyword_overlap_score(set()) == 0.0


def test_recall_keywords_keep_tail_cjk_tokens_consistent_with_scoring():
    event_keywords = _event_recall_keywords({**RELATED_EVENT, "summary_cn": ""})
    candidate_keywords = _candidate_recall_keywords(
        {
            **RELATED_CANDIDATE,
            "summary_cn": "",
            "recall_text": "",
            "alias_titles": [],
            "recent_titles": [],
        }
    )

    assert "绿色" in event_keywords
    assert "绿色" in candidate_keywords
    assert len(event_keywords & candidate_keywords) >= 2


def test_compute_merge_title_overlap_uses_deeper_cjk_keyword_window():
    overlap = _compute_merge_title_overlap(RELATED_EVENT, RELATED_CANDIDATE)

    assert overlap >= 4


def test_score_merge_candidate_boosts_related_cjk_titles_without_topic_help():
    score = _score_merge_candidate(RELATED_EVENT, RELATED_CANDIDATE)

    assert score >= 7.0


def test_fast_path_does_not_reject_related_cjk_titles_with_tail_overlap():
    candidate = dict(RELATED_CANDIDATE)
    candidate["merge_score"] = _score_merge_candidate(RELATED_EVENT, RELATED_CANDIDATE)

    result = _select_deterministic_merge_fast_path(RELATED_EVENT, candidates=[candidate])

    assert result is None


def test_fast_path_still_rejects_unrelated_cjk_titles():
    event = {
        "title_cn": "中国央行下调存款准备金率",
        "title_original": "",
        "main_category": "国际",
        "topic_tags": [],
        "story_key": "story-x",
        "source_count": 1,
    }
    candidate = {
        "event_id": "evt-unrelated",
        "title_cn": "欧洲杯决赛法国队逆转夺冠",
        "title_original": "",
        "main_category": "国际",
        "topic_tags": [],
        "story_key": "story-y",
        "source_count": 1,
        "is_near_field": True,
        "alias_story_hit": False,
        "alias_title_hit": False,
    }
    candidate["merge_score"] = _score_merge_candidate(event, candidate)

    result = _select_deterministic_merge_fast_path(event, candidates=[candidate])

    assert result is not None
    assert result["decision"] == "new_thread"


def test_score_merge_candidate_keeps_ascii_titles_mergeable():
    event = {
        "title_original": "OpenAI expands enterprise agent deployment",
        "title_cn": "",
        "main_category": "科技",
        "topic_tags": ["AI"],
        "story_key": "story-openai-a",
        "source_count": 1,
    }
    candidate = {
        "event_id": "evt-openai",
        "title_original": "OpenAI broadens enterprise agent rollout for banks",
        "title_cn": "",
        "main_category": "科技",
        "topic_tags": ["AI"],
        "story_key": "story-openai-b",
        "source_count": 1,
        "is_near_field": True,
        "alias_story_hit": False,
        "alias_title_hit": False,
    }

    assert _score_merge_candidate(event, candidate) >= 7.0
