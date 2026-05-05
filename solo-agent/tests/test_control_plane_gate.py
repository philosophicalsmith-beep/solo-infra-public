"""Tests for control-plane operator gate helper."""

from datetime import datetime
import json
from pathlib import Path

import pytest

import solo_agent.control_plane.gate as gate_module


def test_run_local_operator_gate_passes_with_healthy_metadata_smoke():
    result = gate_module.run_local_operator_gate(
        runtime_config={"state": {"fact_db": "/tmp/fact.db"}},
        profile="metadata-only",
        health_handler=lambda fact_db_path, max_gap_hours=28: {
            "status": "healthy",
            "alerts": [],
            "gap_hours": 2.5,
            "latest_success_run": {"run_id": "run-ok", "triggered_at": "2026-04-03T06:45:00+00:00"},
            "recent_failure_count": 0,
            "recent_success_count": 3,
        },
        smoke_runner=lambda **kwargs: {
            "profile": "metadata-only",
            "summary": {"overall_status": "passed", "failed_tools": []},
            "operator_summary": {
                "recommended_action": "metadata_smoke_passed",
                "dry_run_outcome_class": None,
                "run_id": None,
                "trace_status": None,
                "stop_reason": None,
            },
        },
    )

    assert result["summary"] == {
        "overall_status": "passed",
        "health_status": "healthy",
        "health_alerts": [],
        "smoke_status": "passed",
        "smoke_recommended_action": "metadata_smoke_passed",
        "failed_tools": [],
    }
    assert result["health_overview"] == {
        "status": "healthy",
        "alerts": [],
        "gap_hours": 2.5,
        "latest_success_run_id": "run-ok",
        "latest_success_triggered_at": "2026-04-03T06:45:00+00:00",
        "recent_failure_count": 0,
        "recent_success_count": 3,
    }
    assert result["operator_summary"] == {
        "profile": "metadata-only",
        "overall_status": "passed",
        "recommended_action": "metadata_gate_passed",
        "health_status": "healthy",
        "health_alerts": [],
        "failed_tools": [],
        "dry_run_outcome_class": None,
        "run_id": None,
        "trace_status": None,
        "stop_reason": None,
        "latest_success_run_id": "run-ok",
        "gap_hours": 2.5,
        "report_path": None,
    }


def test_run_local_operator_gate_marks_attention_for_health_alert():
    result = gate_module.run_local_operator_gate(
        runtime_config={"state": {"fact_db": "/tmp/fact.db"}},
        profile="metadata-only",
        health_handler=lambda fact_db_path, max_gap_hours=28: {
            "status": "alert",
            "alerts": ["trace_recent_failures"],
            "gap_hours": 39.5,
            "latest_success_run": {"run_id": "run-old", "triggered_at": "2026-04-01T06:45:00+00:00"},
            "recent_failure_count": 1,
            "recent_success_count": 2,
        },
        smoke_runner=lambda **kwargs: {
            "profile": "metadata-only",
            "summary": {"overall_status": "passed", "failed_tools": []},
            "operator_summary": {
                "recommended_action": "metadata_smoke_passed",
                "dry_run_outcome_class": None,
                "run_id": None,
                "trace_status": None,
                "stop_reason": None,
            },
        },
    )

    assert result["summary"]["overall_status"] == "attention"
    assert result["operator_summary"]["recommended_action"] == "inspect_trace_health"
    assert result["operator_summary"]["health_alerts"] == ["trace_recent_failures"]


def test_run_local_operator_gate_marks_attention_for_review_required_smoke():
    result = gate_module.run_local_operator_gate(
        runtime_config={"state": {"fact_db": "/tmp/fact.db"}},
        profile="metadata-only",
        health_handler=lambda fact_db_path, max_gap_hours=28: {
            "status": "healthy",
            "alerts": [],
            "gap_hours": 2.0,
            "latest_success_run": {"run_id": "run-ok", "triggered_at": "2026-04-03T06:45:00+00:00"},
            "recent_failure_count": 0,
            "recent_success_count": 3,
        },
        smoke_runner=lambda **kwargs: {
            "profile": "metadata-only",
            "summary": {"overall_status": "passed", "failed_tools": []},
            "operator_summary": {
                "recommended_action": "controlled_dry_run_needs_review",
                "dry_run_outcome_class": "attention",
                "run_id": "run-attention",
                "trace_status": "completed",
                "stop_reason": "max_batches_reached",
            },
        },
    )

    assert result["summary"]["overall_status"] == "attention"
    assert result["operator_summary"]["recommended_action"] == "review_controlled_dry_run"
    assert result["operator_summary"]["dry_run_outcome_class"] == "attention"


def test_run_local_operator_gate_marks_failed_when_smoke_fails():
    result = gate_module.run_local_operator_gate(
        runtime_config={"state": {"fact_db": "/tmp/fact.db"}},
        profile="metadata-only",
        health_handler=lambda fact_db_path, max_gap_hours=28: {
            "status": "healthy",
            "alerts": [],
            "gap_hours": 2.0,
            "latest_success_run": {"run_id": "run-ok", "triggered_at": "2026-04-03T06:45:00+00:00"},
            "recent_failure_count": 0,
            "recent_success_count": 3,
        },
        smoke_runner=lambda **kwargs: {
            "profile": "metadata-only",
            "summary": {"overall_status": "failed", "failed_tools": ["list_control_plane_tools"]},
            "operator_summary": {
                "recommended_action": "inspect_failed_checks",
                "dry_run_outcome_class": None,
                "run_id": None,
                "trace_status": None,
                "stop_reason": None,
            },
        },
    )

    assert result["summary"]["overall_status"] == "failed"
    assert result["operator_summary"]["recommended_action"] == "inspect_failed_checks"
    assert result["operator_summary"]["failed_tools"] == ["list_control_plane_tools"]


def test_run_local_operator_gate_can_write_report(tmp_path):
    fact_db_path = tmp_path / "fact" / "solo_agent.db"
    fact_db_path.parent.mkdir(parents=True)
    fact_db_path.write_text("", encoding="utf-8")

    result = gate_module.run_local_operator_gate(
        runtime_config={"state": {"fact_db": str(fact_db_path)}},
        profile="metadata-only",
        write_report=True,
        now=lambda: datetime(2026, 4, 3, 16, 30, 31),
        health_handler=lambda fact_db_path, max_gap_hours=28: {
            "status": "healthy",
            "alerts": [],
            "gap_hours": 2.0,
            "latest_success_run": {"run_id": "run-ok", "triggered_at": "2026-04-03T06:45:00+00:00"},
            "recent_failure_count": 0,
            "recent_success_count": 3,
        },
        smoke_runner=lambda **kwargs: {
            "profile": "metadata-only",
            "summary": {"overall_status": "passed", "failed_tools": []},
            "operator_summary": {
                "recommended_action": "metadata_smoke_passed",
                "dry_run_outcome_class": None,
                "run_id": None,
                "trace_status": None,
                "stop_reason": None,
            },
        },
    )

    report_path = Path(result["report_path"])
    assert report_path.name == "control-plane-gate-metadata-only-20260403-163031.json"
    assert report_path.exists() is True
    assert json.loads(report_path.read_text(encoding="utf-8"))["summary"]["overall_status"] == "passed"


def test_main_exits_nonzero_when_strict_gate_not_passed(monkeypatch, capsys):
    monkeypatch.setattr(
        gate_module,
        "run_local_operator_gate",
        lambda **kwargs: {
            "status": "ok",
            "summary": {"overall_status": "attention"},
        },
    )
    monkeypatch.setattr(gate_module.sys, "argv", ["solo-agent-control-plane-gate"])

    with pytest.raises(SystemExit, match="1"):
        gate_module.main()

    captured = capsys.readouterr()
    assert json.loads(captured.out)["summary"]["overall_status"] == "attention"


def test_main_allows_attention_when_no_strict(monkeypatch, capsys):
    monkeypatch.setattr(
        gate_module,
        "run_local_operator_gate",
        lambda **kwargs: {
            "status": "ok",
            "summary": {"overall_status": "attention"},
        },
    )
    monkeypatch.setattr(gate_module.sys, "argv", ["solo-agent-control-plane-gate", "--no-strict"])

    gate_module.main()

    captured = capsys.readouterr()
    assert json.loads(captured.out)["summary"]["overall_status"] == "attention"
