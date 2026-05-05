#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TMP_DIR="$(mktemp -d)"
trap 'rm -rf "$TMP_DIR"' EXIT

FACT_DB_PATH="$TMP_DIR/fact.db"
HUMAN_NOTES_PATH="$TMP_DIR/human-notes.md"

mkdir -p "$(dirname "$FACT_DB_PATH")"
touch "$FACT_DB_PATH"
cat > "$HUMAN_NOTES_PATH" <<'EOF'
# human notes

wave5a local surface smoke
EOF

cd "$ROOT_DIR"

ROOT_DIR="$ROOT_DIR" FACT_DB_PATH="$FACT_DB_PATH" HUMAN_NOTES_PATH="$HUMAN_NOTES_PATH" uv run python - <<'PY'
import os

from solo_agent.control_plane.read_models import survival_pack_status_bundle_data
from solo_agent.control_plane.survival_pack_bundle import build_survival_pack_bundle

root_dir = os.environ["ROOT_DIR"]
fact_db_path = os.environ["FACT_DB_PATH"]
human_notes_path = os.environ["HUMAN_NOTES_PATH"]
runtime_config = {
    "state": {
        "fact_db": fact_db_path,
        "human_notes": human_notes_path,
    }
}

bundle = build_survival_pack_bundle(
    repo_root=root_dir,
    runtime_config=runtime_config,
)
assert bundle["surface"] == "survival_pack"
assert bundle["status"] == "ready"
assert bundle["recovery_readiness"] == "ready"
assert bundle["blocking_missing_keys"] == []
assert bundle["advisory_missing_keys"] == []
assert any(item["key"] == "current_state" for item in bundle["recovery_entrypoints"])
assert bundle["recommended_next_steps"]

payload = survival_pack_status_bundle_data(
    runtime_config=runtime_config,
    repo_root=root_dir,
)
assert payload["status"] == "ready"
assert payload["shared_contract"]["contract_name"] == "survival_pack_status_bundle_v1"
assert payload["operator_surface"]["tool_name"] == "survival_pack_status_bundle"
assert payload["operator_surface"]["tool_access"] == "read_only"
assert payload["restore_manifest"]["summary"]["recovery_readiness"] == "ready"

print("[OK] wave5a survival pack local surface passed")
PY
