#!/usr/bin/env bash
set -uo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
FACT_DB_PATH="${1:-${FACT_DB_PATH:-${ROOT_DIR}/tmp/world-intelligence-v1.fact.db}}"
export SOLO_INFRA_ENABLE_SHARED_ENV_FALLBACK="${SOLO_INFRA_ENABLE_SHARED_ENV_FALLBACK:-1}"
export PATH="/root/.local/bin:$PATH"

cd "${ROOT_DIR}"
eval "$(
  PYTHONPATH=services/src uv run python -m services.app.runtime.worker_cadence \
    --emit-profile world-intelligence-poller
)"

echo "[world-intelligence-poller] fact_db=${FACT_DB_PATH}"
echo "[world-intelligence-poller] since_hours=${SINCE_HOURS} poll_interval=${POLL_SECONDS}s"

while true; do
  date +"[world-intelligence-poller] tick %Y-%m-%d %H:%M:%S"
  SINCE_HOURS="${SINCE_HOURS}" bash scripts/run_world_intelligence_collect.sh "${FACT_DB_PATH}" || \
    echo "[world-intelligence-poller] tick failed (exit=$?), will retry after sleep"
  sleep "${POLL_SECONDS}"
done
