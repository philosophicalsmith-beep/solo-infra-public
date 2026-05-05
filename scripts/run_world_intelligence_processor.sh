#!/usr/bin/env bash
set -uo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
FACT_DB_PATH="${1:-${FACT_DB_PATH:-${ROOT_DIR}/tmp/world-intelligence-v1.fact.db}}"
export SOLO_INFRA_ENABLE_SHARED_ENV_FALLBACK="${SOLO_INFRA_ENABLE_SHARED_ENV_FALLBACK:-1}"
export PATH="/root/.local/bin:$PATH"
PROCESS_TIMEOUT_SECONDS="${WORLD_INTEL_PROCESS_TIMEOUT_SECONDS:-420}"

cd "${ROOT_DIR}"
eval "$(
  PYTHONPATH=services/src uv run python -m services.app.runtime.worker_cadence \
    --emit-profile world-intelligence-processor
)"

echo "[world-intelligence-processor] fact_db=${FACT_DB_PATH}"
echo "[world-intelligence-processor] since_hours=${SINCE_HOURS} idle_interval=${PROCESSOR_IDLE_SECONDS}s hot_interval=${PROCESSOR_HOT_SECONDS}s"
echo "[world-intelligence-processor] per_tick_timeout=${PROCESS_TIMEOUT_SECONDS}s"

while true; do
  date +"[world-intelligence-processor] tick %Y-%m-%d %H:%M:%S"
  if command -v timeout >/dev/null 2>&1; then
    run_cmd=(timeout --foreground "${PROCESS_TIMEOUT_SECONDS}s" bash scripts/run_world_intelligence_process.sh "${FACT_DB_PATH}")
  else
    run_cmd=(bash scripts/run_world_intelligence_process.sh "${FACT_DB_PATH}")
  fi
  if report_output="$(SINCE_HOURS="${SINCE_HOURS}" "${run_cmd[@]}" 2>&1)"; then
    printf '%s\n' "${report_output}"
    sleep_seconds="$(
      printf '%s\n' "${report_output}" | \
      PYTHONPATH=services/src uv run python -m services.app.runtime.worker_cadence \
        --kind world-intel \
        --idle-seconds "${PROCESSOR_IDLE_SECONDS}" \
        --hot-seconds "${PROCESSOR_HOT_SECONDS}"
    )"
  else
    status="$?"
    printf '%s\n' "${report_output}"
    if [[ "${status}" == "124" ]]; then
      PYTHONPATH=services/src:solo-agent/src uv run python -m solo_agent.interfaces.world_intelligence_process \
        --fact-db "${FACT_DB_PATH}" \
        --mark-timeout \
        --timeout-seconds "${PROCESS_TIMEOUT_SECONDS}" || true
      echo "[world-intelligence-processor] tick timed out after ${PROCESS_TIMEOUT_SECONDS}s, will retry after idle sleep"
    else
      echo "[world-intelligence-processor] tick failed (exit=${status}), will retry after idle sleep"
    fi
    sleep_seconds="${PROCESSOR_IDLE_SECONDS}"
  fi
  echo "[world-intelligence-processor] next_sleep=${sleep_seconds}s"
  sleep "${sleep_seconds}"
done
