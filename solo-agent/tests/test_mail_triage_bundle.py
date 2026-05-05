"""Tests for the Wave 5B mail triage bundle."""

from __future__ import annotations

from solo_agent.control_plane.mail_triage_bundle import build_mail_triage_bundle


def test_build_mail_triage_bundle_summarizes_mail_triage_status():
    bundle = build_mail_triage_bundle(
        runtime_config={"state": {"fact_db": "/tmp/fact.db"}},
        source="fixture",
        fixture_dir="/tmp/mail-fixtures",
        status_builder=lambda **kwargs: {
            "status": "ok",
            "surface": "mail_triage",
            "write_mode": "preview_only",
            "generated_at": "2026-04-10T10:00:00",
            "source": "fixture",
            "summary": {
                "message_count": 2,
                "reply_needed_count": 1,
                "park_count": 1,
                "discard_count": 0,
                "written_count": 0,
            },
            "triage_results": [{"thread_id": "thread-agent-1", "triage_decision": "reply_needed"}],
            "action_candidates": [{"target_surface": "attention_triage", "recommended_action": "reply_needed"}],
            "recommended_next_steps": [{"tool_name": "mail_triage_status_bundle", "reason": "reply_needed_present"}],
        },
    )

    assert bundle["status"] == "ok"
    assert bundle["surface"] == "mail_triage"
    assert bundle["write_mode"] == "preview_only"
    assert bundle["summary"]["reply_needed_count"] == 1
    assert bundle["recommended_next_steps"][0]["tool_name"] == "mail_triage_status_bundle"
