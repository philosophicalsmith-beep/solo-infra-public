#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
FACT_DB_PATH="${1:-${FACT_DB_PATH:-${ROOT_DIR}/tmp/world-intelligence-v1.fact.db}}"
SINCE_HOURS="${SINCE_HOURS:-24}"
export SOLO_INFRA_ENV_FILE="${SOLO_INFRA_ENV_FILE:-~/.config/solo-infra/solo-infra.env}"
export SOLO_INFRA_ENABLE_SHARED_ENV_FALLBACK="${SOLO_INFRA_ENABLE_SHARED_ENV_FALLBACK:-0}"
export PATH="/root/.local/bin:$PATH"

cd "${ROOT_DIR}"
PYTHONPATH=services/src:solo-agent/src uv run python -m solo_agent.interfaces.world_intelligence_hotlist_collect \
  --fact-db "${FACT_DB_PATH}" \
  --since-hours "${SINCE_HOURS}"
