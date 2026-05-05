from solo_agent.control_plane.actuation_status_bundle import build_actuation_status_bundle
from solo_agent.control_plane.execution import execute_actuation_adapter


def test_execute_actuation_adapter_runs_local_probe_and_records_receipt(tmp_path):
    runtime_config = {"state": {"fact_db": str(tmp_path / "fact.db")}}

    result = execute_actuation_adapter(
        runtime_config=runtime_config,
        adapter_name="local_cli_probe",
        operation="emit_probe_marker",
        approval_token={"approved": True, "reason": "test"},
    )

    assert result["status"] == "ok"
    assert result["adapter_name"] == "local_cli_probe"
    assert result["operation"] == "emit_probe_marker"
    assert result["execution_receipt"]["execution_status"] == "applied"

    status_bundle = build_actuation_status_bundle(runtime_config=runtime_config)
    assert status_bundle["summary"]["recent_receipt_count"] == 1


def test_execute_actuation_adapter_rejects_unknown_operation(tmp_path):
    result = execute_actuation_adapter(
        runtime_config={"state": {"fact_db": str(tmp_path / "fact.db")}},
        adapter_name="local_cli_probe",
        operation="dangerous_shell",
        approval_token={"approved": True, "reason": "test"},
    )

    assert result["status"] == "invalid_input"
    assert result["reason"] == "operation_not_allowed"
    assert result["recovery"]["recovery_status"] == "recovery_not_needed"
