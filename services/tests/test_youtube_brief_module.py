"""Compatibility checks for the extracted YouTube brief module."""

from services.app.youtube_briefing import (
    build_staging_record,
    generate_video_brief,
    render_staging_markdown,
    stage_video_record,
)


def test_youtube_briefing_module_exports_core_helpers(tmp_path):
    assert callable(generate_video_brief)
    assert callable(build_staging_record)
    assert callable(render_staging_markdown)
    assert callable(stage_video_record)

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
        "generation_mode": "llm",
        "fallback_reason": "",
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

    record = build_staging_record(
        video,
        brief_result,
        "20260327-100000-youtube-knowledge-intake",
    )
    markdown = render_staging_markdown(record)
    assert 'source_type: "youtube_video_brief"' in markdown

    (tmp_path / "inbox").mkdir()
    target = stage_video_record(record, tmp_path, "20260327-100000-youtube-knowledge-intake")
    assert target.exists()
    rendered = target.read_text(encoding="utf-8")
    assert 'source_type: "youtube_video_brief"' in rendered
    assert 'video_id: "abc123"' in rendered
    assert "# Agent 工作流方法" in rendered