"""Tests for Heart facade."""

from __future__ import annotations

from services.heart import HeartFacade


def test_heart_facade_check_health_delegates_to_heartbeat(monkeypatch):
    captured = {}

    monkeypatch.setattr(
        "services.heart.heartbeat.check_heartbeat",
        lambda db_path, cadence_config=None, now=None: captured.update(
            {
                "db_path": db_path,
                "cadence_config": cadence_config,
                "now": now,
            }
        )
        or {"status": "healthy"},
    )

    result = HeartFacade.check_health("/tmp/fact.db", cadence_config={"max_gap_hours": 28}, now="mock-now")

    assert captured["db_path"] == "/tmp/fact.db"
    assert captured["cadence_config"] == {"max_gap_hours": 28}
    assert captured["now"] == "mock-now"
    assert result == {"status": "healthy"}


def test_heart_facade_should_wake_builds_and_validates_payload_via_contract(monkeypatch):
    captured = {}

    monkeypatch.setattr(
        "services.heart.gate_contract.build_wake_payload",
        lambda **kwargs: captured.update({"build_kwargs": kwargs}) or {"wake_at": "now", "wake_source": "cron", "wake_profile": "daily"},
    )
    monkeypatch.setattr(
        "services.heart.gate_contract.validate_wake_payload",
        lambda payload: captured.update({"payload": payload}) or [],
    )

    result = HeartFacade.should_wake(
        wake_at="2026-04-05T09:00:00+08:00",
        wake_source="cron",
        wake_profile="daily",
    )

    assert captured["build_kwargs"]["wake_source"] == "cron"
    assert captured["payload"]["wake_profile"] == "daily"
    assert result["should_wake"] is True
    assert result["errors"] == []


def test_heart_facade_resolve_cadence_delegates_to_contract(monkeypatch):
    captured = {}

    monkeypatch.setattr(
        "services.heart.gate_contract.resolve_cadence_config",
        lambda cadence_config, **kwargs: captured.update(
            {
                "cadence_config": cadence_config,
                "kwargs": kwargs,
            }
        )
        or ({"max_gap_hours": 28, "retry_interval_min": 5, "retry_interval_max": 60}, []),
    )

    result = HeartFacade.resolve_cadence({"max_gap_hours": 30}, max_gap_hours=28)

    assert captured["cadence_config"] == {"max_gap_hours": 30}
    assert captured["kwargs"]["max_gap_hours"] == 28
    assert result[0]["retry_interval_max"] == 60


def test_heart_facade_build_operator_trigger_delegates_to_contract(monkeypatch):
    captured = {}

    monkeypatch.setattr(
        "services.heart.gate_contract.resolve_operator_trigger_payload",
        lambda trigger_payload, **kwargs: captured.update(
            {
                "trigger_payload": trigger_payload,
                "kwargs": kwargs,
            }
        )
        or ({"trigger_source": "cron", "db_path": "/tmp/fact.db"}, []),
    )

    result = HeartFacade.build_operator_trigger(
        trigger_payload=None,
        db_path="/tmp/fact.db",
        trigger_source="cron",
        trigger_profile="health-check",
    )

    assert captured["trigger_payload"] is None
    assert captured["kwargs"]["db_path"] == "/tmp/fact.db"
    assert captured["kwargs"]["trigger_source"] == "cron"
    assert result[0]["trigger_source"] == "cron"


def test_heart_facade_build_event_wake_can_consume_structured_wake_request(monkeypatch):
    captured = {}

    monkeypatch.setattr(
        "services.heart.event_wake.build_event_signal",
        lambda **kwargs: captured.update({"build_signal": kwargs}) or {"event_source": "resume_recovery", "event_name": "resume_candidate", "event_at": "2026-04-09T02:00:00+00:00", "event_ref": "run-1", "event_context": {"resume_key": "daily"}},
    )
    monkeypatch.setattr(
        "services.heart.event_wake.should_wake_for_event",
        lambda event_signal, **kwargs: captured.update({"should_wake": {"event_signal": event_signal, "kwargs": kwargs}}) or {"should_wake": True, "wake_payload": {"wake_profile": kwargs["wake_profile"]}, "errors": []},
    )

    result = HeartFacade.build_event_wake(
        wake_request={
            "event_source": "resume_recovery",
            "event_name": "resume_candidate",
            "event_ref": "run-1",
            "event_context": {"resume_key": "daily"},
            "wake_profile": "resume-recovery",
            "allowed_sources": ["resume_recovery"],
        }
    )

    assert captured["build_signal"]["event_source"] == "resume_recovery"
    assert captured["build_signal"]["event_ref"] == "run-1"
    assert captured["should_wake"]["kwargs"]["wake_profile"] == "resume-recovery"
    assert captured["should_wake"]["kwargs"]["allowed_sources"] == ["resume_recovery"]
    assert result["should_wake"] is True


def test_heart_facade_get_session_report_delegates_to_contract_builders(monkeypatch):
    captured = {}

    monkeypatch.setattr(
        "services.heart.gate_contract.build_notify_session_report",
        lambda **kwargs: captured.update({"notify": kwargs}) or {"kind": "notify"},
    )
    monkeypatch.setattr(
        "services.heart.gate_contract.build_health_session_report",
        lambda **kwargs: captured.update({"health": kwargs}) or {"kind": "health"},
    )

    notify_report = HeartFacade.get_session_report(
        heartbeat_report={"status": "healthy"},
        trigger_info={"trigger_source": "cron"},
        notified=False,
        error_summary={"severity": "none", "stage": "", "messages": []},
    )
    health_report = HeartFacade.get_session_report(
        checked_at="2026-04-05T09:00:00+08:00",
        status="healthy",
        alerts=[],
        max_gap_hours=28,
        gap_hours=1.5,
        latest_success_run={"run_id": "run-1"},
        recent_daily_runs=[{"run_id": "run-1"}],
        recent_failure_count=0,
        recent_success_count=1,
    )

    assert captured["notify"]["heartbeat_report"] == {"status": "healthy"}
    assert captured["health"]["status"] == "healthy"
    assert notify_report == {"kind": "notify"}
    assert health_report == {"kind": "health"}
