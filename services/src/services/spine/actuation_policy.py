"""Spine actuation policy contract."""

from __future__ import annotations

ACTUATION_POLICY_CONTRACT_NAME = "actuation_policy_v1"


def build_actuation_policy() -> dict:
    return {
        "contract_name": ACTUATION_POLICY_CONTRACT_NAME,
        "boundary_mode": "local_allowlist_only",
        "forbidden_capabilities": [
            "arbitrary_shell",
            "remote_network_write",
            "implicit_unapproved_execution",
        ],
        "adapter_families": [
            "cli_anything_style_local",
            "opencli_style_network",
        ],
    }


__all__ = [
    "ACTUATION_POLICY_CONTRACT_NAME",
    "build_actuation_policy",
]
