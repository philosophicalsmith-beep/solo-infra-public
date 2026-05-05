from services.app.runtime.worker_cadence import (
    resolve_worker_profile,
    resolve_knowledge_worker_sleep_seconds,
    resolve_world_intel_processor_sleep_seconds,
)


def test_world_intel_processor_stays_hot_when_backlog_exists():
    assert resolve_world_intel_processor_sleep_seconds(
        {
            "claimed_story_count": 0,
            "processed_story_count": 0,
            "pending_raw_count": 5,
        },
        idle_seconds=180,
        hot_seconds=20,
    ) == 20


def test_world_intel_processor_returns_idle_when_no_backlog():
    assert resolve_world_intel_processor_sleep_seconds(
        {
            "claimed_story_count": 0,
            "processed_story_count": 0,
            "pending_raw_count": 0,
        },
        idle_seconds=180,
        hot_seconds=20,
    ) == 180


def test_knowledge_worker_stays_hot_after_claiming_items():
    assert resolve_knowledge_worker_sleep_seconds(
        {
            "claimed": 8,
            "done": 8,
            "failed": 0,
        },
        idle_seconds=180,
        hot_seconds=30,
    ) == 30


def test_knowledge_worker_returns_idle_when_queue_is_empty():
    assert resolve_knowledge_worker_sleep_seconds(
        {
            "claimed": 0,
            "done": 0,
            "failed": 0,
        },
        idle_seconds=180,
        hot_seconds=30,
    ) == 180


def test_worker_profile_prefers_specific_env_over_shared_defaults():
    profile = resolve_worker_profile(
        "knowledge-triage",
        environ={
            "KNOWLEDGE_WORKER_LIMIT": "99",
            "KNOWLEDGE_TRIAGE_LIMIT": "8",
            "KNOWLEDGE_TRIAGE_IDLE_POLL_SECONDS": "360",
        },
    )
    assert profile == {
        "IDLE_POLL_SECONDS": 360,
        "HOT_POLL_SECONDS": 60,
        "LIMIT": 8,
    }


def test_worker_profile_supports_string_outputs_for_pipeline_shell():
    profile = resolve_worker_profile(
        "knowledge-pipeline",
        environ={"KNOWLEDGE_SOURCE": "youtube"},
    )
    assert profile["SOURCE"] == "youtube"
    assert profile["POLL_SECONDS"] == 600
    assert profile["WORKER_LIMIT"] == 20
