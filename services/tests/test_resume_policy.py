"""Tests for Spine resume policy helpers."""

from datetime import datetime
from zoneinfo import ZoneInfo


def test_scan_resume_candidates_filters_terminal_states_and_dedupes_latest():
    from services.spine.resume_policy import scan_resume_candidates

    candidates = scan_resume_candidates(
        [
            {
                "run_id": "run-old",
                "resume_key": "daily-briefing",
                "status": "incomplete",
                "updated_at": "2026-04-09T08:00:00+08:00",
                "retry_count": 0,
            },
            {
                "run_id": "run-new",
                "resume_key": "daily-briefing",
                "status": "incomplete",
                "updated_at": "2026-04-09T09:30:00+08:00",
                "retry_count": 1,
                "recovery_point": "after_tool_call",
                "resume_context": {"skill_name": "daily-briefing"},
            },
            {
                "run_id": "run-done",
                "resume_key": "ignored",
                "status": "success",
                "updated_at": "2026-04-09T09:40:00+08:00",
            },
        ]
    )

    assert [item["run_id"] for item in candidates] == ["run-new"]
    assert candidates[0]["resume_context"]["skill_name"] == "daily-briefing"


def test_classify_resume_candidates_applies_cooldown_and_retry_limits():
    from services.spine.resume_policy import classify_resume_candidates

    classifications = classify_resume_candidates(
        [
            {
                "run_id": "ready-run",
                "resume_key": "portfolio-check",
                "status": "incomplete",
                "updated_at": "2026-04-09T08:00:00+08:00",
                "retry_count": 1,
            },
            {
                "run_id": "cooldown-run",
                "resume_key": "daily-briefing",
                "status": "incomplete",
                "updated_at": "2026-04-09T09:55:00+08:00",
                "retry_count": 0,
            },
            {
                "run_id": "limit-run",
                "resume_key": "urgent-scan",
                "status": "failed",
                "updated_at": "2026-04-09T07:30:00+08:00",
                "retry_count": 3,
            },
        ],
        now=datetime(2026, 4, 9, 10, 0, 0, tzinfo=ZoneInfo("Asia/Hong_Kong")),
        cooldown_minutes=30,
        max_retry_count=3,
    )

    by_run_id = {item["run_id"]: item for item in classifications}
    assert by_run_id["ready-run"]["decision"] == "resume_now"
    assert "eligible_resume" in by_run_id["ready-run"]["reason_codes"]
    assert by_run_id["cooldown-run"]["decision"] == "cooldown"
    assert "cooldown_active" in by_run_id["cooldown-run"]["reason_codes"]
    assert by_run_id["limit-run"]["decision"] == "manual_review"
    assert "retry_limit_reached" in by_run_id["limit-run"]["reason_codes"]


def test_build_resume_wake_request_normalizes_resume_candidate_into_event_contract():
    from services.spine.resume_policy import build_resume_wake_request

    wake_request = build_resume_wake_request(
        {
            "run_id": "run-ready",
            "resume_key": "daily-briefing",
            "status": "incomplete",
            "decision": "resume_now",
            "reason_codes": ["eligible_resume"],
            "recovery_point": "after_tool_call",
            "resume_context": {"skill_name": "daily-briefing"},
        },
        now=datetime(2026, 4, 9, 10, 0, 0, tzinfo=ZoneInfo("Asia/Hong_Kong")),
    )

    assert wake_request["event_source"] == "resume_recovery"
    assert wake_request["event_name"] == "resume_candidate"
    assert wake_request["event_ref"] == "run-ready"
    assert wake_request["wake_profile"] == "resume-recovery"
    assert wake_request["wake_context"]["resume_context"]["skill_name"] == "daily-briefing"
