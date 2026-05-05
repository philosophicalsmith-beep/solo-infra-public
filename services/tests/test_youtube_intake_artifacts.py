"""Tests for YouTube intake markdown artifacts."""

from pathlib import Path

from services.app.youtube_intake_artifacts import (
    render_youtube_intake_review,
    render_youtube_retry_review,
    write_youtube_intake_artifact,
)
from services.app.youtube_retry_review import build_retry_review
from services.youtube.state import (
    init_state_db,
    mark_video_brief_config,
    mark_video_brief_result,
    mark_video_enriched,
    upsert_discovered_video,
)


def test_render_youtube_intake_review_is_human_readable():
    markdown = render_youtube_intake_review(
        {
            "generated_at": "2026-04-08T09:00:00+08:00",
            "summary": {
                "total_runs": 3,
                "completed_runs": 2,
                "failed_runs": 1,
                "retry_recommended_videos": 2,
                "fallback_videos": 2,
                "staged_videos": 4,
                "failed_videos": 1,
            },
            "latest_runs": [
                {
                    "run_id": "run-20260408",
                    "status": "completed",
                    "discovered_count": 6,
                    "staged_count": 2,
                    "failed_count": 1,
                    "source_failed_count": 1,
                }
            ],
            "recent_video_outcomes": [
                {
                    "video_id": "vid-1",
                    "title": "Agent workflow debrief",
                    "channel_name": "Creator",
                    "outcome": "fallback",
                    "brief_generation_mode": "fallback",
                    "retry_recommended": 1,
                    "retry_reason": "llm_read_timeout",
                },
                {
                    "video_id": "vid-2",
                    "title": "Stable systems thinking",
                    "channel_name": "Creator",
                    "outcome": "staged",
                    "brief_generation_mode": "llm",
                    "retry_recommended": 0,
                    "retry_reason": "",
                },
            ],
        }
    )

    assert "# YouTube Intake Review" in markdown
    assert "## Summary" in markdown
    assert "总运行数：3" in markdown
    assert "建议重试视频：2" in markdown
    assert "## Latest Runs" in markdown
    assert "run-20260408" in markdown
    assert "## Recent Video Outcomes" in markdown
    assert "llm_read_timeout" in markdown


def test_render_youtube_retry_review_highlights_retry_reasons():
    markdown = render_youtube_retry_review(
        {
            "generated_at": "2026-04-08T09:30:00+08:00",
            "summary": {
                "retry_candidates": 3,
                "reason_counts": {
                    "llm_read_timeout": 2,
                    "llm_connect_timeout": 1,
                },
                "model_counts": {
                    "qwen3-coder-next": 2,
                    "qwen3.5-plus": 1,
                },
            },
            "candidates": [
                {
                    "video_id": "vid-1",
                    "title": "Timeout-heavy video",
                    "channel_name": "Creator A",
                    "brief_generation_mode": "fallback",
                    "retry_reason": "llm_read_timeout",
                    "retry_count": 1,
                }
            ],
            "audit_samples": [
                {
                    "video_id": "vid-2",
                    "title": "Fallback sample",
                    "brief_generation_mode": "fallback",
                    "brief_fallback_reason": "llm_connect_timeout",
                    "retry_recommended": 1,
                }
            ],
        }
    )

    assert "# YouTube Retry Review" in markdown
    assert "## Retry Pressure" in markdown
    assert "llm_read_timeout" in markdown
    assert "qwen3-coder-next" in markdown
    assert "## Candidates" in markdown
    assert "Timeout-heavy video" in markdown
    assert "## Audit Samples" in markdown
    assert "generation_mode=fallback" in markdown


def test_write_youtube_intake_artifact_persists_markdown(tmp_path):
    output_path = tmp_path / "artifacts" / "youtube-review.md"

    result = write_youtube_intake_artifact(
        {
            "generated_at": "2026-04-08T10:00:00+08:00",
            "summary": {
                "total_runs": 1,
                "completed_runs": 1,
                "failed_runs": 0,
                "retry_recommended_videos": 0,
                "fallback_videos": 0,
                "staged_videos": 1,
                "failed_videos": 0,
            },
            "latest_runs": [],
            "recent_video_outcomes": [],
        },
        str(output_path),
    )

    assert result["output_path"] == str(output_path)
    assert result["artifact_type"] == "youtube_intake_review"
    assert Path(result["output_path"]).exists()
    assert "# YouTube Intake Review" in Path(result["output_path"]).read_text(encoding="utf-8")


def test_render_youtube_retry_review_accepts_canonical_service_payload(tmp_path):
    db_path = str(tmp_path / "youtube_intake.db")
    conn = init_state_db(db_path)
    upsert_discovered_video(
        conn,
        {
            "video_id": "vid-1",
            "url": "https://www.youtube.com/watch?v=vid-1",
            "title": "Retry Candidate",
            "channel_name": "Creator",
            "channel_id": "UC_TEST",
            "published_at": "",
            "description": "",
            "duration_seconds": 600,
            "is_short": False,
        },
    )
    mark_video_enriched(conn, "vid-1")
    mark_video_brief_config(
        conn,
        "vid-1",
        qwen_base_url="https://example.com/v1",
        qwen_model="qwen3-coder-next",
        qwen_timeout_seconds=120,
    )
    mark_video_brief_result(conn, "vid-1", generation_mode="fallback", fallback_reason="llm_read_timeout")
    conn.close()

    markdown = render_youtube_retry_review(build_retry_review(db_path, limit=5))

    assert "# YouTube Retry Review" in markdown
    assert "Retry Candidate" in markdown
    assert "llm_read_timeout" in markdown
