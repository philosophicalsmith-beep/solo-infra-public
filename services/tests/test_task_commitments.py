"""Task commitment tests."""

from datetime import datetime

from services.app.task_commitments import (
    build_commitment_period_key,
    record_today_plan_commitments,
    record_weekly_commitments,
    summarize_today_commitments,
    summarize_weekly_commitments,
)
from services.taskforge.store import create_task


def test_task_commitments_record_today_and_weekly_periods(tmp_path):
    db_path = str(tmp_path / "fact.db")
    task_a = create_task(db_path, title="今日承诺 A")
    task_b = create_task(db_path, title="本周承诺 B")

    today = datetime(2026, 4, 1, 9, 0, 0)
    record_today_plan_commitments(
        db_path,
        execution_queue=[{"id": task_a["id"]}],
        source_run_id="run-daily",
        now=today,
    )
    record_weekly_commitments(
        db_path,
        task_ids=[task_a["id"], task_b["id"]],
        source_run_id="run-weekly",
        now=today,
    )

    assert build_commitment_period_key("daily", now=today) == "2026-04-01"
    assert build_commitment_period_key("weekly", now=today) == "2026-W14"
    assert summarize_today_commitments(db_path, now=today)["total_count"] == 1
    assert summarize_weekly_commitments(db_path, now=today)["total_count"] == 2
