"""Heart 层测试：通知模块集成测试。"""

from datetime import datetime, timedelta, timezone

import services.heart.notify as notify_module

from solo_agent.tracing.tracer import init_trace_db, save_trace
from services.heart.notify import notify_operator_if_alert
from services.heart.gate_contract import build_operator_trigger_payload, build_cadence_config


CST = timezone(timedelta(hours=8))


def _save_trace(db_path: str, *, run_id: str, triggered_at: datetime, skill: str = "daily-briefing", error: str | None = None) -> None:
    """写入一条 trace 记录，供测试使用。"""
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


def test_notify_operator_if_alert_sends_telegram_only_when_alerting(tmp_path, monkeypatch):
    db_path = str(tmp_path / "fact.db")
    init_trace_db(db_path)
    now = datetime(2026, 4, 1, 9, 0, tzinfo=CST)
    _save_trace(db_path, run_id="run-f3", triggered_at=now - timedelta(hours=1), error="network")
    _save_trace(db_path, run_id="run-f2", triggered_at=now - timedelta(hours=5), error="network")
    _save_trace(db_path, run_id="run-f1", triggered_at=now - timedelta(hours=24), error="network")
    sent: dict[str, str] = {}

    monkeypatch.setattr(
        "services.heart.notify.send_message",
        lambda bot_token, chat_id, text: sent.update({"bot_token": bot_token, "chat_id": chat_id, "text": text}),
    )

    # 使用统一的 trigger contract 构建结构化请求
    trigger = build_operator_trigger_payload(
        triggered_at=now.isoformat(),
        trigger_source="test",
        trigger_profile="health-check",
        db_path=db_path,
        telegram_config={"bot_token": "bot", "chat_id": "chat"},
        max_gap_hours=28,
    )
    cadence = build_cadence_config(
        max_gap_hours=28,
        retry_interval_min=5,
        retry_interval_max=60,
    )
    result = notify_operator_if_alert(
        trigger_payload=trigger,
        cadence_config=cadence,
        now=now,
    )

    assert result["status"] == "alert"
    assert result["notified"] is True
    assert sent["bot_token"] == "bot"
    assert sent["chat_id"] == "chat"
    assert "runtime trace" in sent["text"]


def test_notify_operator_if_alert_stays_silent_when_healthy(tmp_path, monkeypatch):
    db_path = str(tmp_path / "fact.db")
    init_trace_db(db_path)
    now = datetime(2026, 4, 1, 9, 0, tzinfo=CST)
    _save_trace(db_path, run_id="run-success", triggered_at=now - timedelta(hours=2))
    called = {"count": 0}

    monkeypatch.setattr(
        "services.heart.notify.send_message",
        lambda bot_token, chat_id, text: called.update({"count": called["count"] + 1}),
    )

    # 使用统一的 trigger contract 构建结构化请求
    trigger = build_operator_trigger_payload(
        triggered_at=now.isoformat(),
        trigger_source="test",
        trigger_profile="health-check",
        db_path=db_path,
        telegram_config={"bot_token": "bot", "chat_id": "chat"},
        max_gap_hours=28,
    )
    cadence = build_cadence_config(
        max_gap_hours=28,
        retry_interval_min=5,
        retry_interval_max=60,
    )
    result = notify_operator_if_alert(
        trigger_payload=trigger,
        cadence_config=cadence,
        now=now,
    )

    assert result["status"] == "healthy"
    assert result["notified"] is False
    assert called["count"] == 0


def test_notify_operator_if_alert_normalizes_legacy_kwargs_through_contract(monkeypatch):
    captured = {}

    monkeypatch.setattr(
        "services.heart.gate_contract.resolve_operator_trigger_payload",
        lambda trigger_payload, **kwargs: captured.update(
            {
                "trigger_payload": trigger_payload,
                "kwargs": kwargs,
            }
        )
        or (
            {
                "triggered_at": "2026-04-01T01:00:00+00:00",
                "trigger_source": "legacy_shim",
                "trigger_profile": "health-check",
                "db_path": "/tmp/fact.db",
                "telegram_config": {"bot_token": "bot", "chat_id": "chat"},
                "max_gap_hours": 28,
            },
            [],
        ),
    )
    monkeypatch.setattr(
        notify_module,
        "check_heartbeat",
        lambda db_path, cadence_config=None, now=None: {"status": "healthy", "alerts": []},
    )

    result = notify_operator_if_alert(
        db_path="/tmp/fact.db",
        telegram_config={"bot_token": "bot", "chat_id": "chat"},
        max_gap_hours=28,
    )

    assert captured["trigger_payload"] is None
    assert captured["kwargs"]["db_path"] == "/tmp/fact.db"
    assert captured["kwargs"]["max_gap_hours"] == 28
    assert result["trigger_info"]["trigger_source"] == "legacy_shim"


def test_notify_operator_if_alert_rebuilds_session_report_via_contract(monkeypatch):
    captured = {}

    monkeypatch.setattr(
        notify_module,
        "check_heartbeat",
        lambda db_path, cadence_config=None, now=None: {
            "checked_at": "2026-04-01T01:00:00+00:00",
            "status": "healthy",
            "alerts": [],
            "max_gap_hours": 28,
            "gap_hours": 2.0,
            "latest_success_run": {"run_id": "run-1"},
            "recent_daily_runs": [{"run_id": "run-1"}],
            "recent_failure_count": 0,
            "recent_success_count": 1,
            "trigger_info": {
                "triggered_at": None,
                "trigger_source": "system",
                "trigger_profile": "heartbeat",
            },
            "notified": False,
            "error_summary": {"severity": "none", "stage": "", "messages": []},
        },
    )
    monkeypatch.setattr(
        "services.heart.gate_contract.build_notify_session_report",
        lambda **kwargs: captured.update(kwargs) or {"session_contract": "heart_health_session_report_v1", **kwargs},
    )

    result = notify_operator_if_alert(
        trigger_payload=build_operator_trigger_payload(
            triggered_at="2026-04-01T01:00:00+00:00",
            trigger_source="cron",
            trigger_profile="health-check",
            db_path="/tmp/fact.db",
        ),
    )

    assert result["session_contract"] == "heart_health_session_report_v1"
    assert captured["trigger_info"]["trigger_source"] == "cron"
    assert captured["heartbeat_report"]["status"] == "healthy"
    assert captured["notified"] is False


def test_notify_operator_if_alert_surfaces_missing_telegram_config_in_error_summary(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_trace_db(db_path)
    now = datetime(2026, 4, 1, 9, 0, tzinfo=CST)
    _save_trace(db_path, run_id="run-f3", triggered_at=now - timedelta(hours=1), error="network")
    _save_trace(db_path, run_id="run-f2", triggered_at=now - timedelta(hours=5), error="network")
    _save_trace(db_path, run_id="run-f1", triggered_at=now - timedelta(hours=24), error="network")

    trigger = build_operator_trigger_payload(
        triggered_at=now.isoformat(),
        trigger_source="cron",
        trigger_profile="health-check",
        db_path=db_path,
        telegram_config={},
        max_gap_hours=28,
    )
    cadence = build_cadence_config(
        max_gap_hours=28,
        retry_interval_min=5,
        retry_interval_max=60,
    )

    result = notify_operator_if_alert(
        trigger_payload=trigger,
        cadence_config=cadence,
        now=now,
    )

    assert result["status"] == "alert"
    assert result["notified"] is False
    assert result["error_summary"]["severity"] == "warning"
    assert any("Telegram 配置不完整" in message for message in result["error_summary"]["messages"])


def test_notify_operator_if_alert_renders_operator_message_via_contract(monkeypatch):
    captured = {}

    monkeypatch.setattr(
        notify_module,
        "check_heartbeat",
        lambda db_path, cadence_config=None, now=None: {
            "checked_at": "2026-04-01T01:00:00+00:00",
            "status": "alert",
            "alerts": ["trace_recent_failures"],
            "max_gap_hours": 28,
            "gap_hours": 40.0,
            "latest_success_run": {"run_id": "run-1", "triggered_at": "2026-03-30T09:00:00+00:00"},
            "recent_daily_runs": [{"run_id": "run-1"}],
            "recent_failure_count": 1,
            "recent_success_count": 0,
            "trigger_info": {
                "triggered_at": None,
                "trigger_source": "system",
                "trigger_profile": "heartbeat",
            },
            "notified": False,
            "error_summary": {"severity": "none", "stage": "", "messages": []},
        },
    )
    monkeypatch.setattr(
        "services.heart.gate_contract.render_notify_operator_message",
        lambda report: captured.update({"report": report}) or "contract-message",
    )
    monkeypatch.setattr(
        "services.heart.notify.send_message",
        lambda bot_token, chat_id, text: captured.update(
            {"bot_token": bot_token, "chat_id": chat_id, "text": text}
        ),
    )

    result = notify_operator_if_alert(
        trigger_payload=build_operator_trigger_payload(
            triggered_at="2026-04-01T01:00:00+00:00",
            trigger_source="cron",
            trigger_profile="health-check",
            db_path="/tmp/fact.db",
            telegram_config={"bot_token": "bot", "chat_id": "chat"},
        ),
    )

    assert result["status"] == "alert"
    assert captured["report"]["session_contract"] == "heart_health_session_report_v1"
    assert captured["report"]["notified"] is False
    assert captured["text"] == "contract-message"
