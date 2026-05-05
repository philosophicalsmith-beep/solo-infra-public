#!/bin/bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

export PYTHONPATH="${ROOT_DIR}/services/src:${PYTHONPATH:-}"

OVERRIDE_VARS=(
  "SOLO_ARCHIVE_PATH"
  "YOUTUBE_CHANNELS_CONFIG"
  "YOUTUBE_STAGING_DIR"
  "YOUTUBE_INTAKE_DB_PATH"
  "YOUTUBE_MAX_CONCURRENT_VIDEOS"
  "YOUTUBE_QWEN_BASE_URL"
  "YOUTUBE_QWEN_MODEL"
  "YOUTUBE_QWEN_TIMEOUT_SECONDS"
  "QWEN_API_KEY"
  "QWEN_BASE_URL"
  "QWEN_MODEL"
  "QWEN_TIMEOUT_SECONDS"
)

for VAR_NAME in "${OVERRIDE_VARS[@]}"; do
  if [ "${!VAR_NAME+x}" = x ]; then
    printf -v "__ORIG_${VAR_NAME}" '%s' "${!VAR_NAME}"
  fi
done

ENV_CANDIDATES=(
  "${ROOT_DIR}/knowledge-base/.env"
)

for ENV_FILE in "${ENV_CANDIDATES[@]}"; do
  if [ -f "${ENV_FILE}" ]; then
    set -a
    # shellcheck disable=SC1090
    source "${ENV_FILE}"
    set +a
    break
  fi
done

for VAR_NAME in "${OVERRIDE_VARS[@]}"; do
  ORIG_VAR="__ORIG_${VAR_NAME}"
  if [ "${!ORIG_VAR+x}" = x ]; then
    export "${VAR_NAME}=${!ORIG_VAR}"
    unset "${ORIG_VAR}"
  fi
done

CHANNELS_CONFIG="${YOUTUBE_CHANNELS_CONFIG:-${ROOT_DIR}/profiles/youtube_channels.yaml}"
DEFAULT_ARCHIVE_ROOT="${SOLO_HOT_DATA_PATH:-${HOME}/.solo-infra}"
DEFAULT_STAGING_DIR="${DEFAULT_ARCHIVE_ROOT%/}/knowledge/staging/youtube-knowledge-intake"
if [ -n "${SOLO_ARCHIVE_PATH:-}" ]; then
  DEFAULT_STAGING_DIR="${SOLO_ARCHIVE_PATH%/}/knowledge/staging/youtube-knowledge-intake"
fi
STAGING_DIR="${YOUTUBE_STAGING_DIR:-${DEFAULT_STAGING_DIR}}"
STATE_DB_PATH="${YOUTUBE_INTAKE_DB_PATH:-~/.solo-infra/fact/youtube_intake.db}"
PYTHON_BIN="${ROOT_DIR}/.venv/bin/python"

if [ ! -x "${PYTHON_BIN}" ]; then
  echo "缺少 Python 解释器: ${PYTHON_BIN}" >&2
  exit 1
fi

exec "${PYTHON_BIN}" -m services.app.youtube_knowledge_intake \
  --channels-config "${CHANNELS_CONFIG}" \
  --staging-dir "${STAGING_DIR}" \
  --state-db-path "${STATE_DB_PATH}" \
  "$@"
