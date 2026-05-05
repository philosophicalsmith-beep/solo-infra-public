"""API surface freeze tests for Spine and Heart."""

from __future__ import annotations

import services.heart as heart
import services.spine as spine
from services.heart import gate, gate_contract, heartbeat, notify, schedule_registry
from services.heart.facade import HeartFacade
from services.spine import (
    approval_protocol,
    control_plane_contract,
    governance_gate,
    quota_registry,
    schema_lifecycle,
)


def test_spine_public_api_surface_is_exported():
    expected_exports = {
        "ApprovalProtocol": approval_protocol,
        "SpineContract": control_plane_contract,
        "approval_protocol": approval_protocol,
        "control_plane_contract": control_plane_contract,
        "governance_gate": governance_gate,
        "quota_registry": quota_registry,
        "schema_lifecycle": schema_lifecycle,
    }

    assert "[V4.5 API-STABLE]" in (spine.__doc__ or "")
    assert set(spine.__all__) == set(expected_exports)
    for export_name, expected in expected_exports.items():
        assert getattr(spine, export_name) is expected


def test_heart_public_api_surface_is_exported():
    expected_exports = {
        "HeartContract": gate_contract,
        "HeartFacade": HeartFacade,
        "gate": gate,
        "gate_contract": gate_contract,
        "heartbeat": heartbeat,
        "notify": notify,
        "schedule_registry": schedule_registry,
    }

    assert "[V4.5 API-STABLE]" in (heart.__doc__ or "")
    assert set(heart.__all__) == set(expected_exports)
    for export_name, expected in expected_exports.items():
        assert getattr(heart, export_name) is expected


def test_heart_module_all_lists_only_public_symbols():
    assert gate.__all__ == [
        "OPERATOR_GATE_REPORT_CONTRACT_NAME",
        "execute_operator_gate",
    ]
    assert heartbeat.__all__ == ["check_heartbeat"]
    assert notify.__all__ == ["notify_operator_if_alert"]
    assert "build_wake_payload" in gate_contract.__all__
    assert "resolve_cadence_config" in gate_contract.__all__
