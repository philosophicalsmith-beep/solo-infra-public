#!/bin/bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ROOT_PYTHON="${ROOT_DIR}/.venv/bin/python"

if [ ! -x "${ROOT_PYTHON}" ]; then
  echo "[FAIL] 根目录 Python 不存在: ${ROOT_PYTHON}" >&2
  exit 1
fi

export PYTHONPATH="${ROOT_DIR}/services/src:${ROOT_DIR}/solo-agent/src${PYTHONPATH:+:${PYTHONPATH}}"

"${ROOT_PYTHON}" - <<'PY'
from pathlib import Path
import sys

from solo_agent.core.config import load_runtime_config
from services.app.operator_action_preview import execute

cfg = load_runtime_config()
state = dict(cfg.get("state", {}) or {})
db_path = Path(str(state.get("fact_db", "") or "")).expanduser()
if not str(db_path):
    print("[FAIL] state.fact_db 未配置")
    sys.exit(1)
if not db_path.exists():
    print(f"[FAIL] fact_db 不存在: {db_path}")
    sys.exit(1)

result = execute(str(db_path), limit=5)
required = {
    "generated_at",
    "summary",
    "contract",
    "candidate_actions",
    "remediation",
    "project_feedback",
    "inbox_batch",
    "today_plan",
    "markdown",
}
missing = sorted(required - set(result.keys()))
if missing:
    print(f"[FAIL] action preview 缺少 key: {missing}")
    sys.exit(1)

summary = dict(result.get("summary", {}) or {})
contract = dict(result.get("contract", {}) or {})
if summary.get("read_only") is not True:
    print("[FAIL] summary.read_only 必须为 True")
    sys.exit(1)
if contract.get("read_only") is not True:
    print("[FAIL] contract.read_only 必须为 True")
    sys.exit(1)
if list(contract.get("write_operations", []) or []):
    print("[FAIL] contract.write_operations 必须为空")
    sys.exit(1)

items = list(result.get("candidate_actions", []) or [])
if items:
    top = dict(items[0] or {})
    if top.get("mode") != "preview":
        print("[FAIL] 顶部 candidate action 必须为 preview")
        sys.exit(1)
    if not list(top.get("reason_codes", []) or []):
        print("[FAIL] 顶部 candidate action 的 reason_codes 不能为空")
        sys.exit(1)
    print(
        "top="
        f"{top.get('severity', '?')} "
        f"{top.get('mode', '?')} "
        f"{top.get('title', '')}"
    )
else:
    print("top=none")

print("== Operator Action Preview ==")
print(
    f"summary=total:{summary.get('total_count', '?')} "
    f"high:{summary.get('high_count', '?')} "
    f"medium:{summary.get('medium_count', '?')}"
)
print("[OK] action preview read-only contract 校验通过")
PY
