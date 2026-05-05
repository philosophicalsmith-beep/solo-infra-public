#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd -- "${SCRIPT_DIR}/.." && pwd)"
REPORT_DIR="${SQLITE_SCHEMA_GUARD_REPORT_DIR:-${ROOT_DIR}/.artifacts/sqlite-schema-guard}"

mkdir -p "${REPORT_DIR}"

export PYTHONPATH="${ROOT_DIR}/services/src${PYTHONPATH:+:${PYTHONPATH}}"

run_guard() {
  local label="$1"
  shift
  echo "[sqlite-schema-guard] ${label}"
  uv run solo-infra-sqlite-schema-guard "$@"
}

run_guard \
  "audit" \
  --json \
  --report-file "${REPORT_DIR}/audit.json"

run_guard \
  "inventory/schema_root" \
  --list-inventory \
  --inventory-kind schema_root \
  --json \
  --report-file "${REPORT_DIR}/inventory-schema-root.json"

run_guard \
  "inventory/consumer" \
  --list-inventory \
  --inventory-kind consumer \
  --json \
  --report-file "${REPORT_DIR}/inventory-consumer.json"

