#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TMP_DIR="$(mktemp -d)"
trap 'rm -rf "$TMP_DIR"' EXIT

FACT_DB_PATH="$TMP_DIR/fact.db"

cd "$ROOT_DIR"

FACT_DB_PATH="$FACT_DB_PATH" uv run python - <<'PY'
import os

from solo_agent.control_plane.actuation_status_bundle import build_actuation_status_bundle
from solo_agent.control_plane.execution import execute_actuation_adapter
from solo_agent.control_plane.server import create_control_plane_server


class FakeFastMCP:
    def __init__(self, name: str, instructions: str = ""):
        self.name = name
        self.instructions = instructions
        self.tools: dict[str, dict] = {}

    def tool(self, *, name: str, description: str):
        def decorator(func):
            self.tools[name] = {
                "description": description,
                "func": func,
            }
            return func

        return decorator


fact_db_path = os.environ["FACT_DB_PATH"]
runtime_config = {"state": {"fact_db": fact_db_path}}

before = build_actuation_status_bundle(runtime_config=runtime_config)
assert before["status"] == "ok"
assert before["registry"]["default_adapter"]["adapter_name"] == "local_cli_probe"
assert before["summary"]["recent_receipt_count"] == 0
assert before["recommended_tools"] == ["execute_actuation_adapter"]

result = execute_actuation_adapter(
    runtime_config=runtime_config,
    adapter_name="local_cli_probe",
    operation="emit_probe_marker",
    approval_token={"approved": True, "reason": "wave6-local-smoke"},
)
assert result["status"] == "ok"
assert result["adapter_name"] == "local_cli_probe"
assert result["operation"] == "emit_probe_marker"
assert result["result"]["stdout"].strip() == "solo-infra-actuation-probe"
assert result["execution_receipt"]["execution_status"] == "applied"
assert result["recovery"]["recovery_status"] == "recovery_not_needed"

after = build_actuation_status_bundle(runtime_config=runtime_config)
assert after["summary"]["recent_receipt_count"] >= 1
latest_receipt = after["recent_receipts"][0]
assert latest_receipt["lane"] == "actuation_adapter"
assert latest_receipt["record_status"] == "applied"
assert latest_receipt["payload"]["execution_tool"] == "execute_actuation_adapter"
assert latest_receipt["payload"]["result_summary"]["stdout"].strip() == "solo-infra-actuation-probe"

server = create_control_plane_server(
    fact_db_path=fact_db_path,
    fastmcp_cls=FakeFastMCP,
    runtime_config=runtime_config,
)
assert "actuation_status_bundle" in server.tools
assert "execute_actuation_adapter" in server.tools

status_payload = server.tools["actuation_status_bundle"]["func"]()
assert status_payload["status"] == "ok"
assert status_payload["shared_contract"]["contract_name"] == "actuation_status_bundle_v1"
assert status_payload["operator_surface"]["tool_name"] == "actuation_status_bundle"
assert status_payload["operator_surface"]["tool_access"] == "read_only"

execution_payload = server.tools["execute_actuation_adapter"]["func"](
    adapter_name="local_cli_probe",
    operation="emit_probe_marker",
    approval_token={"approved": True, "reason": "wave6-server-smoke"},
)
assert execution_payload["status"] == "ok"
assert execution_payload["execution_contract"]["contract_name"] == "execute_actuation_adapter_v1"
assert execution_payload["operator_surface"]["tool_name"] == "execute_actuation_adapter"
assert execution_payload["operator_surface"]["tool_access"] == "approval_gated_write"
assert execution_payload["execution_receipt"]["execution_status"] == "applied"

print("[OK] wave6 local surface passed")
PY
