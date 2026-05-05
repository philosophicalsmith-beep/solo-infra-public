#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd -- "${SCRIPT_DIR}/.." && pwd)"
export SOLO_INFRA_ENABLE_SHARED_ENV_FALLBACK="${SOLO_INFRA_ENABLE_SHARED_ENV_FALLBACK:-1}"

if [ ! -x "${ROOT_DIR}/.venv/bin/python" ]; then
  echo "[$(date '+%Y-%m-%d %H:%M:%S')] missing root runtime: ${ROOT_DIR}/.venv/bin/python" >&2
  echo "[$(date '+%Y-%m-%d %H:%M:%S')] run 'uv sync' at repository root before invoking control-plane web console" >&2
  exit 1
fi

if [ ! -x "${ROOT_DIR}/.venv/bin/solo-agent-control-plane-web-console" ]; then
  echo "[$(date '+%Y-%m-%d %H:%M:%S')] missing control-plane web console entrypoint in root .venv" >&2
  echo "[$(date '+%Y-%m-%d %H:%M:%S')] run 'uv sync' at repository root before invoking control-plane web console" >&2
  exit 1
fi

echo "[$(date '+%Y-%m-%d %H:%M:%S')] using root control-plane web console entrypoint" >&2

export PYTHONPATH="${ROOT_DIR}/services/src:${ROOT_DIR}/solo-agent/src${PYTHONPATH:+:${PYTHONPATH}}"

exec "${ROOT_DIR}/.venv/bin/solo-agent-control-plane-web-console" "$@"
