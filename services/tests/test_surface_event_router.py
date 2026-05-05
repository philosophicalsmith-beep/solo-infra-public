"""Tests for top-level surface event routing."""

from __future__ import annotations

from datetime import datetime, timezone

from services.app.surface_event_router import (
    build_event_dispatch_plan,
    build_surface_event,
    resolve_surface_targets,
)


UTC = timezone.utc


def test_build_surface_event_normalizes_payload():
    now = datetime(2026, 4, 8, 10, 15, tzinfo=UTC)

    event = build_surface_event(
        " Briefing_Completed ",
        payload={"batch_id": "b-1", "count": 3},
        now=now,
    )

    assert event == {
        "event_type": "briefing_completed",
        "payload": {"batch_id": "b-1", "count": 3},
        "event_at": now.isoformat(),
    }


def test_resolve_surface_targets_for_briefing_completed():
    event = build_surface_event(
        "briefing_completed",
        payload={"batch_id": "b-1"},
        now=datetime(2026, 4, 8, 10, 15, tzinfo=UTC),
    )

    targets = resolve_surface_targets(event)

    assert targets == [
        {
            "surface": "task-triage",
            "skill_name": "task-triage",
            "event_type": "briefing_completed",
            "trigger_reason": "surface-event:briefing_completed",
            "priority_hint": "medium",
        }
    ]


def test_resolve_surface_targets_filters_disabled_surfaces():
    event = build_surface_event(
        "kb_import_done",
        payload={"import_id": "kb-1"},
        now=datetime(2026, 4, 8, 10, 15, tzinfo=UTC),
    )

    targets = resolve_surface_targets(
        event,
        enabled_surfaces=["weekly-review"],
    )

    assert targets == [
        {
            "surface": "weekly-review",
            "skill_name": "weekly-review",
            "event_type": "kb_import_done",
            "trigger_reason": "surface-event:kb_import_done",
            "priority_hint": "low",
        }
    ]


def test_kb_import_done_routes_to_wiki_related_surfaces():
    event = build_surface_event(
        "kb_import_done",
        payload={"import_id": "kb-1"},
        now=datetime(2026, 4, 8, 10, 15, tzinfo=UTC),
    )

    targets = resolve_surface_targets(event)

    assert [target["surface"] for target in targets] == [
        "weekly-review",
        "knowledge-wiki-compile",
    ]
    assert all(target["event_type"] == "kb_import_done" for target in targets)


def test_build_event_dispatch_plan_returns_explainable_plan():
    event = build_surface_event(
        "task_overdue",
        payload={"task_id": "task-1"},
        now=datetime(2026, 4, 8, 10, 15, tzinfo=UTC),
    )

    plan = build_event_dispatch_plan(
        event,
        enabled_surfaces=["task-triage", "weekly-review"],
    )

    assert plan["event"] == event
    assert plan["target_count"] == 1
    assert plan["targets"][0]["surface"] == "task-triage"
    assert plan["targets"][0]["priority_hint"] == "high"
    assert plan["skipped_surfaces"] == []
    assert plan["explanation"] == "事件 task_overdue 建议投递到 1 个消费面。"
