"""Control remediation tests."""

from datetime import datetime

from services.app.task_control_remediation import execute
from services.taskforge.store import create_inbox_item, create_project, create_task, list_task_runs, set_task_blocked_reason


def test_task_control_remediation_builds_preview_hooks(tmp_path):
    db_path = str(tmp_path / "fact.db")
    project = create_project(db_path, name="Remediation", priority="P1")
    task = create_task(db_path, title="高风险任务", project_id=project["id"], priority="P1", due_date="2026-04-01")
    set_task_blocked_reason(db_path, task["id"], blocked_reason="等待外部输入")
    create_inbox_item(db_path, title="高价值候选", priority="P1", policy_action="accept", urgency_score=95)
    baseline_run_count = len(list_task_runs(db_path, limit=20))

    remediation = execute(db_path, limit=5, since_days=7, now=datetime(2026, 4, 1, 10, 0, 0))
    after_run_count = len(list_task_runs(db_path, limit=20))

    assert remediation["summary"]["total_count"] >= 1
    assert remediation["hooks"][0]["command"].startswith("uv run solo-agent")
    assert "TaskForge Control Remediation" in remediation["message"]
    assert after_run_count == baseline_run_count
