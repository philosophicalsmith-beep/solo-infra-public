#!/usr/bin/env bash
set -uo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
export SOLO_INFRA_ENV_FILE="${SOLO_INFRA_ENV_FILE:-~/.config/solo-infra/solo-infra.env}"
export SOLO_INFRA_ENABLE_SHARED_ENV_FALLBACK="${SOLO_INFRA_ENABLE_SHARED_ENV_FALLBACK:-0}"
export PATH="/root/.local/bin:$PATH"

cd "${ROOT_DIR}"
eval "$(
  PYTHONPATH=services/src "${ROOT_DIR}/.venv/bin/python" -m services.app.runtime.worker_cadence \
    --emit-profile knowledge-telegram-ingress
)"

echo "[knowledge-telegram-ingress] poll_interval=${POLL_SECONDS}s"

while true; do
  date +"[knowledge-telegram-ingress] tick %Y-%m-%d %H:%M:%S"
  PYTHONPATH=services/src:knowledge-base/src uv run python -m knowledge_base.run_kb \
    knowledge-telegram-poll || \
    echo "[knowledge-telegram-ingress] tick failed (exit=$?), will retry after sleep"
  sleep "${POLL_SECONDS}"
done
