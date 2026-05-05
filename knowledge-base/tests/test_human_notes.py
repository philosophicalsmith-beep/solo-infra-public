"""Human note generation tests."""

from datetime import datetime

from knowledge_base.human_notes import (
    render_briefing_note,
    render_youtube_note,
    write_briefing_note,
    write_youtube_note,
)


def test_render_briefing_note_includes_summary_sections():
    docs = [
        {
            "title": "AI 基础设施周报",
            "url": "https://example.com/ai",
            "source_type": "daily_briefing_archive",
            "tags": ["ai", "daily-briefing"],
            "metadata": {
                "score": 85,
                "archive_reason": "high_score",
                "promotion_status": "archived",
                "ai_category": "AI Infra",
            },
        }
    ]

    note = render_briefing_note(
        docs,
        run_id="20260325-064500-daily-briefing",
        generated_at=datetime(2026, 3, 25, 7, 0, 0),
    )

    assert "# 晨报沉淀笔记 - 20260325-064500-daily-briefing" in note
    assert "沉淀文章数：1" in note
    assert "AI 基础设施周报" in note
    assert "归档分数：85" in note


def test_write_briefing_note_creates_markdown_file(tmp_path):
    docs = [
        {
            "title": "宏观观察",
            "url": "https://example.com/macro",
            "source_type": "daily_briefing_archive",
            "tags": ["world"],
            "metadata": {
                "score": 81,
                "archive_reason": "core_domain_signal",
                "promotion_status": "archived",
                "ai_category": "world",
            },
        }
    ]

    note_path = write_briefing_note(
        str(tmp_path),
        docs,
        run_id="20260325-064500-daily-briefing",
        generated_at=datetime(2026, 3, 25, 7, 0, 0),
    )

    content = (tmp_path / "briefings" / "2026" / "03" / "briefing-20260325-064500-daily-briefing.md").read_text(
        encoding="utf-8"
    )
    assert note_path.endswith("briefing-20260325-064500-daily-briefing.md")
    assert "宏观观察" in content


def test_render_youtube_note_includes_event_sections():
    docs = [
        {
            "title": "Claude Code 发布说明",
            "url": "https://www.youtube.com/watch?v=abc123",
            "source_type": "youtube_video_brief",
            "tags": ["youtube", "agent"],
            "metadata": {
                "channel_name": "Anthropic",
                "time_sensitivity": "timely",
                "event_signal_summary": "Anthropic 说明了 Claude Code 的开放范围与定位。",
                "event_entities": ["Anthropic", "Claude Code"],
                "brief_generation_mode": "llm",
                "learning_value": 91,
                "archive_value": 87,
            },
        }
    ]

    note = render_youtube_note(
        docs,
        run_id="run-youtube-20260402",
        generated_at=datetime(2026, 4, 2, 8, 0, 0),
    )

    assert "# YouTube 知识稿笔记 - run-youtube-20260402" in note
    assert "知识稿条目数：1" in note
    assert "Claude Code 发布说明" in note
    assert "Anthropic 说明了 Claude Code 的开放范围与定位。" in note
    assert "频道：Anthropic" in note


def test_write_youtube_note_creates_markdown_file(tmp_path):
    docs = [
        {
            "title": "OpenAI 发布更新",
            "url": "https://www.youtube.com/watch?v=event123",
            "source_type": "youtube_video_brief",
            "tags": ["youtube", "ai"],
            "metadata": {
                "channel_name": "OpenAI",
                "time_sensitivity": "timely",
                "event_signal_summary": "OpenAI 公布了新的模型发布时间窗口。",
                "event_entities": ["OpenAI"],
                "brief_generation_mode": "llm",
                "learning_value": 88,
                "archive_value": 84,
            },
        }
    ]

    note_path = write_youtube_note(
        str(tmp_path),
        docs,
        run_id="run-youtube-20260402",
        generated_at=datetime(2026, 4, 2, 8, 0, 0),
    )

    content = (tmp_path / "youtube" / "2026" / "04" / "youtube-run-youtube-20260402.md").read_text(
        encoding="utf-8"
    )
    assert note_path.endswith("youtube-run-youtube-20260402.md")
    assert "OpenAI 发布更新" in content
