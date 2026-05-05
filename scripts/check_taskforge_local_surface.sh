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
from shutil import copy2
from tempfile import TemporaryDirectory
import os

from solo_agent.core.config import load_runtime_config
from services.app.taskforge_operator_review import execute

cfg = load_runtime_config()
db_path = Path(cfg["state"]["fact_db"]).expanduser()

print("== TaskForge Local Surface Check ==")
print(f"fact_db={db_path}")

if not db_path.exists():
    raise SystemExit(f"[FAIL] fact_db 不存在: {db_path}")

with TemporaryDirectory(prefix="taskforge-local-surface-") as tmpdir:
    probe_db = Path(tmpdir) / "surface-check.db"
    copy2(db_path, probe_db)
    print(f"probe_db={probe_db}")
    artifact_path = str(os.getenv("TASKFORGE_LOCAL_SURFACE_ARTIFACT", "") or "").strip()

    payload = execute(str(probe_db), limit=5, output_path=artifact_path)
    summary = payload["summary"]
    contract = dict(payload.get("contract", {}) or {})
    readiness = dict(payload.get("readiness", {}) or {})
    required = {
        "generated_at",
        "summary",
        "contract",
        "readiness",
        "dashboard",
        "review",
        "governance",
        "recent_runs",
        "markdown",
    }
    missing = sorted(required - set(payload.keys()))
    if missing:
        raise SystemExit(f"[FAIL] local surface 缺少 key: {missing}")
    if contract.get("read_only") is not True:
        raise SystemExit("[FAIL] contract.read_only 必须为 True")
    if contract.get("fact_db_access") != "read_only":
        raise SystemExit("[FAIL] contract.fact_db_access 必须为 read_only")
    if list(contract.get("write_operations", []) or []):
        raise SystemExit("[FAIL] contract.write_operations 必须为空")
    if readiness.get("status") != "ready":
        raise SystemExit(f"[FAIL] readiness.status 非 ready: {readiness.get('status', '')}")

    print(
        "summary="
        f"open:{summary['open_count']} "
        f"overdue:{summary['overdue_count']} "
        f"inbox:{summary['inbox_new_count']} "
        f"governance:{summary['governance_score']}"
    )
    print("contract=read_only")
    print("readiness=ready")
    if payload.get("artifact"):
        print(f"artifact={payload['artifact']['output_path']}")
    print(payload["markdown"])
PY
