"""Daily autopilot tests."""

from datetime import datetime

from services.app.task_daily_autopilot import execute
from services.taskforge.store import create_inbox_item, create_task


def test_task_daily_autopilot_runs_bundle_and_records_commitments(tmp_path):
    db_path = str(tmp_path / "fact.db")
    human_notes = str(tmp_path / "human" / "notes")
    create_inbox_item(db_path, title="先 triage 这条", priority="P1")
    create_task(db_path, title="今天收口任务", priority="P1", due_date="2026-04-01")

    result = execute(
        db_path,
        limit=5,
        human_notes_path=human_notes,
        write_artifact=True,
        now=datetime(2026, 4, 1, 9, 0, 0),
    )

    assert result["today_plan"]["commitment_record"]["task_count"] >= 1
    assert result["run_record"]["run_type"] == "daily_autopilot"
    assert result["reminders"]["reminders"]
    assert result["output_path"].endswith(".md")
    assert "TaskForge Daily Autopilot" in result["message"]
