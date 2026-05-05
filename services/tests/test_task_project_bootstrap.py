"""Project bootstrap tests."""

from services.app.task_project_bootstrap import execute
from services.taskforge.store import create_project


def test_project_bootstrap_updates_project_and_creates_starter_tasks(tmp_path):
    db_path = str(tmp_path / "fact.db")
    project = create_project(
        db_path,
        name="TaskForge 自动驾驶",
        priority="P1",
        description="把日常执行变成自动闭环",
        target_date="2026-04-10",
    )

    result = execute(db_path, project_id=project["id"], goal="形成第一个自动运行链路")

    assert result["project"]["milestone"]
    assert result["project"]["next_action"]
    assert len(result["tasks"]) == 3
    assert "Starter Tasks" in result["message"]
