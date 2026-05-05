"""Tests for the canonical YouTube retry review app service."""

from services.app.youtube_retry_review import (
    build_retry_review,
    list_fallback_audit_samples,
    summarize_retry_pressure,
)
from services.youtube.state import (
    init_state_db,
    mark_video_brief_config,
    mark_video_brief_result,
    mark_video_enriched,
    upsert_discovered_video,
)


def test_build_retry_review_returns_canonical_payload(tmp_path):
    db_path = str(tmp_path / "youtube_intake.db")
    conn = init_state_db(db_path)

    _record_fallback_video(
        conn,
        video_id="retry-1",
        title="Retry One",
        qwen_model="qwen3-coder-next",
        fallback_reason="llm_read_timeout",
    )
    _record_fallback_video(
        conn,
        video_id="retry-2",
        title="Retry Two",
        qwen_model="qwen3.5-plus",
        fallback_reason="llm_connect_timeout",
    )
    _record_fallback_video(
        conn,
        video_id="fallback-no-retry",
        title="Fallback Only",
        qwen_model="qwen3-coder-next",
        fallback_reason="json_parse_failed",
    )
    conn.close()

    review = build_retry_review(db_path, limit=1)

    assert review["summary"]["retry_candidates"] == 2
    assert review["summary"]["reason_counts"] == {
        "llm_connect_timeout": 1,
        "llm_read_timeout": 1,
    }
    assert review["summary"]["model_counts"] == {
        "qwen3-coder-next": 1,
        "qwen3.5-plus": 1,
    }
    assert len(review["candidates"]) == 1
    assert len(review["audit_samples"]) == 1
    assert review["candidates"][0]["retry_recommended"] == 1
    assert review["candidates"][0]["outcome"] == "fallback"


def test_list_fallback_audit_samples_includes_non_retry_fallbacks(tmp_path):
    db_path = str(tmp_path / "youtube_intake.db")
    conn = init_state_db(db_path)

    _record_fallback_video(
        conn,
        video_id="retry-1",
        title="Retry One",
        qwen_model="qwen3-coder-next",
        fallback_reason="llm_read_timeout",
    )
    _record_fallback_video(
        conn,
        video_id="fallback-no-retry",
        title="Fallback Only",
        qwen_model="qwen3-coder-next",
        fallback_reason="json_parse_failed",
    )

    upsert_discovered_video(
        conn,
        {
            "video_id": "steady",
            "url": "https://www.youtube.com/watch?v=steady",
            "title": "Steady",
            "channel_name": "Creator",
            "channel_id": "UC_TEST",
            "published_at": "",
            "description": "",
            "duration_seconds": 600,
            "is_short": False,
        },
    )
    mark_video_enriched(conn, "steady")
    mark_video_brief_config(
        conn,
        "steady",
        qwen_base_url="https://example.com/v1",
        qwen_model="qwen3-coder-next",
        qwen_timeout_seconds=120,
    )
    mark_video_brief_result(conn, "steady", generation_mode="llm", fallback_reason="")
    conn.close()

    samples = list_fallback_audit_samples(db_path, limit=10)
    pressure = summarize_retry_pressure(db_path)

    assert {item["video_id"] for item in samples} == {"retry-1", "fallback-no-retry"}
    assert all(item["brief_generation_mode"] == "fallback" for item in samples)
    assert pressure["retry_candidates"] == 1
    assert pressure["reason_counts"] == {"llm_read_timeout": 1}
    assert pressure["model_counts"] == {"qwen3-coder-next": 1}


def _record_fallback_video(
    conn,
    *,
    video_id: str,
    title: str,
    qwen_model: str,
    fallback_reason: str,
) -> None:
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
    mark_video_brief_config(
        conn,
        video_id,
        qwen_base_url="https://example.com/v1",
        qwen_model=qwen_model,
        qwen_timeout_seconds=120,
    )
    mark_video_brief_result(conn, video_id, generation_mode="fallback", fallback_reason=fallback_reason)
