"""Task governance tests."""

from datetime import datetime
from pathlib import Path

import services.app.task_governance as task_governance_module

from services.app.task_governance import execute, render_governance_report
from services.taskforge.store import create_inbox_item, create_project, create_task, record_task_run, update_task_status


def test_task_governance_execute_returns_message_and_project_controls(tmp_path):
    db_path = str(tmp_path / "fact.db")
    human_notes = str(tmp_path / "human" / "notes")
    project = create_project(db_path, name="治理项目", priority="P1")
    create_inbox_item(db_path, title="需要治理的 inbox 项", priority="P1")
    task = create_task(
        db_path,
        title="晨报任务",
        source_type="briefing",
        dedupe_key="briefing:event-1",
        project_id=project["id"],
        now=datetime(2026, 3, 31, 9, 0, 0),
    )
    update_task_status(db_path, task["id"], status="done", now=datetime(2026, 3, 31, 10, 0, 0))
    record_task_run(
        db_path,
        run_id="run-before",
        run_type="task_review",
        trigger_source="cli",
        status="success",
        summary={"ok": True},
        now=datetime(2026, 3, 31, 10, 30, 0),
    )

    governance = execute(
        db_path,
        since_days=7,
        run_id="run-audit",
        human_notes_path=human_notes,
        write_artifact=True,
        now=datetime(2026, 3, 31, 11, 0, 0),
    )
    assert governance["run_count"] >= 2
    assert governance["success_run_count"] >= 2
    assert 0 <= governance["governance_score"] <= 100
    assert "scorecard" in governance
    assert governance["project_controls"][0]["project"]["id"] == project["id"]
    assert Path(governance["output_path"]).exists()
    assert "TaskForge Governance" in governance["message"]


def test_render_governance_report_contains_core_metrics():
    message = render_governance_report(
        {
            "total_tasks": 10,
            "briefing_tasks": 5,
            "deduped_tasks": 3,
            "delegated_task_count": 2,
            "done_tasks": 4,
            "briefing_completion_rate": 0.4,
            "stale_open_tasks": 2,
            "inbox_total_count": 6,
            "inbox_new_count": 2,
            "inbox_accepted_count": 3,
            "task_event_count": 12,
            "run_count": 6,
            "success_run_count": 5,
            "failed_run_count": 1,
            "governance_score": 78,
            "inbox_discipline_score": 82,
            "execution_focus_score": 75,
            "project_clarity_score": 70,
            "completion_hygiene_score": 85,
            "scorecard": {
                "inbox_discipline": {"label": "Inbox Discipline", "score": 82, "summary": "已 triage 4/6，仍有 2 条待分流。"},
                "execution_focus": {"label": "Execution Focus", "score": 75, "summary": "未完成 6 项，陈旧 2 项，超出建议容量 1 项。"},
                "project_clarity": {"label": "Project Clarity", "score": 70, "summary": "1/1 个项目有明确 next action，blocked 0，stalled/idle 0。"},
                "completion_hygiene": {"label": "Completion Hygiene", "score": 85, "summary": "完成 4/10，晨报闭环率 0.4，拒绝 Inbox 占比 0.1。"},
            },
            "project_controls": [
                {
                    "project": {"priority": "P1", "name": "TaskForge"},
                    "control": {"health": "at_risk", "overdue_count": 1, "stale_open_count": 2},
                }
            ],
        },
        since_days=7,
    )

    assert "最近 7 天" in message
    assert "治理运行" in message
    assert "项目风险" in message
    assert "Scorecard" in message


def test_build_governance_snapshot_delegates_to_store_contract(monkeypatch):
    captured = {}

    monkeypatch.setattr(
        task_governance_module,
        "_store_build_governance_snapshot",
        lambda db_path, *, since_days, project_limit, reference_now=None: captured.update(
            {
                "db_path": db_path,
                "since_days": since_days,
                "project_limit": project_limit,
                "reference_now": reference_now,
            }
        )
        or {
            "total_tasks": 1,
            "briefing_tasks": 0,
            "deduped_tasks": 0,
            "delegated_task_count": 0,
            "done_tasks": 0,
            "briefing_completion_rate": 0.0,
            "stale_open_tasks": 0,
            "inbox_total_count": 0,
            "inbox_new_count": 0,
            "inbox_accepted_count": 0,
            "inbox_rejected_count": 0,
            "task_event_count": 0,
            "run_count": 0,
            "success_run_count": 0,
            "failed_run_count": 0,
            "governance_score": 88,
            "inbox_discipline_score": 90,
            "execution_focus_score": 85,
            "project_clarity_score": 84,
            "completion_hygiene_score": 93,
            "scorecard": {},
            "project_controls": [],
        },
        raising=False,
    )

    result = task_governance_module.build_governance_snapshot(
        "/tmp/fact.db",
        since_days=14,
        project_limit=7,
    )

    assert captured == {
        "db_path": "/tmp/fact.db",
        "since_days": 14,
        "project_limit": 7,
        "reference_now": None,
    }
    assert result["governance_score"] == 88
