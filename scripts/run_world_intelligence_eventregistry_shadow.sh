#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
FACT_DB_PATH="${1:-${ROOT_DIR}/tmp/world-intelligence-eventregistry-shadow.fact.db}"
MAX_ITEMS="${MAX_ITEMS:-10}"
SINCE_HOURS="${SINCE_HOURS:-24}"
CATEGORY_URI="${CATEGORY_URI:-}"
LOCATION_URI="${LOCATION_URI:-}"

cd "${ROOT_DIR}"
PYTHONPATH=services/src:solo-agent/src uv run python -m solo_agent.interfaces.world_intelligence_eventregistry_shadow \
  --fact-db "${FACT_DB_PATH}" \
  --max-items "${MAX_ITEMS}" \
  --since-hours "${SINCE_HOURS}" \
  --category-uri "${CATEGORY_URI}" \
  --location-uri "${LOCATION_URI}"
