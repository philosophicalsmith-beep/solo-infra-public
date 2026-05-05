#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd -- "${SCRIPT_DIR}/.." && pwd)"

echo "[$(date '+%Y-%m-%d %H:%M:%S')] 启动判断回溯检查" >&2

if [ ! -x "${ROOT_DIR}/.venv/bin/python" ]; then
  echo "[$(date '+%Y-%m-%d %H:%M:%S')] missing runtime: ${ROOT_DIR}/.venv/bin/python" >&2
  exit 1
fi

exec "${ROOT_DIR}/.venv/bin/python" -m services.app.judgment_review "$@"
