import solo_agent.control_plane.operator_workflow_owner as owner_module


def test_inspect_parent_approval_ledger_uses_execution_adapter_seam(monkeypatch):
    captured: dict = {}

    monkeypatch.setattr(
        owner_module,
        "_execution_adapters",
        type(
            "Adapters",
            (),
            {
                "require_fact_db": staticmethod(
                    lambda runtime_config: captured.update(runtime_config=runtime_config) or "/tmp/fact.db"
                ),
                "list_control_plane_write_audit_events": staticmethod(
                    lambda trace_db, **kwargs: captured.update(audit_call=(trace_db, kwargs))
                    or [{"event_type": "approval_request", "request_id": "req-1"}]
                ),
                "list_control_plane_write_lane_statuses": staticmethod(
                    lambda trace_db, **kwargs: captured.update(status_call=(trace_db, kwargs))
                    or [{"request_id": "req-1", "request_status": "requested"}]
                ),
            },
        ),
        raising=False,
    )

    result = owner_module.inspect_parent_approval_ledger(
        runtime_config={"state": {"fact_db": "/tmp/runtime.db"}},
        lane="parent_side_effects",
        parent_run_id="parent-run-1",
        limit=7,
    )

    assert result == {
        "status": "ok",
        "lane": "parent_side_effects",
        "parent_run_id": "parent-run-1",
        "count": 1,
        "items": [{"event_type": "approval_request", "request_id": "req-1"}],
        "request_statuses": [{"request_id": "req-1", "request_status": "requested"}],
    }
    assert captured == {
        "runtime_config": {"state": {"fact_db": "/tmp/runtime.db"}},
        "audit_call": (
            "/tmp/fact.db",
            {
                "lane": "parent_side_effects",
                "parent_run_id": "parent-run-1",
                "limit": 7,
                "event_types": [
                    "approval_request",
                    "approval_verdict",
                    "approval_cancellation",
                    "execution_lease",
                    "lease_transition",
                    "recovery_action",
                ],
            },
        ),
        "status_call": (
            "/tmp/fact.db",
            {"lane": "parent_side_effects", "parent_run_id": "parent-run-1", "limit": 7},
        ),
    }
