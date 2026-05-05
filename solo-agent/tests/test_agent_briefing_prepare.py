"""Briefing preparation tests."""

from services.app import briefing_prepare


def test_briefing_prepare_truncates_youtube_transcript(monkeypatch):
    monkeypatch.setattr(briefing_prepare, "get_auth_token", lambda *args, **kwargs: "token")
    monkeypatch.setattr(
        briefing_prepare,
        "fetch_articles",
        lambda *args, **kwargs: [
            {
                "id": "a1",
                "title": "视频",
                "content": "正文",
                "url": "https://www.youtube.com/watch?v=abc123",
                "source": "YouTube",
                "published": 1,
            }
        ],
    )
    monkeypatch.setattr(briefing_prepare, "dedup_articles", lambda articles, title_threshold: articles)
    monkeypatch.setattr(briefing_prepare, "extract_video_id", lambda url: "abc123")
    monkeypatch.setattr(briefing_prepare, "is_youtube_url", lambda url: True)
    monkeypatch.setattr(
        briefing_prepare,
        "fetch_transcript",
        lambda video_id: {"language": "中文", "text": "t" * 5000},
    )

    articles = briefing_prepare.execute(
        freshrss_url="http://freshrss.local",
        freshrss_user="user",
        freshrss_api_password="pwd",
    )

    assert len(articles[0]["transcript_text"]) == briefing_prepare.MAX_TRANSCRIPT_LENGTH
