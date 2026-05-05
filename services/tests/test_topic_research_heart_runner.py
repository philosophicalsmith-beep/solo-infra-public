"""Tests for Topic Research Heart runner."""

from datetime import datetime, timezone

from services.heart.schedule_registry import WakeSchedule
from services.heart import topic_research_runner


def test_dispatch_schedule_dry_run_exposes_monthly_params():
    schedule = WakeSchedule(
        skill_name="monthly-topic-landscape",
        cron_expr="0 9 1 * *",
        wake_profile="topic_research",
        enabled=True,
        cadence_config={
            "watchlist_set": "default",
            "locale": "dual",
            "window_days": 30,
            "depth": "standard",
            "delivery_mode": "telegram_and_kb",
            "publish_report": True,
        },
    )

    result = topic_research_runner.dispatch_schedule(schedule, dry_run=True)

    assert result["status"] == "dry_run"
    assert result["params"]["watchlist_set"] == "default"
    assert result["params"]["delivery_mode"] == "telegram_and_kb"


def test_run_due_schedules_executes_monthly_landscape(monkeypatch):
    captured: dict = {}
    schedule = WakeSchedule(
        skill_name="monthly-topic-landscape",
        cron_expr="0 9 1 * *",
        wake_profile="topic_research",
        enabled=True,
        cadence_config={
            "watchlist_set": "default",
            "locale": "dual",
            "window_days": 30,
            "depth": "standard",
            "delivery_mode": "telegram_and_kb",
            "publish_report": True,
        },
    )
    monkeypatch.setattr(
        topic_research_runner,
        "execute_monthly_topic_landscape",
        lambda **kwargs: captured.update(kwargs) or {"status": "ok", "run": {"run_id": "run-1", "published_message_count": 2}},
    )

    results = topic_research_runner.run_due_schedules(
        schedules=[schedule],
        now=datetime(2026, 5, 1, 9, 0, tzinfo=timezone.utc),
        runtime_config={"state": {"fact_db": "/tmp/fact.db"}},
    )

    assert results[0]["status"] == "ok"
    assert results[0]["run_id"] == "run-1"
    assert captured["watchlist_set"] == "default"
    assert captured["delivery_mode"] == "telegram_and_kb"
    assert captured["publish_report"] is True
