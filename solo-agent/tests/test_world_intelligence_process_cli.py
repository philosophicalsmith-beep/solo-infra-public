from __future__ import annotations

import inspect

import solo_agent.interfaces.world_intelligence_process as world_intelligence_process_module
from solo_agent.interfaces.world_intelligence_process import (
    arm_world_intelligence_process_stack_dump,
    _summarize_process_report,
    mark_world_intelligence_process_timeout,
    run_world_intelligence_process,
)


def test_world_intelligence_process_cli_returns_processor_report(tmp_path):
    payload = run_world_intelligence_process(
        fact_db_path=str(tmp_path / "fact.db"),
        since_hours=24,
        process_fn=lambda db_path, since_hours=24: {
            "status": "ok",
            "run_id": "wi-process:2026-04-15T06:00:00Z",
            "processed_story_count": 5,
            "pending_raw_count": 17,
        },
    )

    assert payload["status"] == "ok"
    assert payload["run_id"] == "wi-process:2026-04-15T06:00:00Z"
    assert payload["processed_story_count"] == 5
    assert payload["pending_raw_count"] == 17


def test_world_intelligence_process_module_does_not_import_event_clustering_v3_surface():
    source = inspect.getsource(world_intelligence_process_module)

    assert "event_clustering_v3" not in source


def test_summarize_process_report_surfaces_idle_window_coverage_state():
    summary = _summarize_process_report(
        {
            "status": "ok",
            "run_id": "wi-process:2026-04-18T15:13:54Z",
            "claimed_story_count": 0,
            "processed_story_count": 0,
            "pending_raw_count": 0,
            "window_raw_item_count": 5087,
            "frontdoor_event_count": 574,
            "frontdoor_unread_count": 528,
            "active_unread_count": 2654,
            "events": [],
        }
    )

    assert summary["work_state"] == "idle_window_covered"
    assert summary["events_count"] == 574
    assert summary["processed_event_count"] == 0
    assert summary["frontdoor_unread_count"] == 528
    assert summary["active_unread_count"] == 2654


def test_summarize_process_report_marks_active_work_when_processing_occurs():
    summary = _summarize_process_report(
        {
            "status": "ok",
            "run_id": "wi-process:2026-04-18T15:20:00Z",
            "claimed_story_count": 3,
            "processed_story_count": 2,
            "pending_raw_count": 11,
            "window_raw_item_count": 42,
            "events": [{"event_id": "wi-1"}, {"event_id": "wi-2"}],
        }
    )

    assert summary["work_state"] == "processing_active"
    assert summary["processed_event_count"] == 2
    assert summary["events_count"] == 2


def test_summarize_process_report_surfaces_llm_health_and_warnings():
    summary = _summarize_process_report(
        {
            "status": "ok",
            "run_id": "wi-process:2026-04-18T15:20:00Z",
            "pending_raw_count": 4,
            "llm_health_state": "degraded",
            "warnings": ["classification_llm_partial_failures"],
            "events": [],
        }
    )

    assert summary["llm_health_state"] == "degraded"
    assert summary["warnings"] == ["classification_llm_partial_failures"]


def test_summarize_process_report_preserves_processor_timings():
    summary = _summarize_process_report(
        {
            "status": "ok",
            "run_id": "wi-process:2026-04-18T15:20:00Z",
            "claimed_story_count": 3,
            "processed_story_count": 3,
            "pending_raw_count": 8,
            "timings_ms": {
                "localization_repair": 12,
                "claim_and_pack": 18,
                "story_process": 245,
                "frontdoor_refresh": 21,
                "total": 301,
            },
            "events": [],
        }
    )

    assert summary["timings_ms"] == {
        "localization_repair": 12,
        "claim_and_pack": 18,
        "story_process": 245,
        "frontdoor_refresh": 21,
        "total": 301,
    }


def test_summarize_process_report_preserves_story_substage_timings_and_soft_deadline_phase():
    summary = _summarize_process_report(
        {
            "status": "partial",
            "run_id": "wi-process:2026-04-22T07:10:03Z",
            "claimed_story_count": 3,
            "processed_story_count": 2,
            "pending_raw_count": 12,
            "soft_deadline_phase": "build_world_intel_events:classification",
            "story_step_timings_ms": {
                "build_world_intel_events": {
                    "classification": 18000,
                    "importance": 300,
                }
            },
            "events": [],
        }
    )

    assert summary["soft_deadline_phase"] == "build_world_intel_events:classification"
    assert summary["story_step_timings_ms"] == {
        "build_world_intel_events": {
            "classification": 18000,
            "importance": 300,
        }
    }


def test_mark_world_intelligence_process_timeout_returns_marker_payload(tmp_path):
    payload = mark_world_intelligence_process_timeout(
        fact_db_path=str(tmp_path / "fact.db"),
        timeout_seconds=420,
        mark_fn=lambda db_path, **kwargs: {
            "status": kwargs["status"],
            "run_id": "wi-process:2026-04-15T08:00:00Z",
            "summary_updates": kwargs["summary_updates"],
        },
    )

    assert payload["status"] == "timeout"
    assert payload["run_id"] == "wi-process:2026-04-15T08:00:00Z"
    assert payload["summary_updates"]["timeout_reason"] == "tick_timeout"
    assert payload["summary_updates"]["timeout_seconds"] == 420


def test_arm_world_intelligence_process_stack_dump_schedules_pre_timeout_trace():
    calls: list[dict] = []

    payload = arm_world_intelligence_process_stack_dump(
        timeout_seconds=420,
        lead_seconds=20,
        dump_later_fn=lambda timeout, repeat=False, file=None: calls.append(
            {"timeout": timeout, "repeat": repeat, "file": file}
        ),
    )

    assert payload == {"armed": True, "delay_seconds": 400}
    assert len(calls) == 1
    assert calls[0]["timeout"] == 400
    assert calls[0]["repeat"] is False


def test_arm_world_intelligence_process_stack_dump_skips_non_positive_timeouts():
    calls: list[dict] = []

    payload = arm_world_intelligence_process_stack_dump(
        timeout_seconds=0,
        dump_later_fn=lambda timeout, repeat=False, file=None: calls.append(
            {"timeout": timeout, "repeat": repeat, "file": file}
        ),
    )

    assert payload == {"armed": False, "delay_seconds": 0}
    assert calls == []
