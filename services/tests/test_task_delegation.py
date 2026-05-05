"""Task delegation tests."""

from services.app.task_delegation import delegate_task, execute
from services.app.task_execution_cycle import execute_cycle, plan_cycle
from services.taskforge.store import add_task_dependency, create_project, create_task, set_task_progress_note


def test_task_delegation_builds_execution_brief_and_subtask(tmp_path):
    db_path = str(tmp_path / "fact.db")
    project = create_project(
        db_path,
        name="TaskForge 主线",
        priority="P1",
        milestone="Phase 11-16",
        next_action="先跑服务层测试",
    )
    task = create_task(db_path, title="推进 TaskForge 主任务", project_id=project["id"], priority="P1")
    set_task_progress_note(db_path, task["id"], note="已经完成 schema 打底")
    delegated = delegate_task(db_path, task_id=task["id"], title="补 delegation tests")
    brief = execute(db_path, task_id=task["id"])

    assert delegated["subtask"]["parent_task_id"] == task["id"]
    assert brief["project"]["id"] == project["id"]
    assert brief["child_tasks"][0]["title"] == "补 delegation tests"
    assert brief["child_summary"]["total_count"] == 1
    assert brief["next_action"]
    assert brief["blocker_summary"]["dependency_count"] == 0
    assert "Task Execution Brief" in brief["message"]


def test_task_execution_cycle_can_start_note_and_complete(tmp_path):
    db_path = str(tmp_path / "fact.db")
    task = create_task(db_path, title="推进执行 cycle", priority="P1")

    first_plan = plan_cycle(db_path, task_id=task["id"])
    cycled = execute_cycle(db_path, task_id=task["id"], note="开始执行", complete_when_ready=True)

    assert first_plan["recommended_action"] == "start"
    assert "started" in cycled["actions"]
    assert "noted" in cycled["actions"]
    assert "completed" in cycled["actions"]


def test_task_delegation_surfaces_blockers_in_brief(tmp_path):
    db_path = str(tmp_path / "fact.db")
    parent = create_task(db_path, title="推进受阻任务", priority="P1")
    dependency = create_task(db_path, title="先完成依赖", priority="P1")
    add_task_dependency(db_path, parent["id"], dependency["id"])

    brief = execute(db_path, task_id=parent["id"])

    assert brief["blocker_summary"]["is_blocked"] is True
    assert brief["dependencies"][0]["task"]["id"] == dependency["id"]
    assert "依赖" in brief["message"]
