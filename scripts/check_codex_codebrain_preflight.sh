#!/bin/bash
set -euo pipefail

ROOT_DIR=$(cd "$(dirname "$0")/.." && pwd)

echo "[preflight] 仓库根目录: $ROOT_DIR"

if ! command -v codex >/dev/null 2>&1; then
  echo "[preflight] 未找到 codex CLI"
  exit 1
fi

if ! command -v uv >/dev/null 2>&1; then
  echo "[preflight] 未找到 uv"
  exit 1
fi

echo "[preflight] 检查 CodeBrain 可执行入口..."
uv run --project "$ROOT_DIR" codebrain-mcp --help >/dev/null

echo "[preflight] 检查项目级 Codex MCP 配置..."
(cd "$ROOT_DIR" && codex mcp get codebrain >/dev/null)

echo "[preflight] 检查自动脚本语法..."
bash -n "$ROOT_DIR/scripts/codex-loop.sh"
bash -n "$ROOT_DIR/scripts/constitutional-review-hook.sh"

if [ "${CODEBRAIN_LIVE_SMOKE:-0}" = "1" ]; then
  echo "[preflight] 执行 CodeBrain 活体烟雾测试..."
  bash "$ROOT_DIR/scripts/check_codex_codebrain_live_smoke.sh"
fi

echo "[preflight] CodeBrain + Codex 自动化接入检查通过"