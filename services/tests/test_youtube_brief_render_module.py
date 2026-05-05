"""Compatibility checks for the extracted YouTube render helpers."""

from services.app import youtube_brief_render, youtube_briefing


def test_youtube_brief_render_module_exports_core_helpers(tmp_path):
    assert callable(youtube_brief_render.build_staging_record)
    assert callable(youtube_brief_render.render_staging_markdown)
    assert callable(youtube_brief_render.stage_video_record)
    assert callable(youtube_brief_render.render_fallback_reason_label)

    video = {
        "video_id": "abc123",
        "title": "Agent 工作流方法",
        "url": "https://www.youtube.com/watch?v=abc123",
        "channel_name": "Example Creator",
        "channel_id": "UC_TEST",
        "discovery_source": "channel_videos_page",
        "published_at": "2026-03-27T10:00:00+08:00",
        "transcript_language": "zh-Hans",
        "qwen_base_url": "https://example.com/v1",
        "qwen_model": "qwen-test",
        "qwen_timeout_seconds": 30.0,
        "topic_tags": ["agent", "workflow"],
    }
    brief_result = {
        "generation_mode": "fallback",
        "fallback_reason": "json_parse_failed",
        "brief": {
            "brief_title": "Agent 工作流方法",
            "one_paragraph_summary": "这是一段视频摘要。",
            "core_takeaways": ["结论 1"],
            "knowledge_points": ["知识点 1"],
            "methods_or_frameworks": ["方法 1"],
            "use_cases": ["场景 1"],
            "caveats": ["注意 1"],
            "evidence_snippets": ["证据 1"],
            "learning_value": 88,
            "archive_value": 91,
            "topic_tags": ["agent", "workflow"],
        },
    }

    record = youtube_brief_render.build_staging_record(
        video,
        brief_result,
        "20260327-100000-youtube-knowledge-intake",
        normalize_list=youtube_briefing._normalize_list,
        coerce_score=youtube_briefing._coerce_score,
    )
    markdown = youtube_brief_render.render_staging_markdown(record)
    assert 'source_type: "youtube_video_brief"' in markdown
    assert "回退原因：LLM 返回无法解析为 JSON" in markdown

    (tmp_path / "inbox").mkdir()
    target = youtube_brief_render.stage_video_record(record, tmp_path, "20260327-100000-youtube-knowledge-intake")
    assert target.exists()
    rendered = target.read_text(encoding="utf-8")
    assert 'brief_fallback_reason: "json_parse_failed"' in rendered


def test_youtube_briefing_delegates_build_staging_record_to_render_module(monkeypatch):
    captured = {}

    def fake_build_staging_record(*args, **kwargs):
        captured["args"] = args
        captured["kwargs"] = kwargs
        return {"video_id": "abc123", "title": "Agent 工作流方法"}

    monkeypatch.setattr(youtube_brief_render, "build_staging_record", fake_build_staging_record)

    record = youtube_briefing.build_staging_record(
        {"video_id": "abc123", "title": "Agent 工作流方法"},
        {"brief": {}},
        "run-123",
    )

    assert record["video_id"] == "abc123"
    assert captured["args"][2] == "run-123"
    assert captured["kwargs"]["normalize_list"] is youtube_briefing._normalize_list
    assert captured["kwargs"]["coerce_score"] is youtube_briefing._coerce_score