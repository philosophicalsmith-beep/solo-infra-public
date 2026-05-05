"""Tests for Heart generic event wake evaluation."""

from __future__ import annotations

from datetime import datetime, timezone

from services.heart import HeartFacade
from services.heart.event_wake import build_event_signal, should_wake_for_event


UTC = timezone.utc


def test_build_event_signal_normalizes_fields():
    now = datetime(2026, 4, 8, 9, 30, tzinfo=UTC)

    signal = build_event_signal(
        event_source="  telegram  ",
        event_name=" briefing_completed ",
        event_ref=123,
        event_context={"batch_id": "b-1"},
        now=now,
    )

    assert signal["event_source"] == "telegram"
    assert signal["event_name"] == "briefing_completed"
    assert signal["event_ref"] == "123"
    assert signal["event_context"] == {"batch_id": "b-1"}
    assert signal["event_at"] == now.isoformat()


def test_should_wake_for_event_returns_wake_payload():
    event_signal = build_event_signal(
        event_source="telegram",
        event_name="briefing_completed",
        event_ref="msg-1",
        event_context={"batch_id": "b-1"},
        now=datetime(2026, 4, 8, 9, 30, tzinfo=UTC),
    )

    verdict = should_wake_for_event(event_signal)

    assert verdict["should_wake"] is True
    assert verdict["errors"] == []
    assert verdict["wake_payload"]["wake_source"] == "upstream"
    assert verdict["wake_payload"]["wake_profile"] == "event-driven"
    assert verdict["wake_payload"]["wake_reason"] == "event:briefing_completed"
    assert verdict["wake_payload"]["wake_context"]["event_source"] == "telegram"
    assert verdict["wake_payload"]["wake_context"]["event_ref"] == "msg-1"


def test_should_wake_for_event_rejects_missing_event_name():
    event_signal = build_event_signal(
        event_source="telegram",
        event_name="   ",
        now=datetime(2026, 4, 8, 9, 30, tzinfo=UTC),
    )

    verdict = should_wake_for_event(event_signal)

    assert verdict["should_wake"] is False
    assert any("event_name" in message for message in verdict["errors"])


def test_should_wake_for_event_rejects_disallowed_source():
    event_signal = build_event_signal(
        event_source="email",
        event_name="briefing_completed",
        now=datetime(2026, 4, 8, 9, 30, tzinfo=UTC),
    )

    verdict = should_wake_for_event(
        event_signal,
        allowed_sources=["telegram", "manual"],
    )

    assert verdict["should_wake"] is False
    assert any("event_source" in message for message in verdict["errors"])


def test_facade_build_event_wake_delegates_to_contract(monkeypatch):
    captured = {}

    monkeypatch.setattr(
        "services.heart.event_wake.build_event_signal",
        lambda **kwargs: captured.update({"signal_kwargs": kwargs})
        or {"event_source": "telegram", "event_name": "briefing_completed", "event_at": "2026-04-08T09:30:00+00:00"},
    )
    monkeypatch.setattr(
        "services.heart.event_wake.should_wake_for_event",
        lambda event_signal, **kwargs: captured.update(
            {
                "event_signal": event_signal,
                "verdict_kwargs": kwargs,
            }
        )
        or {"wake_payload": {"wake_profile": "event-driven"}, "errors": [], "should_wake": True},
    )

    verdict = HeartFacade.build_event_wake(
        event_source="telegram",
        event_name="briefing_completed",
        event_ref="msg-1",
        event_context={"batch_id": "b-1"},
        wake_profile="event-driven",
        allowed_sources=["telegram"],
    )

    assert captured["signal_kwargs"]["event_source"] == "telegram"
    assert captured["signal_kwargs"]["event_ref"] == "msg-1"
    assert captured["verdict_kwargs"]["wake_profile"] == "event-driven"
    assert captured["verdict_kwargs"]["allowed_sources"] == ["telegram"]
    assert verdict["should_wake"] is True
