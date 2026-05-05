#!/usr/bin/env bash
set -uo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
export SOLO_INFRA_ENV_FILE="${SOLO_INFRA_ENV_FILE:-~/.config/solo-infra/solo-infra.env}"
export SOLO_INFRA_ENABLE_SHARED_ENV_FALLBACK="${SOLO_INFRA_ENABLE_SHARED_ENV_FALLBACK:-0}"
export PATH="/root/.local/bin:$PATH"

GOVERNANCE_LIMIT="${KNOWLEDGE_GOVERNANCE_APPLY_LIMIT:-200}"
GOVERNANCE_REVIEWER="${KNOWLEDGE_GOVERNANCE_REVIEWER:-auto:b1-policy}"

cd "${ROOT_DIR}"

date +"[knowledge-governance] run %Y-%m-%d %H:%M:%S"

PYTHONPATH=services/src:knowledge-base/src uv run python -m knowledge_base.run_kb \
  ckr-governance-apply \
  --limit "${GOVERNANCE_LIMIT}" \
  --reviewed-by "${GOVERNANCE_REVIEWER}" || {
    echo "[knowledge-governance] failed (exit=$?)"
    exit 1
  }

echo "[knowledge-governance] done"
