#!/usr/bin/env bash
set -uo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
export SOLO_INFRA_ENV_FILE="${SOLO_INFRA_ENV_FILE:-~/.config/solo-infra/solo-infra.env}"
export SOLO_INFRA_ENABLE_SHARED_ENV_FALLBACK="${SOLO_INFRA_ENABLE_SHARED_ENV_FALLBACK:-0}"
export PATH="/root/.local/bin:$PATH"
VIEW_LIMIT="${KNOWLEDGE_VIEW_REFRESH_LIMIT:-0}"
AUTO_TOPIC_LIMIT="${KNOWLEDGE_AUTO_VIEW_TOPIC_LIMIT:-0}"
AUTO_EVENT_LIMIT="${KNOWLEDGE_AUTO_VIEW_EVENT_LIMIT:-0}"
AUTO_MIN_AUTHORITY="${KNOWLEDGE_AUTO_VIEW_MIN_AUTHORITY:-formal}"
MAX_REFRESH_ROUNDS="${KNOWLEDGE_VIEW_REFRESH_MAX_ROUNDS:-20}"

cd "${ROOT_DIR}"

date +"[knowledge-view-refresh] run %Y-%m-%d %H:%M:%S"

PYTHONPATH=services/src:knowledge-base/src uv run python -m knowledge_base.run_kb \
  ckr-view-auto-register \
  --topic-limit "${AUTO_TOPIC_LIMIT}" \
  --event-limit "${AUTO_EVENT_LIMIT}" \
  --min-authority "${AUTO_MIN_AUTHORITY}" || {
    echo "[knowledge-view-refresh] auto-register failed (exit=$?)"
    exit 1
  }

round=1
while true; do
  refresh_output="$(
    PYTHONPATH=services/src:knowledge-base/src uv run python -m knowledge_base.run_kb \
      ckr-view-refresh --all-stale --limit "${VIEW_LIMIT}"
  )" || {
      exit_code=$?
      echo "[knowledge-view-refresh] failed (exit=${exit_code})"
      exit "${exit_code}"
    }
  echo "${refresh_output}"
  refreshed_count="$(printf '%s\n' "${refresh_output}" | sed -n 's/.*refreshed=\([0-9][0-9]*\).*/\1/p' | tail -n 1)"
  if [[ -z "${refreshed_count}" ]]; then
    echo "[knowledge-view-refresh] unable to parse refreshed count"
    exit 1
  fi
  if [[ "${refreshed_count}" == "0" ]]; then
    break
  fi
  if (( round >= MAX_REFRESH_ROUNDS )); then
    echo "[knowledge-view-refresh] stopped after ${round} rounds with refreshed=${refreshed_count}"
    break
  fi
  round=$((round + 1))
done

echo "[knowledge-view-refresh] done"
