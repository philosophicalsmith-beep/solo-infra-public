"""Tests for YouTube intake state tracking."""

import json
import sqlite3

import pytest

from services.youtube.state import (
    begin_run,
    build_retry_report,
    build_trial_stats,
    finish_run,
    get_video_state,
    init_state_db,
    list_retry_candidates,
    mark_transcript_failed,
    mark_video_brief_config,
    mark_video_brief_result,
    mark_video_brief_started,
    mark_video_briefed,
    mark_video_enriched,
    mark_video_retry_attempted,
    mark_video_short_skipped,
    mark_video_staged,
    should_skip_video,
    upsert_discovered_video,
)


def test_state_db_tracks_video_lifecycle(tmp_path):
    db_path = tmp_path / "youtube_intake.db"
    conn = init_state_db(str(db_path))

    begin_run(conn, "run-1")
    upsert_discovered_video(
        conn,
        {
            "video_id": "abc123",
            "url": "https://www.youtube.com/watch?v=abc123",
            "title": "Agent Workflow",
            "channel_name": "Creator",
            "channel_id": "UC_TEST",
            "published_at": "2026-03-27T10:00:00+08:00",
            "description": "Video description",
            "duration_seconds": 600,
            "is_short": False,
        },
    )
    mark_video_enriched(conn, "abc123")
    mark_video_briefed(conn, "abc123")
    mark_video_staged(conn, "abc123", "/tmp/staging/inbox/run-1__abc123.md")
    finish_run(
        conn,
        "run-1",
        {
            "qwen_base_url": "https://example.com/v1",
            "qwen_model": "qwen3-coder-next",
            "qwen_timeout_seconds": 120,
            "channel_count": 1,
            "discovered": 1,
            "source_failed": 0,
            "channel_failures": [],
            "enriched": 1,
            "briefed": 1,
            "staged": 1,
            "dismissed": 0,
            "failed": 0,
        },
    )

    state = get_video_state(conn, "abc123")
    assert state is not None
    assert state["transcript_status"] == "ready"
    assert state["brief_status"] == "ready"
    assert state["archive_status"] == "staged"
    assert should_skip_video(conn, "abc123") is True

    run_row = conn.execute(
        """
        SELECT channel_count, discovered_count, source_failed_count, source_failures_json,
               enriched_count, briefed_count, staged_count, qwen_model, qwen_timeout_seconds, status
        FROM youtube_runs
        WHERE run_id = ?
        """,
        ("run-1",),
    ).fetchone()
    assert run_row["channel_count"] == 1
    assert run_row["discovered_count"] == 1
    assert run_row["source_failed_count"] == 0
    assert json.loads(run_row["source_failures_json"]) == []
    assert run_row["enriched_count"] == 1
    assert run_row["briefed_count"] == 1
    assert run_row["staged_count"] == 1
    assert run_row["qwen_model"] == "qwen3-coder-next"
    assert run_row["qwen_timeout_seconds"] == 120
    assert run_row["status"] == "completed"
    conn.close()


def test_state_db_records_failures_and_short_skips(tmp_path):
    db_path = tmp_path / "youtube_intake.db"
    conn = init_state_db(str(db_path))

    upsert_discovered_video(
        conn,
        {
            "video_id": "short1",
            "url": "https://www.youtube.com/watch?v=short1",
            "title": "Short video",
            "channel_name": "Creator",
            "channel_id": "UC_TEST",
            "published_at": "",
            "description": "",
            "duration_seconds": 60,
            "is_short": True,
        },
    )
    mark_video_short_skipped(conn, "short1")

    upsert_discovered_video(
        conn,
        {
            "video_id": "fail1",
            "url": "https://www.youtube.com/watch?v=fail1",
            "title": "Failed video",
            "channel_name": "Creator",
            "channel_id": "UC_TEST",
            "published_at": "",
            "description": "",
            "duration_seconds": 600,
            "is_short": False,
        },
    )
    mark_transcript_failed(conn, "fail1")

    short_state = get_video_state(conn, "short1")
    fail_state = get_video_state(conn, "fail1")
    assert short_state["archive_status"] == "dismissed"
    assert short_state["last_error"] == "short_skipped"
    assert fail_state["transcript_status"] == "failed"
    assert fail_state["archive_status"] == "failed"
    conn.close()


def test_state_db_records_brief_generation_progress_and_timeout_fallback(tmp_path):
    db_path = tmp_path / "youtube_intake.db"
    conn = init_state_db(str(db_path))

    upsert_discovered_video(
        conn,
        {
            "video_id": "timeout1",
            "url": "https://www.youtube.com/watch?v=timeout1",
            "title": "Timeout video",
            "channel_name": "Creator",
            "channel_id": "UC_TEST",
            "published_at": "",
            "description": "",
            "duration_seconds": 600,
            "is_short": False,
        },
    )
    mark_video_enriched(conn, "timeout1")
    mark_video_brief_started(conn, "timeout1")

    pending_state = get_video_state(conn, "timeout1")
    assert pending_state["transcript_status"] == "ready"
    assert pending_state["brief_status"] == "generating"
    assert pending_state["brief_generation_mode"] == "llm_pending"
    assert pending_state["brief_fallback_reason"] == ""
    assert pending_state["brief_started_at"]
    assert pending_state["last_error"] == "llm_request_in_progress"

    mark_video_brief_result(
        conn,
        "timeout1",
        generation_mode="fallback",
        fallback_reason="llm_request_timeout",
    )

    final_state = get_video_state(conn, "timeout1")
    assert final_state["brief_status"] == "fallback"
    assert final_state["brief_generation_mode"] == "fallback"
    assert final_state["brief_fallback_reason"] == "llm_request_timeout"
    assert final_state["brief_started_at"]
    assert final_state["last_error"] == "llm_request_timeout"
    assert final_state["retry_recommended"] == 1
    assert final_state["retry_reason"] == "llm_request_timeout"
    assert final_state["next_retry_after"]

    candidates = list_retry_candidates(conn, limit=5)
    assert [item["video_id"] for item in candidates] == ["timeout1"]

    mark_video_retry_attempted(conn, "timeout1")
    retried_state = get_video_state(conn, "timeout1")
    assert retried_state["retry_count"] == 1
    assert retried_state["last_retry_at"]
    conn.close()


def test_finish_run_persists_channel_failures_for_audit(tmp_path):
    db_path = tmp_path / "youtube_intake.db"
    conn = init_state_db(str(db_path))

    begin_run(conn, "run-2")
    finish_run(
        conn,
        "run-2",
        {
            "channel_count": 3,
            "discovered": 1,
            "source_failed": 2,
            "channel_failures": [
                {
                    "channel_name": "Broken One",
                    "channel_id": "UC_BAD_1",
                    "feed_url": "https://example.com/one",
                    "error_type": "HTTPStatusError",
                    "error_message": "404",
                },
                {
                    "channel_name": "Broken Two",
                    "channel_id": "UC_BAD_2",
                    "feed_url": "https://example.com/two",
                    "error_type": "ReadTimeout",
                    "error_message": "timed out",
                },
            ],
            "enriched": 1,
            "briefed": 1,
            "staged": 1,
            "dismissed": 0,
            "failed": 0,
        },
    )

    run_row = conn.execute(
        """
        SELECT channel_count, source_failed_count, source_failures_json, status
        FROM youtube_runs
        WHERE run_id = ?
        """,
        ("run-2",),
    ).fetchone()
    failures = json.loads(run_row["source_failures_json"])
    assert run_row["channel_count"] == 3
    assert run_row["source_failed_count"] == 2
    assert run_row["status"] == "completed"
    assert len(failures) == 2
    assert failures[0]["channel_name"] == "Broken One"
    assert failures[1]["error_type"] == "ReadTimeout"
    conn.close()


def test_build_retry_report_and_trial_stats_include_model_audit(tmp_path):
    db_path = tmp_path / "youtube_intake.db"
    conn = init_state_db(str(db_path))

    upsert_discovered_video(
        conn,
        {
            "video_id": "a1",
            "url": "https://www.youtube.com/watch?v=a1",
            "title": "Video A",
            "channel_name": "Channel A",
            "channel_id": "UC_A",
            "published_at": "",
            "description": "",
            "duration_seconds": 600,
            "is_short": False,
        },
    )
    mark_video_enriched(conn, "a1")
    mark_video_brief_config(
        conn,
        "a1",
        qwen_base_url="https://example.com/v1",
        qwen_model="qwen3-coder-next",
        qwen_timeout_seconds=120,
    )
    mark_video_brief_result(conn, "a1", generation_mode="fallback", fallback_reason="llm_read_timeout")

    upsert_discovered_video(
        conn,
        {
            "video_id": "b2",
            "url": "https://www.youtube.com/watch?v=b2",
            "title": "Video B",
            "channel_name": "Channel B",
            "channel_id": "UC_B",
            "published_at": "",
            "description": "",
            "duration_seconds": 600,
            "is_short": False,
        },
    )
    mark_video_enriched(conn, "b2")
    mark_video_brief_config(
        conn,
        "b2",
        qwen_base_url="https://example.com/v1",
        qwen_model="qwen3.5-plus",
        qwen_timeout_seconds=45,
    )
    mark_video_brief_result(conn, "b2", generation_mode="llm", fallback_reason="")

    retry_report = build_retry_report(conn, limit=5)
    assert retry_report["retry_candidates"] == 1
    assert retry_report["reason_counts"]["llm_read_timeout"] == 1
    assert retry_report["model_counts"]["qwen3-coder-next"] == 1

    stats = build_trial_stats(conn)
    assert stats["total_videos"] == 2
    assert stats["transcript_counts"]["ready"] == 2
    assert stats["generation_mode_counts"]["fallback"] == 1
    assert stats["generation_mode_counts"]["llm"] == 1
    assert stats["fallback_reason_counts"]["llm_read_timeout"] == 1
    assert stats["model_counts"]["qwen3-coder-next"] == 1
    assert stats["model_counts"]["qwen3.5-plus"] == 1
    assert stats["retry_recommended_count"] == 1
    conn.close()


def test_mark_video_failed_clears_generating_and_retry_state(tmp_path):
    db_path = tmp_path / "youtube_intake.db"
    conn = init_state_db(str(db_path))

    upsert_discovered_video(
        conn,
        {
            "video_id": "fail-after-start",
            "url": "https://www.youtube.com/watch?v=fail-after-start",
            "title": "Failure Example",
            "channel_name": "Creator",
            "channel_id": "UC_TEST",
            "published_at": "",
            "description": "",
            "duration_seconds": 600,
            "is_short": False,
        },
    )
    mark_video_enriched(conn, "fail-after-start")
    mark_video_brief_started(conn, "fail-after-start")
    mark_video_brief_result(
        conn,
        "fail-after-start",
        generation_mode="fallback",
        fallback_reason="llm_read_timeout",
    )

    from services.youtube.state import mark_video_failed

    mark_video_failed(conn, "fail-after-start", reason="processing_exception:RuntimeError")
    state = get_video_state(conn, "fail-after-start")

    assert state["brief_status"] == "failed"
    assert state["brief_generation_mode"] == "failed"
    assert state["brief_fallback_reason"] == ""
    assert state["archive_status"] == "failed"
    assert state["retry_recommended"] == 0
    assert state["retry_reason"] == ""
    assert state["next_retry_after"] == ""
    assert state["last_error"] == "processing_exception:RuntimeError"
    conn.close()


def test_init_state_db_records_schema_version(tmp_path):
    db_path = tmp_path / "youtube_intake.db"

    conn = init_state_db(str(db_path))
    row = conn.execute(
        "SELECT version FROM schema_versions WHERE schema_name = ?",
        ("services.youtube.state",),
    ).fetchone()

    assert row is not None
    assert row[0] == 1
    conn.close()


def test_init_state_db_rejects_future_schema_version(tmp_path):
    db_path = tmp_path / "youtube-future.db"

    with sqlite3.connect(db_path) as conn:
        conn.execute(
            """
            CREATE TABLE schema_versions (
                schema_name TEXT PRIMARY KEY,
                version INTEGER NOT NULL,
                updated_at TEXT DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        conn.execute(
            "INSERT INTO schema_versions (schema_name, version) VALUES (?, ?)",
            ("services.youtube.state", 99),
        )
        conn.commit()

    with pytest.raises(RuntimeError, match="schema version"):
        init_state_db(str(db_path))
