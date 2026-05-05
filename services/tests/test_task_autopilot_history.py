"""Autopilot history tests."""

from datetime import datetime

from services.app.task_autopilot_history import execute
from services.app.task_daily_autopilot import execute as run_daily_autopilot
from services.app.task_weekly_autopilot import execute as run_weekly_autopilot
from services.taskforge.store import create_task


def test_task_autopilot_history_summarizes_daily_and_weekly_runs(tmp_path):
    db_path = str(tmp_path / "fact.db")
    human_notes = str(tmp_path / "human" / "notes")
    create_task(db_path, title="自动驾驶收口", priority="P1", due_date="2026-04-01")

    run_daily_autopilot(
        db_path,
        limit=5,
        human_notes_path=human_notes,
        write_artifact=False,
        now=datetime(2026, 4, 1, 9, 0, 0),
    )
    run_daily_autopilot(
        db_path,
        limit=5,
        human_notes_path=human_notes,
        write_artifact=False,
        now=datetime(2026, 4, 2, 9, 0, 0),
    )
    run_weekly_autopilot(
        db_path,
        limit=5,
        human_notes_path=human_notes,
        write_artifact=False,
        now=datetime(2026, 4, 1, 10, 0, 0),
    )
    run_weekly_autopilot(
        db_path,
        limit=5,
        human_notes_path=human_notes,
        write_artifact=False,
        now=datetime(2026, 4, 8, 10, 0, 0),
    )

    history = execute(db_path, scope="all", limit=10)

    assert history["summary"]["run_count"] >= 4
    assert history["summary"]["daily_run_count"] >= 2
    assert history["summary"]["weekly_run_count"] >= 2
    assert history["summary"]["daily_delta"]["status"] == "ok"
    assert history["summary"]["weekly_delta"]["status"] == "ok"
    assert "Recent Runs" in history["message"]
