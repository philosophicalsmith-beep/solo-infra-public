"""Project review tests."""

from datetime import datetime

from services.app.project_review import build_project_control, execute, list_project_controls, render_project_review
from services.taskforge.store import create_project, create_task


def test_project_review_execute_builds_control(tmp_path):
    db_path = str(tmp_path / "fact.db")
    project = create_project(db_path, name="TaskForge 主线", priority="P1")
    create_task(
        db_path,
        title="补项目视图",
        project_id=project["id"],
        priority="P1",
        due_date="2026-03-01",
        now=datetime(2026, 3, 31, 9, 0, 0),
    )

    review = execute(db_path, project_id=project["id"], limit=5)

    assert review["project"]["id"] == project["id"]
    assert review["control"]["health"] == "at_risk"
    # Pure read model: no message in return, render is separate
    message = render_project_review(review)
    assert "Project Review" in message
    assert "阻塞项" in message


def test_list_project_controls_returns_health_summary(tmp_path):
    db_path = str(tmp_path / "fact.db")
    active = create_project(db_path, name="活跃项目", priority="P1", next_action="推进下一步")
    create_task(db_path, title="推进任务", project_id=active["id"], priority="P1")

    controls = list_project_controls(db_path, limit=5)

    assert controls[0]["project"]["id"] == active["id"]
    assert controls[0]["control"]["health"] in {"on_track", "at_risk", "blocked", "stalled", "idle"}
    assert controls[0]["control"]["next_action"] == "推进下一步"


def test_build_project_control_marks_idle_when_project_has_no_open_tasks():
    control = build_project_control(
        {
            "project": {"status": "active"},
            "summary": {"open_task_count": 0, "stale_open_count": 0},
            "focus_tasks": [],
            "overdue_tasks": [],
        }
    )

    assert control["health"] == "idle"


def test_build_project_control_marks_blocked_when_project_has_block_reason():
    control = build_project_control(
        {
            "project": {"status": "active", "blocked_reason": "等待外部依赖", "next_action": "追踪依赖方"},
            "summary": {"open_task_count": 1, "stale_open_count": 0},
            "focus_tasks": [{"id": "task-1"}],
            "overdue_tasks": [],
        }
    )

    assert control["health"] == "blocked"
    assert control["blocked_reason"] == "等待外部依赖"


def test_build_project_control_marks_blocked_when_project_has_blocked_tasks():
    control = build_project_control(
        {
            "project": {"status": "active", "blocked_reason": "", "next_action": ""},
            "summary": {"open_task_count": 2, "stale_open_count": 0, "blocked_task_count": 1},
            "focus_tasks": [{"id": "task-1", "title": "推进受阻任务"}],
            "overdue_tasks": [],
        }
    )

    assert control["health"] == "blocked"
    assert control["blocked_task_count"] == 1


def test_project_review_infers_lifecycle_and_next_action_when_missing(tmp_path):
    db_path = str(tmp_path / "fact.db")
    project = create_project(db_path, name="TaskForge 计划", priority="P1")
    create_task(db_path, title="推进 today plan", project_id=project["id"], priority="P1")

    review = execute(db_path, project_id=project["id"], limit=5)

    assert review["control"]["lifecycle_stage"] in {"queued", "executing", "shaping"}
    assert "推进 today plan" in review["control"]["next_action"]
