"""Tests for briefing preparation pipeline."""

from __future__ import annotations

import pytest

from services.app import briefing_prepare


def test_execute_filters_already_pushed_articles_and_returns_snapshot(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, object] = {}
    raw_articles = [
        {"id": "keep", "title": "Keep"},
        {"id": "skip", "title": "Skip"},
    ]

    monkeypatch.setattr(briefing_prepare, "get_auth_token", lambda *args, **kwargs: "token")
    monkeypatch.setattr(briefing_prepare, "fetch_articles", lambda *args, **kwargs: raw_articles)

    def fake_prepare_snapshot_candidates(*, articles: list[dict], max_articles: int, dedup_title_threshold: float) -> list[dict]:
        captured["articles"] = articles
        captured["max_articles"] = max_articles
        captured["dedup_title_threshold"] = dedup_title_threshold
        return [{"id": "keep", "title": "Keep"}]

    monkeypatch.setattr(briefing_prepare, "prepare_snapshot_candidates", fake_prepare_snapshot_candidates)

    result = briefing_prepare.execute(
        "https://rss.example.com",
        "alice",
        "secret",
        max_articles=10,
        dedup_title_threshold=0.9,
        already_pushed_ids={"skip"},
        return_snapshot=True,
    )

    assert result == {
        "snapshot_articles": raw_articles,
        "candidate_articles": [{"id": "keep", "title": "Keep"}],
    }
    assert captured == {
        "articles": [{"id": "keep", "title": "Keep"}],
        "max_articles": 10,
        "dedup_title_threshold": 0.9,
    }


def test_prepare_snapshot_candidates_dedups_sorts_limits_and_enriches_youtube(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(briefing_prepare, "is_youtube_url", lambda url: "youtube.com" in url)
    monkeypatch.setattr(briefing_prepare, "extract_video_id", lambda url: "vid-1")
    monkeypatch.setattr(
        briefing_prepare,
        "fetch_transcript",
        lambda video_id: {"language": "en", "text": "x" * (briefing_prepare.MAX_TRANSCRIPT_LENGTH + 50)},
    )

    articles = [
        {
            "id": "older",
            "title": "MCP older",
            "url": "https://example.com/old",
            "content": "old",
            "published": 100,
        },
        {
            "id": "youtube",
            "title": "MCP video",
            "url": "https://www.youtube.com/watch?v=vid-1",
            "content": "video",
            "published": 300,
        },
        {
            "id": "newer",
            "title": "MCP newer",
            "url": "https://example.com/new",
            "content": "new",
            "published": 200,
        },
    ]

    result = briefing_prepare.prepare_snapshot_candidates(articles, max_articles=2)

    assert [item["id"] for item in result] == ["youtube", "newer"]
    assert result[0]["is_youtube"] is True
    assert result[0]["transcript_language"] == "en"
    assert len(result[0]["transcript_text"]) == briefing_prepare.MAX_TRANSCRIPT_LENGTH


def test_prepare_snapshot_candidates_skips_youtube_enrichment_without_transcript(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(briefing_prepare, "is_youtube_url", lambda url: True)
    monkeypatch.setattr(briefing_prepare, "extract_video_id", lambda url: "vid-2")
    monkeypatch.setattr(briefing_prepare, "fetch_transcript", lambda video_id: None)

    articles = [
        {
            "id": "youtube",
            "title": "No transcript",
            "url": "https://www.youtube.com/watch?v=vid-2",
            "content": "video",
            "published": 100,
        }
    ]

    result = briefing_prepare.prepare_snapshot_candidates(articles, max_articles=5)

    assert result == [
        {
            "id": "youtube",
            "title": "No transcript",
            "url": "https://www.youtube.com/watch?v=vid-2",
            "content": "video",
            "published": 100,
            "normalized_url": "https://www.youtube.com/watch?v=vid-2",
        }
    ]


def test_prepare_snapshot_candidates_requires_positive_max_articles() -> None:
    with pytest.raises(ValueError, match="max_articles 必须是正整数"):
        briefing_prepare.prepare_snapshot_candidates([], max_articles=0)
