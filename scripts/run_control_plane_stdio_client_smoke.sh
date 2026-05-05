#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd -- "${SCRIPT_DIR}/.." && pwd)"
export SOLO_INFRA_ENABLE_SHARED_ENV_FALLBACK="${SOLO_INFRA_ENABLE_SHARED_ENV_FALLBACK:-1}"

if [ ! -x "${ROOT_DIR}/.venv/bin/python" ]; then
  echo "[$(date '+%Y-%m-%d %H:%M:%S')] missing root runtime: ${ROOT_DIR}/.venv/bin/python" >&2
  echo "[$(date '+%Y-%m-%d %H:%M:%S')] run 'uv sync' at repository root before invoking control-plane stdio client smoke" >&2
  exit 1
fi

if [ ! -x "${ROOT_DIR}/.venv/bin/solo-agent-control-plane-stdio-client-smoke" ]; then
  echo "[$(date '+%Y-%m-%d %H:%M:%S')] missing control-plane stdio client smoke entrypoint in root .venv" >&2
  echo "[$(date '+%Y-%m-%d %H:%M:%S')] run 'uv sync' at repository root before invoking control-plane stdio client smoke" >&2
  exit 1
fi

if ! "${ROOT_DIR}/.venv/bin/python" -c 'from mcp import ClientSession, StdioServerParameters; from mcp.client.stdio import stdio_client' >/dev/null 2>&1; then
  echo "[$(date '+%Y-%m-%d %H:%M:%S')] missing MCP client runtime in root .venv" >&2
  echo "[$(date '+%Y-%m-%d %H:%M:%S')] run 'uv sync --extra mcp --package solo-agent' at repository root before invoking control-plane stdio client smoke" >&2
  exit 1
fi

echo "[$(date '+%Y-%m-%d %H:%M:%S')] using root control-plane stdio client smoke entrypoint" >&2

export PYTHONPATH="${ROOT_DIR}/services/src:${ROOT_DIR}/solo-agent/src${PYTHONPATH:+:${PYTHONPATH}}"

exec "${ROOT_DIR}/.venv/bin/solo-agent-control-plane-stdio-client-smoke" --no-strict "$@"
