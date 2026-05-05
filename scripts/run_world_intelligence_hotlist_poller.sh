#!/usr/bin/env bash
set -uo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
FACT_DB_PATH="${1:-${FACT_DB_PATH:-${ROOT_DIR}/tmp/world-intelligence-v1.fact.db}}"
HOTLIST_POLL_SECONDS="${HOTLIST_POLL_SECONDS:-1800}"
export SOLO_INFRA_ENV_FILE="${SOLO_INFRA_ENV_FILE:-~/.config/solo-infra/solo-infra.env}"
export SOLO_INFRA_ENABLE_SHARED_ENV_FALLBACK="${SOLO_INFRA_ENABLE_SHARED_ENV_FALLBACK:-0}"

cd "${ROOT_DIR}"

echo "[world-intelligence-hotlist] fact_db=${FACT_DB_PATH}"
echo "[world-intelligence-hotlist] poll_interval=${HOTLIST_POLL_SECONDS}s"

while true; do
  date +"[world-intelligence-hotlist] tick %Y-%m-%d %H:%M:%S"
  bash scripts/run_world_intelligence_hotlist_collect.sh "${FACT_DB_PATH}" || \
    echo "[world-intelligence-hotlist] tick failed (exit=$?), will retry after sleep"
  sleep "${HOTLIST_POLL_SECONDS}"
done
