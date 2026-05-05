"""Tests for operator decision queue surface."""

from datetime import datetime

from services.taskforge.store import create_inbox_item, create_project, create_task


def test_operator_decision_queue_prioritizes_resume_over_queue_overflow(tmp_path):
    from services.app.operator_decision_queue import execute

    db_path = str(tmp_path / "fact.db")
    project = create_project(db_path, name="Decision Queue", priority="P1")
    create_task(
        db_path,
        title="逾期任务",
        project_id=project["id"],
        priority="P1",
        due_date="2026-04-09",
    )
    create_inbox_item(
        db_path,
        title="批量 triage",
        priority="P1",
        policy_action="accept",
        urgency_score=90,
    )

    result = execute(
        db_path,
        limit=5,
        now=datetime(2026, 4, 10, 10, 0, 0),
        resume_candidates=[
            {
                "run_id": "run-resume",
                "resume_key": "daily-briefing",
                "status": "incomplete",
                "updated_at": "2026-04-10T08:30:00+08:00",
                "retry_count": 1,
            }
        ],
        free_windows=[
            {
                "start_at": "2026-04-10T14:00:00+08:00",
                "end_at": "2026-04-10T15:00:00+08:00",
                "duration_minutes": 60,
                "label": "14:00 - 15:00",
            }
        ],
    )

    assert result["decision_queue"][0]["decision_type"] == "resume_now"
    assert result["summary"]["read_only"] is True
    assert result["contract"]["read_only"] is True
    assert result["contract"]["write_operations"] == []
    assert "reason_codes" in result["decision_queue"][0]
    assert result["summary"]["high_priority_count"] >= 1
    assert "## Decision Queue" in result["markdown"]
