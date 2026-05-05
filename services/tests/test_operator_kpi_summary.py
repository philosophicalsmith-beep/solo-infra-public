"""Unified operator KPI cockpit tests."""

from datetime import datetime, timedelta, timezone

from services.app.operator_kpi_summary import execute
from services.app.task_daily_autopilot import execute as run_daily_autopilot
from services.app.wealthpulse_decision_log import execute as log_wealthpulse_decision
from services.taskforge.store import create_inbox_item, create_project, create_task
from services.wealthpulse.store import create_holding, create_transaction
from solo_agent.tracing.tracer import init_trace_db, save_trace


HKT = timezone(timedelta(hours=8))


def test_operator_kpi_summary_aggregates_health_cost_backlog_and_retry_pressure(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_trace_db(db_path)
    now = datetime(2026, 4, 10, 12, 0, 0, tzinfo=HKT)
    save_trace(
        db_path,
        {
            "run_id": "run-success",
            "triggered_at": (now - timedelta(hours=2)).isoformat(),
            "skill": "daily-briefing",
            "trigger_source": "cron",
            "model": "qwen-test",
            "tool_calls_json": "[]",
            "token_input": 100,
            "token_output": 30,
            "duration_ms": 1200,
            "result_summary": "ok",
            "error": None,
        },
    )
    save_trace(
        db_path,
        {
            "run_id": "run-failed",
            "triggered_at": (now - timedelta(hours=1, minutes=30)).isoformat(),
            "skill": "daily-briefing",
            "trigger_source": "cron",
            "model": "qwen-test",
            "tool_calls_json": "[]",
            "token_input": 120,
            "token_output": 40,
            "duration_ms": 1800,
            "result_summary": "failed",
            "error": "timeout",
        },
    )
    save_trace(
        db_path,
        {
            "run_id": "run-incomplete",
            "triggered_at": (now - timedelta(hours=1)).isoformat(),
            "skill": "daily-briefing",
            "trigger_source": "cron",
            "model": "qwen-test",
            "tool_calls_json": "[]",
            "token_input": 50,
            "token_output": 20,
            "duration_ms": 900,
            "status": "incomplete",
            "stop_reason": "token_budget",
            "result_summary": "stopped early",
            "error": None,
        },
    )

    project = create_project(db_path, name="夜跑收口", priority="P1")
    create_inbox_item(db_path, title="清理 operator backlog", priority="P1")
    create_task(
        db_path,
        title="修复 overdue 任务",
        project_id=project["id"],
        priority="P1",
        due_date="2026-04-09",
        now=datetime(2026, 4, 9, 9, 0, 0),
    )
    run_daily_autopilot(
        db_path,
        limit=5,
        write_artifact=False,
        now=datetime(2026, 4, 10, 8, 0, 0),
    )

    holding = create_holding(
        db_path,
        symbol="NVDA",
        name="NVIDIA",
        quantity=10,
        avg_cost=100,
        account="ibkr",
        now=datetime(2026, 4, 9, 9, 30, 0),
    )
    create_transaction(
        db_path,
        symbol="NVDA",
        action="buy",
        quantity=2,
        price=120,
        fees=2,
        account="ibkr",
        occurred_at=datetime(2026, 4, 10, 9, 0, 0),
        now=datetime(2026, 4, 10, 9, 0, 0),
    )
    log_wealthpulse_decision(
        db_path,
        title="继续观察 NVDA",
        action="watch",
        symbol="NVDA",
        holding_id=holding["id"],
        account="ibkr",
        rationale="等下一次财报",
        now=datetime(2026, 4, 10, 9, 30, 0),
    )

    result = execute(
        db_path,
        since_days=7,
        limit=5,
        account="ibkr",
        max_gap_hours=28,
        now=now,
    )

    assert result["status"] == "ok"
    assert result["summary"]["overall_status"] == "alert"
    assert result["summary"]["health_status"] == "healthy"
    assert result["summary"]["backlog_status"] == "alert"
    assert result["summary"]["retry_pressure_status"] == "watch"
    assert result["health"]["status"] == "healthy"
    assert result["backlog"]["summary"]["overdue_count"] == 1
    assert result["backlog"]["summary"]["inbox_new_count"] == 1
    assert result["cost"]["summary"]["run_count"] == 3
    assert result["cost"]["summary"]["total_token_io"] == 360
    assert result["retry_pressure"]["summary"]["incomplete_run_count"] == 1
    assert result["retry_pressure"]["summary"]["failure_run_count"] == 1
    assert result["quality"]["summary"]["governance_score"] >= 0
    assert result["wealthpulse"]["summary"]["position_count"] == 1
    assert result["wealthpulse"]["summary"]["decision_count"] == 1
    assert result["operator_cues"][0]["area"] == "backlog"

