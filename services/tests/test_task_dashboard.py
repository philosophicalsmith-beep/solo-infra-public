"""Task dashboard read-model tests."""

from datetime import datetime

from services.app.task_daily_autopilot import execute as run_daily_autopilot
from services.app.task_dashboard import execute, build_dashboard_drift_alerts
from services.taskforge.store import create_inbox_item, create_project, create_task, list_task_runs, set_task_blocked_reason


def test_task_dashboard_aggregates_core_control_surfaces(tmp_path):
    db_path = str(tmp_path / "fact.db")
    project = create_project(db_path, name="TaskForge Dashboard", priority="P1")
    create_inbox_item(db_path, title="先 triage 这条", priority="P1")
    task = create_task(db_path, title="高优先级任务", project_id=project["id"], priority="P1", due_date="2026-04-01")
    set_task_blocked_reason(db_path, task["id"], blocked_reason="等待外部输入")
    run_daily_autopilot(
        db_path,
        limit=5,
        write_artifact=False,
        now=datetime(2026, 4, 1, 9, 0, 0),
    )
    baseline_run_count = len(list_task_runs(db_path, limit=20))

    # Pure read model: no side effects, just structured data.
    dashboard = execute(
        db_path,
        limit=5,
        since_days=7,
        now=datetime(2026, 4, 1, 10, 0, 0),
    )
    after_run_count = len(list_task_runs(db_path, limit=20))

    assert dashboard["autopilot_history"]["summary"]["run_count"] >= 1
    assert dashboard["control_history"]["summary"]["run_count"] >= 1
    assert "trend_status" in dashboard["control_history"]["summary"]
    assert dashboard["control_actions"]["summary"]["total_count"] >= 0
    assert dashboard["control_remediation"]["summary"]["total_count"] >= 0
    assert dashboard["project_feedback"]["items"]
    assert "inbox_batch_preview" in dashboard
    assert isinstance(dashboard["drift_alerts"], list)
    assert "generated_at" in dashboard
    # No write-side fields: read model never returns run_record / output_path
    assert "run_record" not in dashboard
    assert "output_path" not in dashboard
    assert "message" not in dashboard
    assert after_run_count == baseline_run_count


def test_build_dashboard_drift_alerts_detects_stale_autopilot():
    """Detects stale autopilot when latest run is older than 2 days."""
    alerts = build_dashboard_drift_alerts(
        generated_at="2026-04-03T09:00:00",
        governance={"governance_score": 80},
        today_plan={"overload": {"queue_overflow": 0}},
        autopilot_history={
            "summary": {
                "latest_daily_run_at": "2026-03-30T09:00:00",
                "latest_weekly_run_at": "2026-03-20T09:00:00",
            }
        },
        inbox_batch_preview={"summary": {"candidate_accept_count": 0}},
        reference_now=datetime(2026, 4, 3, 9, 0, 0),
    )
    alert_codes = [a["code"] for a in alerts]
    assert "daily_autopilot_stale" in alert_codes
    assert "weekly_autopilot_stale" in alert_codes


def test_build_dashboard_drift_alerts_detects_governance_drop():
    """Detects low governance score."""
    alerts = build_dashboard_drift_alerts(
        generated_at="2026-04-03T09:00:00",
        governance={"governance_score": 55},
        today_plan={"overload": {"queue_overflow": 0}},
        autopilot_history={
            "summary": {
                "latest_daily_run_at": "2026-04-02T09:00:00",
                "latest_weekly_run_at": "2026-04-01T09:00:00",
            }
        },
        inbox_batch_preview={"summary": {"candidate_accept_count": 0}},
        reference_now=datetime(2026, 4, 3, 9, 0, 0),
    )
    alert_codes = [a["code"] for a in alerts]
    assert "governance_score_low" in alert_codes


def test_build_dashboard_drift_alerts_no_false_positives_when_fresh():
    """No alerts when everything is fresh and healthy."""
    alerts = build_dashboard_drift_alerts(
        generated_at="2026-04-03T09:00:00",
        governance={"governance_score": 90},
        today_plan={"overload": {"queue_overflow": 0}},
        autopilot_history={
            "summary": {
                "latest_daily_run_at": "2026-04-03T08:00:00",
                "latest_weekly_run_at": "2026-04-02T09:00:00",
            }
        },
        inbox_batch_preview={"summary": {"candidate_accept_count": 0}},
        reference_now=datetime(2026, 4, 3, 9, 0, 0),
    )
    assert alerts == []
