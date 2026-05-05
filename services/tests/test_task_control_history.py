"""Control history tests."""

from datetime import datetime

from services.app.task_control_history import execute
from services.app.task_daily_autopilot import execute as run_daily_autopilot
from services.app.task_dashboard import execute as run_task_dashboard
from services.app.task_inbox_batch import execute as run_inbox_batch
from services.app.task_project_feedback import execute as run_project_feedback
from services.taskforge.store import create_inbox_item, create_project, create_task, set_task_blocked_reason


def test_task_control_history_summarizes_control_plane_runs(tmp_path):
    db_path = str(tmp_path / "fact.db")
    human_notes = str(tmp_path / "human" / "notes")
    project = create_project(db_path, name="控制面项目", priority="P1")
    task = create_task(db_path, title="主任务", project_id=project["id"], priority="P1", due_date="2026-04-01")
    set_task_blocked_reason(db_path, task["id"], blocked_reason="等待外部输入")
    create_inbox_item(db_path, title="高价值候选", priority="P1", policy_action="accept", urgency_score=95)

    run_daily_autopilot(db_path, limit=5, human_notes_path=human_notes, write_artifact=False, now=datetime(2026, 4, 1, 9, 0, 0))
    run_project_feedback(db_path, since_days=7, limit=5, apply_updates=True, now=datetime(2026, 4, 1, 9, 30, 0))
    run_inbox_batch(db_path, limit=10, accept_threshold=85, apply_changes=True, now=datetime(2026, 4, 1, 9, 45, 0))
    # Pure read model: dashboard execute() no longer records task_runs.
    # Record them explicitly to simulate the write-side effect that the
    # real CLI / artifact path would trigger.
    from services.app.task_artifacts import record_dashboard_run
    run_task_dashboard(db_path, limit=5, since_days=7, now=datetime(2026, 4, 1, 10, 0, 0))
    record_dashboard_run(db_path, run_id="test-record-1", now=datetime(2026, 4, 1, 10, 0, 0))
    record_dashboard_run(db_path, run_id="test-record-2", now=datetime(2026, 4, 1, 11, 0, 0))

    history = execute(db_path, scope="all", limit=20)

    # autopilot(1) + project_feedback(1) + inbox_batch(1) + dashboard(2) = 5
    assert history["summary"]["run_count"] >= 3
    assert history["summary"]["dashboard_run_count"] >= 2
    assert history["summary"]["project_feedback_apply_count"] >= 1
    assert history["summary"]["inbox_batch_apply_count"] >= 1
    assert history["summary"]["trend_status"] in {"improving", "steady", "deteriorating"}
    assert "scope" in history
