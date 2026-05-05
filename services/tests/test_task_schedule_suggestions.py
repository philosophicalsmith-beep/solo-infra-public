"""Calendar-based task schedule suggestion tests."""

from datetime import datetime

from services.taskforge.store import create_project, create_task


def test_task_schedule_suggestions_prioritizes_urgent_tasks_into_earliest_fit_window(tmp_path):
    from services.app.task_schedule_suggestions import execute

    db_path = str(tmp_path / "fact.db")
    project = create_project(db_path, name="TaskForge 主线", priority="P1")
    create_task(
        db_path,
        title="今天必须收口",
        project_id=project["id"],
        priority="P1",
        due_date="2026-04-09",
        estimated_minutes=45,
    )
    create_task(
        db_path,
        title="本周整理文档",
        project_id=project["id"],
        priority="P2",
        due_date="2026-04-12",
        estimated_minutes=60,
    )

    result = execute(
        db_path,
        free_windows=[
            {
                "start_at": "2026-04-09T09:00:00+08:00",
                "end_at": "2026-04-09T10:00:00+08:00",
                "duration_minutes": 60,
                "label": "09:00 - 10:00",
            },
            {
                "start_at": "2026-04-09T14:00:00+08:00",
                "end_at": "2026-04-09T16:00:00+08:00",
                "duration_minutes": 120,
                "label": "14:00 - 16:00",
            },
        ],
        now=datetime(2026, 4, 9, 8, 30, 0),
    )

    assert result["summary"]["scheduled_count"] == 2
    assert result["suggestions"][0]["title"] == "今天必须收口"
    assert result["suggestions"][0]["window_label"] == "09:00 - 10:00"
    assert result["suggestions"][0]["suggested_start_at"] == "2026-04-09T09:00:00+08:00"
    assert result["suggestions"][0]["reason"]
    assert "due_today" in result["suggestions"][0]["reason_codes"]
    assert "priority_boost" in result["suggestions"][0]["reason_codes"]
    assert "## Schedule Suggestions" in result["markdown"]


def test_task_schedule_suggestions_leaves_oversized_tasks_unscheduled_with_reason(tmp_path):
    from services.app.task_schedule_suggestions import execute

    db_path = str(tmp_path / "fact.db")
    project = create_project(db_path, name="TaskForge 主线", priority="P1")
    create_task(
        db_path,
        title="大块深度工作",
        project_id=project["id"],
        priority="P1",
        due_date="2026-04-10",
        estimated_minutes=180,
    )
    create_task(
        db_path,
        title="快速回复确认",
        project_id=project["id"],
        priority="P2",
        due_date="2026-04-10",
        estimated_minutes=30,
    )

    result = execute(
        db_path,
        free_windows=[
            {
                "start_at": "2026-04-09T10:00:00+08:00",
                "end_at": "2026-04-09T10:45:00+08:00",
                "duration_minutes": 45,
                "label": "10:00 - 10:45",
            },
            {
                "start_at": "2026-04-09T15:00:00+08:00",
                "end_at": "2026-04-09T16:00:00+08:00",
                "duration_minutes": 60,
                "label": "15:00 - 16:00",
            },
        ],
        now=datetime(2026, 4, 9, 8, 30, 0),
    )

    assert result["summary"]["scheduled_count"] == 1
    assert result["summary"]["unscheduled_count"] == 1
    assert result["suggestions"][0]["title"] == "快速回复确认"
    assert result["unscheduled"][0]["title"] == "大块深度工作"
    assert result["unscheduled"][0]["reason_code"] == "no_fit_window"
    assert "没有足够长的空档" in result["unscheduled"][0]["reason"]
