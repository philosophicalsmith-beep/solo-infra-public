"""Tests for batch governance and CLI-first operator cockpit."""

import json
from pathlib import Path

from solo_agent.control_plane import execution as execution_module
from solo_agent.control_plane.operator_cli import (
    _build_operator_run_receipt_payload,
    _read_compact_json_if_exists,
    build_operator_audit_timeline_bundle,
    build_operator_artifact_catalog_bundle,
    build_operator_batch_closeout_bundle,
    build_operator_closeout_bundle,
    build_operator_contract_drift_bundle,
    build_operator_delta_bundle,
    build_operator_handoff_bundle,
    build_operator_mvp_bundle,
    build_operator_release_checklist_bundle,
    build_operator_resume_bundle,
    build_operator_review_bundle,
    build_operator_review_super_bundle,
    build_operator_status_bundle,
)
import solo_agent.control_plane.operator_cli as operator_cli_module
from solo_agent.control_plane.read_models import control_plane_batch_governance_data


def test_control_plane_batch_governance_prioritizes_recovery_and_expiring_leases(monkeypatch):
    monkeypatch.setattr(execution_module._execution_adapters, "init_fact_tables", lambda trace_db: None)
    monkeypatch.setattr(execution_module._execution_adapters, "ensure_materialized_write_lifecycle", lambda trace_db, **kwargs: None)
    monkeypatch.setattr(
        execution_module._execution_adapters,
        "list_control_plane_write_lane_statuses",
        lambda trace_db, **kwargs: [
            {
                "lane": "parent_side_effects",
                "request_id": "req-recovery",
                "parent_run_id": "run-1",
                "request_status": "approved",
                "lease_status": "active",
                "execution_status": "pending",
                "recovery_status": "recovery_pending",
                "expires_at": "2999-01-01T00:05:00+00:00",
                "latest_event_at": "2026-04-04 11:00:00",
            },
            {
                "lane": "taskforge_inbox_batch",
                "request_id": "req-expiring",
                "parent_run_id": "run-2",
                "request_status": "approved",
                "lease_status": "active",
                "execution_status": "pending",
                "recovery_status": "recovery_not_needed",
                "expires_at": "2999-01-01T00:10:00+00:00",
                "latest_event_at": "2026-04-04 11:05:00",
            },
        ],
    )
    monkeypatch.setattr(execution_module._execution_adapters, "minutes_until_iso_timestamp", lambda value: 5 if "00:05" in value else 10)
    monkeypatch.setattr(
        execution_module._execution_adapters,
        "list_pending_parent_kb_reconciliations",
        lambda trace_db, limit=10: [{"parent_run_id": "run-kb"}],
    )

    result = execution_module.control_plane_batch_governance(
        runtime_config={"state": {"fact_db": "/tmp/fact.db"}},
        limit=10,
        lease_warning_minutes=15,
    )

    assert result["status"] == "ok"
    assert result["summary"]["recovery_required_count"] == 1
    assert result["summary"]["expiring_lease_count"] == 2
    assert result["recommended_focus_lane"]["lane"] == "parent_side_effects"
    assert result["recommended_focus_lane"]["tool_name"] == "cancel_parent_write_request"
    assert result["lane_summaries"][0]["recommended_action"] == "cancel_parent_write_request"
    assert result["expiring_leases"][0]["request_id"] == "req-recovery"


def test_control_plane_batch_governance_data_attaches_contract_metadata():
    result = control_plane_batch_governance_data(
        runtime_config={"state": {"fact_db": "/tmp/fact.db"}},
        limit=8,
        lease_warning_minutes=20,
        governance_handler=lambda runtime_config, limit=10, lease_warning_minutes=30: {
            "status": "ok",
            "generated_at": "2026-04-04T12:00:00+08:00",
            "lease_warning_minutes": lease_warning_minutes,
            "summary": {"lane_count": 1},
            "recommended_focus_lane": {"lane": "taskforge_inbox_batch", "tool_name": "inspect_parent_approval_ledger"},
            "lane_summaries": [],
            "expiring_leases": [],
            "playbooks": [],
            "recommended_tools": [],
        },
    )

    assert result["shared_contract"]["contract_name"] == "control_plane_batch_governance_v1"
    assert result["operator_surface"]["tool_name"] == "control_plane_batch_governance"
    assert result["operator_surface"]["tool_access"] == "read_only"


def test_build_operator_status_bundle_assembles_commands():
    result = build_operator_status_bundle(
        runtime_config={"state": {"fact_db": "/tmp/fact.db"}},
        about_builder=lambda **kwargs: {
            "status": "ok",
            "tool_count": 53,
            "active_session": {
                "principal": {"principal_id": kwargs["principal_id"], "capability_profile": kwargs["capability_profile"]},
                "session": {"session_id": kwargs["session_id"], "cockpit_name": kwargs["cockpit_name"]},
            },
        },
        governance_handler=lambda runtime_config, limit=10, lease_warning_minutes=30: {
            "status": "ok",
            "generated_at": "2026-04-04T12:00:00+08:00",
            "lease_warning_minutes": lease_warning_minutes,
            "summary": {"lane_count": 1},
            "recommended_focus_lane": {"lane": "taskforge_inbox_batch", "tool_name": "execute_approved_taskforge_inbox_batch_apply"},
            "lane_summaries": [],
            "expiring_leases": [],
            "playbooks": [],
            "recommended_tools": ["inspect_parent_approval_ledger"],
        },
        actions_handler=lambda runtime_config, limit=10: {
            "status": "ok",
            "generated_at": "2026-04-04T12:00:00+08:00",
            "summary": {"pending_approval_count": 1, "active_lease_count": 0, "pending_kb_reconcile_count": 0, "recovery_required_count": 0},
            "pending_approvals": [],
            "active_leases": [],
            "recovery_queue": [],
            "pending_kb_reconciliations": [],
            "recommended_tools": ["inspect_parent_approval_ledger"],
        },
        workflow_handler=lambda runtime_config, limit=10: {
            "status": "ok",
            "generated_at": "2026-04-04T12:00:00+08:00",
            "summary": {"pending_approval_count": 1},
            "workflow_steps": [],
            "next_step": {"tool_name": "inspect_parent_approval_ledger", "reason": "approval pending"},
            "recommended_sequence": ["control_plane_operator_actions", "inspect_parent_approval_ledger"],
        },
        gate_handler=lambda runtime_config, profile="metadata-only", max_gap_hours=28, **kwargs: {
            "status": "ok",
            "summary": {"overall_status": "passed", "check_status": "passed"},
            "operator_summary": {"recommended_action": "metadata_gate_passed"},
        },
    )

    assert result["status"] == "ok"
    assert result["session_scope"]["cockpit_name"] == "local_operator"
    assert result["operator_trigger"]["status"] == "ok"
    assert result["operator_trigger"]["trigger_payload"]["trigger_profile"] == "control-plane-operator-status"
    assert any("run_control_plane_operator.sh status" in command for command in result["recommended_cli_commands"])
    assert any("batch-closeout --lane taskforge_inbox_batch" in command for command in result["recommended_cli_commands"])


def test_build_operator_mvp_bundle_exposes_taskforge_topic_research_and_survival():
    result = build_operator_mvp_bundle(
        runtime_config={"state": {"fact_db": "/tmp/fact.db"}},
        review_super_builder=lambda **kwargs: {
            "status": "ok",
            "summary": {"overall_status": "passed"},
            "recommended_cli_commands": ["scripts/run_control_plane_operator.sh review-super-bundle"],
        },
        service_bundle_builder=lambda **kwargs: {
            "summary": {
                "open_count": 2,
                "topic_run_count": 1,
                "pending_kb_candidate_count": 1,
                "missing_asset_count": 0,
            },
            "markdown": "# Solo-Infra Operator MVP Bundle",
        },
    )

    assert result["status"] == "ok"
    assert result["service_bundle"]["summary"]["topic_run_count"] == 1
    assert result["summary"]["overall_status"] == "passed"
    assert any("mvp-bundle" in command for command in result["recommended_cli_commands"])
    assert any("status" in command for command in result["recommended_cli_commands"])
    assert any("resume-pack" in command for command in result["recommended_cli_commands"])
    assert any("closeout" in command for command in result["recommended_cli_commands"])
    assert any("release-checklist" in command for command in result["recommended_cli_commands"])


def test_build_operator_mvp_bundle_degrades_overall_status_when_survival_pack_is_missing_assets():
    result = build_operator_mvp_bundle(
        runtime_config={"state": {"fact_db": "/tmp/fact.db"}},
        review_super_builder=lambda **kwargs: {
            "status": "ok",
            "summary": {"overall_status": "passed"},
            "recommended_cli_commands": ["scripts/run_control_plane_operator.sh review-super-bundle"],
        },
        service_bundle_builder=lambda **kwargs: {
            "summary": {
                "open_count": 2,
                "topic_run_count": 1,
                "topic_run_count_may_be_truncated": False,
                "pending_kb_candidate_count": 1,
                "pending_kb_candidate_count_may_be_truncated": False,
                "missing_asset_count": 2,
            },
            "markdown": "# Solo-Infra Operator MVP Bundle",
        },
    )

    assert result["status"] == "ok"
    assert result["summary"]["overall_status"] == "attention_required"
    assert "survival_pack_missing_assets" in result["summary"]["attention_reasons"]


def test_build_operator_closeout_bundle_selects_request_and_recommends_cancel():
    result = build_operator_closeout_bundle(
        runtime_config={"state": {"fact_db": "/tmp/fact.db"}},
        request_id="req-1",
        status_lister=lambda fact_db_path, lane="", parent_run_id="", limit=120: [
            {
                "lane": "parent_side_effects",
                "parent_run_id": "parent-run-1",
                "request_id": "req-1",
                "lease_status": "active",
                "execution_status": "pending",
                "recovery_status": "recovery_pending",
            }
        ],
        ledger_handler=lambda runtime_config, lane="", parent_run_id="", limit=10: {
            "status": "ok",
            "lane": lane,
            "parent_run_id": parent_run_id,
            "count": 1,
            "items": [],
            "request_statuses": [{"request_id": "req-1"}],
        },
        receipts_handler=lambda runtime_config, lane="", parent_run_id="", limit=10: {
            "status": "ok",
            "lane": lane,
            "parent_run_id": parent_run_id,
            "count": 0,
            "items": [],
        },
    )

    assert result["status"] == "ok"
    assert result["selected_request"]["request_id"] == "req-1"
    assert result["operator_trigger"]["trigger_payload"]["trigger_profile"] == "control-plane-operator-closeout"
    assert result["recommended_action"]["tool_name"] == "cancel_parent_write_request"
    assert any("req-1" in command for command in result["recommended_cli_commands"])


def test_build_operator_batch_closeout_bundle_prioritizes_recovery_lane():
    result = build_operator_batch_closeout_bundle(
        runtime_config={"state": {"fact_db": "/tmp/fact.db"}},
        status_lister=lambda fact_db_path, lane="", limit=120: [
            {
                "lane": "taskforge_inbox_batch",
                "parent_run_id": "run-1",
                "request_id": "req-recovery",
                "request_status": "approved",
                "lease_status": "active",
                "execution_status": "pending",
                "recovery_status": "recovery_pending",
                "latest_event_at": "2026-04-04 12:00:00",
                "is_terminal": False,
            },
            {
                "lane": "parent_side_effects",
                "parent_run_id": "run-2",
                "request_id": "req-pending",
                "request_status": "approved",
                "lease_status": "not_issued",
                "execution_status": "pending",
                "recovery_status": "recovery_not_needed",
                "latest_event_at": "2026-04-04 11:00:00",
                "is_terminal": False,
            },
        ],
        ledger_handler=lambda runtime_config, lane="", parent_run_id="", limit=10: {
            "status": "ok",
            "lane": lane,
            "parent_run_id": parent_run_id,
            "count": 1,
            "items": [],
            "request_statuses": [{"request_id": "req-recovery"}],
        },
        receipts_handler=lambda runtime_config, lane="", parent_run_id="", limit=10: {
            "status": "ok",
            "lane": lane,
            "parent_run_id": parent_run_id,
            "count": 0,
            "items": [],
        },
    )

    assert result["status"] == "ok"
    assert result["selected_lane"] == "taskforge_inbox_batch"
    assert result["operator_trigger"]["trigger_payload"]["trigger_profile"] == "control-plane-operator-batch-closeout"
    assert result["lane_summary"]["recovery_required_count"] == 1
    assert result["work_items"][0]["request_id"] == "req-recovery"
    assert result["work_items"][0]["recommended_action"]["tool_name"] == "cancel_parent_write_request"
    assert any("batch-closeout --lane taskforge_inbox_batch" in command for command in result["recommended_cli_commands"])


def test_build_operator_batch_closeout_bundle_honors_explicit_lane():
    result = build_operator_batch_closeout_bundle(
        runtime_config={"state": {"fact_db": "/tmp/fact.db"}},
        lane="parent_side_effects",
        status_lister=lambda fact_db_path, lane="", limit=120: [
            {
                "lane": "parent_side_effects",
                "parent_run_id": "run-2",
                "request_id": "req-pending",
                "request_status": "approved",
                "lease_status": "active",
                "execution_status": "pending",
                "recovery_status": "recovery_not_needed",
                "latest_event_at": "2026-04-04 11:00:00",
                "is_terminal": False,
            },
        ],
        ledger_handler=lambda runtime_config, lane="", parent_run_id="", limit=10: {
            "status": "ok",
            "lane": lane,
            "parent_run_id": parent_run_id,
            "count": 1,
            "items": [],
            "request_statuses": [{"request_id": "req-pending"}],
        },
        receipts_handler=lambda runtime_config, lane="", parent_run_id="", limit=10: {
            "status": "ok",
            "lane": lane,
            "parent_run_id": parent_run_id,
            "count": 0,
            "items": [],
        },
    )

    assert result["selected_lane"] == "parent_side_effects"
    assert result["approval_ledger"]["lane"] == "parent_side_effects"
    assert result["work_items"][0]["recommended_action"]["tool_name"] == "execute_approved_parent_side_effects"


def test_build_operator_handoff_bundle_indexes_latest_artifacts(tmp_path):
    artifact_root = tmp_path / "control-plane-artifacts"
    web_console_dir = artifact_root / "web-console"
    web_console_dir.mkdir(parents=True)
    (web_console_dir / "latest.json").write_text(
        json.dumps({"snapshot_id": "snap-1", "generated_at": "2026-04-05T02:00:00+08:00"}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    telegram_dir = artifact_root / "telegram-inbox"
    telegram_dir.mkdir(parents=True)
    (telegram_dir / "last-delivery.json").write_text(
        json.dumps({"sent_at": "2026-04-05T02:10:00+08:00", "severity": "idle"}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    freeze_dir = artifact_root / "contract-freeze"
    freeze_dir.mkdir(parents=True)
    (freeze_dir / "latest-local.json").write_text(
        json.dumps({"transport": "local", "cockpit_registry": {"cockpits": [{"cockpit_name": "local_operator"}]}}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    (freeze_dir / "latest-stdio.json").write_text(
        json.dumps({"transport": "stdio"}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    client_smoke_dir = artifact_root / "client-smoke"
    client_smoke_dir.mkdir(parents=True)
    (client_smoke_dir / "control-plane-client-smoke-metadata-only-20260405-020000.json").write_text(
        json.dumps({"summary": {"overall_status": "passed"}}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    stdio_smoke_dir = artifact_root / "stdio-client-smoke"
    stdio_smoke_dir.mkdir(parents=True)
    (stdio_smoke_dir / "control-plane-stdio-client-smoke-metadata-only-20260405-020100.json").write_text(
        json.dumps({"summary": {"overall_status": "attention"}}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    gate_dir = artifact_root / "gate"
    gate_dir.mkdir(parents=True)
    (gate_dir / "control-plane-gate-metadata-only-20260405-020200.json").write_text(
        json.dumps({"summary": {"overall_status": "attention"}}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    result = build_operator_handoff_bundle(
        runtime_config={"state": {"fact_db": str(tmp_path / "solo_agent.db")}},
        write_artifact=True,
    )

    assert result["status"] == "ok"
    assert result["summary"]["web_console_snapshot_id"] == "snap-1"
    assert result["summary"]["artifact_catalog_available_count"] == 6
    assert result["summary"]["artifact_catalog_collected_at"] != ""
    assert result["summary"]["review_generated_at"] == ""
    assert result["operator_trigger"]["trigger_payload"]["trigger_profile"] == "control-plane-operator-handoff-pack"
    assert result["summary"]["client_smoke_overall_status"] == "passed"
    assert result["summary"]["stdio_client_smoke_overall_status"] == "attention"
    assert result["summary"]["freeze_local_transport"] == "local"
    assert Path(result["artifact_paths"]["latest_path"]).exists() is True
    assert any("run_control_plane_client_smoke.sh" in command for command in result["recommended_cli_commands"])


def test_build_operator_artifact_catalog_bundle_indexes_latest_surfaces(tmp_path):
    artifact_root = tmp_path / "control-plane-artifacts"
    (artifact_root / "web-console").mkdir(parents=True)
    (artifact_root / "web-console" / "latest.json").write_text(
        json.dumps({"snapshot_id": "snap-2", "generated_at": "2026-04-05T05:00:00+08:00"}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    (artifact_root / "handoff").mkdir(parents=True)
    (artifact_root / "handoff" / "latest.json").write_text(
        json.dumps({"summary": {"gate_overall_status": "passed"}}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    (artifact_root / "gate").mkdir(parents=True)
    (artifact_root / "gate" / "control-plane-gate-metadata-only-20260405-050100.json").write_text(
        json.dumps({"summary": {"overall_status": "attention"}, "profile": "metadata-only"}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    result = build_operator_artifact_catalog_bundle(
        runtime_config={"state": {"fact_db": str(tmp_path / "solo_agent.db")}},
        write_artifact=True,
    )

    assert result["status"] == "ok"
    assert result["operator_trigger"]["trigger_payload"]["trigger_profile"] == "control-plane-operator-artifact-catalog"
    assert result["summary"]["available_count"] == 3
    assert "review" in result["summary"]["missing_surfaces"]
    web_entry = next(item for item in result["entries"] if item["surface"] == "web_console")
    assert web_entry["summary"]["snapshot_id"] == "snap-2"
    gate_entry = next(item for item in result["entries"] if item["surface"] == "gate")
    assert gate_entry["summary"]["overall_status"] == "attention"
    assert Path(result["artifact_paths"]["latest_path"]).exists() is True
    assert any("artifact-catalog" in command for command in result["recommended_cli_commands"])


def test_build_operator_review_bundle_assembles_spine_audit_surface(tmp_path):
    artifact_root = tmp_path / "control-plane-artifacts"
    handoff_dir = artifact_root / "handoff"
    handoff_dir.mkdir(parents=True)
    (handoff_dir / "latest.json").write_text(
        json.dumps({"collected_at": "2026-04-05T04:00:00+08:00", "summary": {"gate_overall_status": "attention"}}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    freeze_dir = artifact_root / "contract-freeze"
    freeze_dir.mkdir(parents=True)
    (freeze_dir / "latest-local.json").write_text(
        json.dumps({"transport": "local"}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    (freeze_dir / "latest-stdio.json").write_text(
        json.dumps({"transport": "stdio"}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    gate_dir = artifact_root / "gate"
    gate_dir.mkdir(parents=True)
    (gate_dir / "control-plane-gate-metadata-only-20260405-040100.json").write_text(
        json.dumps({"summary": {"overall_status": "passed"}}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    result = build_operator_review_bundle(
        runtime_config={"state": {"fact_db": str(tmp_path / "solo_agent.db")}},
        lane="taskforge_inbox_batch",
        write_artifact=True,
        status_lister=lambda fact_db_path, lane="", parent_run_id="", limit=120: [
            {
                "lane": "taskforge_inbox_batch",
                "parent_run_id": "run-1",
                "request_id": "req-1",
                "request_status": "approved",
                "lease_status": "active",
                "execution_status": "pending",
                "recovery_status": "recovery_not_needed",
                "latest_event_at": "2026-04-05 04:05:00",
                "is_terminal": False,
            }
        ],
        ledger_handler=lambda runtime_config, lane="", parent_run_id="", limit=10: {
            "status": "ok",
            "lane": lane,
            "parent_run_id": parent_run_id,
            "count": 1,
            "request_statuses": [{"request_id": "req-1"}],
        },
        receipts_handler=lambda runtime_config, lane="", parent_run_id="", limit=10: {
            "status": "ok",
            "lane": lane,
            "parent_run_id": parent_run_id,
            "count": 0,
            "items": [],
        },
    )

    assert result["status"] == "ok"
    assert result["operator_trigger"]["trigger_payload"]["trigger_profile"] == "control-plane-operator-review-bundle"
    assert result["summary"]["handoff_generated_at"] == "2026-04-05T04:00:00+08:00"
    assert result["summary"]["freeze_local_transport"] == "local"
    assert result["spine_contracts"]["write_lifecycle_policy"]["contract_name"] == "control_plane_write_lifecycle_policy_v1"
    assert Path(result["artifact_paths"]["latest_path"]).exists() is True
    assert any("review-bundle" in command for command in result["recommended_cli_commands"])


def test_build_operator_run_receipt_payload_summarizes_status_command():
    payload = _build_operator_run_receipt_payload(
        command="status",
        result={
            "status": "ok",
            "generated_at": "2026-04-05T06:00:00+08:00",
            "session_scope": {"session_id": "local_operator:local-operator"},
            "operator_trigger": {"status": "ok"},
            "batch_governance": {"recommended_focus_lane": {"lane": "taskforge_inbox_batch"}},
            "actions": {"summary": {"pending_approval_count": 2}},
            "gate": {"summary": {"overall_status": "attention"}},
        },
    )

    assert payload["contract_name"] == "control_plane_operator_run_receipt_v1"
    assert payload["command"] == "status"
    assert payload["summary"]["focus_lane"] == "taskforge_inbox_batch"
    assert payload["summary"]["gate_overall_status"] == "attention"
    assert payload["summary"]["pending_approval_count"] == 2


def test_build_operator_delta_bundle_compares_latest_handoff_review_and_receipt(tmp_path):
    artifact_root = tmp_path / "control-plane-artifacts"
    handoff_dir = artifact_root / "handoff"
    handoff_dir.mkdir(parents=True)
    for idx, gate_status in enumerate(["passed", "attention"], start=1):
        (handoff_dir / f"control-plane-handoff-20260405-0{idx}0000.json").write_text(
            json.dumps(
                {
                    "contract_name": "control_plane_operator_handoff_pack_v1",
                    "collected_at": f"2026-04-05T0{idx}:00:00+08:00",
                    "summary": {
                        "gate_overall_status": gate_status,
                        "artifact_catalog_available_count": idx,
                    },
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
    review_dir = artifact_root / "review"
    review_dir.mkdir(parents=True)
    for idx, receipt_count in enumerate([0, 2], start=1):
        (review_dir / f"control-plane-review-20260405-0{idx}0100.json").write_text(
            json.dumps(
                {
                    "contract_name": "control_plane_operator_review_bundle_v1",
                    "generated_at": f"2026-04-05T0{idx}:01:00+08:00",
                    "summary": {
                        "receipt_count": receipt_count,
                        "ledger_request_count": 1,
                        "gate_overall_status": "attention",
                    },
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
    receipt_dir = artifact_root / "operator-receipts"
    receipt_dir.mkdir(parents=True)
    for idx, command in enumerate(["review-bundle", "delta-pack"], start=1):
        (receipt_dir / f"operator-run-receipt-status-20260405-0{idx}0200.json").write_text(
            json.dumps(
                {
                    "contract_name": "control_plane_operator_run_receipt_v1",
                    "generated_at": f"2026-04-05T0{idx}:02:00+08:00",
                    "command": command,
                    "summary": {"command": command, "result_status": "ok"},
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )

    result = build_operator_delta_bundle(
        runtime_config={"state": {"fact_db": str(tmp_path / "solo_agent.db")}},
        write_artifact=True,
    )

    assert result["status"] == "ok"
    assert result["contract_name"] == "control_plane_operator_delta_pack_v1"
    assert result["summary"]["overall_status"] == "attention"
    assert result["summary"]["reason"] == "检测到 read surface 变化，优先复核变更摘要"
    assert result["summary"]["changed_surface_count"] == 3
    assert "handoff" in result["summary"]["changed_surfaces"]
    assert result["delta"]["delta_assessment"]["governance_action"] == "review_read_surface_delta"
    assert result["slim_projection"]["surface"] == "delta_pack"
    assert Path(result["artifact_paths"]["latest_path"]).exists() is True


def test_build_operator_contract_drift_bundle_detects_contract_change_and_identity_gap(tmp_path):
    artifact_root = tmp_path / "control-plane-artifacts"
    catalog_dir = artifact_root / "catalog"
    catalog_dir.mkdir(parents=True)
    (catalog_dir / "control-plane-artifact-catalog-20260405-010000.json").write_text(
        json.dumps(
            {
                "contract_name": "control_plane_operator_artifact_catalog_v1",
                "collected_at": "2026-04-05T01:00:00+08:00",
                "entries": [
                    {"surface": "handoff", "status": "available", "contract_name": "control_plane_operator_handoff_pack_v1"},
                    {"surface": "gate", "status": "available", "contract_name": "control_plane_operator_gate_v1"},
                ],
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    (catalog_dir / "control-plane-artifact-catalog-20260405-020000.json").write_text(
        json.dumps(
            {
                "contract_name": "control_plane_operator_artifact_catalog_v1",
                "collected_at": "2026-04-05T02:00:00+08:00",
                "entries": [
                    {"surface": "handoff", "status": "available", "contract_name": "control_plane_operator_handoff_pack_v2"},
                    {"surface": "gate", "status": "available", "contract_name": ""},
                    {"surface": "delta", "status": "available", "contract_name": "control_plane_operator_delta_pack_v1"},
                ],
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )

    result = build_operator_contract_drift_bundle(
        runtime_config={"state": {"fact_db": str(tmp_path / "solo_agent.db")}},
        write_artifact=True,
    )

    assert result["status"] == "ok"
    assert result["summary"]["overall_status"] == "attention"
    assert result["summary"]["reason"] == "存在 artifact contract identity gap"
    assert result["summary"]["drift_count"] == 3
    assert result["summary"]["identity_gap_count"] == 1
    assert {item["surface"] for item in result["drift"]["contract_changes"]} == {"handoff", "gate"}
    assert result["drift"]["identity_gaps"]["surfaces"] == ["gate"]
    assert result["slim_projection"]["surface"] == "contract_drift"
    assert Path(result["artifact_paths"]["latest_path"]).exists() is True


def test_build_operator_audit_timeline_bundle_collects_recent_events(tmp_path):
    artifact_root = tmp_path / "control-plane-artifacts"
    for directory, filename, payload in (
        ("operator-receipts", "operator-run-receipt-status-20260405-010000.json", {"contract_name": "control_plane_operator_run_receipt_v1", "generated_at": "2026-04-05T01:00:00+08:00", "summary": {"command": "status"}}),
        ("catalog", "control-plane-artifact-catalog-20260405-010100.json", {"contract_name": "control_plane_operator_artifact_catalog_v1", "collected_at": "2026-04-05T01:01:00+08:00", "summary": {"available_count": 4}}),
        ("handoff", "control-plane-handoff-20260405-010200.json", {"contract_name": "control_plane_operator_handoff_pack_v1", "collected_at": "2026-04-05T01:02:00+08:00", "summary": {"gate_overall_status": "passed"}}),
        ("review", "control-plane-review-20260405-010300.json", {"contract_name": "control_plane_operator_review_bundle_v1", "generated_at": "2026-04-05T01:03:00+08:00", "summary": {"receipt_count": 1}}),
        ("delta", "control-plane-delta-20260405-010400.json", {"contract_name": "control_plane_operator_delta_pack_v1", "collected_at": "2026-04-05T01:04:00+08:00", "summary": {"changed_surface_count": 1}}),
        ("contract-drift", "control-plane-contract-drift-20260405-010500.json", {"contract_name": "control_plane_operator_contract_drift_v1", "generated_at": "2026-04-05T01:05:00+08:00", "summary": {"overall_status": "passed"}}),
    ):
        target_dir = artifact_root / directory
        target_dir.mkdir(parents=True)
        (target_dir / filename).write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    result = build_operator_audit_timeline_bundle(
        runtime_config={"state": {"fact_db": str(tmp_path / "solo_agent.db")}},
        limit=10,
        write_artifact=True,
    )

    assert result["status"] == "ok"
    assert result["summary"]["overall_status"] == "passed"
    assert result["summary"]["reason"] == "timeline 已收集最近 operator audit 事件"
    assert result["summary"]["event_count"] == 6
    assert result["summary"]["latest_event_type"] == "contract_drift"
    assert result["events"][0]["event_type"] == "contract_drift"
    assert result["slim_projection"]["surface"] == "audit_timeline"
    assert Path(result["artifact_paths"]["latest_path"]).exists() is True


def test_build_operator_resume_bundle_recommends_refresh_delta_when_history_is_missing(tmp_path):
    artifact_root = tmp_path / "control-plane-artifacts"
    for directory, payload in (
        ("catalog", {"contract_name": "control_plane_operator_artifact_catalog_v1", "collected_at": "2026-04-05T02:00:00+08:00", "summary": {"available_count": 4}}),
        ("operator-receipts", {"contract_name": "control_plane_operator_run_receipt_v1", "generated_at": "2026-04-05T02:01:00+08:00", "command": "review-bundle", "result_status": "ok"}),
        ("handoff", {"contract_name": "control_plane_operator_handoff_pack_v1", "collected_at": "2026-04-05T02:02:00+08:00", "summary": {"gate_overall_status": "passed"}}),
        ("review", {"contract_name": "control_plane_operator_review_bundle_v1", "generated_at": "2026-04-05T02:03:00+08:00", "summary": {"receipt_count": 1}}),
        ("delta", {"contract_name": "control_plane_operator_delta_pack_v1", "status": "insufficient_history", "summary": {"delta_status": "insufficient_history"}}),
        ("contract-drift", {"contract_name": "control_plane_operator_contract_drift_v1", "generated_at": "2026-04-05T02:04:00+08:00", "summary": {"overall_status": "passed"}}),
        ("audit-timeline", {"contract_name": "control_plane_operator_audit_timeline_v1", "generated_at": "2026-04-05T02:05:00+08:00", "summary": {"event_count": 5}}),
        (
            "review-super",
            {
                "contract_name": "control_plane_operator_review_super_bundle_v1",
                "generated_at": "2026-04-05T02:06:00+08:00",
                "summary": {"overall_status": "attention"},
                "latest_surfaces": {"release_checklist": {"latest_surfaces": {"too_deep": True}}},
            },
        ),
    ):
        target_dir = artifact_root / directory
        target_dir.mkdir(parents=True)
        filename = "latest.json" if directory != "operator-receipts" else "latest.json"
        (target_dir / filename).write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    result = build_operator_resume_bundle(
        runtime_config={"state": {"fact_db": str(tmp_path / "solo_agent.db")}},
        write_artifact=True,
    )

    assert result["status"] == "ok"
    assert result["summary"]["overall_status"] == "attention"
    assert result["summary"]["last_command"] == "review-bundle"
    assert result["summary"]["resume_mode"] == "refresh_delta"
    assert result["resume_assessment"]["reason"] == "delta history 尚未形成，先补一轮 review/handoff/delta"
    assert result["summary"]["reason"] == "delta history 尚未形成，先补一轮 review/handoff/delta"
    assert "latest_surfaces" not in result["latest_surfaces"]["review_super"]
    assert result["slim_projection"]["surface"] == "resume_pack"
    assert any("delta-pack" in command for command in result["recommended_cli_commands"])
    assert Path(result["artifact_paths"]["latest_path"]).exists() is True


def test_build_operator_release_checklist_bundle_returns_attention_when_required_surfaces_are_missing(tmp_path):
    artifact_root = tmp_path / "control-plane-artifacts"
    (artifact_root / "catalog").mkdir(parents=True)
    (artifact_root / "catalog" / "latest.json").write_text(
        json.dumps({"contract_name": "control_plane_operator_artifact_catalog_v1", "summary": {"available_count": 4}}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    (artifact_root / "operator-receipts").mkdir(parents=True)
    (artifact_root / "operator-receipts" / "latest.json").write_text(
        json.dumps({"contract_name": "control_plane_operator_run_receipt_v1", "command": "status", "result_status": "ok"}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    (artifact_root / "handoff").mkdir(parents=True)
    (artifact_root / "handoff" / "latest.json").write_text(
        json.dumps({"contract_name": "control_plane_operator_handoff_pack_v1"}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    (artifact_root / "review").mkdir(parents=True)
    (artifact_root / "review" / "latest.json").write_text(
        json.dumps({"contract_name": "control_plane_operator_review_bundle_v1"}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    (artifact_root / "delta").mkdir(parents=True)
    (artifact_root / "delta" / "latest.json").write_text(
        json.dumps({"contract_name": "control_plane_operator_delta_pack_v1", "status": "ok"}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    (artifact_root / "contract-drift").mkdir(parents=True)
    (artifact_root / "contract-drift" / "latest.json").write_text(
        json.dumps({"contract_name": "control_plane_operator_contract_drift_v1", "summary": {"overall_status": "attention"}}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    (artifact_root / "audit-timeline").mkdir(parents=True)
    (artifact_root / "audit-timeline" / "latest.json").write_text(
        json.dumps({"contract_name": "control_plane_operator_audit_timeline_v1"}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    result = build_operator_release_checklist_bundle(
        runtime_config={"state": {"fact_db": str(tmp_path / "solo_agent.db")}},
        write_artifact=True,
    )

    assert result["status"] == "ok"
    assert result["summary"]["overall_status"] == "attention"
    assert result["summary"]["reason"] == "仍有 release surface 未闭环"
    assert "web_console_latest_pointer" in result["summary"]["failed_checks"]
    assert "contract_drift" in result["summary"]["failed_checks"]
    assert result["slim_projection"]["surface"] == "release_checklist"
    assert any("release-checklist" in command for command in result["recommended_cli_commands"])
    assert Path(result["artifact_paths"]["latest_path"]).exists() is True


def test_build_operator_release_checklist_bundle_references_wave2_governance_commands_and_docs(tmp_path):
    artifact_root = tmp_path / "control-plane-artifacts"
    for directory, payload in (
        ("catalog", {"contract_name": "control_plane_operator_artifact_catalog_v1", "artifact_path": str(artifact_root / "catalog" / "latest.json")}),
        ("operator-receipts", {"contract_name": "control_plane_operator_run_receipt_v1", "artifact_path": str(artifact_root / "operator-receipts" / "latest.json"), "command": "status", "result_status": "ok"}),
        ("handoff", {"contract_name": "control_plane_operator_handoff_pack_v1", "artifact_path": str(artifact_root / "handoff" / "latest.json")}),
        ("review", {"contract_name": "control_plane_operator_review_bundle_v1", "artifact_path": str(artifact_root / "review" / "latest.json")}),
        ("delta", {"contract_name": "control_plane_operator_delta_pack_v1", "artifact_path": str(artifact_root / "delta" / "latest.json"), "status": "ok"}),
        ("contract-drift", {"contract_name": "control_plane_operator_contract_drift_v1", "artifact_path": str(artifact_root / "contract-drift" / "latest.json"), "summary": {"overall_status": "passed"}}),
        ("audit-timeline", {"contract_name": "control_plane_operator_audit_timeline_v1", "artifact_path": str(artifact_root / "audit-timeline" / "latest.json")}),
        (
            "resume",
            {
                "contract_name": "control_plane_operator_resume_pack_v1",
                "artifact_path": str(artifact_root / "resume" / "latest.json"),
                "summary": {"resume_mode": "continue_cli_triage"},
                "latest_surfaces": {"release_checklist": {"latest_surfaces": {"too_deep": True}}},
            },
        ),
        (
            "release-checklist",
            {
                "contract_name": "control_plane_operator_release_checklist_v1",
                "artifact_path": str(artifact_root / "release-checklist" / "latest.json"),
                "summary": {"overall_status": "passed", "failed_check_count": 0},
                "latest_surfaces": {"resume": {"latest_surfaces": {"too_deep": True}}},
            },
        ),
    ):
        target_dir = artifact_root / directory
        target_dir.mkdir(parents=True)
        (target_dir / "latest.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    web_console_dir = artifact_root / "web-console" / "bi"
    web_console_dir.mkdir(parents=True)
    (artifact_root / "web-console" / "latest.json").write_text(
        json.dumps(
            {
                "contract_name": "control_plane_web_console_latest_pointer_v1",
                "artifact_path": str(artifact_root / "web-console" / "latest.json"),
                "bi_manifest_path": str(web_console_dir / "bi-manifest.json"),
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    (web_console_dir / "bi-manifest.json").write_text(json.dumps({"status": "ok"}, ensure_ascii=False, indent=2), encoding="utf-8")
    (web_console_dir / "control-plane-bi.sqlite").write_text("", encoding="utf-8")

    result = build_operator_release_checklist_bundle(
        runtime_config={"state": {"fact_db": str(tmp_path / "solo_agent.db")}},
        write_artifact=False,
    )

    assert result["summary"]["overall_status"] == "passed"
    assert "latest_surfaces" not in result["latest_surfaces"]["resume"]
    assert "latest_surfaces" not in result["latest_surfaces"]["release_checklist"]
    assert "scripts/run_control_plane_operator.sh status --limit 5" in result["verification_commands"]
    assert "scripts/run_control_plane_operator.sh batch-closeout --limit 5" in result["verification_commands"]
    assert "scripts/run_control_plane_operator.sh closeout --limit 5" in result["verification_commands"]
    assert "scripts/run_control_plane_operator.sh review-bundle --limit 5" in result["verification_commands"]
    assert "scripts/run_control_plane_operator.sh delta-pack" in result["verification_commands"]
    assert "scripts/run_control_plane_operator.sh contract-drift" in result["verification_commands"]
    assert "scripts/run_control_plane_operator.sh audit-timeline --limit 12" in result["verification_commands"]
    assert "scripts/run_control_plane_operator.sh resume-pack" in result["verification_commands"]
    assert "scripts/run_control_plane_operator.sh release-checklist" in result["verification_commands"]
    assert "docs/private-runbooks/2026-04-05-control-plane-operator-cockpit-runbook.md" in result["document_paths"]
    assert "docs/private-runbooks/2026-04-10-operator-ledger-closeout.md" in result["document_paths"]
    assert "docs/current-state.md" in result["document_paths"]


def test_build_operator_handoff_bundle_prunes_history_to_retention_limit(tmp_path):
    artifact_root = tmp_path / "control-plane-artifacts"
    handoff_dir = artifact_root / "handoff"
    handoff_dir.mkdir(parents=True)
    for idx in range(25):
        (handoff_dir / f"control-plane-handoff-20260405-{idx:06d}.json").write_text(
            json.dumps({"contract_name": "control_plane_operator_handoff_pack_v1", "collected_at": f"2026-04-05T02:{idx:02d}:00+08:00"}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    result = build_operator_handoff_bundle(
        runtime_config={"state": {"fact_db": str(tmp_path / "solo_agent.db")}},
        write_artifact=True,
    )

    assert result["artifact_paths"]["retention_limit"] == 20
    assert result["artifact_paths"]["pruned_history_count"] >= 1
    assert len(list(handoff_dir.glob("control-plane-handoff-*.json"))) == 20
    assert (handoff_dir / "latest.json").exists() is True


def test_read_compact_json_if_exists_short_circuits_oversized_artifact(tmp_path, monkeypatch):
    artifact_path = tmp_path / "oversized.json"
    artifact_path.write_text(
        json.dumps(
            {
                "contract_name": "control_plane_operator_release_checklist_v1",
                "summary": {"overall_status": "passed"},
                "latest_surfaces": {"resume": {"latest_surfaces": {"too_deep": True}}},
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(operator_cli_module, "MAX_COMPACT_ARTIFACT_BYTES", 32)

    result = _read_compact_json_if_exists(artifact_path)

    assert result["status"] == "oversized_artifact"
    assert result["contract_name"] == "oversized_artifact"
    assert result["artifact_path"] == str(artifact_path)
    assert result["summary"]["overall_status"] == "attention"


def test_build_operator_review_super_bundle_aggregates_latest_read_surfaces(tmp_path):
    artifact_root = tmp_path / "control-plane-artifacts"
    fixtures = (
        ("review", {"contract_name": "control_plane_operator_review_bundle_v1", "generated_at": "2026-04-05T03:00:00+08:00", "summary": {"receipt_count": 2}}),
        ("delta", {"contract_name": "control_plane_operator_delta_pack_v1", "collected_at": "2026-04-05T03:01:00+08:00", "summary": {"overall_status": "attention", "changed_surface_count": 2}}),
        ("contract-drift", {"contract_name": "control_plane_operator_contract_drift_v1", "generated_at": "2026-04-05T03:02:00+08:00", "summary": {"overall_status": "passed", "reason": "最近两轮 catalog contract identity 稳定"}}),
        ("audit-timeline", {"contract_name": "control_plane_operator_audit_timeline_v1", "generated_at": "2026-04-05T03:03:00+08:00", "summary": {"event_count": 7}}),
        ("resume", {"contract_name": "control_plane_operator_resume_pack_v1", "collected_at": "2026-04-05T03:04:00+08:00", "summary": {"resume_mode": "continue_cli_triage", "reason": "延续最近一次 operator 命令: review-bundle"}}),
        ("release-checklist", {"contract_name": "control_plane_operator_release_checklist_v1", "generated_at": "2026-04-05T03:05:00+08:00", "summary": {"overall_status": "attention", "reason": "仍有 release surface 未闭环", "failed_check_count": 1}}),
    )
    for directory, payload in fixtures:
        target_dir = artifact_root / directory
        target_dir.mkdir(parents=True)
        (target_dir / "latest.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    result = build_operator_review_super_bundle(
        runtime_config={"state": {"fact_db": str(tmp_path / "solo_agent.db")}},
        write_artifact=True,
    )

    assert result["status"] == "ok"
    assert result["summary"]["overall_status"] == "attention"
    assert result["summary"]["available_surface_count"] == 6
    assert result["summary"]["checklist_overall_status"] == "attention"
    assert result["slim_projection"]["surface"] == "review_super_bundle"
    assert any("review-super-bundle" in command for command in result["recommended_cli_commands"])
    assert Path(result["artifact_paths"]["latest_path"]).exists() is True


def test_operator_continuity_harness_builds_serial_read_surfaces_without_identity_gaps(tmp_path):
    artifact_root = tmp_path / "control-plane-artifacts"
    (artifact_root / "web-console").mkdir(parents=True)
    (artifact_root / "web-console" / "latest.json").write_text(
        json.dumps(
            {
                "contract_name": "control_plane_web_console_latest_pointer_v1",
                "snapshot_id": "snap-1",
                "generated_at": "2026-04-05T04:00:00+08:00",
                "bi_manifest_path": str(artifact_root / "web-console" / "bi" / "bi-manifest.json"),
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    (artifact_root / "web-console" / "bi").mkdir(parents=True)
    (artifact_root / "web-console" / "bi" / "bi-manifest.json").write_text(json.dumps({"status": "ok"}, ensure_ascii=False, indent=2), encoding="utf-8")
    (artifact_root / "web-console" / "bi" / "control-plane-bi.sqlite").write_text("", encoding="utf-8")
    (artifact_root / "telegram-inbox").mkdir(parents=True)
    (artifact_root / "telegram-inbox" / "latest.json").write_text(
        json.dumps(
            {
                "contract_name": "control_plane_telegram_inbox_snapshot_v1",
                "generated_at": "2026-04-05T04:00:10+08:00",
                "delivery_plan": {"severity": "idle"},
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    freeze_dir = artifact_root / "contract-freeze"
    freeze_dir.mkdir(parents=True)
    (freeze_dir / "latest-local.json").write_text(
        json.dumps({"contract_name": "control_plane_external_client_freeze_v1", "transport": "local", "cockpit_registry": {"cockpits": [{"cockpit_name": "local_operator"}]}}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    (freeze_dir / "latest-stdio.json").write_text(
        json.dumps({"contract_name": "control_plane_external_client_freeze_v1", "transport": "stdio"}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    for directory, filename, payload in (
        ("client-smoke", "control-plane-client-smoke-metadata-only-20260405-040100.json", {"contract_name": "control_plane_local_client_smoke_report_v1", "profile": "metadata-only", "summary": {"overall_status": "passed"}}),
        ("stdio-client-smoke", "control-plane-stdio-client-smoke-metadata-only-20260405-040200.json", {"contract_name": "control_plane_stdio_client_smoke_report_v1", "profile": "metadata-only", "summary": {"overall_status": "passed"}}),
        ("gate", "control-plane-gate-metadata-only-20260405-040300.json", {"contract_name": "control_plane_operator_gate_v1", "profile": "metadata-only", "summary": {"overall_status": "passed"}}),
    ):
        target_dir = artifact_root / directory
        target_dir.mkdir(parents=True)
        (target_dir / filename).write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    runtime_config = {"state": {"fact_db": str(tmp_path / "solo_agent.db")}}
    common_review_kwargs = {
        "runtime_config": runtime_config,
        "write_artifact": True,
        "status_lister": lambda fact_db_path, lane="", parent_run_id="", limit=120: [
            {
                "lane": "taskforge_inbox_batch",
                "parent_run_id": "run-1",
                "request_id": "req-1",
                "request_status": "approved",
                "lease_status": "active",
                "execution_status": "pending",
                "recovery_status": "recovery_not_needed",
                "latest_event_at": "2026-04-05 04:05:00",
                "is_terminal": False,
            }
        ],
        "ledger_handler": lambda runtime_config, lane="", parent_run_id="", limit=10: {
            "status": "ok",
            "lane": lane,
            "parent_run_id": parent_run_id,
            "count": 1,
            "request_statuses": [{"request_id": "req-1"}],
        },
        "receipts_handler": lambda runtime_config, lane="", parent_run_id="", limit=10: {
            "status": "ok",
            "lane": lane,
            "parent_run_id": parent_run_id,
            "count": 0,
            "items": [],
        },
    }

    build_operator_artifact_catalog_bundle(runtime_config=runtime_config, write_artifact=True)
    build_operator_handoff_bundle(runtime_config=runtime_config, write_artifact=True)
    build_operator_review_bundle(**common_review_kwargs)

    gate_dir = artifact_root / "gate"
    (gate_dir / "control-plane-gate-metadata-only-20260405-040400.json").write_text(
        json.dumps({"contract_name": "control_plane_operator_gate_v1", "profile": "metadata-only", "summary": {"overall_status": "attention"}}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    build_operator_artifact_catalog_bundle(runtime_config=runtime_config, write_artifact=True)
    build_operator_handoff_bundle(runtime_config=runtime_config, write_artifact=True)
    build_operator_review_bundle(**common_review_kwargs)

    delta = build_operator_delta_bundle(runtime_config=runtime_config, write_artifact=True)
    drift = build_operator_contract_drift_bundle(runtime_config=runtime_config, write_artifact=True)
    timeline = build_operator_audit_timeline_bundle(runtime_config=runtime_config, limit=20, write_artifact=True)
    resume = build_operator_resume_bundle(runtime_config=runtime_config, write_artifact=True)
    checklist = build_operator_release_checklist_bundle(runtime_config=runtime_config, write_artifact=True)
    super_bundle = build_operator_review_super_bundle(runtime_config=runtime_config, write_artifact=True)

    assert delta["summary"]["changed_surface_count"] >= 1
    assert drift["summary"]["identity_gap_count"] == 0
    assert timeline["summary"]["event_count"] >= 6
    assert resume["slim_projection"]["surface"] == "resume_pack"
    assert checklist["slim_projection"]["surface"] == "release_checklist"
    assert super_bundle["summary"]["available_surface_count"] == 6
    assert Path(super_bundle["artifact_paths"]["latest_path"]).exists() is True
