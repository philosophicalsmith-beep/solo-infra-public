"""Tests for YouTube intake review read model."""

from services.youtube.state import (
    begin_run,
    finish_run,
    init_state_db,
    mark_video_brief_config,
    mark_video_brief_result,
    mark_video_briefed,
    mark_video_enriched,
    mark_video_staged,
    upsert_discovered_video,
)
from services.app.youtube_intake_review import (
    build_youtube_intake_review,
    get_latest_intake_runs,
    list_recent_video_outcomes,
)


def test_build_review_summarizes_latest_runs(tmp_path):
    db_path = str(tmp_path / "youtube_intake.db")
    conn = init_state_db(db_path)

    begin_run(conn, "run-old")
    finish_run(
        conn,
        "run-old",
        {
            "channel_count": 1,
            "discovered": 1,
            "source_failed": 0,
            "channel_failures": [],
            "enriched": 1,
            "briefed": 1,
            "staged": 1,
            "dismissed": 0,
            "failed": 0,
            "qwen_model": "qwen3-coder-next",
            "qwen_timeout_seconds": 120,
        },
    )
    begin_run(conn, "run-new")
    finish_run(
        conn,
        "run-new",
        {
            "channel_count": 2,
            "discovered": 3,
            "source_failed": 1,
            "channel_failures": [{"channel_name": "Broken"}],
            "enriched": 2,
            "briefed": 2,
            "staged": 1,
            "dismissed": 1,
            "failed": 1,
            "qwen_model": "qwen3.5-plus",
            "qwen_timeout_seconds": 45,
        },
    )
    conn.close()

    review = build_youtube_intake_review(db_path, limit=2)

    assert review["summary"]["total_runs"] == 2
    assert review["summary"]["completed_runs"] == 2
    assert review["summary"]["latest_run_id"] == "run-new"
    assert review["summary"]["latest_status"] == "completed"
    assert review["summary"]["latest_discovered_count"] == 3
    assert review["latest_runs"][0]["run_id"] == "run-new"
    assert review["latest_runs"][1]["run_id"] == "run-old"


def test_list_recent_video_outcomes_orders_latest_first(tmp_path):
    db_path = str(tmp_path / "youtube_intake.db")
    conn = init_state_db(db_path)

    _record_video(conn, video_id="older", title="Older Video")
    _record_video(conn, video_id="newer", title="Newer Video")
    mark_video_staged(conn, "newer", "/tmp/inbox/newer.md")
    conn.close()

    outcomes = list_recent_video_outcomes(db_path, limit=2)

    assert [item["video_id"] for item in outcomes] == ["newer", "older"]


def test_review_counts_retry_recommended_videos(tmp_path):
    db_path = str(tmp_path / "youtube_intake.db")
    conn = init_state_db(db_path)

    _record_video(conn, video_id="retry-me", title="Retry Me")
    mark_video_brief_config(
        conn,
        "retry-me",
        qwen_base_url="https://example.com/v1",
        qwen_model="qwen3-coder-next",
        qwen_timeout_seconds=120,
    )
    mark_video_brief_result(
        conn,
        "retry-me",
        generation_mode="fallback",
        fallback_reason="llm_read_timeout",
    )

    _record_video(conn, video_id="steady", title="Steady Video")
    mark_video_briefed(conn, "steady")
    mark_video_staged(conn, "steady", "/tmp/inbox/steady.md")

    begin_run(conn, "run-review")
    finish_run(
        conn,
        "run-review",
        {
            "channel_count": 1,
            "discovered": 2,
            "source_failed": 0,
            "channel_failures": [],
            "enriched": 2,
            "briefed": 2,
            "staged": 1,
            "dismissed": 0,
            "failed": 0,
            "qwen_model": "qwen3-coder-next",
            "qwen_timeout_seconds": 120,
        },
    )
    conn.close()

    review = build_youtube_intake_review(db_path, limit=5)

    assert review["summary"]["retry_recommended_videos"] == 1
    assert review["summary"]["fallback_videos"] == 1
    assert review["summary"]["staged_videos"] == 1
    assert review["summary"]["failed_videos"] == 0
    assert review["summary"]["status_counts"]["staged"] == 1
    assert review["summary"]["status_counts"]["fallback"] == 1


def test_review_handles_empty_db(tmp_path):
    db_path = str(tmp_path / "youtube_intake.db")
    conn = init_state_db(db_path)
    conn.close()

    assert get_latest_intake_runs(db_path, limit=5) == []
    assert list_recent_video_outcomes(db_path, limit=5) == []

    review = build_youtube_intake_review(db_path, limit=5)

    assert review["latest_runs"] == []
    assert review["recent_video_outcomes"] == []
    assert review["summary"]["total_runs"] == 0
    assert review["summary"]["retry_recommended_videos"] == 0


def _record_video(conn, *, video_id: str, title: str) -> None:
    upsert_discovered_video(
        conn,
        {
            "video_id": video_id,
            "url": f"https://www.youtube.com/watch?v={video_id}",
            "title": title,
            "channel_name": "Creator",
            "channel_id": "UC_TEST",
            "published_at": "",
            "description": "",
            "duration_seconds": 600,
            "is_short": False,
        },
    )
    mark_video_enriched(conn, video_id)
