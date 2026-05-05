"""Tests for control-plane local smoke helper on the current surface."""

from __future__ import annotations

from datetime import datetime
import json
from pathlib import Path

import solo_agent.control_plane.server as server_module
import solo_agent.control_plane.smoke as smoke_module


def test_run_local_smoke_reports_minimal_chain(monkeypatch):
    monkeypatch.setattr(
        smoke_module,
        "load_runtime_config",
        lambda: {"state": {"fact_db": "/tmp/fact.db"}},
    )
    monkeypatch.setattr(
        smoke_module,
        "create_control_plane_server",
        lambda *, fact_db_path, fastmcp_cls=None, runtime_config=None: server_module.create_control_plane_server(
            fact_db_path=fact_db_path,
            fastmcp_cls=fastmcp_cls,
            runtime_config=runtime_config,
        ),
    )

    result = smoke_module.run_local_smoke()

    assert result["status"] == "ok"
    assert result["profile"] == "custom"
    assert result["include_dry_run"] is False
    assert result["summary"] == {
        "overall_status": "passed",
        "total_checks": 2,
        "passed_checks": 2,
        "failed_checks": 0,
        "failed_tools": [],
    }
    assert result["dry_run"] is None
    assert result["dry_run_overview"] is None
    assert [check["tool"] for check in result["checks"]] == [
        "control_plane_about",
        "list_control_plane_tools",
    ]
    assert result["checks"][1]["summary"]["has_control_plane_operator_gate"] is True
    assert result["catalog"]["risk_tiers"] == smoke_module.EXPECTED_RISK_TIERS
    assert "has_daily_briefing_dry_run" not in result["checks"][1]["summary"]
    assert result["operator_summary"] == {
        "profile": "custom",
        "mode": "metadata_only",
        "overall_status": "passed",
        "recommended_action": "metadata_smoke_passed",
        "failed_tools": [],
        "dry_run_outcome_class": None,
        "run_id": None,
        "trace_status": None,
        "stop_reason": None,
        "report_path": None,
    }


def test_run_local_smoke_passes_for_scoped_cockpit_subset(monkeypatch):
    monkeypatch.setattr(
        smoke_module,
        "load_runtime_config",
        lambda: {"state": {"fact_db": "/tmp/fact.db"}},
    )
    monkeypatch.setattr(
        smoke_module,
        "create_control_plane_server",
        lambda *, fact_db_path, fastmcp_cls=None, runtime_config=None, principal_id="", capability_profile="", cockpit_name="", session_id="": server_module.create_control_plane_server(
            fact_db_path=fact_db_path,
            fastmcp_cls=fastmcp_cls,
            runtime_config=runtime_config,
            principal_id=principal_id,
            capability_profile=capability_profile,
            cockpit_name=cockpit_name,
            session_id=session_id,
        ),
    )

    result = smoke_module.run_local_smoke(
        principal_id="web-operator",
        capability_profile="primary_operator",
        cockpit_name="web_operator",
        session_id="web_operator:web-operator",
    )

    assert result["summary"]["overall_status"] == "passed"
    assert "command_center_bundle" in result["about"]["tool_names"]
    assert "hotlist_status_bundle" in result["about"]["tool_names"]
    assert "world_intelligence_frontdoor_bundle" in result["about"]["tool_names"]
    assert "knowledge_frontdoor_bundle" in result["about"]["tool_names"]
    assert "daily_briefing_health" not in result["about"]["tool_names"]
    assert "daily_briefing_dry_run" not in result["about"]["tool_names"]


def test_run_local_smoke_executes_dry_run_branch(monkeypatch):
    monkeypatch.setattr(
        smoke_module,
        "load_runtime_config",
        lambda: {"state": {"fact_db": "/tmp/fact.db"}},
    )
    monkeypatch.setattr(
        smoke_module,
        "create_control_plane_server",
        lambda *, fact_db_path, fastmcp_cls=None, runtime_config=None: server_module.create_control_plane_server(
            fact_db_path=fact_db_path,
            fastmcp_cls=fastmcp_cls,
            runtime_config=runtime_config,
        ),
    )

    def fake_dry_run_handler(**kwargs):
        assert kwargs["prompt"] == "smoke prompt"
        assert kwargs["serial_mode"] is True
        assert kwargs["full_window"] is True
        assert kwargs["max_batches"] == 3
        assert kwargs["max_cumulative_tokens"] == 1200
        return {
            "status": "ok",
            "execution_mode": smoke_module.EXPECTED_DRY_RUN_MODE,
            "approved_scope": smoke_module.EXPECTED_DRY_RUN_SCOPE,
            "run_id": "dry-run-1",
            "trace_status": "completed",
            "stop_reason": "completed",
            "result_summary": "dry-run completed",
            "final_text": "",
            "dry_run_contract": dict(smoke_module.EXPECTED_DRY_RUN_CONTRACT),
        }

    result = smoke_module.run_local_smoke(
        include_dry_run=True,
        prompt="smoke prompt",
        serial_mode=True,
        full_window=True,
        max_batches=3,
        max_cumulative_tokens=1200,
        dry_run_handler=fake_dry_run_handler,
    )

    assert result["summary"] == {
        "overall_status": "passed",
        "total_checks": 3,
        "passed_checks": 3,
        "failed_checks": 0,
        "failed_tools": [],
    }
    assert [check["tool"] for check in result["checks"]] == [
        "control_plane_about",
        "list_control_plane_tools",
        "daily_briefing_dry_run",
    ]
    assert result["dry_run_overview"] == {
        "run_id": "dry-run-1",
        "trace_status": "completed",
        "stop_reason": "completed",
        "outcome_class": "completed",
        "approved_scope": smoke_module.EXPECTED_DRY_RUN_SCOPE,
        "execution_mode": smoke_module.EXPECTED_DRY_RUN_MODE,
        "result_summary": "dry-run completed",
        "final_text_present": False,
        "dry_run_contract_safe": True,
    }
    assert result["operator_summary"] == {
        "profile": "custom",
        "mode": "dry_run",
        "overall_status": "passed",
        "recommended_action": "dry_run_smoke_passed",
        "failed_tools": [],
        "dry_run_outcome_class": "completed",
        "run_id": "dry-run-1",
        "trace_status": "completed",
        "stop_reason": "completed",
        "report_path": None,
    }


def test_run_local_smoke_can_write_report(monkeypatch, tmp_path):
    fact_db_path = tmp_path / "fact" / "solo_agent.db"
    fact_db_path.parent.mkdir(parents=True)
    fact_db_path.write_text("", encoding="utf-8")

    monkeypatch.setattr(
        smoke_module,
        "load_runtime_config",
        lambda: {"state": {"fact_db": str(fact_db_path)}},
    )
    monkeypatch.setattr(
        smoke_module,
        "create_control_plane_server",
        lambda *, fact_db_path, fastmcp_cls=None, runtime_config=None: server_module.create_control_plane_server(
            fact_db_path=fact_db_path,
            fastmcp_cls=fastmcp_cls,
            runtime_config=runtime_config,
        ),
    )

    result = smoke_module.run_local_smoke(
        write_report=True,
        now=lambda: datetime(2026, 4, 3, 16, 45, 46),
    )

    report_path = Path(result["report_path"])
    assert report_path.name == "control-plane-smoke-custom-20260403-164546.json"
    assert json.loads(report_path.read_text(encoding="utf-8"))["summary"]["overall_status"] == "passed"


def test_run_local_smoke_fails_when_catalog_risk_tiers_drift(monkeypatch):
    monkeypatch.setattr(
        smoke_module,
        "load_runtime_config",
        lambda: {"state": {"fact_db": "/tmp/fact.db"}},
    )

    def build_server(*, fact_db_path, fastmcp_cls=None, runtime_config=None):
        server = server_module.create_control_plane_server(
            fact_db_path=fact_db_path,
            fastmcp_cls=fastmcp_cls,
            runtime_config=runtime_config,
        )
        original_catalog_tool = server.tools["list_control_plane_tools"]["func"]

        def drifted_tool():
            payload = dict(original_catalog_tool())
            payload["risk_tiers"] = ["L0", "L1"]
            return payload

        server.tools["list_control_plane_tools"]["func"] = drifted_tool
        return server

    result = smoke_module.run_local_smoke(server_builder=build_server)

    assert result["summary"]["overall_status"] == "failed"
    catalog_check = {check["tool"]: check for check in result["checks"]}["list_control_plane_tools"]
    assert catalog_check["ok"] is False
    assert catalog_check["issues"] == ["catalog_risk_tiers_mismatch:['L0', 'L1']"]
