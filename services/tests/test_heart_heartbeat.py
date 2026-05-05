"""Heart 层测试：心跳与静默扫描 (H2)。"""

from datetime import datetime, timedelta, timezone

import services.heart.heartbeat as heartbeat_module

from solo_agent.tracing.tracer import init_trace_db, save_trace
from services.heart.heartbeat import check_heartbeat
from services.heart.gate_contract import build_cadence_config


CST = timezone(timedelta(hours=8))


def _save_trace(db_path: str, *, run_id: str, triggered_at: datetime, skill: str = "daily-briefing", error: str | None = None) -> None:
    """写入一条 trace 记录，供健康检查测试复用。"""
    save_trace(
        db_path,
        {
            "run_id": run_id,
            "triggered_at": triggered_at.isoformat(),
            "skill": skill,
            "trigger_source": "cron",
            "model": "qwen-test",
            "tool_calls_json": "[]",
            "token_input": 10,
            "token_output": 5,
            "duration_ms": 1000,
            "result_summary": "ok" if error is None else "failed",
            "error": error,
        },
    )


def test_check_heartbeat_is_healthy_when_recent_success_exists(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_trace_db(db_path)
    now = datetime(2026, 4, 1, 9, 0, tzinfo=CST)
    _save_trace(db_path, run_id="run-success", triggered_at=now - timedelta(hours=2))
    _save_trace(db_path, run_id="run-urgent", triggered_at=now - timedelta(hours=1), skill="urgent-scan")

    cadence = build_cadence_config(
        max_gap_hours=28,
        retry_interval_min=5,
        retry_interval_max=60,
    )
    result = check_heartbeat(db_path, cadence_config=cadence, now=now)

    assert result["status"] == "healthy"
    assert result["alerts"] == []
    assert result["latest_success_run"]["run_id"] == "run-urgent"
    assert result["recent_daily_runs"][0]["run_id"] == "run-urgent"


def test_check_heartbeat_does_not_alert_when_only_old_trace_exists(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_trace_db(db_path)
    now = datetime(2026, 4, 1, 9, 0, tzinfo=CST)
    _save_trace(db_path, run_id="run-old", triggered_at=now - timedelta(hours=40))

    cadence = build_cadence_config(
        max_gap_hours=28,
        retry_interval_min=5,
        retry_interval_max=60,
    )
    result = check_heartbeat(db_path, cadence_config=cadence, now=now)

    assert result["status"] == "healthy"
    assert result["alerts"] == []
    assert result["gap_hours"] >= 40


def test_check_heartbeat_alerts_when_recent_runs_all_failed(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_trace_db(db_path)
    now = datetime(2026, 4, 1, 9, 0, tzinfo=CST)
    _save_trace(db_path, run_id="run-f3", triggered_at=now - timedelta(hours=1), error="network")
    _save_trace(db_path, run_id="run-f2", triggered_at=now - timedelta(hours=5), error="network")
    _save_trace(db_path, run_id="run-f1", triggered_at=now - timedelta(hours=24), error="network")

    cadence = build_cadence_config(
        max_gap_hours=28,
        retry_interval_min=5,
        retry_interval_max=60,
    )
    result = check_heartbeat(db_path, cadence_config=cadence, now=now)

    assert result["status"] == "alert"
    assert "trace_recent_failures" in result["alerts"]
    assert result["recent_failure_count"] == 3
    assert result["recent_success_count"] == 0


def test_check_heartbeat_resolves_cadence_through_contract(tmp_path, monkeypatch):
    db_path = str(tmp_path / "fact.db")
    init_trace_db(db_path)
    now = datetime(2026, 4, 1, 9, 0, tzinfo=CST)
    _save_trace(db_path, run_id="run-success", triggered_at=now - timedelta(hours=2))
    captured = {}

    monkeypatch.setattr(
        "services.heart.gate_contract.resolve_cadence_config",
        lambda cadence_config, **kwargs: captured.update(
            {
                "cadence_config": cadence_config,
                "kwargs": kwargs,
            }
        )
        or (
            {
                "max_gap_hours": 28,
                "retry_interval_min": 5,
                "retry_interval_max": 60,
            },
            [],
        ),
    )

    result = heartbeat_module.check_heartbeat(db_path, cadence_config=None, now=now)

    assert captured["cadence_config"] is None
    assert captured["kwargs"]["max_gap_hours"] == 28
    assert result["status"] == "healthy"


def test_check_heartbeat_uses_contract_default_cadence_without_local_constants(tmp_path, monkeypatch):
    db_path = str(tmp_path / "fact.db")
    init_trace_db(db_path)
    now = datetime(2026, 4, 1, 9, 0, tzinfo=CST)
    _save_trace(db_path, run_id="run-success", triggered_at=now - timedelta(hours=2))
    captured = {}

    def _default_cadence_config(*, max_gap_hours=None):
        captured["default_used"] = True
        return {
            "max_gap_hours": 99 if max_gap_hours is None else max_gap_hours,
            "retry_interval_min": 7,
            "retry_interval_max": 77,
        }

    monkeypatch.setattr(
        "services.heart.gate_contract.default_cadence_config",
        _default_cadence_config,
    )

    result = heartbeat_module.check_heartbeat(db_path, cadence_config=None, now=now)

    assert captured["default_used"] is True
    assert result["max_gap_hours"] == 99


def test_check_heartbeat_builds_session_report_via_contract(tmp_path, monkeypatch):
    db_path = str(tmp_path / "fact.db")
    init_trace_db(db_path)
    now = datetime(2026, 4, 1, 9, 0, tzinfo=CST)
    _save_trace(db_path, run_id="run-success", triggered_at=now - timedelta(hours=2))
    captured = {}

    monkeypatch.setattr(
        "services.heart.gate_contract.build_health_session_report",
        lambda **kwargs: captured.update(kwargs) or {"session_contract": "heart_health_session_report_v1", **kwargs},
    )

    result = check_heartbeat(db_path, now=now)

    assert result["session_contract"] == "heart_health_session_report_v1"
    assert captured["status"] == "healthy"
    assert captured["trigger_info"]["trigger_source"] == "system"
    assert captured["notified"] is False
    assert captured["error_summary"]["severity"] == "none"
