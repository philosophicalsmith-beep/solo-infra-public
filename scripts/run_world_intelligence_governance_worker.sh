#!/usr/bin/env bash
set -uo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
FACT_DB_PATH="${1:-${FACT_DB_PATH:-${ROOT_DIR}/tmp/world-intelligence-v1.fact.db}}"
export SOLO_INFRA_ENABLE_SHARED_ENV_FALLBACK="${SOLO_INFRA_ENABLE_SHARED_ENV_FALLBACK:-1}"
export PATH="/root/.local/bin:$PATH"

POLL_SECONDS="${WORLD_INTEL_GOVERNANCE_POLL_SECONDS:-60}"
BATCH_LIMIT="${WORLD_INTEL_GOVERNANCE_BATCH_LIMIT:-4}"
RETRY_AFTER_SECONDS="${WORLD_INTEL_GOVERNANCE_RETRY_AFTER_SECONDS:-180}"
MAX_ATTEMPTS="${WORLD_INTEL_GOVERNANCE_MAX_ATTEMPTS:-5}"

cd "${ROOT_DIR}"

echo "[world-intelligence-governance-worker] fact_db=${FACT_DB_PATH}"
echo "[world-intelligence-governance-worker] poll_interval=${POLL_SECONDS}s batch_limit=${BATCH_LIMIT} retry_after=${RETRY_AFTER_SECONDS}s max_attempts=${MAX_ATTEMPTS}"

while true; do
  date +"[world-intelligence-governance-worker] tick %Y-%m-%d %H:%M:%S"
  PYTHONPATH=services/src:solo-agent/src uv run python -m services.app.world_intelligence_governance_worker \
    --fact-db "${FACT_DB_PATH}" \
    --limit "${BATCH_LIMIT}" \
    --retry-after-seconds "${RETRY_AFTER_SECONDS}" \
    --max-attempts "${MAX_ATTEMPTS}"
  status=$?
  if [[ "${status}" -ne 0 ]]; then
    echo "[world-intelligence-governance-worker] tick failed (exit=${status}), will retry after sleep"
  fi
  sleep "${POLL_SECONDS}"
done
