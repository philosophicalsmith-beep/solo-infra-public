"""Spine/Heart second-round integration tests."""

from __future__ import annotations

from datetime import datetime, timezone

from services.event_bus import Event, consume_events, emit_event, mark_consumed
from services.heart import HeartContract, HeartFacade, schedule_registry
from services.spine import approval_protocol, governance_gate, quota_registry, schema_lifecycle


UTC = timezone.utc


def test_spine_and_heart_package_exports_are_importable():
    assert callable(quota_registry.resolve_quota_config)
    assert callable(approval_protocol.build_approval_request)
    assert callable(governance_gate.evaluate_gate)
    assert callable(schema_lifecycle.ensure_schema_versions_table)
    assert callable(schedule_registry.load_schedules)
    assert callable(HeartContract.build_wake_payload)
    assert HeartFacade.__name__ == "HeartFacade"


def test_schedule_to_quota_to_gate_to_event_bus_chain(tmp_path):
    config_path = tmp_path / "heart.yaml"
    config_path.write_text(
        """
heart:
  schedules:
    - skill_name: daily-briefing
      cron_expr: "45 6 * * *"
      wake_profile: "daily-briefing"
      cadence_config:
        max_gap_hours: 28
        retry_interval_min: 5
        retry_interval_max: 60
      enabled: true
agent:
  token_budget: 120000
  shadow_serial_max_rounds: 12
""".strip(),
        encoding="utf-8",
    )
    db_path = str(tmp_path / "event-bus.db")

    schedules = schedule_registry.load_schedules(config_path)
    active = schedule_registry.list_active_schedules(schedules)
    next_wake = schedule_registry.get_next_wake(
        active[0],
        now=datetime(2026, 4, 6, 6, 10, tzinfo=UTC),
    )
    wake_payload = schedule_registry.build_schedule_wake_payload(active[0], wake_at=next_wake)
    wake_verdict = HeartFacade.should_wake(wake_payload)
    resolved_quota = quota_registry.resolve_quota_config(
        "daily_briefing_dry_run",
        config={"agent": {"token_budget": 120000, "shadow_serial_max_rounds": 12}},
    )
    gate_policy = governance_gate.GatePolicy(
        gate_name="daily_briefing_launch_gate",
        required_conditions={
            "should_wake": True,
            "quota_available": True,
            "wake_source": "cron",
        },
        block_action="hold_launch",
        pass_action="emit_wake_event",
    )
    gate_verdict = governance_gate.evaluate_gate(
        gate_policy,
        {
            "should_wake": wake_verdict["should_wake"],
            "quota_available": resolved_quota["max_cumulative_tokens"] is not None,
            "wake_source": wake_payload["wake_source"],
        },
        checked_at=datetime(2026, 4, 6, 6, 45, tzinfo=UTC),
    )
    emitted = emit_event(
        db_path,
        Event(
            event_type="heart.wake",
            source_module="services.heart.schedule_registry",
            payload={
                "skill_name": active[0].skill_name,
                "wake_profile": active[0].wake_profile,
                "gate_name": gate_verdict.gate_name,
                "max_cumulative_tokens": resolved_quota["max_cumulative_tokens"],
            },
            created_at=next_wake.isoformat(),
        ),
    )
    consumed = consume_events(
        db_path,
        consumer_module="services.spine.governance_gate",
        event_types=["heart.wake"],
    )
    marked = mark_consumed(
        db_path,
        event_id=emitted["event_id"],
        consumer_module="services.spine.governance_gate",
    )

    assert active[0].skill_name == "daily-briefing"
    assert wake_payload["wake_profile"] == "daily-briefing"
    assert wake_verdict["should_wake"] is True
    assert gate_verdict.passed is True
    assert gate_verdict.pass_action == "emit_wake_event"
    assert emitted["payload"]["max_cumulative_tokens"] == 120000
    assert len(consumed) == 1
    assert consumed[0]["payload"]["skill_name"] == "daily-briefing"
    assert marked["status"] == "consumed"
