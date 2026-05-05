#!/usr/bin/env bash
set -uo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
export SOLO_INFRA_ENV_FILE="${SOLO_INFRA_ENV_FILE:-~/.config/solo-infra/solo-infra.env}"
export SOLO_INFRA_ENABLE_SHARED_ENV_FALLBACK="${SOLO_INFRA_ENABLE_SHARED_ENV_FALLBACK:-0}"
export PATH="/root/.local/bin:$PATH"

WIKI_BRIDGE_PERIOD="${KNOWLEDGE_WIKI_BRIDGE_PERIOD:-weekly}"
WORKER_LIMIT="${KNOWLEDGE_WIKI_BRIDGE_WORKER_LIMIT:-24}"
WIKI_BRIDGE_YEAR="${KNOWLEDGE_WIKI_BRIDGE_YEAR:-}"
WIKI_BRIDGE_WEEK="${KNOWLEDGE_WIKI_BRIDGE_WEEK:-}"
WIKI_BRIDGE_MONTH="${KNOWLEDGE_WIKI_BRIDGE_MONTH:-}"

cd "${ROOT_DIR}"

args=(
  knowledge-pipeline-run
  --source wiki_bridge
  --wiki-bridge-period "${WIKI_BRIDGE_PERIOD}"
  --worker-limit "${WORKER_LIMIT}"
)

if [[ -n "${WIKI_BRIDGE_YEAR}" ]]; then
  args+=(--wiki-bridge-year "${WIKI_BRIDGE_YEAR}")
fi
if [[ -n "${WIKI_BRIDGE_WEEK}" ]]; then
  args+=(--wiki-bridge-week "${WIKI_BRIDGE_WEEK}")
fi
if [[ -n "${WIKI_BRIDGE_MONTH}" ]]; then
  args+=(--wiki-bridge-month "${WIKI_BRIDGE_MONTH}")
fi

date +"[knowledge-wiki-bridge] run %Y-%m-%d %H:%M:%S"

PYTHONPATH=services/src:knowledge-base/src uv run python -m knowledge_base.run_kb "${args[@]}" || {
  echo "[knowledge-wiki-bridge] failed (exit=$?)"
  exit 1
}

echo "[knowledge-wiki-bridge] done"
