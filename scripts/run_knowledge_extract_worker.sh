#!/usr/bin/env bash
set -uo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
export SOLO_INFRA_ENV_FILE="${SOLO_INFRA_ENV_FILE:-~/.config/solo-infra/solo-infra.env}"
export SOLO_INFRA_ENABLE_SHARED_ENV_FALLBACK="${SOLO_INFRA_ENABLE_SHARED_ENV_FALLBACK:-0}"
export PATH="/root/.local/bin:$PATH"

cd "${ROOT_DIR}"
eval "$(
  PYTHONPATH=services/src "${ROOT_DIR}/.venv/bin/python" -m services.app.runtime.worker_cadence \
    --emit-profile knowledge-extract
)"

echo "[knowledge-extract-worker] idle_interval=${IDLE_POLL_SECONDS}s hot_interval=${HOT_POLL_SECONDS}s limit=${LIMIT}"

while true; do
  date +"[knowledge-extract-worker] tick %Y-%m-%d %H:%M:%S"
  if report_output="$(
    PYTHONPATH=services/src:knowledge-base/src uv run python -m knowledge_base.run_kb \
      knowledge-extract-run --limit "${LIMIT}" --json 2>&1
  )"; then
    printf '%s\n' "${report_output}"
    sleep_seconds="$(
      printf '%s\n' "${report_output}" | \
      PYTHONPATH=services/src "${ROOT_DIR}/.venv/bin/python" -m services.app.runtime.worker_cadence \
        --kind knowledge \
        --idle-seconds "${IDLE_POLL_SECONDS}" \
        --hot-seconds "${HOT_POLL_SECONDS}"
    )"
  else
    printf '%s\n' "${report_output}"
    echo "[knowledge-extract-worker] tick failed, will retry after idle sleep"
    sleep_seconds="${IDLE_POLL_SECONDS}"
  fi
  echo "[knowledge-extract-worker] next_sleep=${sleep_seconds}s"
  sleep "${sleep_seconds}"
done
