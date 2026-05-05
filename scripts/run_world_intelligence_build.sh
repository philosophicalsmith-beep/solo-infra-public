#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
FACT_DB_PATH="${1:-${FACT_DB_PATH:-${ROOT_DIR}/tmp/world-intelligence-v1.fact.db}}"
SINCE_HOURS="${SINCE_HOURS:-24}"
INGEST_LIVE="${INGEST_LIVE:-1}"
export SOLO_INFRA_ENABLE_SHARED_ENV_FALLBACK="${SOLO_INFRA_ENABLE_SHARED_ENV_FALLBACK:-1}"

cd "${ROOT_DIR}"
CMD=(
  uv run python -m solo_agent.interfaces.world_intelligence_build
  --fact-db "${FACT_DB_PATH}"
  --since-hours "${SINCE_HOURS}"
)
if [[ "${INGEST_LIVE}" == "1" ]]; then
  CMD+=(--ingest-live)
fi
PYTHONPATH=services/src:solo-agent/src "${CMD[@]}"
