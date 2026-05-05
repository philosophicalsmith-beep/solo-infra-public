#!/bin/bash
set -euo pipefail

# check_operator_mvp_local_surface.sh
# 最小 smoke 检查：确认 Operator MVP Bundle 可以在本地构建并返回正常结构。
# 使用方式：bash scripts/check_operator_mvp_local_surface.sh
# 风险：只读操作，会拷贝 fact_db 到临时目录后操作，不修改任何生产数据。

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ROOT_PYTHON="${ROOT_DIR}/.venv/bin/python"

if [ ! -x "${ROOT_PYTHON}" ]; then
  echo "[FAIL] 根目录 Python 不存在: ${ROOT_PYTHON}" >&2
  exit 1
fi

export PYTHONPATH="${ROOT_DIR}/services/src:${ROOT_DIR}/solo-agent/src${PYTHONPATH:+:${PYTHONPATH}}"
export SOLO_INFRA_REPO_ROOT="${ROOT_DIR}"

"${ROOT_PYTHON}" - <<'PY'
from pathlib import Path
from shutil import copy2
from tempfile import TemporaryDirectory
import json, os, sys

from solo_agent.core.config import load_runtime_config

print("== Operator MVP Local Surface Check ==")

# 1. 读取配置
cfg = load_runtime_config()
db_raw = (cfg.get("state", {}) or {}).get("fact_db", "")
if not db_raw:
    print("[FAIL] state.fact_db 未配置")
    sys.exit(1)

db_path = Path(db_raw).expanduser()
print(f"fact_db={db_path}")

if not db_path.exists():
    print(f"[FAIL] fact_db 不存在: {db_path}")
    sys.exit(1)

# 2. 拷贝到临时目录（只读探测，不碰生产数据）
with TemporaryDirectory(prefix="operator-mvp-surface-") as tmpdir:
    probe_db = Path(tmpdir) / "probe.db"
    copy2(db_path, probe_db)
    print(f"probe_db={probe_db}")

    # 3. 构建 MVP service bundle（底层纯数据聚合）
    from solo_agent.control_plane.operator_mvp_bundle import build_operator_mvp_service_bundle
    # heredoc 中无 __file__，通过环境变量传入 repo_root
    repo_root = os.environ.get("SOLO_INFRA_REPO_ROOT", os.getcwd())

    svc = build_operator_mvp_service_bundle(
        fact_db_path=str(probe_db),
        repo_root=repo_root,
        limit=3,
    )

    # 4. 结构完整性检查
    required_keys = ["generated_at", "summary", "taskforge", "topic_research", "night_closeout", "survival_pack", "markdown"]
    missing = [k for k in required_keys if k not in svc]
    if missing:
        print(f"[FAIL] service bundle 缺少 key: {missing}")
        sys.exit(1)

    summary = svc.get("summary", {}) or {}
    print(
        f"summary="
        f"open:{summary.get('open_count', '?')} "
        f"decision:{summary.get('decision_count', '?')} "
        f"topic_runs:{summary.get('topic_run_count', '?')} "
        f"kb_candidates:{summary.get('pending_kb_candidate_count', '?')} "
        f"missing_assets:{summary.get('missing_asset_count', '?')}"
    )

    # 5. 核心 read-only 契约检查（避免仅打印 markdown）
    night_closeout = dict(svc.get("night_closeout", {}) or {})
    nc_required = {"summary", "contract", "resume_pack", "action_preview", "survival_pack"}
    nc_missing = sorted(nc_required - set(night_closeout.keys()))
    if nc_missing:
        print(f"[FAIL] night_closeout 缺少 key: {nc_missing}")
        sys.exit(1)
    nc_summary = dict(night_closeout.get("summary", {}) or {})
    nc_contract = dict(night_closeout.get("contract", {}) or {})
    if nc_summary.get("read_only") is not True:
        print("[FAIL] night_closeout.summary.read_only 必须为 True")
        sys.exit(1)
    if nc_contract.get("read_only") is not True:
        print("[FAIL] night_closeout.contract.read_only 必须为 True")
        sys.exit(1)
    if list(nc_contract.get("write_operations", []) or []):
        print("[FAIL] night_closeout.contract.write_operations 必须为空")
        sys.exit(1)
    resume_summary = dict(night_closeout.get("resume_pack", {}).get("summary", {}) or {})
    preview_summary = dict(night_closeout.get("action_preview", {}).get("summary", {}) or {})
    if resume_summary.get("read_only") is not True or preview_summary.get("read_only") is not True:
        print("[FAIL] resume_pack/action_preview 的 summary.read_only 必须为 True")
        sys.exit(1)

    # 6. 输出 markdown 摘要
    md = svc.get("markdown", "")
    if md:
        print("---")
        # 只打印前 20 行避免刷屏
        for line in md.splitlines()[:20]:
            print(line)
        if len(md.splitlines()) > 20:
            print(f"... ({len(md.splitlines())} lines total)")
    else:
        print("[WARN] markdown 为空")

    print("---")
    print("[OK] Operator MVP service bundle 结构与 read-only contract 校验通过。")
PY
