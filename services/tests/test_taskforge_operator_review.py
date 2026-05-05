"""TaskForge operator closeout surface tests."""

from datetime import datetime

from services.app.task_daily_autopilot import execute as run_daily_autopilot
from services.app.taskforge_operator_review import execute
from services.taskforge.store import create_inbox_item, create_project, create_task, list_task_runs


def test_taskforge_operator_review_aggregates_closeout_surface_without_side_effects(tmp_path):
    db_path = str(tmp_path / "fact.db")
    project = create_project(db_path, name="TaskForge Closeout", priority="P1")
    create_inbox_item(db_path, title="清空 inbox 候选", priority="P1")
    create_task(
        db_path,
        title="补 operator closeout surface",
        project_id=project["id"],
        priority="P1",
        due_date="2026-04-01",
    )
    run_daily_autopilot(
        db_path,
        limit=5,
        write_artifact=False,
        now=datetime(2026, 4, 1, 9, 0, 0),
    )
    baseline_run_count = len(list_task_runs(db_path, limit=20))

    review = execute(
        db_path,
        limit=5,
        since_days=7,
        now=datetime(2026, 4, 1, 10, 0, 0),
    )

    assert review["summary"]["open_count"] == 1
    assert review["summary"]["overdue_count"] == 1
    assert review["summary"]["inbox_new_count"] == 1
    assert 0 <= review["summary"]["governance_score"] <= 100
    assert "generated_at" in review
    assert "dashboard" in review
    assert "review" in review
    assert "governance" in review
    assert "recent_runs" in review
    assert "contract" in review
    assert "readiness" in review
    assert "markdown" in review
    assert review["contract"]["read_only"] is True
    assert review["contract"]["write_operations"] == []
    assert review["contract"]["fact_db_access"] == "read_only"
    assert review["readiness"]["status"] == "ready"
    assert review["recent_runs"]["autopilot"]["run_count"] >= 1
    assert isinstance(review["markdown"], str)
    assert "TaskForge Operator Closeout" in review["markdown"]
    assert "治理分数" in review["markdown"]
    assert len(list_task_runs(db_path, limit=20)) == baseline_run_count


def test_taskforge_operator_review_can_write_read_only_markdown_artifact(tmp_path):
    db_path = str(tmp_path / "fact.db")
    project = create_project(db_path, name="TaskForge Artifact", priority="P1")
    create_task(
        db_path,
        title="验证 artifact 输出",
        project_id=project["id"],
        priority="P1",
    )
    output_path = tmp_path / "artifacts" / "taskforge-closeout.md"
    baseline_run_count = len(list_task_runs(db_path, limit=20))

    review = execute(
        db_path,
        limit=5,
        since_days=7,
        now=datetime(2026, 4, 1, 11, 0, 0),
        output_path=str(output_path),
    )

    assert review["artifact"]["output_path"] == str(output_path)
    assert review["contract"]["read_only"] is True
    assert review["readiness"]["status"] == "ready"
    assert output_path.exists()
    assert "TaskForge Operator Closeout" in output_path.read_text(encoding="utf-8")
    assert len(list_task_runs(db_path, limit=20)) == baseline_run_count
