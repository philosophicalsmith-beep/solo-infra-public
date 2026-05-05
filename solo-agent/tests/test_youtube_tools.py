from __future__ import annotations

import json
from pathlib import Path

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
from solo_agent.core.skill_loader import load_skill
from solo_agent.tools.briefing_tools import BriefingRuntime


def _runtime(tmp_path, *, skill_name: str = "youtube-knowledge-intake") -> BriefingRuntime:
    return BriefingRuntime(
        config={
            "youtube": {
                "channels_config_path": str(tmp_path / "youtube_channels.yaml"),
                "staging_dir": str(tmp_path / "youtube-staging"),
                "state_db_path": str(tmp_path / "youtube_intake.db"),
                "artifact_dir": str(tmp_path / "artifacts"),
            },
            "llm": {
                "api_key": "test-key",
                "model": "qwen-test",
                "base_url": "https://example.test/v1",
            },
        },
        skill_name=skill_name,
        run_id="run-youtube-tools",
        fact_db_path=str(tmp_path / "fact.db"),
    )


def test_youtube_skill_declares_required_tools():
    skills_dir = Path(__file__).resolve().parents[2] / "skills"
    skill = load_skill("youtube-knowledge-intake", str(skills_dir))

    assert "run_youtube_intake" in skill["tools_required"]
    assert "review_youtube_intake" in skill["tools_required"]
    assert "review_youtube_retry_queue" in skill["tools_required"]


def test_build_registry_exposes_youtube_intake_tools(tmp_path):
    registry = _runtime(tmp_path).build_registry()

    assert registry.has_tool("run_youtube_intake")
    assert registry.has_tool("review_youtube_intake")
    assert registry.has_tool("review_youtube_retry_queue")


def test_run_youtube_intake_forwards_execute_and_retry_modes(tmp_path, monkeypatch):
    from solo_agent.tools import youtube_tools

    runtime = _runtime(tmp_path)
    registry = runtime.build_registry()
    captured: dict[str, dict] = {}

    def fake_execute(channels_config_path, staging_dir, **kwargs):
        captured["execute"] = {
            "channels_config_path": channels_config_path,
            "staging_dir": staging_dir,
            **kwargs,
        }
        return {"run_id": "run-execute", "staged": 1}

    def fake_retry(staging_dir, **kwargs):
        captured["retry"] = {
            "staging_dir": staging_dir,
            **kwargs,
        }
        return {"run_id": "run-retry", "restaged": 1}

    monkeypatch.setattr(
        youtube_tools,
        "execute",
        fake_execute,
    )
    monkeypatch.setattr(
        youtube_tools,
        "retry_recommended_fallbacks",
        fake_retry,
    )

    normal_payload = json.loads(
        registry.call(
            "run_youtube_intake",
            max_videos_per_channel=2,
            qwen_model="qwen-explicit",
        )
    )
    retry_payload = json.loads(
        registry.call(
            "run_youtube_intake",
            retry_recommended_only=True,
            retry_limit=3,
        )
    )

    assert normal_payload["run_id"] == "run-execute"
    assert captured["execute"]["channels_config_path"].endswith("youtube_channels.yaml")
    assert captured["execute"]["staging_dir"].endswith("youtube-staging")
    assert captured["execute"]["state_db_path"].endswith("youtube_intake.db")
    assert captured["execute"]["max_videos_per_channel"] == 2
    assert captured["execute"]["qwen_model"] == "qwen-explicit"

    assert retry_payload["run_id"] == "run-retry"
    assert captured["retry"]["staging_dir"].endswith("youtube-staging")
    assert captured["retry"]["state_db_path"].endswith("youtube_intake.db")
    assert captured["retry"]["retry_limit"] == 3


def test_review_youtube_tools_render_markdown_and_artifacts(tmp_path):
    runtime = _runtime(tmp_path)
    db_path = Path(runtime.config["youtube"]["state_db_path"])
    conn = init_state_db(str(db_path))

    _record_video(conn, video_id="steady", title="Stable Video")
    mark_video_brief_config(
        conn,
        "steady",
        qwen_base_url="https://example.test/v1",
        qwen_model="qwen3-coder-next",
        qwen_timeout_seconds=120,
    )
    mark_video_briefed(conn, "steady")
    mark_video_staged(conn, "steady", str(tmp_path / "youtube-staging" / "inbox" / "steady.md"))

    _record_video(conn, video_id="retry-me", title="Retry Video")
    mark_video_brief_config(
        conn,
        "retry-me",
        qwen_base_url="https://example.test/v1",
        qwen_model="qwen3.5-plus",
        qwen_timeout_seconds=120,
    )
    mark_video_brief_result(conn, "retry-me", generation_mode="fallback", fallback_reason="llm_read_timeout")

    begin_run(conn, "run-youtube-review")
    finish_run(
        conn,
        "run-youtube-review",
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

    registry = runtime.build_registry()
    intake_output_path = tmp_path / "artifacts" / "youtube-intake-review.md"
    retry_output_path = tmp_path / "artifacts" / "youtube-retry-review.md"

    intake_payload = json.loads(
        registry.call(
            "review_youtube_intake",
            limit=5,
            output_path=str(intake_output_path),
        )
    )
    retry_payload = json.loads(
        registry.call(
            "review_youtube_retry_queue",
            limit=5,
            output_path=str(retry_output_path),
        )
    )

    assert intake_payload["review"]["summary"]["total_runs"] == 1
    assert intake_payload["artifact"]["output_path"] == str(intake_output_path)
    assert "# YouTube Intake Review" in intake_payload["markdown"]
    assert intake_output_path.exists()

    assert retry_payload["review"]["summary"]["retry_candidates"] == 1
    assert retry_payload["artifact"]["output_path"] == str(retry_output_path)
    assert "llm_read_timeout" in retry_payload["markdown"]
    assert retry_output_path.exists()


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
