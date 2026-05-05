"""Tests for Heart schedule registry."""

from __future__ import annotations

from datetime import datetime, timezone

from services.heart.schedule_registry import (
    WakeSchedule,
    build_schedule_wake_payload,
    get_next_wake,
    list_active_schedules,
    load_schedules,
)


UTC = timezone.utc


def test_load_schedules_supports_yaml_heart_namespace(tmp_path):
    config_path = tmp_path / "heart-schedules.yaml"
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
    - skill_name: urgent-scan
      cron_expr: "0 */2 * * *"
      wake_profile: "urgent-scan"
      enabled: false
""".strip(),
        encoding="utf-8",
    )

    schedules = load_schedules(config_path)

    assert [schedule.skill_name for schedule in schedules] == ["daily-briefing", "urgent-scan"]
    assert schedules[0].cadence_config["max_gap_hours"] == 28
    assert schedules[1].enabled is False


def test_load_schedules_supports_toml_top_level_schedule_list(tmp_path):
    config_path = tmp_path / "heart-schedules.toml"
    config_path.write_text(
        """
[[schedules]]
skill_name = "health-check"
cron_expr = "*/30 * * * *"
wake_profile = "health-check"
enabled = true

[schedules.cadence_config]
max_gap_hours = 12
retry_interval_min = 5
retry_interval_max = 60
""".strip(),
        encoding="utf-8",
    )

    schedules = load_schedules(config_path)

    assert len(schedules) == 1
    assert schedules[0].skill_name == "health-check"
    assert schedules[0].cadence_config["retry_interval_max"] == 60


def test_list_active_schedules_filters_disabled_items():
    schedules = [
        WakeSchedule(
            skill_name="daily-briefing",
            cron_expr="45 6 * * *",
            wake_profile="daily-briefing",
            cadence_config={"max_gap_hours": 28, "retry_interval_min": 5, "retry_interval_max": 60},
            enabled=True,
        ),
        WakeSchedule(
            skill_name="urgent-scan",
            cron_expr="0 */2 * * *",
            wake_profile="urgent-scan",
            cadence_config={"max_gap_hours": 6, "retry_interval_min": 5, "retry_interval_max": 60},
            enabled=False,
        ),
    ]

    active = list_active_schedules(schedules)

    assert [schedule.skill_name for schedule in active] == ["daily-briefing"]


def test_get_next_wake_computes_next_matching_time():
    schedule = WakeSchedule(
        skill_name="daily-briefing",
        cron_expr="45 6 * * *",
        wake_profile="daily-briefing",
        cadence_config={"max_gap_hours": 28, "retry_interval_min": 5, "retry_interval_max": 60},
    )

    next_wake = get_next_wake(schedule, now=datetime(2026, 4, 6, 6, 10, tzinfo=UTC))

    assert next_wake == datetime(2026, 4, 6, 6, 45, tzinfo=UTC)


def test_get_next_wake_supports_step_and_weekday_fields():
    schedule = WakeSchedule(
        skill_name="weekday-check",
        cron_expr="*/30 9-10 * * 1-5",
        wake_profile="weekday-check",
        cadence_config={"max_gap_hours": 8, "retry_interval_min": 5, "retry_interval_max": 60},
    )

    # 2026-04-05 is Sunday UTC, so it should skip to Monday 09:00.
    next_wake = get_next_wake(schedule, now=datetime(2026, 4, 5, 10, 10, tzinfo=UTC))

    assert next_wake == datetime(2026, 4, 6, 9, 0, tzinfo=UTC)


def test_build_schedule_wake_payload_delegates_to_heart_contract(monkeypatch):
    schedule = WakeSchedule(
        skill_name="daily-briefing",
        cron_expr="45 6 * * *",
        wake_profile="daily-briefing",
        cadence_config={"max_gap_hours": 28, "retry_interval_min": 5, "retry_interval_max": 60},
    )
    captured = {}

    monkeypatch.setattr(
        "services.heart.gate_contract.build_wake_payload",
        lambda **kwargs: captured.update(kwargs) or kwargs,
    )

    payload = build_schedule_wake_payload(
        schedule,
        wake_at=datetime(2026, 4, 6, 6, 45, tzinfo=UTC),
    )

    assert payload["wake_source"] == "cron"
    assert captured["wake_profile"] == "daily-briefing"
    assert captured["wake_context"]["skill_name"] == "daily-briefing"
    assert captured["wake_context"]["cadence_config"]["max_gap_hours"] == 28
