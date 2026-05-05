"""Tests for briefing runtime merge and serialization helpers."""

import pytest
from types import SimpleNamespace

import solo_agent.tools.briefing_runtime_merge as briefing_runtime_merge


def test_parse_article_ids_supports_json_and_greader_ids():
    assert briefing_runtime_merge.parse_article_ids('["a1", 2]') == ["a1", "2"]
    assert briefing_runtime_merge.parse_article_ids(
        "tag:google.com,2005:reader/item/aaa111,tag:google.com,2005:reader/item/bbb222"
    ) == [
        "tag:google.com,2005:reader/item/aaa111",
        "tag:google.com,2005:reader/item/bbb222",
    ]


def test_parse_scored_articles_accepts_wrapped_payload_and_rejects_invalid_json():
    assert briefing_runtime_merge.parse_scored_articles(
        '{"articles": [{"id": "a1"}, "skip-me"]}'
    ) == [{"id": "a1"}]

    with pytest.raises(ValueError, match="publish_briefing 需要合法 JSON"):
        briefing_runtime_merge.parse_scored_articles("{not-json}")


def test_serialize_article_and_cluster_summaries_preserve_contract():
    articles = [
        {
            "id": "youtube-1",
            "title": "长视频",
            "content": "正文",
            "url": "https://youtube.com/watch?v=1",
            "source": "YouTube",
            "published": 1,
            "is_youtube": True,
            "transcript_language": "中文",
            "transcript_text": "不应暴露",
            "merged_ids": ["youtube-1", "youtube-2"],
        }
    ]
    serialized_articles = briefing_runtime_merge.serialize_article_summaries(
        articles,
        cluster_meta_by_article_id={"youtube-1": {"event_id": "event-1"}},
    )
    serialized_clusters = briefing_runtime_merge.serialize_event_cluster_summaries(
        [
            {
                "event_id": "event-1",
                "title": "视频事件",
                "representative_article_id": "youtube-1",
                "cluster_size": 2,
                "duplicate_count": 1,
                "incremental_count": 0,
                "members": [
                    {"article_id": "youtube-1"},
                    {"article_id": "youtube-2"},
                ],
            }
        ],
        articles_by_id={
            "youtube-1": articles[0],
            "youtube-2": {"source": "Bilibili", "published": 2},
        },
    )

    assert serialized_articles == [
        {
            "id": "youtube-1",
            "title": "长视频",
            "url": "https://youtube.com/watch?v=1",
            "source": "YouTube",
            "published": 1,
            "event_id": "event-1",
            "is_youtube": True,
            "transcript_language": "中文",
            "merged_ids": ["youtube-1", "youtube-2"],
        }
    ]
    assert serialized_clusters == [
        {
            "event_id": "event-1",
            "title": "视频事件",
            "event_lifecycle": "",
            "representative_article_id": "youtube-1",
            "representative_title": "长视频",
            "representative_source": "YouTube",
            "representative_published": 1,
            "cluster_size": 2,
            "duplicate_count": 1,
            "incremental_count": 0,
            "new_member_count": 0,
            "new_duplicate_member_count": 0,
            "new_incremental_member_count": 0,
            "source_count": 2,
            "sources": ["YouTube", "Bilibili"],
        }
    ]


def test_merge_articles_uses_similarity_and_richer_text_hooks():
    merged = briefing_runtime_merge.merge_articles(
        [
            {"id": "a1", "title": "标题 1", "content": "短正文"},
            {"id": "a2", "title": "标题 2", "content": "更长的正文"},
            {"id": "a3", "title": "标题 3", "content": "独立正文"},
        ],
        are_semantically_similar=lambda left, right: right["id"] == "a1",
        pick_richer_text=lambda left, right: right if len(right) > len(left) else left,
    )

    assert len(merged) == 2
    assert merged[0]["merged_ids"] == ["a2", "a1"]
    assert merged[0]["content"] == "更长的正文"
    assert merged[1]["merged_ids"] == ["a3"]


def test_get_event_clusters_serializes_runtime_clusters():
    runtime = SimpleNamespace(
        shadow_event_clusters=[{"event_id": "event-1"}],
        articles_by_id={"a1": {"id": "a1", "title": "标题"}},
    )
    captured = {}

    payload = briefing_runtime_merge.get_event_clusters(
        runtime,
        handlers={
            "serialize_event_cluster_summaries": lambda clusters, articles_by_id: captured.update(
                {"clusters": list(clusters), "articles_by_id": dict(articles_by_id)}
            )
            or [{"event_id": "event-1", "cluster_size": 1}],
        },
    )

    assert captured == {
        "clusters": [{"event_id": "event-1"}],
        "articles_by_id": {"a1": {"id": "a1", "title": "标题"}},
    }
    assert payload == '[{"event_id": "event-1", "cluster_size": 1}]'


def test_merge_similar_articles_updates_runtime_state_and_serializes_result():
    runtime = SimpleNamespace(
        articles_by_id={
            "a1": {"id": "a1", "title": "标题 1"},
            "a2": {"id": "a2", "title": "标题 2"},
            "a3": {"id": "a3", "title": "标题 3"},
        },
        active_article_ids=["a1", "a2", "a3"],
    )
    captured = {}

    payload = briefing_runtime_merge.merge_similar_articles(
        runtime,
        article_ids='["a1", "a2"]',
        handlers={
            "parse_article_ids": lambda article_ids: ["a1", "a2"],
            "merge_articles": lambda selected: captured.update(
                {"selected": [article["id"] for article in selected]}
            )
            or [{"id": "a2", "title": "标题 2", "merged_ids": ["a2", "a1"]}],
            "serialize_article_summaries": lambda articles: captured.update(
                {"serialized_ids": [article["id"] for article in articles]}
            )
            or [{"id": article["id"], "merged_ids": article.get("merged_ids", [])} for article in articles],
        },
    )

    assert captured == {
        "selected": ["a1", "a2"],
        "serialized_ids": ["a2"],
    }
    assert runtime.articles_by_id["a2"]["merged_ids"] == ["a2", "a1"]
    assert runtime.active_article_ids == ["a2", "a3"]
    assert payload == '[{"id": "a2", "merged_ids": ["a2", "a1"]}]'
