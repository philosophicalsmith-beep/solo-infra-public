"""Task scheduler tests."""

from datetime import datetime
from pathlib import Path

import services.app.task_scheduler as task_scheduler_module

from services.app.task_scheduler import execute
from services.taskforge.store import add_task_dependency, create_inbox_item, create_project, create_task


def test_task_scheduler_builds_today_plan_and_artifact(tmp_path):
    db_path = str(tmp_path / "fact.db")
    human_notes = str(tmp_path / "human" / "notes")
    project = create_project(db_path, name="TaskForge 主线", priority="P1")
    create_inbox_item(db_path, title="先分流 inbox", priority="P1")
    create_task(db_path, title="进行中任务", project_id=project["id"], priority="P1", status="in_progress")
    create_task(db_path, title="今日收口", project_id=project["id"], priority="P1", due_date="2026-04-01")

    plan = execute(
        db_path,
        limit=5,
        human_notes_path=human_notes,
        write_artifact=True,
        now=datetime(2026, 4, 1, 9, 0, 0),
    )

    assert plan["inbox_triage"][0]["title"] == "先分流 inbox"
    assert plan["continue_now"][0]["title"] == "进行中任务"
    assert plan["finish_today"][0]["title"] == "今日收口"
    assert plan["commitment_summary"]["total_count"] == 0
    assert Path(plan["output_path"]).exists()
    assert "## Finish Today" in Path(plan["output_path"]).read_text(encoding="utf-8")


def test_task_scheduler_compresses_execution_queue_with_focus_budget(tmp_path):
    db_path = str(tmp_path / "fact.db")
    project = create_project(db_path, name="TaskForge 主线", priority="P1")
    create_task(db_path, title="进行中 A", project_id=project["id"], priority="P1", status="in_progress")
    create_task(db_path, title="进行中 B", project_id=project["id"], priority="P1", status="in_progress")
    create_task(db_path, title="今日截止", project_id=project["id"], priority="P1", due_date="2026-04-01")
    create_task(db_path, title="新开工 1", project_id=project["id"], priority="P1")
    create_task(db_path, title="新开工 2", project_id=project["id"], priority="P1")

    plan = execute(
        db_path,
        limit=5,
        focus_budget={"max_commitments": 3, "max_in_progress": 1, "max_new_starts": 1},
        now=datetime(2026, 4, 1, 9, 0, 0),
    )

    assert len(plan["execution_queue"]) == 3
    assert plan["execution_queue"][0]["lane"] == "finish"
    assert plan["execution_queue"][0]["title"] == "今日截止"
    assert all("queue_score" in item for item in plan["execution_queue"])
    assert plan["overload"]["in_progress_overflow"] >= 1


def test_task_scheduler_skips_blocked_tasks_and_can_record_commitments(tmp_path):
    db_path = str(tmp_path / "fact.db")
    prerequisite = create_task(db_path, title="前置任务", priority="P1")
    blocked = create_task(db_path, title="被阻塞任务", priority="P1")
    runnable = create_task(db_path, title="可执行任务", priority="P1", status="in_progress")
    add_task_dependency(db_path, blocked["id"], prerequisite["id"])

    plan = execute(
        db_path,
        limit=5,
        record_commitments=True,
        source_run_id="run-plan",
        now=datetime(2026, 4, 1, 9, 0, 0),
    )

    assert plan["blocked_tasks"][0]["title"] == "被阻塞任务"
    assert all(item["title"] != "被阻塞任务" for item in plan["execution_queue"])
    assert plan["commitment_record"]["task_count"] >= 1


def test_task_scheduler_execute_delegates_planning_snapshot_to_store(monkeypatch):
    captured = {}

    monkeypatch.setattr(
        task_scheduler_module,
        "_store_build_today_plan_snapshot",
        lambda db_path, *, limit, focus_budget, now: captured.update(
            {
                "db_path": db_path,
                "limit": limit,
                "focus_budget": focus_budget,
                "now": now,
            }
        )
        or {
            "generated_at": "2026-04-01T09:00:00",
            "inbox_triage": [{"title": "先分流 inbox", "priority": "P1"}],
            "continue_now": [],
            "finish_today": [],
            "start_today": [],
            "stretch": [],
            "blocked_tasks": [],
            "project_watch": [],
            "execution_queue": [],
            "focus_budget": {"max_commitments": 5, "max_in_progress": 2, "max_new_starts": 2},
            "overload": {"in_progress_overflow": 0, "new_start_overflow": 0, "queue_overflow": 0, "blocked_count": 0},
            "commitment_summary": {"total_count": 0, "completed_count": 0, "rolled_over_count": 0},
        },
        raising=False,
    )

    plan = task_scheduler_module.execute(
        "/tmp/fact.db",
        limit=3,
        focus_budget={"max_commitments": 2},
        now=datetime(2026, 4, 1, 9, 0, 0),
    )

    assert captured["db_path"] == "/tmp/fact.db"
    assert captured["limit"] == 3
    assert captured["focus_budget"] == {"max_commitments": 2}
    assert captured["now"] == datetime(2026, 4, 1, 9, 0, 0)
    assert plan["inbox_triage"][0]["title"] == "先分流 inbox"

