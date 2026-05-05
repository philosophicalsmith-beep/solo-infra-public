#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd -- "${SCRIPT_DIR}/.." && pwd)"
export SOLO_INFRA_ENV_FILE="${SOLO_INFRA_ENV_FILE:-~/.config/solo-infra/solo-infra.env}"
export SOLO_INFRA_ENABLE_SHARED_ENV_FALLBACK="${SOLO_INFRA_ENABLE_SHARED_ENV_FALLBACK:-0}"
export CONTROL_PLANE_CONFIG_PATH="${CONTROL_PLANE_CONFIG_PATH:-${ROOT_DIR}/solo-agent/config.yaml}"

if [ ! -x "${ROOT_DIR}/.venv/bin/python" ]; then
  echo "[$(date '+%Y-%m-%d %H:%M:%S')] missing root runtime: ${ROOT_DIR}/.venv/bin/python" >&2
  echo "[$(date '+%Y-%m-%d %H:%M:%S')] run 'uv sync' at repository root before invoking control-plane server" >&2
  exit 1
fi

export PYTHONPATH="${ROOT_DIR}/services/src:${ROOT_DIR}/solo-agent/src${PYTHONPATH:+:${PYTHONPATH}}"

if ! "${ROOT_DIR}/.venv/bin/python" -c 'from mcp.server.fastmcp import FastMCP' >/dev/null 2>&1; then
  echo "[$(date '+%Y-%m-%d %H:%M:%S')] missing MCP runtime in root .venv" >&2
  echo "[$(date '+%Y-%m-%d %H:%M:%S')] run 'cd ${ROOT_DIR}/solo-agent && uv sync --extra mcp' before invoking control-plane server" >&2
  exit 1
fi

if [ ! -x "${ROOT_DIR}/.venv/bin/solo-agent-control-plane" ]; then
  echo "[$(date '+%Y-%m-%d %H:%M:%S')] missing control-plane server entrypoint in root .venv" >&2
  echo "[$(date '+%Y-%m-%d %H:%M:%S')] run 'uv sync' at repository root before invoking control-plane server" >&2
  exit 1
fi

if [ ! -r "${CONTROL_PLANE_CONFIG_PATH}" ]; then
  echo "[$(date '+%Y-%m-%d %H:%M:%S')] missing or unreadable private control-plane config: ${CONTROL_PLANE_CONFIG_PATH}" >&2
  echo "[$(date '+%Y-%m-%d %H:%M:%S')] do not commit private solo-agent/config.yaml into Git" >&2
  echo "[$(date '+%Y-%m-%d %H:%M:%S')] deploy it via a secure channel to ${ROOT_DIR}/solo-agent/config.yaml or set CONTROL_PLANE_CONFIG_PATH" >&2
  echo "[$(date '+%Y-%m-%d %H:%M:%S')] env overrides may be supplied via SOLO_INFRA_ENV_FILE=${SOLO_INFRA_ENV_FILE}" >&2
  exit 1
fi

"${ROOT_DIR}/.venv/bin/python" - "${CONTROL_PLANE_CONFIG_PATH}" <<'PY'
from pathlib import Path
import sys

import yaml

config_path = Path(sys.argv[1]).expanduser()
try:
    payload = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}
except Exception as exc:
    print(f"invalid private control-plane config YAML: {config_path}: {exc}", file=sys.stderr)
    sys.exit(1)
state = payload.get("state") if isinstance(payload, dict) else {}
state = state if isinstance(state, dict) else {}
required_fields = ("fact_db", "machine_vectors", "human_notes")
missing = [field for field in required_fields if not str(state.get(field) or "").strip()]
if missing:
    missing_paths = ", ".join(f"state.{field}" for field in missing)
    print(f"private control-plane config must define {missing_paths}: {config_path}", file=sys.stderr)
    print("do not commit private solo-agent/config.yaml; deploy it securely or set CONTROL_PLANE_CONFIG_PATH", file=sys.stderr)
    sys.exit(1)
PY

echo "[$(date '+%Y-%m-%d %H:%M:%S')] using root control-plane server entrypoint" >&2
exec "${ROOT_DIR}/.venv/bin/solo-agent-control-plane" "$@"
