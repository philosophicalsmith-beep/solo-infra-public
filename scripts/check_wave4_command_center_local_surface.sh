#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TMP_DIR="$(mktemp -d)"
trap 'rm -rf "$TMP_DIR"' EXIT

FACT_DB_PATH="$TMP_DIR/fact.db"
ARTIFACT_ROOT="$TMP_DIR/control-plane-artifacts"

mkdir -p \
  "$ARTIFACT_ROOT/web-console" \
  "$ARTIFACT_ROOT/telegram-inbox" \
  "$ARTIFACT_ROOT/catalog" \
  "$ARTIFACT_ROOT/resume"

cd "$ROOT_DIR"

cat > "$ARTIFACT_ROOT/web-console/latest-manifest.json" <<'JSON'
{"contract_name":"control_plane_web_console_manifest_v1","generated_at":"2026-04-10T21:00:00+0800"}
JSON

cat > "$ARTIFACT_ROOT/telegram-inbox/latest.json" <<'JSON'
{"contract_name":"control_plane_telegram_inbox_snapshot_v1","generated_at":"2026-04-10T21:01:00+0800"}
JSON

cat > "$ARTIFACT_ROOT/catalog/latest.json" <<'JSON'
{"contract_name":"control_plane_operator_artifact_catalog_v1","collected_at":"2026-04-10T21:02:00+0800"}
JSON

cat > "$ARTIFACT_ROOT/resume/latest.json" <<'JSON'
{"contract_name":"control_plane_operator_resume_pack_v1","generated_at":"2026-04-10T21:03:00+0800"}
JSON

FACT_DB_PATH="$FACT_DB_PATH" uv run python - <<'PY'
import os

from solo_agent.control_plane.read_models import command_center_bundle_data

fact_db_path = os.environ["FACT_DB_PATH"]

payload = command_center_bundle_data(
    runtime_config={"state": {"fact_db": fact_db_path}},
    principal_id="hermes-bot",
    capability_profile="hermes_operator",
    cockpit_name="hermes_operator",
)

assert payload["status"] == "ok"
assert payload["shared_contract"]["contract_name"] == "command_center_bundle_v1"
assert payload["operator_surface"]["tool_name"] == "command_center_bundle"
assert payload["session_bootstrap"]["contract_name"] == "control_plane_session_bootstrap_v1"
assert payload["cockpit_artifacts"]["summary"]["available_count"] == 4
assert payload["transcript_resume"]["status"] == "unavailable"
assert payload["transcript_resume"]["reason"] == "trace_schema_not_ready"

print("[OK] wave4 command center local surface passed")
PY
