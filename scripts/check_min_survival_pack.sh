#!/bin/bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ROOT_PYTHON="${ROOT_DIR}/.venv/bin/python"

if [ ! -x "${ROOT_PYTHON}" ]; then
  echo "[FAIL] 根目录 Python 不存在: ${ROOT_PYTHON}" >&2
  exit 1
fi

export PYTHONPATH="${ROOT_DIR}/services/src:${ROOT_DIR}/solo-agent/src${PYTHONPATH:+:${PYTHONPATH}}"

"${ROOT_PYTHON}" - <<'PY'
from pathlib import Path

from solo_agent.core.config import load_runtime_config
from services.app.restore_manifest import build_restore_manifest

cfg = load_runtime_config()
state = dict(cfg.get("state", {}) or {})
manifest = build_restore_manifest(
    str(Path.cwd()),
    fact_db_path=str(state.get("fact_db", "") or ""),
    human_notes_path=str(state.get("human_notes", "") or ""),
)
print("== Minimum Survival Pack Check ==")
print(manifest["markdown"])

missing = [item for item in manifest["required_assets"] if not item["exists"]]
if missing:
    print("")
    print("missing_keys=" + ",".join(item["key"] for item in missing))
PY
