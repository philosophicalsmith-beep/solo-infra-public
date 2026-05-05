#!/usr/bin/env bash
set -uo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
FACT_DB_PATH="${1:-${FACT_DB_PATH:-${ROOT_DIR}/tmp/world-intelligence-v1.fact.db}}"
SINCE_HOURS="${SINCE_HOURS:-24}"
MICRO_BATCH_SECONDS="${MICRO_BATCH_SECONDS:-300}"
INGEST_LIVE="${INGEST_LIVE:-1}"
export SOLO_INFRA_ENABLE_SHARED_ENV_FALLBACK="${SOLO_INFRA_ENABLE_SHARED_ENV_FALLBACK:-1}"

cd "${ROOT_DIR}"

echo "[world-intelligence-loop] fact_db=${FACT_DB_PATH}"
echo "[world-intelligence-loop] since_hours=${SINCE_HOURS} ingest_live=${INGEST_LIVE} poll_interval=${MICRO_BATCH_SECONDS}s"
echo "[world-intelligence-loop] mode=legacy_build_loop"
echo "[world-intelligence-loop] note=compat_wrapper_prefer_split_poller_and_processor_for_daemon_mode"

while true; do
  date +"[world-intelligence-loop] tick %Y-%m-%d %H:%M:%S"
  SINCE_HOURS="${SINCE_HOURS}" INGEST_LIVE="${INGEST_LIVE}" bash scripts/run_world_intelligence_build.sh "${FACT_DB_PATH}" || \
    echo "[world-intelligence-loop] tick failed (exit=$?), will retry after sleep"
  sleep "${MICRO_BATCH_SECONDS}"
done
