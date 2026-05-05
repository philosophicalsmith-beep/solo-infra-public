"""Heart gate focused tests."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

import services.heart.gate as gate_module


def test_execute_operator_gate_delegates_health_overview_and_verdict_render(monkeypatch, tmp_path):
    captured = {}

    def _build_operator_gate_chain_bundle(*, health_payload, smoke_payload, report_path):
        captured["health_payload"] = health_payload
        captured["smoke_payload"] = smoke_payload
        captured["report_path"] = report_path
        return {
            "health_overview": {
                "status": "healthy",
                "alerts": [],
                "gap_hours": 2.0,
                "latest_success_run_id": "run-1",
                "latest_success_triggered_at": "2026-04-03T05:00:00+08:00",
                "recent_failure_count": 0,
                "recent_success_count": 1,
            },
            "trigger_info": {
                "triggered_at": None,
                "trigger_source": "system",
                "trigger_profile": "heartbeat",
            },
            "error_summary": {
                "severity": "warning",
                "stage": "heartbeat",
                "messages": ["cadence warning"],
            },
            "summary": {
                "overall_status": "passed",
                "health_status": "healthy",
                "health_alerts": [],
                "smoke_status": "passed",
                "smoke_recommended_action": "",
                "failed_tools": [],
            },
            "operator_summary": {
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
                "latest_success_run_id": "run-1",
                "gap_hours": 2.0,
                "report_path": report_path,
            },
            "summary_report": "[Heart Gate] overall_status: passed",
            "operator_report": "[Heart Gate] overall_status: passed",
        }

    monkeypatch.setattr(
        "services.heart.gate_contract.build_operator_gate_chain_bundle",
        _build_operator_gate_chain_bundle,
    )

    result = gate_module.execute_operator_gate(
        fact_db_path=str(tmp_path / "fact.db"),
        profile="metadata-only",
        max_gap_hours=28,
        health_handler=lambda fact_db_path, max_gap_hours: {
            "status": "healthy",
            "alerts": [],
            "gap_hours": 2.0,
            "latest_success_run": {"run_id": "run-1", "triggered_at": "2026-04-03T05:00:00+08:00"},
            "recent_failure_count": 0,
            "recent_success_count": 1,
        },
        smoke_runner=lambda **kwargs: {
            "summary": {"overall_status": "passed", "failed_tools": []},
            "operator_summary": {"recommended_action": ""},
            "profile": "metadata-only",
        },
    )

    assert captured["health_payload"]["status"] == "healthy"
    assert captured["smoke_payload"]["profile"] == "metadata-only"
    assert captured["report_path"] is None
    assert result["operator_report"] == "[Heart Gate] overall_status: passed"


def test_execute_operator_gate_merges_session_error_surface_via_contract(monkeypatch, tmp_path):
    captured = {}

    def _build_operator_gate_chain_bundle(*, health_payload, smoke_payload, report_path):
        captured["health_payload"] = health_payload
        return {
            "health_overview": {
                "status": "healthy",
                "alerts": [],
                "gap_hours": 2.0,
                "latest_success_run_id": "run-1",
                "latest_success_triggered_at": "2026-04-03T05:00:00+08:00",
                "recent_failure_count": 0,
                "recent_success_count": 1,
            },
            "trigger_info": {
                "triggered_at": None,
                "trigger_source": "system",
                "trigger_profile": "heartbeat",
            },
            "error_summary": {
                "severity": "error",
                "stage": "gate",
                "messages": ["gate failed"],
            },
            "summary": {
                "overall_status": "failed",
                "health_status": "healthy",
                "health_alerts": [],
                "smoke_status": "failed",
                "smoke_recommended_action": "",
                "failed_tools": ["tool-x"],
            },
            "operator_summary": {
                "profile": "metadata-only",
                "overall_status": "failed",
                "recommended_action": "inspect_failed_checks",
                "health_status": "healthy",
                "health_alerts": [],
                "failed_tools": ["tool-x"],
                "dry_run_outcome_class": None,
                "run_id": None,
                "trace_status": None,
                "stop_reason": None,
                "latest_success_run_id": "run-1",
                "gap_hours": 2.0,
                "report_path": report_path,
            },
            "summary_report": "[Heart Gate] overall_status: failed",
            "operator_report": "[Heart Gate] overall_status: failed",
        }

    monkeypatch.setattr(
        "services.heart.gate_contract.build_operator_gate_chain_bundle",
        _build_operator_gate_chain_bundle,
    )

    result = gate_module.execute_operator_gate(
        fact_db_path=str(tmp_path / "fact.db"),
        profile="metadata-only",
        max_gap_hours=28,
        health_handler=lambda fact_db_path, max_gap_hours: {
            "status": "healthy",
            "alerts": [],
            "gap_hours": 2.0,
            "latest_success_run": {"run_id": "run-1", "triggered_at": "2026-04-03T05:00:00+08:00"},
            "recent_failure_count": 0,
            "recent_success_count": 1,
        },
        smoke_runner=lambda **kwargs: {
            "summary": {"overall_status": "failed", "failed_tools": ["tool-x"]},
            "operator_summary": {"recommended_action": ""},
            "profile": "metadata-only",
        },
    )

    assert captured["health_payload"]["status"] == "healthy"
    assert result["error_summary"]["severity"] == "error"


def test_run_health_check_shell_consumes_only_contract_renderer():
    script_path = Path(__file__).resolve().parents[2] / "scripts" / "run_health_check.sh"
    content = script_path.read_text(encoding="utf-8")

    assert "render_health_session_report(result)" in content
    assert "build_health_check_launcher_inputs(" in content
    assert "build_health_session_failure_report(" in content
    assert 'print(f"[健康检查] 最终状态:' not in content
    assert 'print(f"[健康检查] 触发来源:' not in content
