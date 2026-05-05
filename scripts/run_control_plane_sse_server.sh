#!/usr/bin/env bash
# 启动 control-plane MCP server over SSE transport
# 用途：让远程客户端（Hermes / Claude Code / Codex）通过 HTTP 连接基座
#
# 用法：
#   bash scripts/run_control_plane_sse_server.sh          # 默认 0.0.0.0:8765
#   bash scripts/run_control_plane_sse_server.sh 9000     # 自定义端口

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
REPO_ROOT="$(dirname "$SCRIPT_DIR")"
PORT="${CONTROL_PLANE_SSE_PORT:-8765}"
HOST="${CONTROL_PLANE_SSE_HOST:-0.0.0.0}"

ARGS=("$@")
if [ "${#ARGS[@]}" -gt 0 ] && [[ "${ARGS[0]}" != --* ]]; then
  PORT="${ARGS[0]}"
  ARGS=("${ARGS[@]:1}")
fi

has_flag() {
  local expected="$1"
  local arg
  for arg in "${ARGS[@]}"; do
    if [ "$arg" = "$expected" ]; then
      return 0
    fi
  done
  return 1
}

CMD=(bash "${REPO_ROOT}/scripts/run_control_plane_server.sh" --transport sse)
if ! has_flag "--host"; then
  CMD+=(--host "$HOST")
fi
if ! has_flag "--port"; then
  CMD+=(--port "$PORT")
fi
CMD+=("${ARGS[@]}")

echo "[solo-infra] 启动 control-plane SSE server via base runner: ${HOST}:${PORT}" >&2
exec "${CMD[@]}"
