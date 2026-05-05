#!/bin/bash
set -euo pipefail

ROOT_DIR=$(cd "$(dirname "$0")/.." && pwd)
TMP_OUTPUT=$(mktemp)
trap 'rm -f "$TMP_OUTPUT"' EXIT

echo "[live-smoke] 仓库根目录: $ROOT_DIR"
echo "[live-smoke] 启动 headless codex exec，验证是否真的发生成功的 CodeBrain MCP 调用..."

if ! (
  cd "$ROOT_DIR" &&
  codex --dangerously-bypass-approvals-and-sandbox exec --json \
    'Use the CodeBrain MCP tool check_health for the current workspace. Do not edit files. Respond in exactly one Chinese sentence.'
) >"$TMP_OUTPUT" 2>&1; then
  echo "[live-smoke] codex exec 运行失败。最近输出如下："
  tail -20 "$TMP_OUTPUT"
  exit 1
fi

if rg '"type":"item.completed".*"type":"mcp_tool_call".*"server":"codebrain".*"status":"completed"' "$TMP_OUTPUT" >/dev/null 2>&1; then
  echo "[live-smoke] CodeBrain MCP 调用成功，自动化链路可真实使用。"
  exit 0
fi

if rg 'user cancelled MCP tool call' "$TMP_OUTPUT" >/dev/null 2>&1; then
  echo "[live-smoke] CodeBrain MCP 调用仍被取消；这说明当前 headless 绕过链路也未恢复。最近输出如下："
  tail -40 "$TMP_OUTPUT"
  exit 1
fi

echo "[live-smoke] 未检测到成功完成的 CodeBrain MCP 调用。最近输出如下："
tail -40 "$TMP_OUTPUT"
exit 1