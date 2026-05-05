"""Weekly autopilot tests."""

from datetime import datetime

from services.app.task_weekly_autopilot import execute
from services.taskforge.store import create_task
from solo_agent.tracing.tracer import init_trace_db


def test_task_weekly_autopilot_runs_bundle_and_records_commitments(tmp_path):
    db_path = str(tmp_path / "fact.db")
    human_notes = str(tmp_path / "human" / "notes")
    init_trace_db(db_path)
    create_task(db_path, title="本周焦点任务", priority="P1")

    result = execute(
        db_path,
        limit=5,
        human_notes_path=human_notes,
        write_artifact=True,
        now=datetime(2026, 4, 1, 9, 0, 0),
    )

    assert result["weekly_commitment_record"]["task_count"] >= 1
    assert result["weekly_commitments"]["total_count"] >= 1
    assert result["run_record"]["run_type"] == "weekly_autopilot"
    assert result["governance"]["governance_score"] >= 0
    assert result["output_path"].endswith(".md")
