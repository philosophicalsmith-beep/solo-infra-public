"""Quick capture tests."""

from datetime import datetime

from services.app.task_capture import execute_capture, parse_capture_input


def test_parse_capture_input_extracts_priority_due_date_and_project_hint():
    parsed = parse_capture_input(
        "任务：P1 明天 @TaskForge 推进 reminder 引擎",
        now=datetime(2026, 4, 1, 9, 0, 0),
    )

    assert parsed["kind"] == "task"
    assert parsed["priority"] == "P1"
    assert parsed["due_date"] == "2026-04-02"
    assert parsed["project_hint"] == "TaskForge"


def test_execute_capture_can_create_inbox_and_project(tmp_path):
    db_path = str(tmp_path / "fact.db")

    inbox_result = execute_capture(
        db_path,
        text="收件箱：P1 下周三 跟进自动提醒",
        now=datetime(2026, 4, 1, 9, 0, 0),
    )
    project_result = execute_capture(
        db_path,
        text="项目：TaskForge 提醒系统",
        now=datetime(2026, 4, 1, 9, 0, 0),
    )

    assert inbox_result["inbox_item"]["priority"] == "P1"
    assert project_result["project"]["name"] == "TaskForge 提醒系统"
