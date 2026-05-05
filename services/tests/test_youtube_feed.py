"""Tests for YouTube feed discovery helpers."""

import json
import httpx

from services.youtube.feed import (
    discover_recent_videos,
    discover_recent_videos_with_audit,
    fetch_video_publish_date,
    load_channel_configs,
    parse_channel_videos_page,
)


def test_load_channel_configs_filters_disabled(tmp_path):
    config_path = tmp_path / "youtube_channels.yaml"
    config_path.write_text(
        """
channels:
  - channel_name: "Enabled"
    feed_url: "https://example.com/enabled"
    enabled: true
    topic_tags:
      - "agent"
  - channel_name: "Disabled"
    feed_url: "https://example.com/disabled"
    enabled: false
""",
        encoding="utf-8",
    )

    channels = load_channel_configs(str(config_path))

    assert len(channels) == 1
    assert channels[0]["channel_name"] == "Enabled"
    assert channels[0]["topic_tags"] == ["agent"]


def test_discover_recent_videos_parses_atom_feed(tmp_path, monkeypatch):
    config_path = tmp_path / "youtube_channels.yaml"
    config_path.write_text(
        """
channels:
  - channel_name: "Creator"
    channel_id: "UC_TEST"
    feed_url: "https://example.com/feed"
    enabled: true
    topic_tags:
      - "workflow"
""",
        encoding="utf-8",
    )

    feed_xml = """<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom"
      xmlns:yt="http://www.youtube.com/xml/schemas/2015"
      xmlns:media="http://search.yahoo.com/mrss/">
  <entry>
    <yt:videoId>abc123</yt:videoId>
    <yt:channelId>UC_TEST</yt:channelId>
    <title>Agent Workflow</title>
    <link rel="alternate" href="https://www.youtube.com/watch?v=abc123"/>
    <author><name>Creator</name></author>
    <published>2026-03-27T02:00:00+00:00</published>
    <media:group>
      <media:description>Video description</media:description>
    </media:group>
  </entry>
</feed>
"""

    class DummyResponse:
        def __init__(self, text: str):
            self.text = text

        def raise_for_status(self) -> None:
            return None

    monkeypatch.setattr("services.youtube.feed.httpx.get", lambda *args, **kwargs: DummyResponse(feed_xml))

    videos = discover_recent_videos(str(config_path), max_videos_per_channel=1)

    assert len(videos) == 1
    assert videos[0]["video_id"] == "abc123"
    assert videos[0]["channel_name"] == "Creator"
    assert videos[0]["topic_tags"] == ["workflow"]


def test_load_channel_configs_accepts_channel_handle_without_feed_url(tmp_path):
    config_path = tmp_path / "youtube_channels.yaml"
    config_path.write_text(
        """
channels:
  - channel_name: "Creator"
    channel_handle: "@creator"
    enabled: true
    topic_tags:
      - "workflow"
""",
        encoding="utf-8",
    )

    channels = load_channel_configs(str(config_path))

    assert len(channels) == 1
    assert channels[0]["channel_handle"] == "creator"
    assert channels[0]["feed_url"] == ""


def test_parse_channel_videos_page_extracts_video_renderers():
    initial_data = {
        "contents": {
            "twoColumnBrowseResultsRenderer": {
                "tabs": [
                    {
                        "tabRenderer": {
                            "content": {
                                "richGridRenderer": {
                                    "contents": [
                                        {
                                            "richItemRenderer": {
                                                "content": {
                                                    "videoRenderer": {
                                                        "videoId": "abc123",
                                                        "title": {"runs": [{"text": "Agent Workflow"}]},
                                                        "descriptionSnippet": {"runs": [{"text": "Video description"}]},
                                                        "thumbnailOverlays": [
                                                            {
                                                                "thumbnailOverlayTimeStatusRenderer": {
                                                                    "text": {"simpleText": "9:57"}
                                                                }
                                                            }
                                                        ],
                                                    }
                                                }
                                            }
                                        }
                                    ]
                                }
                            }
                        }
                    }
                ]
            }
        }
    }
    html = f"<html><script>var ytInitialData = {json.dumps(initial_data)};</script></html>"

    videos = parse_channel_videos_page(html)

    assert len(videos) == 1
    assert videos[0]["video_id"] == "abc123"
    assert videos[0]["title"] == "Agent Workflow"
    assert videos[0]["description"] == "Video description"
    assert videos[0]["duration_seconds"] == 597


def test_fetch_video_publish_date_parses_watch_page_meta(monkeypatch):
    html = """
<html>
  <head>
    <meta itemprop="datePublished" content="2026-03-22T05:59:00-07:00">
  </head>
</html>
"""

    class DummyResponse:
        def __init__(self, text: str):
            self.text = text

        def raise_for_status(self) -> None:
            return None

    monkeypatch.setattr("services.youtube.feed.httpx.get", lambda *args, **kwargs: DummyResponse(html))

    published_at = fetch_video_publish_date("https://www.youtube.com/watch?v=abc123")

    assert published_at == "2026-03-22T20:59:00+08:00"


def test_discover_recent_videos_with_audit_falls_back_to_channel_page(tmp_path, monkeypatch):
    config_path = tmp_path / "youtube_channels.yaml"
    config_path.write_text(
        """
channels:
  - channel_name: "Creator"
    channel_id: "UC_TEST"
    feed_url: "https://example.com/feed"
    enabled: true
    topic_tags:
      - "workflow"
""",
        encoding="utf-8",
    )

    def fake_feed(*args, **kwargs):
        request = httpx.Request("GET", "https://example.com/feed")
        response = httpx.Response(404, request=request)
        raise httpx.HTTPStatusError("404", request=request, response=response)

    monkeypatch.setattr("services.youtube.feed.fetch_channel_videos", fake_feed)
    monkeypatch.setattr(
        "services.youtube.feed.fetch_channel_videos_from_page",
        lambda *args, **kwargs: [
            {
                "video_id": "abc123",
                "url": "https://www.youtube.com/watch?v=abc123",
                "title": "Agent Workflow",
                "channel_id": "",
                "channel_name": "",
                "published_at": "",
                "description": "Video description",
                "duration_seconds": 597,
            }
        ],
    )

    result = discover_recent_videos_with_audit(str(config_path), max_videos_per_channel=1)

    assert result["channel_count"] == 1
    assert len(result["videos"]) == 1
    assert result["videos"][0]["video_id"] == "abc123"
    assert result["videos"][0]["discovery_source"] == "channel_videos_page"
    assert result["videos"][0]["channel_id"] == "UC_TEST"
    assert result["channel_failures"] == []


def test_fetch_channel_videos_from_page_enriches_published_at(monkeypatch):
    page_html = """
<html><script>var ytInitialData = {"contents":{"videoRenderer":{"videoId":"abc123","title":{"runs":[{"text":"Agent Workflow"}]},"descriptionSnippet":{"runs":[{"text":"Video description"}]}}}};</script></html>
"""
    responses = [
        page_html,
        '<html><meta itemprop="datePublished" content="2026-03-22T05:59:00-07:00"></html>',
    ]

    class DummyResponse:
        def __init__(self, text: str):
            self.text = text

        def raise_for_status(self) -> None:
            return None

    def fake_get(*args, **kwargs):
        return DummyResponse(responses.pop(0))

    monkeypatch.setattr("services.youtube.feed.httpx.get", fake_get)

    from services.youtube.feed import fetch_channel_videos_from_page

    videos = fetch_channel_videos_from_page("https://www.youtube.com/@creator/videos")

    assert len(videos) == 1
    assert videos[0]["video_id"] == "abc123"
    assert videos[0]["published_at"] == "2026-03-22T20:59:00+08:00"


def test_discover_recent_videos_with_audit_keeps_partial_success(tmp_path, monkeypatch):
    config_path = tmp_path / "youtube_channels.yaml"
    config_path.write_text(
        """
channels:
  - channel_name: "Healthy"
    channel_id: "UC_OK"
    feed_url: "https://example.com/ok"
    enabled: true
    topic_tags:
      - "workflow"
  - channel_name: "Broken"
    channel_id: "UC_BAD"
    feed_url: "https://example.com/bad"
    enabled: true
    topic_tags:
      - "agent"
""",
        encoding="utf-8",
    )

    def fake_fetch(feed_url: str, **kwargs):
        if feed_url.endswith("/bad"):
            request = httpx.Request("GET", feed_url)
            response = httpx.Response(404, request=request)
            raise httpx.HTTPStatusError("404", request=request, response=response)
        return [
            {
                "video_id": "abc123",
                "url": "https://www.youtube.com/watch?v=abc123",
                "title": "Agent Workflow",
                "channel_id": "UC_OK",
                "channel_name": "Healthy",
                "published_at": "2026-03-27T10:00:00+08:00",
                "description": "Video description",
            }
        ]

    monkeypatch.setattr("services.youtube.feed.fetch_channel_videos", fake_fetch)
    monkeypatch.setattr(
        "services.youtube.feed.fetch_channel_videos_from_page",
        lambda channel_url, **kwargs: (_ for _ in ()).throw(httpx.ReadTimeout("fallback timeout")),
    )

    result = discover_recent_videos_with_audit(str(config_path), max_videos_per_channel=1)

    assert result["channel_count"] == 2
    assert len(result["videos"]) == 1
    assert result["videos"][0]["video_id"] == "abc123"
    assert len(result["channel_failures"]) == 1
    assert result["channel_failures"][0]["channel_name"] == "Broken"
    assert result["channel_failures"][0]["error_type"] == "HTTPStatusError"
    assert len(result["channel_failures"][0]["attempts"]) == 2
    assert result["channel_failures"][0]["attempts"][0]["source"] == "atom_feed"
    assert result["channel_failures"][0]["attempts"][1]["source"] == "channel_videos_page"
