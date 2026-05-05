#!/bin/bash
set -euo pipefail

ROOT_DIR=$(cd "$(dirname "$0")/.." && pwd)
TMP_OUTPUT=$(mktemp)
trap 'rm -f "$TMP_OUTPUT"' EXIT

echo "[generic-mcp-smoke] 仓库根目录: $ROOT_DIR"
echo "[generic-mcp-smoke] 启动 headless codex exec，验证最简单的本地 MCP 探针是否能成功调用..."

if ! (
  cd "$ROOT_DIR" &&
  codex \
    --dangerously-bypass-approvals-and-sandbox \
    -c 'mcp_servers.localprobe.command="uv"' \
    -c 'mcp_servers.localprobe.args=["run","--project",".","python","scripts/codex_mcp_probe_server.py"]' \
    -c 'mcp_servers.localprobe.cwd="."' \
    exec --json \
    'Use the localprobe MCP tool ping. Do not edit files. Respond in exactly one Chinese sentence with the ping result.'
) >"$TMP_OUTPUT" 2>&1; then
  echo "[generic-mcp-smoke] codex exec 运行失败。最近输出如下："
  tail -20 "$TMP_OUTPUT"
  exit 1
fi

if rg '"type":"item.completed".*"type":"mcp_tool_call".*"server":"localprobe".*"status":"completed"' "$TMP_OUTPUT" >/dev/null 2>&1; then
  echo "[generic-mcp-smoke] 最小本地 MCP 探针调用成功，说明 Codex 的通用 MCP 通道可用。"
  exit 0
fi

if rg 'user cancelled MCP tool call' "$TMP_OUTPUT" >/dev/null 2>&1; then
  echo "[generic-mcp-smoke] 最小本地 MCP 探针仍被取消，说明当前 headless 绕过链路也未恢复。最近输出如下："
  tail -40 "$TMP_OUTPUT"
  exit 1
fi

echo "[generic-mcp-smoke] 未检测到成功完成的本地 MCP 探针调用。最近输出如下："
tail -40 "$TMP_OUTPUT"
exit 1
