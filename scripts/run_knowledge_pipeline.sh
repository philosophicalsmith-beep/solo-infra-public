#!/usr/bin/env bash
set -uo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
export SOLO_INFRA_ENV_FILE="${SOLO_INFRA_ENV_FILE:-~/.config/solo-infra/solo-infra.env}"
export SOLO_INFRA_ENABLE_SHARED_ENV_FALLBACK="${SOLO_INFRA_ENABLE_SHARED_ENV_FALLBACK:-0}"
export PATH="/root/.local/bin:$PATH"

cd "${ROOT_DIR}"
eval "$(
  PYTHONPATH=services/src "${ROOT_DIR}/.venv/bin/python" -m services.app.runtime.worker_cadence \
    --emit-profile knowledge-pipeline
)"

echo "[knowledge-pipeline] compat shell enabled; prefer ingress/worker services for production"
echo "[knowledge-pipeline] source=${SOURCE} poll_interval=${POLL_SECONDS}s worker_limit=${WORKER_LIMIT}"

while true; do
  date +"[knowledge-pipeline] tick %Y-%m-%d %H:%M:%S"
  PYTHONPATH=services/src:knowledge-base/src uv run python -m knowledge_base.run_kb \
    knowledge-pipeline-run --source "${SOURCE}" --worker-limit "${WORKER_LIMIT}" || \
    echo "[knowledge-pipeline] tick failed (exit=$?), will retry after sleep"
  sleep "${POLL_SECONDS}"
done
