#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd -- "${SCRIPT_DIR}/.." && pwd)"
export SOLO_INFRA_ENABLE_SHARED_ENV_FALLBACK="${SOLO_INFRA_ENABLE_SHARED_ENV_FALLBACK:-1}"

if [ "$#" -lt 1 ]; then
  echo "Usage: $0 <daily-briefing|weekly-digest> [extra args...]" >&2
  echo "Note: daily-briefing is a legacy compatibility name; dev cluster-v3 and urgent-scan surfaces are retired." >&2
  exit 1
fi

MODE="$1"
shift

if [ "${MODE}" = "dev" ]; then
  cat >&2 <<'EOF'
[solo-agent] dev cluster-v3 surface 已退役：脚本不再暴露任何 dev diagnostic 入口。
[solo-agent] event_clustering_v3 当前只保留内部 residue，不再提供 CLI / briefing / script 调用入口。
EOF
  exit 1
fi

SKILL="${MODE}"

if [ "${SKILL}" = "urgent-scan" ]; then
  cat >&2 <<'EOF'
[solo-agent] urgent-scan 已退役：它不再作为常驻资讯 surface 运行。
[solo-agent] 当前 skill 替代入口：bash scripts/run_world_intelligence_loop.sh
[solo-agent] operator dry-run 替代入口：bash scripts/check_world_intelligence_local_surface.sh
EOF
  exit 1
fi

case "${SKILL}" in
  daily-briefing|weekly-digest)
    ;;
  *)
    echo "Unsupported skill: ${SKILL}" >&2
    exit 1
    ;;
esac

DEFAULT_ARGS=()
if [ "${SKILL}" = "daily-briefing" ]; then
  DEFAULT_ARGS=(--dry-run)
fi

if [ ! -x "${ROOT_DIR}/.venv/bin/solo-agent" ]; then
  echo "[$(date '+%Y-%m-%d %H:%M:%S')] missing root runtime: ${ROOT_DIR}/.venv/bin/solo-agent" >&2
  echo "[$(date '+%Y-%m-%d %H:%M:%S')] run 'uv sync' at repository root before invoking production skill scripts" >&2
  exit 1
fi

echo "[$(date '+%Y-%m-%d %H:%M:%S')] using .venv/bin/solo-agent" >&2
exec "${ROOT_DIR}/.venv/bin/solo-agent" --skill "${SKILL}" "${DEFAULT_ARGS[@]}" "$@"
