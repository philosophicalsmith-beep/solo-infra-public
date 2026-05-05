"""Project feedback tests."""

from services.app.task_project_feedback import execute
from services.taskforge.store import create_project, create_task, list_task_runs, set_task_blocked_reason


def test_task_project_feedback_can_preview_and_apply_updates(tmp_path):
    db_path = str(tmp_path / "fact.db")
    project = create_project(db_path, name="风险项目", priority="P1")
    blocked = create_task(db_path, title="阻塞任务", project_id=project["id"], priority="P1")
    set_task_blocked_reason(db_path, blocked["id"], blocked_reason="等待外部输入")

    preview = execute(db_path, since_days=7, limit=5, apply_updates=False)
    preview_runs = list_task_runs(db_path, limit=10)
    applied = execute(db_path, since_days=7, limit=5, apply_updates=True)
    all_runs = list_task_runs(db_path, limit=10)

    assert preview["items"]
    assert preview["items"][0]["project"]["id"] == project["id"]
    assert preview["items"][0]["candidate_next_action"] != ""
    assert "run_record" not in preview
    assert preview_runs == []
    assert applied["updated_count"] >= 1
    assert applied["items"][0]["updated_project"]["next_action"] != ""
    assert applied["run_record"]["run_type"] == "project_feedback_apply"
    assert len(all_runs) == 1
