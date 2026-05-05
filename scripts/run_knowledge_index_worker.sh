#!/usr/bin/env bash
set -uo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
export SOLO_INFRA_ENV_FILE="${SOLO_INFRA_ENV_FILE:-~/.config/solo-infra/solo-infra.env}"
export SOLO_INFRA_ENABLE_SHARED_ENV_FALLBACK="${SOLO_INFRA_ENABLE_SHARED_ENV_FALLBACK:-0}"
export PATH="/root/.local/bin:$PATH"

cd "${ROOT_DIR}"
eval "$(
  PYTHONPATH=services/src "${ROOT_DIR}/.venv/bin/python" -m services.app.runtime.worker_cadence \
    --emit-profile knowledge-index
)"

echo "[knowledge-index-worker] poll_interval=${POLL_SECONDS}s batch_size=${BATCH_SIZE}"

while true; do
  date +"[knowledge-index-worker] tick %Y-%m-%d %H:%M:%S"
  PYTHONPATH=services/src:knowledge-base/src uv run python -m knowledge_base.run_kb \
    knowledge-index-run --batch-size "${BATCH_SIZE}" || \
    echo "[knowledge-index-worker] tick failed (exit=$?), will retry after sleep"
  sleep "${POLL_SECONDS}"
done
