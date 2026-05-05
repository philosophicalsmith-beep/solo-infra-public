"""Tests for resume recovery review surface."""

from datetime import datetime
from zoneinfo import ZoneInfo


def test_resume_recovery_review_builds_ready_and_blocked_resume_actions(tmp_path):
    from services.app.resume_recovery_review import execute

    db_path = str(tmp_path / "fact.db")

    result = execute(
        db_path,
        candidates=[
            {
                "run_id": "run-ready",
                "resume_key": "daily-briefing",
                "status": "incomplete",
                "updated_at": "2026-04-09T08:00:00+08:00",
                "retry_count": 1,
                "recovery_point": "after_tool_call",
                "resume_context": {"skill_name": "daily-briefing"},
            },
            {
                "run_id": "run-cooldown",
                "resume_key": "portfolio-check",
                "status": "incomplete",
                "updated_at": "2026-04-09T09:50:00+08:00",
                "retry_count": 0,
                "resume_context": {"skill_name": "portfolio-check"},
            },
        ],
        now=datetime(2026, 4, 9, 10, 0, 0, tzinfo=ZoneInfo("Asia/Hong_Kong")),
        cooldown_minutes=30,
        max_retry_count=3,
    )

    assert result["summary"]["total_candidates"] == 2
    assert result["summary"]["ready_count"] == 1
    assert result["summary"]["cooldown_count"] == 1
    assert result["wake_requests"][0]["event_ref"] == "run-ready"
    assert result["items"][0]["decision"] == "resume_now"
    assert result["items"][1]["decision"] == "cooldown"
    assert "## Wake Requests" in result["message"]
