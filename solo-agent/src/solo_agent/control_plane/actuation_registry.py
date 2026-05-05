"""Control-plane actuation adapter registry payload."""

from __future__ import annotations

from services.spine.actuation_policy import build_actuation_policy

LOCAL_CLI_PROBE_ADAPTER = {
    "adapter_name": "local_cli_probe",
    "adapter_family": "cli_anything_style_local",
    "execution_mode": "approval_gated_apply",
    "risk_level": "low",
    "requires_approval": True,
    "allowed_operations": ["emit_probe_marker"],
    "timeout_seconds": 5,
}


def build_actuation_registry_payload() -> dict:
    return {
        "contract_name": "actuation_registry_v1",
        "policy": build_actuation_policy(),
        "default_adapter": dict(LOCAL_CLI_PROBE_ADAPTER),
        "adapters": [dict(LOCAL_CLI_PROBE_ADAPTER)],
    }


__all__ = [
    "LOCAL_CLI_PROBE_ADAPTER",
    "build_actuation_registry_payload",
]
