"""Tests for the Wave 5D lifelog skill bundle."""

from __future__ import annotations

from solo_agent.control_plane.lifelog_skill_bundle import build_lifelog_skill_bundle


def test_build_lifelog_skill_bundle_summarizes_skill_status():
    bundle = build_lifelog_skill_bundle(
        runtime_config={"state": {"fact_db": "/tmp/fact.db"}},
        status_builder=lambda **kwargs: {
            "status": "ok",
            "surface": "lifelog_skill",
            "write_mode": "read_only",
            "generated_at": "2026-04-08T21:00:00+00:00",
            "target_date": "2026-04-08",
            "summary": {
                "entry_count": 3,
                "learning_count": 1,
                "practice_count": 1,
                "blocker_count": 1,
            },
            "items": [{"topic": "Autonomy", "activity_type": "blocker"}],
            "top_topics": [{"topic": "Autonomy", "count": 1}],
            "recommended_next_steps": [{"tool_name": "lifelog_skill_status_bundle", "reason": "blocker_present"}],
        },
    )

    assert bundle["status"] == "ok"
    assert bundle["surface"] == "lifelog_skill"
    assert bundle["write_mode"] == "read_only"
    assert bundle["summary"]["entry_count"] == 3
    assert bundle["recommended_next_steps"][0]["tool_name"] == "lifelog_skill_status_bundle"
