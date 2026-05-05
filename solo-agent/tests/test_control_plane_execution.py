"""Tests for control-plane execution helpers."""

from pathlib import Path

import solo_agent.control_plane.execution as control_plane_execution


def test_execute_daily_briefing_dry_run_uses_safe_runtime_contract(monkeypatch):
    captured = {}

    monkeypatch.setattr(
        control_plane_execution,
        "init_fact_tables",
        lambda trace_db: captured.setdefault("init_calls", []).append(("fact", trace_db)),
    )
    monkeypatch.setattr(
        control_plane_execution,
        "init_trace_db",
        lambda trace_db: captured.setdefault("init_calls", []).append(("trace", trace_db)),
    )

    monkeypatch.setattr(
        control_plane_execution._execution_adapters,
        "validate_execution_args",
        lambda contract: captured.update(
            {
                "validated_skill": contract["skill"],
                "validated_dry_run": contract["args"].dry_run,
                "validated_serial_mode": contract["args"].daily_shadow_serial_run,
                "validated_full_window": contract["args"].full_window,
                "validated_no_fallback": contract["args"].no_fallback,
                "validated_apply_parent_publish": contract["args"].apply_parent_publish,
            }
        ),
    )
    monkeypatch.setattr(
        control_plane_execution._execution_adapters,
        "invoke_skill_execution",
        lambda contract: captured.update(
            {
                "skill": contract["skill"],
                "trace_db": contract["trace_db"],
                "prompt": contract["args"].prompt,
                "dry_run": contract["args"].dry_run,
                "serial_mode": contract["args"].daily_shadow_serial_run,
                "full_window": contract["args"].full_window,
                "max_batches": contract["args"].max_batches,
                "max_cumulative_tokens": contract["args"].max_cumulative_tokens,
                "no_fallback": contract["args"].no_fallback,
                "apply_parent_publish": contract["args"].apply_parent_publish,
                "apply_parent_readback": contract["args"].apply_parent_readback,
                "apply_parent_settlement": contract["args"].apply_parent_settlement,
                "apply_parent_archive": contract["args"].apply_parent_archive,
                "runtime_config": contract["runtime_config"],
            }
        )
        or {
            "run_id": "run-dry-1",
            "result": {
                "status": "completed",
                "stop_reason": "completed",
                "final_text": "ok",
            },
            "result_summary": "ok",
            "error": None,
        },
    )

    result = control_plane_execution.execute_daily_briefing_dry_run(
        runtime_config={"state": {"fact_db": "/tmp/fact.db"}, "llm": {"model": "qwen-test"}, "paths": {"legacy_runtime": "/tmp/legacy"}},
        prompt="继续跑一次 dry-run",
        serial_mode=True,
        full_window=True,
        max_batches=6,
        max_cumulative_tokens=1400,
    )

    assert result == {
        "status": "ok",
        "skill": "daily-briefing",
        "execution_mode": "dry_run",
        "approved_scope": "daily_briefing_dry_run_only",
        "run_id": "run-dry-1",
        "trace_status": "completed",
        "stop_reason": "completed",
        "result_summary": "ok",
        "final_text": "ok",
        "dry_run_contract": {
            "telegram_sent": False,
            "readback_applied": False,
            "settlement_applied": False,
            "archive_applied": False,
        },
    }
    assert captured == {
        "init_calls": [("fact", "/tmp/fact.db"), ("trace", "/tmp/fact.db")],
        "validated_skill": "daily-briefing",
        "validated_dry_run": True,
        "validated_serial_mode": True,
        "validated_full_window": True,
        "validated_no_fallback": True,
        "validated_apply_parent_publish": False,
        "skill": "daily-briefing",
        "trace_db": "/tmp/fact.db",
        "prompt": "继续跑一次 dry-run",
        "dry_run": True,
        "serial_mode": True,
        "full_window": True,
        "max_batches": 6,
        "max_cumulative_tokens": 1400,
        "no_fallback": True,
        "apply_parent_publish": False,
        "apply_parent_readback": False,
        "apply_parent_settlement": False,
        "apply_parent_archive": False,
        "runtime_config": {"state": {"fact_db": "/tmp/fact.db"}, "llm": {"model": "qwen-test"}, "paths": {"legacy_runtime": "/tmp/legacy"}},
    }


def test_request_parent_side_effect_approval_builds_bundle_from_existing_parent_run(monkeypatch):
    captured = {}

    monkeypatch.setattr(control_plane_execution, "init_fact_tables", lambda trace_db: captured.setdefault("init", []).append(("fact", trace_db)))
    monkeypatch.setattr(control_plane_execution, "init_trace_db", lambda trace_db: captured.setdefault("init", []).append(("trace", trace_db)))
    monkeypatch.setattr(
        control_plane_execution,
        "record_control_plane_write_audit_event",
        lambda db_path, **kwargs: captured.setdefault("audit_events", []).append({"db_path": db_path, **kwargs}),
    )
    monkeypatch.setattr(
        control_plane_execution,
        "_hydrate_parent_execution_state",
        lambda *, trace_db, parent_run_id: (
            {
                "summary": {
                    "publish_ready": True,
                    "readback_ready": True,
                    "settlement_ready": True,
                    "archive_ready": False,
                    "publish_applied": False,
                    "readback_applied": False,
                    "settlement_applied": False,
                    "archive_applied": False,
                    "commit_status": "planned",
                    "health_state": "stable",
                    "would_publish_count": 3,
                    "published_readback_article_count": 4,
                    "published_settle_event_count": 2,
                    "published_archive_count": 1,
                }
            },
            [{"batch_index": 1, "child_run_id": "child-1"}],
            {
                "publish_ready": True,
                "readback_ready": True,
                "settlement_ready": True,
                "archive_ready": False,
                "publish_applied": False,
                "readback_applied": False,
                "settlement_applied": False,
                "archive_applied": False,
                "commit_status": "planned",
                "health_state": "stable",
                "requested_side_effects": [],
            },
        ),
    )
    monkeypatch.setattr(
        control_plane_execution._execution_adapters,
        "check_readiness",
        lambda contract: captured.update(
            {
                "readiness_trace_db": contract["trace_db"],
                "readiness_run_id": contract["run_id"],
                "readiness_limit": contract["limit"],
            }
        )
        or {
            "status": "ok",
            "run_id": contract["run_id"],
            "stage_blocked_by": "none",
            "governance": {"controller_verdict": "continue_controlled_trial"},
        },
    )

    result = control_plane_execution.request_parent_side_effect_approval(
        runtime_config={"state": {"fact_db": "/tmp/fact.db"}},
        parent_run_id="parent-run-approval",
        requested_side_effects=["publish", "readback"],
    )

    assert captured["init"] == [("fact", "/tmp/fact.db"), ("trace", "/tmp/fact.db")]
    assert captured["readiness_trace_db"] == "/tmp/fact.db"
    assert captured["readiness_run_id"] == "parent-run-approval"
    assert captured["readiness_limit"] == 5
    assert result["status"] == "ok"
    assert result["lane"] == "parent_side_effects"
    assert result["parent_run_id"] == "parent-run-approval"
    assert result["requested_side_effects"] == ["publish", "readback"]
    assert result["request_id"]
    assert result["approval_request"]["contract_name"] == "control_plane_parent_side_effect_approval_request_v1"
    assert result["approval_request"]["request_id"] == result["request_id"]
    assert result["approval_verdict"]["contract_name"] == "control_plane_parent_side_effect_approval_verdict_v1"
    assert result["approval_verdict"]["verdict"] == "approved"
    assert result["approval_verdict"]["request_id"] == result["request_id"]
    assert result["execution_lease"]["contract_name"] == "control_plane_parent_side_effect_execution_lease_v1"
    assert result["execution_lease"]["lease_status"] == "active"
    assert result["execution_lease"]["parent_run_id"] == "parent-run-approval"
    assert [event["event_type"] for event in captured["audit_events"]] == [
        "approval_request",
        "approval_verdict",
        "execution_lease",
    ]


def test_request_parent_side_effect_approval_returns_structured_not_found(monkeypatch):
    monkeypatch.setattr(control_plane_execution, "init_fact_tables", lambda trace_db: None)
    monkeypatch.setattr(control_plane_execution, "init_trace_db", lambda trace_db: None)
    monkeypatch.setattr(
        control_plane_execution,
        "_hydrate_parent_execution_state",
        lambda *, trace_db, parent_run_id: (_ for _ in ()).throw(ValueError("parent run not found")),
    )

    result = control_plane_execution.request_parent_side_effect_approval(
        runtime_config={"state": {"fact_db": "/tmp/fact.db"}},
        parent_run_id="missing-parent-run",
        requested_side_effects=["publish"],
    )

    assert result["status"] == "not_found"
    assert result["reason"] == "parent_run_not_found"
    assert result["parent_run_id"] == "missing-parent-run"
    assert result["approval_request"]["contract_name"] == "control_plane_parent_side_effect_approval_request_v1"
    assert result["approval_verdict"]["contract_name"] == "control_plane_parent_side_effect_approval_verdict_v1"
    assert result["approval_verdict"]["verdict"] == "rejected"
    assert result["approval_verdict"]["reason_codes"] == ["parent_run_not_found"]
    assert result["execution_lease"]["contract_name"] == "control_plane_parent_side_effect_execution_lease_v1"
    assert result["execution_lease"]["lease_status"] == "not_issued"


def test_execute_approved_parent_side_effects_returns_structured_not_found(monkeypatch):
    monkeypatch.setattr(control_plane_execution, "init_fact_tables", lambda trace_db: None)
    monkeypatch.setattr(control_plane_execution, "init_trace_db", lambda trace_db: None)
    monkeypatch.setattr(
        control_plane_execution,
        "_ensure_materialized_write_lifecycle",
        lambda trace_db, lane, parent_run_id: None,
    )
    monkeypatch.setattr(
        control_plane_execution,
        "_hydrate_parent_execution_state",
        lambda *, trace_db, parent_run_id: (_ for _ in ()).throw(ValueError("parent run not found")),
    )

    result = control_plane_execution.execute_approved_parent_side_effects(
        runtime_config={"state": {"fact_db": "/tmp/fact.db"}},
        parent_run_id="missing-parent-run",
        approval_verdict={
            "request_id": "parent-missing-req",
            "verdict": "approved",
            "reviewed_by": "workflow-operator",
            "approved_side_effects": ["publish"],
        },
        execution_lease={"request_id": "parent-missing-req", "lease_status": "active"},
    )

    assert result["status"] == "blocked"
    assert result["reason"] == "parent_run_not_found"
    assert result["parent_run_id"] == "missing-parent-run"
    assert result["approval_verdict"]["verdict"] == "rejected"
    assert result["execution_lease"]["lease_status"] == "not_issued"


def test_execute_approved_parent_side_effects_routes_through_parent_dispatch(monkeypatch):
    captured = {}

    monkeypatch.setattr(control_plane_execution, "init_fact_tables", lambda trace_db: captured.setdefault("init", []).append(("fact", trace_db)))
    monkeypatch.setattr(control_plane_execution, "init_trace_db", lambda trace_db: captured.setdefault("init", []).append(("trace", trace_db)))
    monkeypatch.setattr(
        control_plane_execution,
        "record_control_plane_write_audit_event",
        lambda db_path, **kwargs: captured.setdefault("audit_events", []).append({"db_path": db_path, **kwargs}),
    )
    monkeypatch.setattr(
        control_plane_execution,
        "_validate_write_request_execution",
        lambda **kwargs: None,
    )
    monkeypatch.setattr(
        control_plane_execution,
        "_hydrate_parent_execution_state",
        lambda *, trace_db, parent_run_id: (
            {
                "summary": {
                    "publish_ready": True,
                    "readback_ready": True,
                    "settlement_ready": False,
                    "archive_ready": False,
                    "publish_applied": False,
                    "readback_applied": False,
                    "settlement_applied": False,
                    "archive_applied": False,
                    "commit_status": "planned",
                    "health_state": "stable",
                },
                "items": [],
                "published_articles": [],
                "published_archive_records": [],
            },
            [{"batch_index": 1, "child_run_id": "child-1"}],
            {
                "publish_ready": True,
                "readback_ready": True,
                "settlement_ready": False,
                "archive_ready": False,
                "publish_applied": False,
                "readback_applied": False,
                "settlement_applied": False,
                "archive_applied": False,
                "commit_status": "planned",
                "health_state": "stable",
                "requested_side_effects": [],
            },
        ),
    )
    monkeypatch.setattr(
        control_plane_execution._execution_adapters,
        "invoke_parent_dispatch",
        lambda contract: captured.update(contract)
        or {
            "publish_result": {"status": "applied", "delivery_mode": "telegram_only"},
            "readback_result": {"status": "applied", "delivery_mode": "published_events_only"},
            "settlement_result": None,
            "archive_result": None,
            "tool_calls": [
                {"tool": "parent_publish", "status": "applied"},
                {"tool": "parent_readback", "status": "applied"},
            ],
        },
    )

    result = control_plane_execution.execute_approved_parent_side_effects(
        runtime_config={"state": {"fact_db": "/tmp/fact.db"}},
        parent_run_id="parent-run-exec",
        approval_verdict={
            "request_id": "test-parent-side-effects-req",
            "parent_run_id": "parent-run-exec",
            "approved_side_effects": ["publish", "readback"],
        },
        execution_lease={
            "parent_run_id": "parent-run-exec",
            "approved_side_effects": ["publish", "readback"],
            "lease_status": "active",
        },
    )

    assert captured["init"] == [("fact", "/tmp/fact.db"), ("trace", "/tmp/fact.db")]
    assert captured["parent_run_id"] == "parent-run-exec"
    assert captured["approved_side_effects"] == ["publish", "readback"]
    assert captured["runtime_config"] == {"state": {"fact_db": "/tmp/fact.db"}}
    assert captured["require_explicit_approval"] is True
    assert sorted(captured["handlers"]) == ["archive", "publish", "readback", "readiness", "settlement"]
    assert result == {
        "status": "ok",
        "lane": "parent_side_effects",
        "parent_run_id": "parent-run-exec",
        "execution_mode": "bounded_write",
        "approved_scope": "approved_parent_side_effects_only",
        "approved_side_effects": ["publish", "readback"],
        "applied_side_effects": ["publish", "readback"],
        "blocked_side_effects": [],
        "commit_snapshot": {
            "publish_ready": True,
            "readback_ready": True,
            "settlement_ready": False,
            "archive_ready": False,
            "publish_applied": False,
            "readback_applied": False,
            "settlement_applied": False,
            "archive_applied": False,
            "commit_status": "planned",
            "health_state": "stable",
            "requested_side_effects": [],
        },
        "stage_results": {
            "publish": {"status": "applied", "delivery_mode": "telegram_only"},
            "readback": {"status": "applied", "delivery_mode": "published_events_only"},
            "settlement": None,
            "archive": None,
        },
        "tool_calls": [
            {"tool": "parent_publish", "status": "applied"},
            {"tool": "parent_readback", "status": "applied"},
        ],
        "execution_receipt": {
            "contract_name": "control_plane_write_execution_receipt_v1",
            "lane": "parent_side_effects",
            "parent_run_id": "parent-run-exec",
            "execution_tool": "execute_approved_parent_side_effects",
            "request_id": "test-parent-side-effects-req",
            "lease_id": "",
            "execution_id": result["execution_receipt"]["execution_id"],
            "execution_status": "applied",
            "applied_operations": ["publish", "readback"],
            "blocked_operations": [],
            "result_summary": {
                "tool_calls": [
                    {"tool": "parent_publish", "status": "applied"},
                    {"tool": "parent_readback", "status": "applied"},
                ],
                "stage_results": {
                    "publish": {"status": "applied", "delivery_mode": "telegram_only"},
                    "readback": {"status": "applied", "delivery_mode": "published_events_only"},
                    "settlement": None,
                    "archive": None,
                },
            },
            "shared_consumers": ["control_plane", "smoke_client", "external_client"],
        },
    }


def test_cancel_parent_write_request_records_cancellation_and_revokes_lease(monkeypatch):
    captured = {}
    monkeypatch.setattr(control_plane_execution, "init_fact_tables", lambda trace_db: captured.setdefault("init", []).append(trace_db))
    monkeypatch.setattr(
        control_plane_execution,
        "list_control_plane_write_lane_statuses",
        lambda trace_db, lane="", limit=100, parent_run_id="": [
            {
                "lane": "parent_side_effects",
                "parent_run_id": "parent-run-1",
                "request_id": "req-1",
                "lease_id": "lease-1",
                "request_status": "approved",
                "lease_status": "active",
                "execution_status": "pending",
            }
        ],
    )
    monkeypatch.setattr(
        control_plane_execution,
        "record_control_plane_write_audit_event",
        lambda db_path, **kwargs: captured.setdefault("events", []).append({"db_path": db_path, **kwargs}),
    )

    result = control_plane_execution.cancel_parent_write_request(
        runtime_config={"state": {"fact_db": "/tmp/fact.db"}},
        request_id="req-1",
        reason="operator_cancelled",
    )

    assert result == {
        "status": "ok",
        "request_id": "req-1",
        "lane": "parent_side_effects",
        "parent_run_id": "parent-run-1",
        "cancellation_status": "cancelled",
        "lease_status": "revoked",
        "reason": "operator_cancelled",
    }
    assert [event["event_type"] for event in captured["events"]] == [
        "approval_cancellation",
        "lease_transition",
    ]


def test_execute_approved_parent_kb_reconcile_routes_through_execution_adapter(monkeypatch):
    captured = {}

    monkeypatch.setattr(control_plane_execution, "init_fact_tables", lambda trace_db: captured.setdefault("init", []).append(("fact", trace_db)))
    monkeypatch.setattr(control_plane_execution, "init_trace_db", lambda trace_db: captured.setdefault("init", []).append(("trace", trace_db)))
    monkeypatch.setattr(control_plane_execution, "_ensure_materialized_write_lifecycle", lambda trace_db, lane, parent_run_id: captured.update({"lifecycle": (trace_db, lane, parent_run_id)}))
    monkeypatch.setattr(
        control_plane_execution,
        "record_control_plane_write_audit_event",
        lambda db_path, **kwargs: captured.setdefault("audit_events", []).append({"db_path": db_path, **kwargs}),
    )
    monkeypatch.setattr(
        control_plane_execution,
        "_record_lease_transition",
        lambda **kwargs: captured.setdefault("lease_transitions", []).append(kwargs),
    )
    monkeypatch.setattr(
        control_plane_execution,
        "_maybe_record_recovery_signal",
        lambda **kwargs: captured.setdefault("recovery_signals", []).append(kwargs),
    )
    monkeypatch.setattr(
        control_plane_execution,
        "_validate_write_request_execution",
        lambda **kwargs: None,
    )
    monkeypatch.setattr(
        control_plane_execution._execution_adapters,
        "invoke_parent_kb_reconcile",
        lambda contract: captured.update(contract)
        or {
            "status": "applied",
            "reason": "",
            "run_id": contract["parent_run_id"],
            "delivery_mode": "parent_staging_receipt",
            "commit_status": "full_commit_completed_parent_staging",
        },
    )

    result = control_plane_execution.execute_approved_parent_kb_reconcile(
        runtime_config={"state": {"fact_db": "/tmp/fact.db"}},
        parent_run_id="parent-kb-run-1",
        approval_verdict={"request_id": "test-parent-kb-req", "approved_operations": ["kb_reconcile"]},
        execution_lease={"lease_status": "active"},
    )

    assert captured["init"] == [("fact", "/tmp/fact.db"), ("trace", "/tmp/fact.db")]
    assert captured["lifecycle"] == ("/tmp/fact.db", "parent_kb_reconcile", "parent-kb-run-1")
    assert captured["trace_db"] == "/tmp/fact.db"
    assert captured["parent_run_id"] == "parent-kb-run-1"
    assert captured["runtime_config"] == {"state": {"fact_db": "/tmp/fact.db"}}
    assert [event["event_type"] for event in captured["audit_events"]] == ["approval_request", "approval_verdict", "execution_lease", "execution_receipt"]
    assert result["status"] == "ok"
    assert result["parent_run_id"] == "parent-kb-run-1"
    assert result["execution_receipt"]["execution_status"] == "applied"


def test_preview_parent_kb_reconcile_returns_rejected_bundle_for_missing_parent(monkeypatch):
    monkeypatch.setattr(
        control_plane_execution,
        "_build_parent_kb_reconcile_preview",
        lambda **kwargs: (
            {"status": "blocked", "reason": "parent_run_not_found"},
            ["parent_run_not_found"],
            {},
            {},
        ),
    )

    result = control_plane_execution.preview_parent_kb_reconcile(
        runtime_config={"state": {"fact_db": "/tmp/fact.db"}},
        parent_run_id="missing-parent-run",
    )

    assert result["status"] == "ok"
    assert result["parent_run_id"] == "missing-parent-run"
    assert result["preview"]["reason"] == "parent_run_not_found"
    assert result["approval_verdict"]["verdict"] == "rejected"
    assert result["approval_verdict"]["reason_codes"] == ["parent_run_not_found"]
    assert result["execution_lease"]["lease_status"] == "not_issued"


def test_execute_approved_parent_kb_reconcile_rejects_missing_request_id(monkeypatch):
    """execute_approved_parent_kb_reconcile 缺 request_id → status=invalid_input。
    回归点：之前 _record_control_plane_approval_bundle 在 request_id 验证前调用，
    空 request_id 可静默通过并写入审批痕迹。"""
    monkeypatch.setattr(control_plane_execution, "init_fact_tables", lambda trace_db: None)
    monkeypatch.setattr(control_plane_execution, "init_trace_db", lambda trace_db: None)
    monkeypatch.setattr(control_plane_execution, "_ensure_materialized_write_lifecycle", lambda trace_db, lane, parent_run_id: None)

    result = control_plane_execution.execute_approved_parent_kb_reconcile(
        runtime_config={"state": {"fact_db": "/tmp/fact.db"}},
        parent_run_id="parent-kb-run-1",
        approval_verdict={"approved_operations": ["kb_reconcile"]},
        execution_lease={"lease_status": "active"},
    )

    assert result["status"] == "invalid_input"
    assert result["reason"] == "request_id_required"


def test_execute_approved_taskforge_inbox_batch_apply_rejects_missing_request_id(monkeypatch):
    """execute_approved_taskforge_inbox_batch_apply 缺 request_id → status=invalid_input。
    回归点：与 parent_kb_reconcile 同模式——空 request_id 可绕过审批验证。"""
    monkeypatch.setattr(control_plane_execution, "init_fact_tables", lambda trace_db: None)
    monkeypatch.setattr(control_plane_execution, "init_trace_db", lambda trace_db: None)
    monkeypatch.setattr(control_plane_execution, "_ensure_materialized_write_lifecycle", lambda trace_db, lane, parent_run_id: None)

    result = control_plane_execution.execute_approved_taskforge_inbox_batch_apply(
        runtime_config={"state": {"fact_db": "/tmp/fact.db"}},
        parent_run_id="tf-inbox-run-1",
        approval_verdict={"approved_operations": ["apply_inbox_batch"]},
        execution_lease={"lease_status": "active"},
    )

    assert result["status"] == "invalid_input"
    assert result["reason"] == "request_id_required"


def test_validate_write_request_execution_blocks_missing_request_id(monkeypatch):
    """_validate_write_request_execution 缺 request_id → status=blocked。
    回归点：之前空 request_id 时返回 None（通过验证），execute lane 无从拦截。"""
    monkeypatch.setattr(control_plane_execution, "list_control_plane_write_lane_statuses", lambda **kwargs: [])

    validation_error = control_plane_execution._validate_write_request_execution(
        trace_db="/tmp/fact.db",
        lane="parent_side_effects",
        parent_run_id="parent-run-1",
        approval_verdict={},
        execution_lease={},
    )

    assert validation_error is not None
    assert validation_error["status"] == "blocked"
    assert validation_error["reason"] == "request_id_required"


def test_build_parent_kb_reconcile_preview_loads_receipt_via_adapter(monkeypatch):
    monkeypatch.setattr(
        control_plane_execution,
        "get_shadow_daily_commit_run_audit",
        lambda trace_db, run_id: {
            "archive_applied": True,
            "kb_reconciled": False,
            "commit_status": "archive_applied_shadow_kb_pending",
            "published_archive_count": 3,
        },
    )
    monkeypatch.setattr(
        control_plane_execution._execution_adapters,
        "load_parent_kb_receipt",
        lambda receipts_dir, parent_run_id: {
            "receipt_path": f"{receipts_dir}/{parent_run_id}.json",
            "run_id": parent_run_id,
            "imported": 2,
            "skipped": 1,
            "failed": 0,
        },
    )

    preview, reason_codes, observed_budget, requested_budget = control_plane_execution._build_parent_kb_reconcile_preview(
        trace_db="/tmp/fact.db",
        runtime_config={"daily_commit": {"parent_archive_receipts_dir": "/tmp/receipts"}},
        parent_run_id="parent-kb-run-2",
    )

    assert preview["receipt_summary"]["receipt_found"] is True
    assert preview["receipt_summary"]["delivered_count"] == 3
    assert reason_codes == []
    assert observed_budget == {
        "expected_archive_count": 3,
        "delivered_archive_count": 3,
        "failed_archive_count": 0,
    }
    assert requested_budget == {
        "requested_operation_count": 1,
        "requested_operations": ["kb_reconcile"],
    }


def test_control_plane_operator_actions_lists_pending_kb_reconciliations_via_adapter(monkeypatch):
    skills_dir = Path(__file__).resolve().parents[2] / "skills"
    monkeypatch.setattr(control_plane_execution._execution_adapters, "init_fact_tables", lambda trace_db: None)
    monkeypatch.setattr(
        control_plane_execution._execution_adapters,
        "ensure_materialized_write_lifecycle",
        lambda trace_db, lane="", parent_run_id="": None,
    )
    monkeypatch.setattr(
        control_plane_execution._execution_adapters,
        "list_control_plane_pending_approval_requests",
        lambda trace_db, limit=10: [],
    )
    monkeypatch.setattr(
        control_plane_execution._execution_adapters,
        "list_control_plane_active_execution_leases",
        lambda trace_db, limit=10: [],
    )
    monkeypatch.setattr(
        control_plane_execution._execution_adapters,
        "list_control_plane_recovery_required_requests",
        lambda trace_db, limit=10: [],
    )
    monkeypatch.setattr(
        control_plane_execution._execution_adapters,
        "list_pending_parent_kb_reconciliations",
        lambda trace_db, limit=10: [{"run_id": "parent-kb-run-3"}],
    )

    result = control_plane_execution.control_plane_operator_actions(
        runtime_config={"state": {"fact_db": "/tmp/fact.db"}, "paths": {"skills": str(skills_dir)}},
        limit=7,
    )

    assert result["summary"]["pending_kb_reconcile_count"] == 1
    assert result["pending_kb_reconciliations"] == [{"run_id": "parent-kb-run-3"}]
    assert "preview_parent_kb_reconcile" in result["recommended_tools"]
    assert result["staged_workflow_governance"] == {
        "status": "ok",
        "skill_name": "event-followup",
        "boundary_kind": "public_private_context_boundary",
        "operator_gate": "phase_summary_required",
        "handoff_required": True,
        "private_phase_reason": "公开信息确认后，才允许带着事件摘要进入私有历史/KB 检索",
        "phase_boundaries": [
            {
                "from_phase": "public_research",
                "to_phase": "private_synthesis",
                "approval_mode": "operator_summary",
                "required_summary_fields": [
                    "selected_event",
                    "why_it_matters",
                    "public_evidence",
                ],
            }
        ],
    }


def test_control_plane_guided_workflow_delegates_to_owner_module(monkeypatch):
    captured = {}

    monkeypatch.setattr(
        control_plane_execution,
        "_operator_workflow_owner",
        type(
            "Owner",
            (),
            {
                "control_plane_guided_workflow": staticmethod(
                    lambda **kwargs: captured.update(kwargs)
                    or {
                        "status": "ok",
                        "generated_at": "2026-04-11T21:20:00+08:00",
                        "summary": {"pending_approval_count": 0},
                        "workflow_steps": [],
                        "next_step": {"tool_name": "control_plane_operator_gate", "reason": "queue empty"},
                        "recommended_sequence": ["control_plane_operator_gate"],
                    }
                )
            },
        ),
        raising=False,
    )

    result = control_plane_execution.control_plane_guided_workflow(
        runtime_config={"state": {"fact_db": "/tmp/fact.db"}},
        limit=9,
    )

    assert result["status"] == "ok"
    assert captured == {
        "runtime_config": {"state": {"fact_db": "/tmp/fact.db"}},
        "limit": 9,
    }


# ── governance lane approval bundle contract tests ──


def _seed_world_intel_db(db_path: str) -> str:
    """Reuse the services test fixture to seed a governance-ready world db."""
    import sys
    svc_test_dir = Path(__file__).resolve().parent.parent.parent / "services" / "tests"
    if str(svc_test_dir) not in sys.path:
        sys.path.insert(0, str(svc_test_dir))
    from test_world_intelligence_governance_actions import _seed_governance_preview_fixture
    return _seed_governance_preview_fixture(db_path)


def test_preview_governance_returns_approval_bundle_with_request_id_and_no_write_audit(tmp_path):
    """preview 返回 approval bundle 且不写 control-plane audit。"""
    fact_db = str(tmp_path / "fact.db")
    world_db = str(tmp_path / "world.db")
    _seed_world_intel_db(world_db)
    control_plane_execution.init_fact_tables(fact_db)

    from solo_agent.core.fact_store import list_control_plane_write_audit_events
    audit_before = len(list_control_plane_write_audit_events(fact_db, limit=500))

    result = control_plane_execution.preview_world_intelligence_governance_actions(
        runtime_config={"state": {"fact_db": fact_db}},
        fact_db_path=world_db,
        actions=[
            {
                "action_type": "reclassify",
                "event_id": "wi-reclassify",
                "expected_event_version": 1,
                "new_category": "经济",
                "reason": "分类调整",
                "operator_note": "测试",
            }
        ],
        principal_id="workflow",
    )

    assert result["status"] == "ok"
    assert result["request_id"]
    assert "approval_request" in result
    assert result["approval_request"]["lane"] == "world_intelligence_governance"
    assert "approval_verdict" in result
    assert result["approval_verdict"]["verdict"] == "approved"
    assert "execution_lease" in result
    assert result["execution_lease"]["lease_status"] == "active"
    assert "preview" in result
    assert result["preview"]["status"] == "ok"

    # preview 不得写 control-plane audit
    audit_after = len(list_control_plane_write_audit_events(fact_db, limit=500))
    assert audit_after == audit_before


def test_execute_governance_via_control_plane_writes_lifecycle_and_keeps_service_receipt(tmp_path):
    """execute 记录 control-plane lifecycle 且保留服务层 receipt。"""
    fact_db = str(tmp_path / "fact.db")
    world_db = str(tmp_path / "world.db")
    _seed_world_intel_db(world_db)
    control_plane_execution.init_fact_tables(fact_db)

    preview = control_plane_execution.preview_world_intelligence_governance_actions(
        runtime_config={"state": {"fact_db": fact_db}},
        fact_db_path=world_db,
        actions=[
            {
                "action_type": "reclassify",
                "event_id": "wi-reclassify",
                "expected_event_version": 1,
                "new_category": "经济",
                "reason": "分类调整",
                "operator_note": "测试执行",
            }
        ],
        principal_id="workflow",
    )

    result = control_plane_execution.execute_approved_world_intelligence_governance_actions(
        runtime_config={"state": {"fact_db": fact_db}},
        fact_db_path=world_db,
        request_id=preview["request_id"],
        reviewed_by="workflow",
        reason="operator approved governance",
        actions=[
            {
                "action_type": "reclassify",
                "event_id": "wi-reclassify",
                "expected_event_version": 1,
                "new_category": "经济",
                "reason": "分类调整",
                "operator_note": "测试执行",
            }
        ],
        approval_verdict=preview["approval_verdict"],
        execution_lease=preview["execution_lease"],
        principal_id="workflow",
    )

    assert result["status"] == "ok"
    assert result["lane"] == "world_intelligence_governance"
    assert result["execution_mode"] == "bounded_write"
    assert result["execution_receipt"]
    assert result["execution_receipt"]["execution_status"] in ("applied", "partial")

    # 服务层 receipt 保留
    domain = result["domain_result"]
    assert domain["status"] in ("ok", "partial")
    assert domain["request_id"] == preview["request_id"]
    assert domain["receipt"]

    # control-plane write audit 中可见 lifecycle
    from solo_agent.core.fact_store import list_control_plane_write_audit_events
    audit_events = list_control_plane_write_audit_events(fact_db, lane="world_intelligence_governance", limit=500)
    event_types = {e["event_type"] for e in audit_events}
    assert "approval_request" in event_types
    assert "approval_verdict" in event_types
    assert "execution_lease" in event_types
    assert "execution_receipt" in event_types


def test_governance_preview_rejects_empty_actions(tmp_path):
    """preview 在空 actions 时返回 invalid_input。"""
    fact_db = str(tmp_path / "fact.db")
    control_plane_execution.init_fact_tables(fact_db)

    result = control_plane_execution.preview_world_intelligence_governance_actions(
        runtime_config={"state": {"fact_db": fact_db}},
        fact_db_path="/tmp/world.db",
        actions=[],
    )

    assert result["status"] == "invalid_input"
    assert result["reason"] == "actions_required"


def test_execute_governance_rejects_missing_approval_fields(tmp_path):
    """execute 在缺少必填字段时返回 invalid_input。"""
    fact_db = str(tmp_path / "fact.db")
    control_plane_execution.init_fact_tables(fact_db)

    result = control_plane_execution.execute_approved_world_intelligence_governance_actions(
        runtime_config={"state": {"fact_db": fact_db}},
        fact_db_path="/tmp/world.db",
        request_id="",
        reviewed_by="",
        reason="",
        actions=[],
        approval_verdict={},
        execution_lease={},
    )

    assert result["status"] == "invalid_input"
    assert result["reason"] in ("fact_db_path_required", "request_id_required")


def test_catalog_governance_lane_tool_access_aligned():
    """catalog 中 governance lane 的 tool_access 与 approval bundle 语义一致。"""
    from solo_agent.control_plane.catalog import (
        PREVIEW_WORLD_INTELLIGENCE_GOVERNANCE_ACTIONS_CONTRACT_NAME,
        EXECUTE_APPROVED_WORLD_INTELLIGENCE_GOVERNANCE_ACTIONS_CONTRACT_NAME,
        build_tool_catalog,
        build_shared_contract_payload,
    )

    catalog = build_tool_catalog()
    gov_preview = next(
        t for t in catalog["tools"]
        if t["name"] == "preview_world_intelligence_governance_actions"
    )
    assert gov_preview["tool_access"] == "approval_request"

    # verify the preview contract includes approval bundle fields
    preview_contract = build_shared_contract_payload(
        PREVIEW_WORLD_INTELLIGENCE_GOVERNANCE_ACTIONS_CONTRACT_NAME
    )
    assert "request_id" in preview_contract["required_fields"]
    assert "approval_request" in preview_contract["required_fields"]

    gov_execute = next(
        t for t in catalog["tools"]
        if t["name"] == "execute_approved_world_intelligence_governance_actions"
    )
    exec_contract = gov_execute.get("execution_contract", {})
    if isinstance(exec_contract, dict):
        assert exec_contract.get("contract_name") == EXECUTE_APPROVED_WORLD_INTELLIGENCE_GOVERNANCE_ACTIONS_CONTRACT_NAME
        assert exec_contract.get("operator_tool_access") == "approval_gated_write"
    else:
        assert exec_contract == EXECUTE_APPROVED_WORLD_INTELLIGENCE_GOVERNANCE_ACTIONS_CONTRACT_NAME


def test_governance_execute_idempotent_replay_on_second_attempt(tmp_path):
    """第二次 execute 同一 request_id 时返回 idempotent_replay，不重复执行。"""
    fact_db = str(tmp_path / "fact.db")
    world_db = str(tmp_path / "world.db")
    _seed_world_intel_db(world_db)
    control_plane_execution.init_fact_tables(fact_db)

    actions = [
        {
            "action_type": "reclassify",
            "event_id": "wi-reclassify",
            "expected_event_version": 1,
            "new_category": "经济",
            "reason": "分类调整",
            "operator_note": "测试执行",
        }
    ]

    preview = control_plane_execution.preview_world_intelligence_governance_actions(
        runtime_config={"state": {"fact_db": fact_db}},
        fact_db_path=world_db,
        actions=actions,
        principal_id="workflow",
    )

    # 第一次 execute → bounded_write
    result1 = control_plane_execution.execute_approved_world_intelligence_governance_actions(
        runtime_config={"state": {"fact_db": fact_db}},
        fact_db_path=world_db,
        request_id=preview["request_id"],
        reviewed_by="workflow",
        reason="operator approved governance",
        actions=actions,
        approval_verdict=preview["approval_verdict"],
        execution_lease=preview["execution_lease"],
        principal_id="workflow",
    )
    assert result1["status"] == "ok"
    assert result1["execution_mode"] == "bounded_write"
    assert result1["execution_receipt"]["execution_status"] in ("applied", "partial")

    # 第二次 execute（不同 session，同一 request_id）→ idempotent_replay
    result2 = control_plane_execution.execute_approved_world_intelligence_governance_actions(
        runtime_config={"state": {"fact_db": fact_db}},
        fact_db_path=world_db,
        request_id=preview["request_id"],
        reviewed_by="workflow",
        reason="replay attempt",
        actions=actions,
        approval_verdict=preview["approval_verdict"],
        execution_lease=preview["execution_lease"],
        principal_id="another-session",
        session_id="session-2",
    )
    assert result2["status"] == "ok"
    assert result2["execution_mode"] == "idempotent_replay"
    assert result2["request_id"] == preview["request_id"]
    assert result2["domain_result"]["status"] == "ok"
    assert result2["applied_operations"] == []
    assert result2["blocked_operations"] == []


def test_governance_replay_rejects_different_actions_with_same_request_id(tmp_path):
    """不同 actions 但复用同一 request_id 的 replay 被 request_fingerprint_mismatch 拒绝。"""
    fact_db = str(tmp_path / "fact.db")
    world_db = str(tmp_path / "world.db")
    _seed_world_intel_db(world_db)
    control_plane_execution.init_fact_tables(fact_db)

    actions_a = [
        {
            "action_type": "reclassify",
            "event_id": "wi-reclassify",
            "expected_event_version": 1,
            "new_category": "经济",
            "reason": "first execute",
            "operator_note": "正确版本",
        }
    ]

    preview = control_plane_execution.preview_world_intelligence_governance_actions(
        runtime_config={"state": {"fact_db": fact_db}},
        fact_db_path=world_db,
        actions=actions_a,
        principal_id="workflow",
    )

    # 第一次 execute（正常）
    result1 = control_plane_execution.execute_approved_world_intelligence_governance_actions(
        runtime_config={"state": {"fact_db": fact_db}},
        fact_db_path=world_db,
        request_id=preview["request_id"],
        reviewed_by="workflow",
        reason="operator approved",
        actions=actions_a,
        approval_verdict=preview["approval_verdict"],
        execution_lease=preview["execution_lease"],
        principal_id="workflow",
    )
    assert result1["status"] == "ok"
    assert result1["execution_mode"] == "bounded_write"

    # 第二次：不同 actions 但复用同一 request_id
    actions_b = [
        {
            "action_type": "reclassify",
            "event_id": "wi-reclassify",
            "expected_event_version": 2,  # 不同 version
            "new_category": "科技",        # 不同 category
            "reason": "hijack",           # 不同 reason
            "operator_note": "被篡改的版本",
        }
    ]

    result2 = control_plane_execution.execute_approved_world_intelligence_governance_actions(
        runtime_config={"state": {"fact_db": fact_db}},
        fact_db_path=world_db,
        request_id=preview["request_id"],
        reviewed_by="workflow",
        reason="replay with different payload",
        actions=actions_b,
        approval_verdict=preview["approval_verdict"],
        execution_lease=preview["execution_lease"],
        principal_id="workflow",
    )
    assert result2["status"] == "blocked"
    assert result2["reason"] == "request_fingerprint_mismatch"


def test_governance_execute_blocked_after_cancel(tmp_path):
    """cancel 后 execute 被 approval_request_cancelled 阻断。"""
    fact_db = str(tmp_path / "fact.db")
    world_db = str(tmp_path / "world.db")
    _seed_world_intel_db(world_db)
    control_plane_execution.init_fact_tables(fact_db)

    from solo_agent.core.fact_store import record_control_plane_write_audit_event

    request_id = "gov-cancel-test-req-1"
    # 种子：一个 pending 状态的情报治理 request（模拟 preview 后但未 execute）
    # parent_run_id 必须与 execute 函数内部通过 execution_lease 推导出的值一致
    record_control_plane_write_audit_event(
        fact_db,
        lane="world_intelligence_governance",
        parent_run_id=request_id,
        event_type="approval_request",
        request_id=request_id,
        record_status="requested",
        payload={
            "request_id": request_id,
            "lane": "world_intelligence_governance",
            "requested_operations": ["apply_governance_actions"],
            "operator_context": {"principal_id": "workflow"},
        },
    )
    record_control_plane_write_audit_event(
        fact_db,
        lane="world_intelligence_governance",
        parent_run_id=request_id,
        event_type="approval_verdict",
        request_id=request_id,
        record_status="approved",
        payload={
            "request_id": request_id,
            "lane": "world_intelligence_governance",
            "verdict": "approved",
            "approved_operations": ["apply_governance_actions"],
            "operator_context": {"principal_id": "workflow"},
        },
    )
    record_control_plane_write_audit_event(
        fact_db,
        lane="world_intelligence_governance",
        parent_run_id=request_id,
        event_type="execution_lease",
        request_id=request_id,
        lease_id="lease-cancel-test",
        record_status="active",
        payload={
            "request_id": request_id,
            "lane": "world_intelligence_governance",
            "lease_id": "lease-cancel-test",
            "lease_status": "active",
            "operator_context": {"principal_id": "workflow"},
        },
    )

    # Cancel
    cancel_result = control_plane_execution.cancel_parent_write_request(
        runtime_config={"state": {"fact_db": fact_db}},
        request_id=request_id,
        lane="world_intelligence_governance",
        reason="operator_cancelled",
    )
    assert cancel_result["status"] == "ok"

    # 尝试 execute → 被阻断
    execute_result = control_plane_execution.execute_approved_world_intelligence_governance_actions(
        runtime_config={"state": {"fact_db": fact_db}},
        fact_db_path=world_db,
        request_id=request_id,
        reviewed_by="workflow",
        reason="should be blocked",
        actions=[{"action_type": "reclassify", "event_id": "wi-reclassify", "expected_event_version": 1, "new_category": "test", "reason": "test", "operator_note": "test"}],
        approval_verdict={"request_id": request_id, "verdict": "approved", "approved_operations": ["apply_governance_actions"]},
        execution_lease={"request_id": request_id, "lease_id": "lease-cancel-test", "lease_status": "active"},
        principal_id="workflow",
    )
    assert execute_result["status"] == "blocked"
    assert execute_result["reason"] == "approval_request_cancelled"


# ── 回归测试：governance execute request_id 合同一致性 ──


def test_governance_execute_top_level_request_id_fills_nested_missing_request_id(monkeypatch):
    """顶层 request_id + approval_verdict/execution_lease 非空但缺 request_id
    且 verdict=approved、lease_status=active → 不应返回 request_id_required。"""
    captured = {}

    monkeypatch.setattr(control_plane_execution, "init_fact_tables", lambda trace_db: captured.setdefault("init", []).append(("fact", trace_db)))
    monkeypatch.setattr(control_plane_execution, "init_trace_db", lambda trace_db: captured.setdefault("init", []).append(("trace", trace_db)))
    monkeypatch.setattr(control_plane_execution, "_ensure_materialized_write_lifecycle", lambda trace_db, lane, parent_run_id: captured.update({"lifecycle": (trace_db, lane, parent_run_id)}))
    monkeypatch.setattr(
        control_plane_execution,
        "list_control_plane_write_lane_statuses",
        lambda trace_db, lane="", limit=100, parent_run_id="": [],
    )
    monkeypatch.setattr(
        control_plane_execution,
        "record_control_plane_write_audit_event",
        lambda db_path, **kwargs: captured.setdefault("audit_events", []).append({"db_path": db_path, **kwargs}),
    )
    monkeypatch.setattr(
        control_plane_execution,
        "_record_lease_transition",
        lambda **kwargs: captured.setdefault("lease_transitions", []).append(kwargs),
    )
    monkeypatch.setattr(
        control_plane_execution,
        "_maybe_record_recovery_signal",
        lambda **kwargs: captured.setdefault("recovery_signals", []).append(kwargs),
    )
    monkeypatch.setattr(
        control_plane_execution,
        "_validate_write_request_execution",
        lambda **kwargs: None,
    )
    monkeypatch.setattr(
        control_plane_execution,
        "_services_execute_governance",
        lambda db_path, request_id, reviewed_by, reason, actions: {
            "status": "ok",
            "request_id": request_id,
            "receipt": {"receipt_id": "receipt-test", "action_count": len(actions)},
        },
    )

    result = control_plane_execution.execute_approved_world_intelligence_governance_actions(
        runtime_config={"state": {"fact_db": "/tmp/fact.db"}},
        fact_db_path="/tmp/world.db",
        request_id="top-level-request-id",
        reviewed_by="workflow",
        reason="operator approved governance",
        actions=[{"action_type": "reclassify", "event_id": "wi-reclassify", "expected_event_version": 1, "new_category": "经济", "reason": "分类调整", "operator_note": "测试"}],
        approval_verdict={
            "verdict": "approved",
            "approved_operations": ["apply_governance_actions"],
            # 故意不传 request_id — 顶层会回填
        },
        execution_lease={
            "lease_status": "active",
            "lease_id": "lease-test",
            # 故意不传 request_id — 顶层会回填
        },
        principal_id="workflow",
    )

    assert result["status"] == "ok"
    assert result["execution_mode"] == "bounded_write"
    assert result["request_id"] == "top-level-request-id"

    # 验证 audit 事件中的 request_id 已回填
    audit_event_types = [e["event_type"] for e in captured["audit_events"]]
    assert "approval_request" in audit_event_types
    assert "execution_receipt" in audit_event_types

    # 验证 _validate_write_request_execution 被调用且通过（monkeypatch 返回 None）
    # 这里不直接调用 _validate_write_request_execution，通过 monkeypatch 确认执行流程畅通


def test_governance_execute_propagates_domain_partial_without_applied_operations(tmp_path, monkeypatch):
    fact_db = str(tmp_path / "fact.db")
    control_plane_execution.init_fact_tables(fact_db)

    monkeypatch.setattr(
        control_plane_execution,
        "_validate_write_request_execution",
        lambda **kwargs: None,
    )
    monkeypatch.setattr(
        control_plane_execution,
        "_services_execute_governance",
        lambda db_path, request_id, reviewed_by, reason, actions: {
            "status": "partial",
            "request_id": request_id,
            "summary": {
                "action_count": 1,
                "success_count": 0,
                "failed_count": 1,
                "version_conflict_count": 1,
                "retryable_conflict_count": 1,
            },
            "action_results": [
                {
                    "index": 0,
                    "action_type": "merge",
                    "status": "failed",
                    "reason": "target_event_version_mismatch",
                    "retry_action": {
                        "action_type": "merge",
                        "source_event_id": "wi-source",
                        "target_event_id": "wi-target",
                        "expected_event_version": 1,
                        "expected_target_version": 3,
                    },
                    "retry_recommendation": "refresh_versions_and_repreview_before_execute",
                }
            ],
            "receipt": {"receipt_id": "receipt-partial"},
        },
    )

    result = control_plane_execution.execute_approved_world_intelligence_governance_actions(
        runtime_config={"state": {"fact_db": fact_db}},
        fact_db_path="/tmp/world.db",
        request_id="wi-gov-partial-001",
        reviewed_by="workflow",
        reason="operator approved governance",
        actions=[
            {
                "action_type": "merge",
                "source_event_id": "wi-source",
                "target_event_id": "wi-target",
                "expected_event_version": 1,
                "expected_target_version": 1,
                "reason": "重复事件",
                "operator_note": "stale target version",
            }
        ],
        approval_verdict={
            "verdict": "approved",
            "approved_operations": ["apply_governance_actions"],
        },
        execution_lease={
            "lease_status": "active",
            "lease_id": "lease-partial",
        },
        principal_id="workflow",
    )

    assert result["status"] == "partial"
    assert result["domain_result"]["status"] == "partial"
    assert result["applied_operations"] == []
    assert result["blocked_operations"] == ["apply_governance_actions"]
    assert result["retryable_conflict_count"] == 1
    assert result["retry_actions"][0]["retry_action"]["expected_target_version"] == 3
    assert result["execution_receipt"]["execution_status"] == "partial"
    assert result["execution_receipt"]["applied_operations"] == []
    assert result["execution_receipt"]["blocked_operations"] == ["apply_governance_actions"]
    assert result["execution_receipt"]["result_summary"]["domain_status"] == "partial"
    assert result["execution_receipt"]["result_summary"]["success_count"] == 0
    assert result["execution_receipt"]["result_summary"]["version_conflict_count"] == 1


def test_governance_execute_rejects_empty_approval_verdict(monkeypatch):
    """顶层 request_id 有效，但 approval_verdict 为空 → 应返回 approval_verdict_not_approved
    而不是 request_id_required。"""
    monkeypatch.setattr(control_plane_execution, "init_fact_tables", lambda trace_db: None)
    monkeypatch.setattr(control_plane_execution, "init_trace_db", lambda trace_db: None)

    result = control_plane_execution.execute_approved_world_intelligence_governance_actions(
        runtime_config={"state": {"fact_db": "/tmp/fact.db"}},
        fact_db_path="/tmp/world.db",
        request_id="valid-request-id",
        reviewed_by="workflow",
        reason="test",
        actions=[{"action_type": "reclassify", "event_id": "wi-test", "expected_event_version": 1, "new_category": "test", "reason": "test", "operator_note": "test"}],
        approval_verdict={},
        execution_lease={"lease_status": "active", "lease_id": "lease-test"},
        principal_id="workflow",
    )

    assert result["status"] == "blocked"
    assert result["reason"] == "approval_verdict_not_approved"


def test_governance_execute_rejects_empty_execution_lease(monkeypatch):
    """顶层 request_id 有效，但 execution_lease 为空 → 应返回 execution_lease_not_active
    而不是 request_id_required。"""
    monkeypatch.setattr(control_plane_execution, "init_fact_tables", lambda trace_db: None)
    monkeypatch.setattr(control_plane_execution, "init_trace_db", lambda trace_db: None)

    result = control_plane_execution.execute_approved_world_intelligence_governance_actions(
        runtime_config={"state": {"fact_db": "/tmp/fact.db"}},
        fact_db_path="/tmp/world.db",
        request_id="valid-request-id",
        reviewed_by="workflow",
        reason="test",
        actions=[{"action_type": "reclassify", "event_id": "wi-test", "expected_event_version": 1, "new_category": "test", "reason": "test", "operator_note": "test"}],
        approval_verdict={"verdict": "approved", "approved_operations": ["apply_governance_actions"]},
        execution_lease={},
        principal_id="workflow",
    )

    assert result["status"] == "blocked"
    assert result["reason"] == "execution_lease_not_active"


def test_governance_execute_rejects_wrong_verdict(monkeypatch):
    """verdict 不是 approved → 应返回 approval_verdict_not_approved。"""
    monkeypatch.setattr(control_plane_execution, "init_fact_tables", lambda trace_db: None)
    monkeypatch.setattr(control_plane_execution, "init_trace_db", lambda trace_db: None)

    result = control_plane_execution.execute_approved_world_intelligence_governance_actions(
        runtime_config={"state": {"fact_db": "/tmp/fact.db"}},
        fact_db_path="/tmp/world.db",
        request_id="valid-request-id",
        reviewed_by="workflow",
        reason="test",
        actions=[{"action_type": "reclassify", "event_id": "wi-test", "expected_event_version": 1, "new_category": "test", "reason": "test", "operator_note": "test"}],
        approval_verdict={"verdict": "rejected"},
        execution_lease={"lease_status": "active", "lease_id": "lease-test"},
        principal_id="workflow",
    )

    assert result["status"] == "blocked"
    assert result["reason"] == "approval_verdict_not_approved"


def test_governance_execute_rejects_expired_lease(monkeypatch):
    """lease_status 不是 active → 应返回 execution_lease_not_active。"""
    monkeypatch.setattr(control_plane_execution, "init_fact_tables", lambda trace_db: None)
    monkeypatch.setattr(control_plane_execution, "init_trace_db", lambda trace_db: None)

    result = control_plane_execution.execute_approved_world_intelligence_governance_actions(
        runtime_config={"state": {"fact_db": "/tmp/fact.db"}},
        fact_db_path="/tmp/world.db",
        request_id="valid-request-id",
        reviewed_by="workflow",
        reason="test",
        actions=[{"action_type": "reclassify", "event_id": "wi-test", "expected_event_version": 1, "new_category": "test", "reason": "test", "operator_note": "test"}],
        approval_verdict={"verdict": "approved", "approved_operations": ["apply_governance_actions"]},
        execution_lease={"lease_status": "expired", "lease_id": "lease-test"},
        principal_id="workflow",
    )

    assert result["status"] == "blocked"
    assert result["reason"] == "execution_lease_not_active"


def test_governance_execute_rejects_approved_verdict_without_governance_operation(monkeypatch):
    """verdict=approved 但 approved_operations 不含 apply_governance_actions → 应返回 approved_operations_required。"""
    monkeypatch.setattr(control_plane_execution, "init_fact_tables", lambda trace_db: None)
    monkeypatch.setattr(control_plane_execution, "init_trace_db", lambda trace_db: None)

    result = control_plane_execution.execute_approved_world_intelligence_governance_actions(
        runtime_config={"state": {"fact_db": "/tmp/fact.db"}},
        fact_db_path="/tmp/world.db",
        request_id="valid-request-id",
        reviewed_by="workflow",
        reason="test",
        actions=[{"action_type": "reclassify", "event_id": "wi-test", "expected_event_version": 1, "new_category": "test", "reason": "test", "operator_note": "test"}],
        approval_verdict={"verdict": "approved", "approved_operations": []},
        execution_lease={"lease_status": "active", "lease_id": "lease-test"},
        principal_id="workflow",
    )

    assert result["status"] == "blocked"
    assert result["reason"] == "approved_operations_required"


def test_governance_execute_missing_nested_request_id_then_replay_idempotent(tmp_path):
    """缺少 nested request_id / content_fingerprint 的首次执行成功后，
    第二次同 request_id replay 应返回 idempotent_replay，不应因 fingerprint 缺失被误杀。"""
    fact_db = str(tmp_path / "fact.db")
    world_db = str(tmp_path / "world.db")
    _seed_world_intel_db(world_db)
    control_plane_execution.init_fact_tables(fact_db)

    actions = [
        {
            "action_type": "reclassify",
            "event_id": "wi-reclassify",
            "expected_event_version": 1,
            "new_category": "经济",
            "reason": "分类调整",
            "operator_note": "测试回填后 replay",
        }
    ]

    # 第一次 execute：只有顶层 request_id，approval_verdict/execution_lease 缺 nested request_id 和 content_fingerprint
    result1 = control_plane_execution.execute_approved_world_intelligence_governance_actions(
        runtime_config={"state": {"fact_db": fact_db}},
        fact_db_path=world_db,
        request_id="wi-gov-backfill-replay-001",
        reviewed_by="workflow",
        reason="operator approved governance",
        actions=actions,
        approval_verdict={
            "verdict": "approved",
            "approved_operations": ["apply_governance_actions"],
            # 故意不传 request_id 和 content_fingerprint
        },
        execution_lease={
            "lease_status": "active",
            "lease_id": "lease-gov-backfill",
            # 故意不传 request_id
        },
        principal_id="workflow",
    )
    assert result1["status"] == "ok"
    assert result1["execution_mode"] == "bounded_write"
    assert result1["request_id"] == "wi-gov-backfill-replay-001"

    # 第二次 execute（不同 session，同一 request_id）→ 应返回 idempotent_replay
    result2 = control_plane_execution.execute_approved_world_intelligence_governance_actions(
        runtime_config={"state": {"fact_db": fact_db}},
        fact_db_path=world_db,
        request_id="wi-gov-backfill-replay-001",
        reviewed_by="workflow",
        reason="replay attempt",
        actions=actions,
        approval_verdict={
            "verdict": "approved",
            "approved_operations": ["apply_governance_actions"],
            # replay 时同样不传
        },
        execution_lease={
            "lease_status": "active",
            "lease_id": "lease-gov-backfill",
        },
        principal_id="another-session",
        session_id="session-replay",
    )
    assert result2["status"] == "ok"
    assert result2["execution_mode"] == "idempotent_replay"
    assert result2["request_id"] == "wi-gov-backfill-replay-001"
    assert result2["domain_result"]["status"] == "ok"
    assert result2["applied_operations"] == []
    assert result2["blocked_operations"] == []


def test_governance_execute_blocked_by_revoked_lease_pending_execution(tmp_path):
    """lease_transition 已 revoked、execution_status=pending 时，
    execute 必须 blocked / execution_lease_revoked，不得执行 domain action。"""
    fact_db = str(tmp_path / "fact.db")
    world_db = str(tmp_path / "world.db")
    _seed_world_intel_db(world_db)
    control_plane_execution.init_fact_tables(fact_db)

    from solo_agent.core.fact_store import record_control_plane_write_audit_event

    request_id = "gov-revoked-lease-001"
    record_control_plane_write_audit_event(
        fact_db, lane="world_intelligence_governance",
        parent_run_id=request_id, event_type="approval_request",
        request_id=request_id, record_status="requested",
        payload={"request_id": request_id, "lane": "world_intelligence_governance",
                 "requested_operations": ["apply_governance_actions"],
                 "operator_context": {"principal_id": "workflow"}},
    )
    record_control_plane_write_audit_event(
        fact_db, lane="world_intelligence_governance",
        parent_run_id=request_id, event_type="approval_verdict",
        request_id=request_id, record_status="approved",
        payload={"request_id": request_id, "lane": "world_intelligence_governance",
                 "verdict": "approved", "approved_operations": ["apply_governance_actions"],
                 "operator_context": {"principal_id": "workflow"}},
    )
    record_control_plane_write_audit_event(
        fact_db, lane="world_intelligence_governance",
        parent_run_id=request_id, event_type="execution_lease",
        request_id=request_id, lease_id="lease-revoked-test", record_status="active",
        payload={"request_id": request_id, "lane": "world_intelligence_governance",
                 "lease_id": "lease-revoked-test", "lease_status": "active",
                 "operator_context": {"principal_id": "workflow"}},
    )
    record_control_plane_write_audit_event(
        fact_db, lane="world_intelligence_governance",
        parent_run_id=request_id, event_type="lease_transition",
        request_id=request_id, lease_id="lease-revoked-test", record_status="revoked",
        payload={"request_id": request_id, "lease_id": "lease-revoked-test",
                 "next_status": "revoked", "reason": "request_cancelled",
                 "operator_context": {"principal_id": "workflow"}},
    )

    exec_result = control_plane_execution.execute_approved_world_intelligence_governance_actions(
        runtime_config={"state": {"fact_db": fact_db}},
        fact_db_path=world_db,
        request_id=request_id,
        reviewed_by="workflow",
        reason="should be blocked by revoked lease",
        actions=[{"action_type": "reclassify", "event_id": "wi-reclassify",
                   "expected_event_version": 1, "new_category": "test",
                   "reason": "test", "operator_note": "test"}],
        approval_verdict={"request_id": request_id, "verdict": "approved",
                          "approved_operations": ["apply_governance_actions"]},
        execution_lease={"request_id": request_id, "lease_id": "lease-revoked-test",
                         "lease_status": "active"},
        principal_id="workflow",
    )
    assert exec_result["status"] == "blocked"
    assert exec_result["reason"] == "execution_lease_revoked"

    from solo_agent.core.fact_store import list_control_plane_write_audit_events
    audit_events = list_control_plane_write_audit_events(fact_db, lane="world_intelligence_governance", limit=100)
    event_types = [e["event_type"] for e in audit_events]
    assert "execution_receipt" not in event_types
    assert event_types.count("approval_request") == 1
    assert event_types.count("approval_verdict") == 1
    assert event_types.count("execution_lease") == 1
    assert event_types.count("lease_transition") == 1


def test_governance_execute_blocked_by_consumed_lease_pending_execution(tmp_path):
    """lease 已 consumed、execution_status=pending 时，
    execute 必须 blocked / execution_lease_consumed，不得执行 domain action。"""
    fact_db = str(tmp_path / "fact.db")
    world_db = str(tmp_path / "world.db")
    _seed_world_intel_db(world_db)
    control_plane_execution.init_fact_tables(fact_db)

    from solo_agent.core.fact_store import record_control_plane_write_audit_event

    request_id = "gov-consumed-lease-001"
    record_control_plane_write_audit_event(
        fact_db, lane="world_intelligence_governance",
        parent_run_id=request_id, event_type="approval_request",
        request_id=request_id, record_status="requested",
        payload={"request_id": request_id, "lane": "world_intelligence_governance",
                 "requested_operations": ["apply_governance_actions"],
                 "operator_context": {"principal_id": "workflow"}},
    )
    record_control_plane_write_audit_event(
        fact_db, lane="world_intelligence_governance",
        parent_run_id=request_id, event_type="approval_verdict",
        request_id=request_id, record_status="approved",
        payload={"request_id": request_id, "lane": "world_intelligence_governance",
                 "verdict": "approved", "approved_operations": ["apply_governance_actions"],
                 "operator_context": {"principal_id": "workflow"}},
    )
    record_control_plane_write_audit_event(
        fact_db, lane="world_intelligence_governance",
        parent_run_id=request_id, event_type="execution_lease",
        request_id=request_id, lease_id="lease-consumed-test", record_status="active",
        payload={"request_id": request_id, "lane": "world_intelligence_governance",
                 "lease_id": "lease-consumed-test", "lease_status": "active",
                 "operator_context": {"principal_id": "workflow"}},
    )
    record_control_plane_write_audit_event(
        fact_db, lane="world_intelligence_governance",
        parent_run_id=request_id, event_type="lease_transition",
        request_id=request_id, lease_id="lease-consumed-test", record_status="consumed",
        payload={"request_id": request_id, "lease_id": "lease-consumed-test",
                 "next_status": "consumed", "reason": "execution_receipt_recorded",
                 "operator_context": {"principal_id": "workflow"}},
    )

    exec_result = control_plane_execution.execute_approved_world_intelligence_governance_actions(
        runtime_config={"state": {"fact_db": fact_db}},
        fact_db_path=world_db,
        request_id=request_id,
        reviewed_by="workflow",
        reason="should be blocked by consumed lease",
        actions=[{"action_type": "reclassify", "event_id": "wi-reclassify",
                   "expected_event_version": 1, "new_category": "test",
                   "reason": "test", "operator_note": "test"}],
        approval_verdict={"request_id": request_id, "verdict": "approved",
                          "approved_operations": ["apply_governance_actions"]},
        execution_lease={"request_id": request_id, "lease_id": "lease-consumed-test",
                         "lease_status": "active"},
        principal_id="workflow",
    )
    assert exec_result["status"] == "blocked"
    assert exec_result["reason"] == "execution_lease_consumed"

    from solo_agent.core.fact_store import list_control_plane_write_audit_events
    audit_events = list_control_plane_write_audit_events(fact_db, lane="world_intelligence_governance", limit=100)
    event_types = [e["event_type"] for e in audit_events]
    assert "execution_receipt" not in event_types
    assert event_types.count("approval_request") == 1
    assert event_types.count("approval_verdict") == 1
    assert event_types.count("execution_lease") == 1
    assert event_types.count("lease_transition") == 1


def test_governance_execute_rejects_request_id_mismatch_and_no_ledger_pollution(tmp_path):
    """preview 得到 request_id=A，execute 传顶层 request_id=B 加 A 的 approval_verdict/execution_lease
    → 返回 request_id_mismatch，且不写入任何新 ledger 事件。"""
    fact_db = str(tmp_path / "fact.db")
    world_db = str(tmp_path / "world.db")
    _seed_world_intel_db(world_db)
    control_plane_execution.init_fact_tables(fact_db)

    preview = control_plane_execution.preview_world_intelligence_governance_actions(
        runtime_config={"state": {"fact_db": fact_db}},
        fact_db_path=world_db,
        actions=[
            {
                "action_type": "reclassify",
                "event_id": "wi-reclassify",
                "expected_event_version": 1,
                "new_category": "经济",
                "reason": "分类调整",
                "operator_note": "mismatch test",
            }
        ],
        principal_id="workflow",
    )
    preview_request_id = preview["request_id"]
    assert preview_request_id

    from solo_agent.core.fact_store import list_control_plane_write_audit_events
    audit_before = len(list_control_plane_write_audit_events(fact_db, lane="world_intelligence_governance", limit=500))

    result = control_plane_execution.execute_approved_world_intelligence_governance_actions(
        runtime_config={"state": {"fact_db": fact_db}},
        fact_db_path=world_db,
        request_id="mismatched-top-level-id",
        reviewed_by="workflow",
        reason="operator approved governance",
        actions=[
            {
                "action_type": "reclassify",
                "event_id": "wi-reclassify",
                "expected_event_version": 1,
                "new_category": "经济",
                "reason": "分类调整",
                "operator_note": "mismatch test",
            }
        ],
        approval_verdict=preview["approval_verdict"],
        execution_lease=preview["execution_lease"],
        principal_id="workflow",
    )

    assert result["status"] == "blocked"
    assert result["reason"] == "request_id_mismatch"
    assert result["request_id"] == "mismatched-top-level-id"

    audit_after = len(list_control_plane_write_audit_events(fact_db, lane="world_intelligence_governance", limit=500))
    assert audit_after == audit_before, (
        f"ledger should not be polluted by request_id_mismatch; "
        f"before={audit_before} after={audit_after}"
    )
