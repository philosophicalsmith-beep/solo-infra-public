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
from services.app.operator_decision_queue import execute

cfg = load_runtime_config()
state = dict(cfg.get("state", {}) or {})
db_path = Path(str(state.get("fact_db", "") or "")).expanduser()
if not str(db_path):
    print("[FAIL] state.fact_db 未配置")
    sys.exit(1)
if not db_path.exists():
    print(f"[FAIL] fact_db 不存在: {db_path}")
    sys.exit(1)

result = execute(str(db_path), limit=5, resume_candidates=[], free_windows=[])
required = {
    "generated_at",
    "summary",
    "contract",
    "resume_pack",
    "remediation",
    "schedule",
    "decision_queue",
    "markdown",
}
missing = sorted(required - set(result.keys()))
if missing:
    print(f"[FAIL] decision queue 缺少 key: {missing}")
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

items = list(result.get("decision_queue", []) or [])
if items:
    top = dict(items[0] or {})
    if not list(top.get("reason_codes", []) or []):
        print("[FAIL] 顶部 decision 的 reason_codes 不能为空")
        sys.exit(1)
    print(
        "top="
        f"{top.get('decision_type', '?')} "
        f"{top.get('urgency', '?')} "
        f"{top.get('title', '')}"
    )
else:
    print("top=none")

print("== Operator Decision Queue ==")
print(
    f"summary=total:{summary.get('total_count', '?')} "
    f"high:{summary.get('high_priority_count', '?')} "
    f"resume:{summary.get('resume_now_count', '?')}"
)
print("[OK] decision queue read-only contract 校验通过")
PY
