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
import shutil
from tempfile import TemporaryDirectory

from solo_agent.core.config import load_runtime_config
from services.app.netweave_contact_merge import execute as build_contact_merge
from services.app.netweave_decision_queue import execute as build_decision_queue
from services.app.netweave_identity_preview import execute as build_identity_preview
from services.app.netweave_intake import execute as build_intake
from services.app.netweave_merge_review import execute as build_merge_review
from services.app.netweave_operator_review import execute as build_operator_review
from services.app.netweave_outreach_queue import execute as build_outreach_queue
from services.app.netweave_review_closeout import execute as build_review_closeout
from services.app.netweave_review_session import execute as build_review_session
from services.netweave.store import create_contact
from services.netweave.store import record_relationship_decision

cfg = load_runtime_config()
state = dict(cfg.get("state", {}) or {})
db_path = str(state.get("fact_db", "") or "").strip()
if not db_path:
    raise SystemExit("[FAIL] state.fact_db 未配置")
if not Path(db_path).expanduser().exists():
    raise SystemExit(f"[FAIL] fact_db 不存在: {db_path}")

with TemporaryDirectory() as tmp_dir:
    probe_db = Path(tmp_dir) / "fact.db"
    shutil.copy2(Path(db_path).expanduser(), probe_db)

    review = build_operator_review(str(probe_db), limit=5, due_within_days=7)
    queue = build_outreach_queue(str(probe_db), limit=3, due_within_days=7)
    session_payload = build_review_session(str(probe_db), limit=5, due_within_days=7)

    print("== NetWeave Operator Review ==")
    print(review["markdown"])
    print("")
    print("== NetWeave Outreach Sample ==")
    items = list(queue.get("items", []) or [])
    if not items:
        print("当前没有需要起草的触达对象。")
    else:
        first = items[0]
        print(f"{first['full_name']} | channel={first['suggested_channel']} | why={first['why_now']}")
        print(first["draft_message"])

    print("")
    print("== NetWeave Decision Loop Sample ==")
    session = session_payload["session"]
    snapshot = list(session.get("queue_snapshot", []) or [])
    if snapshot:
        first_contact = snapshot[0]
        record_relationship_decision(
            str(probe_db),
            session_id=session["id"],
            contact_id=first_contact["contact_id"],
            decision="watch",
            note="probe: 留作后续观察",
        )
    decision_queue = build_decision_queue(str(probe_db), session_id=session["id"])
    closeout = build_review_closeout(str(probe_db), session_id=session["id"])
    print(decision_queue["markdown"])
    print("")
    print(closeout["markdown"])

    print("")
    print("== NetWeave Intake & Merge Sample ==")
    primary = create_contact(
        str(probe_db),
        full_name="Probe 王伟",
        nickname="Probe 王总",
        relationship_type="partner",
        importance="high",
        primary_channel="email",
    )
    duplicate = create_contact(
        str(probe_db),
        full_name="Probe 王伟",
        relationship_type="partner",
        importance="medium",
        primary_channel="wechat",
    )
    preview = build_identity_preview(
        str(probe_db),
        full_name="Probe 王伟",
        primary_channel="wechat",
    )
    intake = build_intake(
        str(probe_db),
        full_name="Probe 王伟",
        channel="wechat",
        summary="probe: intake relationship signal",
        follow_up_date="2026-04-10",
    )
    merge_review = build_merge_review(str(probe_db), limit=5)
    merge = build_contact_merge(
        str(probe_db),
        source_contact_id=duplicate["id"],
        target_contact_id=primary["id"],
    )
    print(preview["markdown"])
    print("")
    print(intake["markdown"])
    print("")
    print(merge_review["markdown"])
    print("")
    print(merge["markdown"])
PY
