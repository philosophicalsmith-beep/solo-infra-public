"""Tests for scoped cockpit helpers and secondary operator surfaces."""

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

from solo_agent.control_plane.session_scope import (
    build_operator_trigger_bundle,
    build_server_cli_args,
    resolve_session_scope_args,
)
from solo_agent.control_plane.telegram_cockpit import (
    build_telegram_approval_inbox,
    send_telegram_approval_inbox,
)
from solo_agent.control_plane.web_console import write_web_operator_console


def test_resolve_session_scope_args_derives_session_id():
    args = type(
        "Args",
        (),
        {
            "principal_id": "web-operator",
            "capability_profile": "primary_operator",
            "cockpit_name": "web_operator",
            "session_id": "",
        },
    )()

    result = resolve_session_scope_args(args)

    assert result == {
        "principal_id": "web-operator",
        "capability_profile": "primary_operator",
        "cockpit_name": "web_operator",
        "session_id": "web_operator:web-operator",
    }


def test_build_server_cli_args_serializes_only_present_scope_fields():
    result = build_server_cli_args(
        principal_id="tg-bot",
        capability_profile="approval_inbox",
        cockpit_name="telegram_operator",
        session_id="telegram_operator:tg-bot",
    )

    assert result == [
        "--principal-id",
        "tg-bot",
        "--capability-profile",
        "approval_inbox",
        "--cockpit-name",
        "telegram_operator",
        "--session-id",
        "telegram_operator:tg-bot",
    ]


def test_build_operator_trigger_bundle_closes_heart_contract():
    result = build_operator_trigger_bundle(
        fact_db_path="/tmp/fact.db",
        principal_id="web-operator",
        capability_profile="primary_operator",
        cockpit_name="web_operator",
        session_id="web_operator:web-operator",
        trigger_profile="control-plane-web-console",
        override_flags=["limit=8", "write_mode=static_export"],
    )

    assert result["status"] == "ok"
    assert result["session_scope"]["session_id"] == "web_operator:web-operator"
    assert result["trigger_payload"]["db_path"] == "/tmp/fact.db"
    assert result["trigger_payload"]["trigger_source"] == "cli"
    assert result["trigger_info"]["trigger_profile"] == "control-plane-web-console"
    assert result["validation_errors"] == []


def test_build_telegram_approval_inbox_renders_message_and_scope(tmp_path):
    fact_db_path = tmp_path / "fact.db"
    result = build_telegram_approval_inbox(
        runtime_config={"state": {"fact_db": str(fact_db_path)}},
        about_builder=lambda **kwargs: {
            "status": "ok",
            "active_session": {
                "principal": {
                    "principal_id": kwargs["principal_id"],
                    "capability_profile": kwargs["capability_profile"],
                },
                "session": {
                    "session_id": kwargs["session_id"],
                    "cockpit_name": kwargs["cockpit_name"],
                },
            },
        },
        actions_handler=lambda runtime_config, limit=5: {
            "status": "ok",
            "summary": {
                "pending_approval_count": 1,
                "active_lease_count": 1,
                "recovery_required_count": 0,
                "pending_kb_reconcile_count": 0,
            },
            "pending_approvals": [{"lane": "parent_side_effects", "request_id": "req-1"}],
            "active_leases": [{"lane": "parent_side_effects", "request_id": "req-1"}],
            "recovery_queue": [],
            "pending_kb_reconciliations": [],
            "recommended_tools": ["inspect_parent_approval_ledger", "execute_approved_parent_side_effects"],
        },
        governance_handler=lambda runtime_config, limit=5, lease_warning_minutes=30: {
            "status": "ok",
            "summary": {"lane_count": 1, "expiring_lease_count": 1},
            "recommended_focus_lane": {"lane": "parent_side_effects", "tool_name": "execute_approved_parent_side_effects"},
            "lane_summaries": [],
            "expiring_leases": [],
            "playbooks": [],
            "recommended_tools": ["inspect_parent_approval_ledger"],
        },
        workflow_handler=lambda runtime_config, limit=5: {
            "status": "ok",
            "next_step": {
                "tool_name": "execute_approved_parent_side_effects",
                "reason": "存在 active lease",
            },
        },
        ledger_handler=lambda runtime_config, lane="", parent_run_id="", limit=5: {
            "status": "ok",
            "lane": lane,
            "request_statuses": [
                {
                    "lane": "parent_side_effects",
                    "request_id": "req-1",
                    "lease_status": "active",
                    "approved_operations": ["publish"],
                }
            ],
        },
        gate_handler=lambda runtime_config, profile="metadata-only", max_gap_hours=28, **kwargs: {
            "status": "ok",
            "summary": {"overall_status": "passed", "check_status": "passed"},
        },
    )

    assert result["status"] == "ok"
    assert result["session_scope"]["cockpit_name"] == "telegram_operator"
    assert result["operator_trigger"]["status"] == "ok"
    assert result["operator_trigger"]["trigger_payload"]["db_path"] == str(fact_db_path)
    assert result["approval_ledger"]["lane"] == "parent_side_effects"
    assert result["batch_governance"]["recommended_focus_lane"]["lane"] == "parent_side_effects"
    assert "Solo-Infra Telegram Approval Inbox" in result["message_text"]
    assert "req-1" in result["message_text"]
    assert "execute_approved_parent_side_effects" in result["message_text"]
    assert result["contract_name"] == "control_plane_telegram_inbox_snapshot_v1"
    assert result["delivery"]["status"] == "preview"
    latest_path = Path(result["artifact_paths"]["latest_path"])
    history_path = Path(result["artifact_paths"]["history_path"])
    assert latest_path.name == "latest.json"
    assert latest_path.exists() is True
    assert history_path.exists() is True
    latest_payload = json.loads(latest_path.read_text(encoding="utf-8"))
    assert latest_payload["contract_name"] == "control_plane_telegram_inbox_snapshot_v1"
    assert latest_payload["delivery"]["status"] == "preview"


def test_send_telegram_approval_inbox_uses_sender(monkeypatch, tmp_path):
    captured = {}

    monkeypatch.setattr(
        "solo_agent.control_plane.telegram_cockpit.send_message",
        lambda bot_token, chat_id, text: captured.update(
            {
                "bot_token": bot_token,
                "chat_id": chat_id,
                "text": text,
            }
        ),
    )

    result = send_telegram_approval_inbox(
        runtime_config={
            "state": {"fact_db": str(tmp_path / "fact.db")},
            "telegram": {"bot_token": "bot", "chat_id": "chat"},
        },
        about_builder=lambda **kwargs: {
            "status": "ok",
            "active_session": {
                "principal": {"principal_id": kwargs["principal_id"], "capability_profile": kwargs["capability_profile"]},
                "session": {"session_id": kwargs["session_id"], "cockpit_name": kwargs["cockpit_name"]},
            },
        },
        actions_handler=lambda runtime_config, limit=5: {
            "status": "ok",
            "summary": {
                "pending_approval_count": 0,
                "active_lease_count": 0,
                "recovery_required_count": 0,
                "pending_kb_reconcile_count": 0,
            },
            "pending_approvals": [],
            "active_leases": [],
            "recovery_queue": [],
            "pending_kb_reconciliations": [],
            "recommended_tools": [],
        },
        governance_handler=lambda runtime_config, limit=5, lease_warning_minutes=30: {
            "status": "ok",
            "summary": {"lane_count": 0, "expiring_lease_count": 0},
            "recommended_focus_lane": {"lane": "", "tool_name": "control_plane_operator_gate"},
            "lane_summaries": [],
            "expiring_leases": [],
            "playbooks": [],
            "recommended_tools": [],
        },
        workflow_handler=lambda runtime_config, limit=5: {
            "status": "ok",
            "next_step": {"tool_name": "control_plane_operator_gate", "reason": "queue empty"},
        },
        ledger_handler=lambda runtime_config, lane="", parent_run_id="", limit=5: {
            "status": "ok",
            "lane": lane,
            "request_statuses": [],
        },
        gate_handler=lambda runtime_config, profile="metadata-only", max_gap_hours=28, **kwargs: {
            "status": "ok",
            "summary": {"overall_status": "passed", "check_status": "passed"},
        },
    )

    assert result["delivery"]["status"] == "sent"
    assert result["operator_trigger"]["trigger_payload"]["trigger_profile"] == "control-plane-telegram-inbox"
    assert captured["bot_token"] == "bot"
    assert captured["chat_id"] == "chat"
    assert "Solo-Infra Telegram Approval Inbox" in captured["text"]
    assert result["contract_name"] == "control_plane_telegram_inbox_snapshot_v1"
    artifact_root = tmp_path / "control-plane-artifacts" / "telegram-inbox"
    latest_payload = json.loads((artifact_root / "latest.json").read_text(encoding="utf-8"))
    receipt_payload = json.loads((artifact_root / "last-delivery.json").read_text(encoding="utf-8"))
    assert latest_payload["contract_name"] == "control_plane_telegram_inbox_snapshot_v1"
    assert latest_payload["delivery"]["status"] == "sent"
    assert receipt_payload["contract_name"] == "control_plane_telegram_delivery_receipt_v1"
    assert receipt_payload["status"] == "ok"


def test_send_telegram_approval_inbox_skips_duplicate_message(monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(
        "solo_agent.control_plane.telegram_cockpit.send_message",
        lambda bot_token, chat_id, text: calls.append((bot_token, chat_id, text)),
    )
    runtime_config = {
        "state": {"fact_db": str(tmp_path / "fact.db")},
        "telegram": {"bot_token": "bot", "chat_id": "chat"},
    }
    common_kwargs = {
        "runtime_config": runtime_config,
        "about_builder": lambda **kwargs: {
            "status": "ok",
            "active_session": {
                "principal": {"principal_id": kwargs["principal_id"], "capability_profile": kwargs["capability_profile"]},
                "session": {"session_id": kwargs["session_id"], "cockpit_name": kwargs["cockpit_name"]},
            },
        },
        "actions_handler": lambda runtime_config, limit=5: {
            "status": "ok",
            "summary": {
                "pending_approval_count": 0,
                "active_lease_count": 0,
                "recovery_required_count": 0,
                "pending_kb_reconcile_count": 0,
            },
            "pending_approvals": [],
            "active_leases": [],
            "recovery_queue": [],
            "pending_kb_reconciliations": [],
            "recommended_tools": [],
        },
        "governance_handler": lambda runtime_config, limit=5, lease_warning_minutes=30: {
            "status": "ok",
            "summary": {"lane_count": 0, "expiring_lease_count": 0},
            "recommended_focus_lane": {"lane": "", "tool_name": "control_plane_operator_gate"},
            "lane_summaries": [],
            "expiring_leases": [],
            "playbooks": [],
            "recommended_tools": [],
        },
        "workflow_handler": lambda runtime_config, limit=5: {
            "status": "ok",
            "next_step": {"tool_name": "control_plane_operator_gate", "reason": "queue empty"},
        },
        "ledger_handler": lambda runtime_config, lane="", parent_run_id="", limit=5: {
            "status": "ok",
            "lane": lane,
            "request_statuses": [],
        },
        "gate_handler": lambda runtime_config, profile="metadata-only", max_gap_hours=28, **kwargs: {
            "status": "ok",
            "summary": {"overall_status": "passed", "check_status": "passed"},
        },
    }

    first = send_telegram_approval_inbox(**common_kwargs)
    second = send_telegram_approval_inbox(**common_kwargs)

    assert first["delivery"]["status"] == "sent"
    assert second["delivery"]["status"] == "skipped"
    assert second["delivery"]["reason"] == "duplicate_within_dedupe_window"
    assert len(calls) == 1
    artifact_root = tmp_path / "control-plane-artifacts" / "telegram-inbox"
    latest_payload = json.loads((artifact_root / "latest.json").read_text(encoding="utf-8"))
    receipt_payload = json.loads((artifact_root / "last-delivery.json").read_text(encoding="utf-8"))
    assert latest_payload["contract_name"] == "control_plane_telegram_inbox_snapshot_v1"
    assert latest_payload["delivery"]["status"] == "skipped"
    assert receipt_payload["contract_name"] == "control_plane_telegram_delivery_receipt_v1"
    assert receipt_payload["fingerprint"] == first["delivery_plan"]["fingerprint"]


def test_send_telegram_approval_inbox_skips_during_quiet_window(monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(
        "solo_agent.control_plane.telegram_cockpit.send_message",
        lambda bot_token, chat_id, text: calls.append((bot_token, chat_id, text)),
    )

    result = send_telegram_approval_inbox(
        runtime_config={
            "state": {"fact_db": str(tmp_path / "fact.db")},
            "telegram": {"bot_token": "bot", "chat_id": "chat"},
        },
        quiet_hours="00:00-08:00",
        now_fn=lambda: datetime(2026, 4, 5, 1, 30, tzinfo=timezone(timedelta(hours=8))),
        about_builder=lambda **kwargs: {
            "status": "ok",
            "active_session": {
                "principal": {"principal_id": kwargs["principal_id"], "capability_profile": kwargs["capability_profile"]},
                "session": {"session_id": kwargs["session_id"], "cockpit_name": kwargs["cockpit_name"]},
            },
        },
        actions_handler=lambda runtime_config, limit=5: {
            "status": "ok",
            "summary": {
                "pending_approval_count": 1,
                "active_lease_count": 0,
                "recovery_required_count": 0,
                "pending_kb_reconcile_count": 0,
            },
            "pending_approvals": [{"lane": "parent_side_effects", "request_id": "req-1"}],
            "active_leases": [],
            "recovery_queue": [],
            "pending_kb_reconciliations": [],
            "recommended_tools": [],
        },
        governance_handler=lambda runtime_config, limit=5, lease_warning_minutes=30: {
            "status": "ok",
            "summary": {"lane_count": 1, "expiring_lease_count": 0},
            "recommended_focus_lane": {"lane": "parent_side_effects", "tool_name": "inspect_parent_approval_ledger"},
            "lane_summaries": [],
            "expiring_leases": [],
            "playbooks": [],
            "recommended_tools": [],
        },
        workflow_handler=lambda runtime_config, limit=5: {
            "status": "ok",
            "next_step": {"tool_name": "inspect_parent_approval_ledger", "reason": "review pending approval"},
        },
        ledger_handler=lambda runtime_config, lane="", parent_run_id="", limit=5: {
            "status": "ok",
            "lane": lane,
            "request_statuses": [{"lane": lane, "request_id": "req-1", "lease_status": "not_issued", "approved_operations": ["publish"]}],
        },
        gate_handler=lambda runtime_config, profile="metadata-only", max_gap_hours=28, **kwargs: {
            "status": "ok",
            "summary": {"overall_status": "passed", "check_status": "passed"},
        },
    )

    assert result["delivery"]["status"] == "skipped"
    assert result["delivery"]["reason"] == "quiet_window_active"
    assert result["delivery_plan"]["quiet_window"]["active"] is True
    assert calls == []
    artifact_root = tmp_path / "control-plane-artifacts" / "telegram-inbox"
    latest_payload = json.loads((artifact_root / "latest.json").read_text(encoding="utf-8"))
    assert latest_payload["contract_name"] == "control_plane_telegram_inbox_snapshot_v1"
    assert latest_payload["delivery"]["status"] == "skipped"
    assert (artifact_root / "last-delivery.json").exists() is False


def test_send_telegram_approval_inbox_bypasses_quiet_window_on_severity_escalation(monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(
        "solo_agent.control_plane.telegram_cockpit.send_message",
        lambda bot_token, chat_id, text: calls.append((bot_token, chat_id, text)),
    )
    artifact_root = tmp_path / "control-plane-artifacts" / "telegram-inbox"
    artifact_root.mkdir(parents=True, exist_ok=True)
    (artifact_root / "last-delivery.json").write_text(
        json.dumps(
            {
                "sent_at": "2026-04-05T00:30:00+08:00",
                "fingerprint": "old",
                "severity": "pending_approval",
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )

    result = send_telegram_approval_inbox(
        runtime_config={
            "state": {"fact_db": str(tmp_path / "fact.db")},
            "telegram": {"bot_token": "bot", "chat_id": "chat"},
        },
        quiet_hours="00:00-08:00",
        now_fn=lambda: datetime(2026, 4, 5, 1, 45, tzinfo=timezone(timedelta(hours=8))),
        about_builder=lambda **kwargs: {
            "status": "ok",
            "active_session": {
                "principal": {"principal_id": kwargs["principal_id"], "capability_profile": kwargs["capability_profile"]},
                "session": {"session_id": kwargs["session_id"], "cockpit_name": kwargs["cockpit_name"]},
            },
        },
        actions_handler=lambda runtime_config, limit=5: {
            "status": "ok",
            "summary": {
                "pending_approval_count": 0,
                "active_lease_count": 0,
                "recovery_required_count": 1,
                "pending_kb_reconcile_count": 0,
            },
            "pending_approvals": [],
            "active_leases": [],
            "recovery_queue": [{"lane": "parent_side_effects", "request_id": "req-2"}],
            "pending_kb_reconciliations": [],
            "recommended_tools": [],
        },
        governance_handler=lambda runtime_config, limit=5, lease_warning_minutes=30: {
            "status": "ok",
            "summary": {"lane_count": 1, "expiring_lease_count": 0},
            "recommended_focus_lane": {"lane": "parent_side_effects", "tool_name": "cancel_parent_write_request"},
            "lane_summaries": [],
            "expiring_leases": [],
            "playbooks": [],
            "recommended_tools": [],
        },
        workflow_handler=lambda runtime_config, limit=5: {
            "status": "ok",
            "next_step": {"tool_name": "cancel_parent_write_request", "reason": "recover request"},
        },
        ledger_handler=lambda runtime_config, lane="", parent_run_id="", limit=5: {
            "status": "ok",
            "lane": lane,
            "request_statuses": [{"lane": lane, "request_id": "req-2", "lease_status": "active", "approved_operations": ["publish"]}],
        },
        gate_handler=lambda runtime_config, profile="metadata-only", max_gap_hours=28, **kwargs: {
            "status": "ok",
            "summary": {"overall_status": "passed", "check_status": "passed"},
        },
    )

    assert result["delivery"]["status"] == "sent"
    assert result["delivery_plan"]["severity_escalated"] is True
    assert result["delivery_plan"]["quiet_window"]["active"] is True
    assert len(calls) == 1
    latest_payload = json.loads((artifact_root / "latest.json").read_text(encoding="utf-8"))
    receipt_payload = json.loads((artifact_root / "last-delivery.json").read_text(encoding="utf-8"))
    assert latest_payload["contract_name"] == "control_plane_telegram_inbox_snapshot_v1"
    assert latest_payload["delivery"]["status"] == "sent"
    assert receipt_payload["contract_name"] == "control_plane_telegram_delivery_receipt_v1"


def test_build_telegram_approval_inbox_uses_governance_focus_lane_for_ledger(monkeypatch, tmp_path):
    monkeypatch.setattr(
        "solo_agent.control_plane.telegram_cockpit._build_telegram_delivery_plan",
        lambda **kwargs: {"should_send": True, "fingerprint": "fp", "severity": "pending_approval"},
    )

    result = build_telegram_approval_inbox(
        runtime_config={"state": {"fact_db": str(tmp_path / "fact.db")}},
        about_builder=lambda **kwargs: {
            "status": "ok",
            "active_session": {
                "principal": {
                    "principal_id": kwargs["principal_id"],
                    "capability_profile": kwargs["capability_profile"],
                },
                "session": {
                    "session_id": kwargs["session_id"],
                    "cockpit_name": kwargs["cockpit_name"],
                },
            },
        },
        actions_handler=lambda runtime_config, limit=5: {
            "status": "ok",
            "summary": {
                "pending_approval_count": 1,
                "active_lease_count": 0,
                "recovery_required_count": 0,
                "pending_kb_reconcile_count": 0,
            },
            "pending_approvals": [{"lane": "parent_side_effects", "request_id": "req-actions"}],
            "active_leases": [],
            "recovery_queue": [],
            "pending_kb_reconciliations": [],
            "recommended_tools": [],
        },
        governance_handler=lambda runtime_config, limit=5, lease_warning_minutes=30: {
            "status": "ok",
            "summary": {"lane_count": 1, "expiring_lease_count": 1},
            "recommended_focus_lane": {
                "lane": "taskforge_inbox_batch",
                "tool_name": "execute_approved_taskforge_inbox_batch_apply",
            },
            "lane_summaries": [],
            "expiring_leases": [],
            "playbooks": [],
            "recommended_tools": [],
        },
        workflow_handler=lambda runtime_config, limit=5: {
            "status": "ok",
            "next_step": {"tool_name": "inspect_parent_approval_ledger", "reason": "review lane"},
        },
        ledger_handler=lambda runtime_config, lane="", parent_run_id="", limit=5: {
            "status": "ok",
            "lane": lane,
            "request_statuses": [],
        },
        gate_handler=lambda runtime_config, profile="metadata-only", max_gap_hours=28, **kwargs: {
            "status": "ok",
            "summary": {"overall_status": "passed", "check_status": "passed"},
        },
    )

    assert result["approval_ledger"]["lane"] == "taskforge_inbox_batch"
    assert result["operator_trigger"]["status"] == "ok"


def test_write_web_operator_console_emits_html_and_json(tmp_path):
    output_dir = tmp_path / "web-console"

    result = write_web_operator_console(
        output_dir=str(output_dir),
        runtime_config={"state": {"fact_db": "/tmp/fact.db"}},
        about_builder=lambda **kwargs: {
            "status": "ok",
            "tool_count": 12,
            "active_session": {
                "principal": {
                    "principal_id": kwargs["principal_id"],
                    "capability_profile": kwargs["capability_profile"],
                },
                "session": {
                    "session_id": kwargs["session_id"],
                    "cockpit_name": kwargs["cockpit_name"],
                },
            },
        },
        catalog_builder=lambda **kwargs: {"status": "ok", "tool_count": 12, "tools": []},
        dashboard_handler=lambda fact_db_path, limit=8, since_days=7: {
            "status": "ok",
            "generated_at": "2026-04-04T10:00:00+08:00",
            "drift_alerts": ["stalled_project"],
        },
        inbox_handler=lambda fact_db_path, limit=8: {
            "status": "ok",
            "summary": {"new_count": 1},
            "items": [{"priority": "P1", "title": "High priority"}],
        },
        governance_handler=lambda runtime_config, limit=8, lease_warning_minutes=30: {
            "status": "ok",
            "summary": {"lane_count": 1, "expiring_lease_count": 1},
            "recommended_focus_lane": {"lane": "taskforge_inbox_batch", "tool_name": "execute_approved_taskforge_inbox_batch_apply"},
            "lane_summaries": [
                {
                    "lane": "taskforge_inbox_batch",
                    "pending_approval_count": 1,
                    "active_lease_count": 0,
                    "recovery_required_count": 0,
                    "tool_name": "inspect_parent_approval_ledger",
                }
            ],
            "expiring_leases": [],
            "playbooks": [],
            "recommended_tools": ["inspect_parent_approval_ledger"],
        },
        actions_handler=lambda runtime_config, limit=8: {
            "status": "ok",
            "summary": {
                "pending_approval_count": 1,
                "active_lease_count": 0,
                "recovery_required_count": 0,
            },
            "recommended_tools": ["inspect_parent_approval_ledger"],
        },
        gate_handler=lambda runtime_config, profile="metadata-only", max_gap_hours=28, **kwargs: {
            "status": "ok",
            "summary": {"overall_status": "passed", "check_status": "passed"},
        },
    )

    assert Path(result["json_path"]).exists() is True
    assert Path(result["html_path"]).exists() is True
    assert Path(result["manifest_path"]).exists() is True
    assert Path(result["latest_path"]).exists() is True
    assert Path(result["latest_manifest_path"]).exists() is True
    assert Path(result["bi_manifest_path"]).exists() is True
    assert Path(result["history_json_path"]).exists() is True
    assert Path(result["history_html_path"]).exists() is True
    html = Path(result["html_path"]).read_text(encoding="utf-8")
    assert "Solo-Infra Web Operator Console" in html
    assert "inspect_parent_approval_ledger" in html
    assert "High priority" in html
    assert "taskforge_inbox_batch" in html
    latest = json.loads(Path(result["latest_path"]).read_text(encoding="utf-8"))
    assert latest["snapshot_id"] == result["manifest"]["snapshot_id"]
    assert latest["console_json_path"] == result["json_path"]
    assert Path(result["bi_exports"]["overview_path"]).exists() is True
    assert Path(result["bi_exports"]["lane_summaries_path"]).exists() is True
    assert Path(result["bi_exports"]["inbox_items_path"]).exists() is True
    assert Path(result["bi_exports"]["recommended_tools_path"]).exists() is True
    assert Path(result["bi_exports"]["schema_path"]).exists() is True
    assert Path(result["bi_exports"]["connector_pack_path"]).exists() is True
    assert Path(result["bi_exports"]["duckdb_sql_path"]).exists() is True
    assert Path(result["bi_exports"]["sqlite_db_path"]).exists() is True
    assert Path(result["bi_exports"]["sqlite_sql_path"]).exists() is True
    assert latest["bi_manifest_path"] == result["bi_manifest_path"]
    assert latest["operator_trigger"]["status"] == "ok"
    connector_pack = json.loads(Path(result["bi_exports"]["connector_pack_path"]).read_text(encoding="utf-8"))
    assert connector_pack["datasets"]["overview"] == result["bi_exports"]["overview_path"]
    assert any(item["connector"] == "duckdb" for item in connector_pack["connectors"])
    bi_manifest = json.loads(Path(result["bi_manifest_path"]).read_text(encoding="utf-8"))
    assert bi_manifest["files"]["sqlite_db"] == result["bi_exports"]["sqlite_db_path"]


def test_write_web_operator_console_prunes_old_history(monkeypatch, tmp_path):
    output_dir = tmp_path / "web-console"
    snapshot_ids = iter(["20260405T100000+0800", "20260405T110000+0800", "20260405T120000+0800"])
    monkeypatch.setattr(
        "solo_agent.control_plane.web_console._build_snapshot_id",
        lambda: next(snapshot_ids),
    )

    common_kwargs = {
        "output_dir": str(output_dir),
        "runtime_config": {"state": {"fact_db": "/tmp/fact.db"}},
        "history_limit": 2,
        "about_builder": lambda **kwargs: {
            "status": "ok",
            "tool_count": 12,
            "active_session": {
                "principal": {
                    "principal_id": kwargs["principal_id"],
                    "capability_profile": kwargs["capability_profile"],
                },
                "session": {
                    "session_id": kwargs["session_id"],
                    "cockpit_name": kwargs["cockpit_name"],
                },
            },
        },
        "catalog_builder": lambda **kwargs: {"status": "ok", "tool_count": 12, "tools": []},
        "dashboard_handler": lambda fact_db_path, limit=8, since_days=7: {
            "status": "ok",
            "generated_at": "2026-04-05T10:00:00+08:00",
            "drift_alerts": [],
        },
        "inbox_handler": lambda fact_db_path, limit=8: {
            "status": "ok",
            "summary": {"new_count": 0},
            "items": [],
        },
        "governance_handler": lambda runtime_config, limit=8, lease_warning_minutes=30: {
            "status": "ok",
            "summary": {"lane_count": 0, "expiring_lease_count": 0},
            "recommended_focus_lane": {"lane": "", "tool_name": "control_plane_operator_gate"},
            "lane_summaries": [],
            "expiring_leases": [],
            "playbooks": [],
            "recommended_tools": [],
        },
        "actions_handler": lambda runtime_config, limit=8: {
            "status": "ok",
            "summary": {
                "pending_approval_count": 0,
                "active_lease_count": 0,
                "recovery_required_count": 0,
            },
            "recommended_tools": [],
        },
        "gate_handler": lambda runtime_config, profile="metadata-only", max_gap_hours=28, **kwargs: {
            "status": "ok",
            "summary": {"overall_status": "passed", "check_status": "passed"},
        },
    }

    write_web_operator_console(**common_kwargs)
    write_web_operator_console(**common_kwargs)
    write_web_operator_console(**common_kwargs)

    history_dir = output_dir / "history"
    assert sorted(path.name for path in history_dir.glob("*-console.json")) == [
        "20260405T110000+0800-console.json",
        "20260405T120000+0800-console.json",
    ]
    assert sorted(path.name for path in history_dir.glob("*-index.html")) == [
        "20260405T110000+0800-index.html",
        "20260405T120000+0800-index.html",
    ]
