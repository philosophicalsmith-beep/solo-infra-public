"""Control action board tests."""

from datetime import datetime

from services.app.task_control_actions import execute
from services.app.task_daily_autopilot import execute as run_daily_autopilot
from services.app.task_inbox_batch import execute as run_inbox_batch
from services.app.task_project_feedback import execute as run_project_feedback
from services.taskforge.store import create_inbox_item, create_project, create_task, list_task_runs, set_task_blocked_reason


def test_task_control_actions_builds_prioritized_action_board(tmp_path):
    db_path = str(tmp_path / "fact.db")
    human_notes = str(tmp_path / "human" / "notes")
    project = create_project(db_path, name="Action Board", priority="P1")
    task = create_task(db_path, title="高风险任务", project_id=project["id"], priority="P1", due_date="2026-04-01")
    set_task_blocked_reason(db_path, task["id"], blocked_reason="等待外部输入")
    create_inbox_item(db_path, title="高价值候选", priority="P1", policy_action="accept", urgency_score=95)

    run_daily_autopilot(db_path, limit=5, human_notes_path=human_notes, write_artifact=False, now=datetime(2026, 3, 31, 9, 0, 0))
    run_project_feedback(db_path, since_days=7, limit=5, apply_updates=False, now=datetime(2026, 4, 1, 9, 0, 0))
    run_inbox_batch(db_path, limit=10, accept_threshold=85, apply_changes=False, now=datetime(2026, 4, 1, 9, 10, 0))
    baseline_run_count = len(list_task_runs(db_path, limit=20))

    board = execute(db_path, limit=5, since_days=7, now=datetime(2026, 4, 1, 10, 0, 0))
    after_run_count = len(list_task_runs(db_path, limit=20))

    assert board["summary"]["total_count"] >= 1
    assert board["actions"][0]["priority"] in {"P0", "P1"}
    assert any(item["action_id"] == "apply-inbox-batch" for item in board["actions"])
    assert "TaskForge Control Actions" in board["message"]
    assert after_run_count == baseline_run_count
