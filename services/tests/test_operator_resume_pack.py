"""Tests for operator resume pack surface."""

from datetime import datetime

import pytest

from services.app.task_daily_autopilot import execute as run_daily_autopilot
from services.taskforge.store import create_project, create_task


def test_operator_resume_pack_collects_resume_and_handoff_signals(tmp_path):
    from services.app.operator_resume_pack import execute

    db_path = str(tmp_path / "fact.db")
    project = create_project(db_path, name="Operator Resume", priority="P1")
    create_task(db_path, title="恢复主线", project_id=project["id"], priority="P1")
    run_daily_autopilot(
        db_path,
        limit=3,
        write_artifact=False,
        now=datetime(2026, 4, 10, 9, 0, 0),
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
                "updated_at": "2026-04-10T09:20:00+08:00",
                "retry_count": 1,
                "resume_context": {"skill_name": "daily-briefing"},
            }
        ],
    )

    assert result["summary"]["open_count"] >= 1
    assert result["summary"]["ready_resume_count"] == 1
    assert result["summary"]["read_only"] is True
    assert result["contract"]["read_only"] is True
    assert result["contract"]["write_operations"] == []
    assert "operator_review" in result
    assert "resume_review" in result
    assert "control_history" in result
    assert "handoff" in result
    assert "read_only_contract=enabled" in result["markdown"]
    assert "## Handoff" in result["markdown"]
    assert result["summary"]["overall_status"] == "actionable"


@pytest.mark.parametrize(
    ("summary", "expected"),
    [
        ({"overdue_count": 1, "ready_resume_count": 0}, "attention_required"),
        ({"overdue_count": 0, "ready_resume_count": 1}, "actionable"),
        ({"overdue_count": 0, "ready_resume_count": 0}, "ok"),
    ],
)
def test_operator_resume_pack_overall_status_semantics(summary, expected):
    from services.app.operator_resume_pack import _derive_resume_pack_overall_status

    assert _derive_resume_pack_overall_status(summary) == expected
