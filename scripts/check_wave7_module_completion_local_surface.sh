#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TMP_DIR="$(mktemp -d)"
trap 'rm -rf "$TMP_DIR"' EXIT

FACT_DB_PATH="$TMP_DIR/fact.db"
HUMAN_NOTES_PATH="$TMP_DIR/human/notes"

mkdir -p "$HUMAN_NOTES_PATH"

cd "$ROOT_DIR"

FACT_DB_PATH="$FACT_DB_PATH" HUMAN_NOTES_PATH="$HUMAN_NOTES_PATH" uv run python - <<'PY'
from __future__ import annotations

from datetime import datetime
import os

from services.app.netweave_review_session import execute as create_review_session
from services.lifelog.habits import check_in_habit, create_habit
from services.lifelog.skill_log import create_skill_entry
from services.lifelog.time_allocation import record_time_block
from services.netweave.store import create_contact, record_interaction
from services.netweave.store import record_relationship_decision as persist_relationship_decision
from services.taskforge.store import create_task, init_task_tables
from solo_agent.control_plane.command_center_bundle import build_command_center_bundle
from solo_agent.control_plane.lifelog_review_hub_bundle import build_lifelog_review_hub_bundle
from solo_agent.control_plane.netweave_operator_review_bundle import build_netweave_operator_review_bundle
from solo_agent.control_plane.server import create_control_plane_server
from solo_agent.tracing.tracer import init_trace_db, save_trace


class FakeFastMCP:
    def __init__(self, name: str, instructions: str = ""):
        self.name = name
        self.instructions = instructions
        self.tools: dict[str, dict] = {}

    def tool(self, *, name: str, description: str):
        def decorator(func):
            self.tools[name] = {
                "description": description,
                "func": func,
            }
            return func

        return decorator


fact_db_path = os.environ["FACT_DB_PATH"]
human_notes_path = os.environ["HUMAN_NOTES_PATH"]
runtime_config = {
    "state": {
        "fact_db": fact_db_path,
        "human_notes": human_notes_path,
    }
}
current = datetime(2026, 4, 11, 13, 0, 0)

init_trace_db(fact_db_path)
init_task_tables(fact_db_path)
save_trace(
    fact_db_path,
    {
        "run_id": "run-wave7-local-smoke",
        "triggered_at": current.isoformat(),
        "skill": "wave7-module-completion",
        "trigger_source": "local-smoke",
        "model": "qwen-test",
        "tool_calls_json": "[]",
        "token_input": 120,
        "token_output": 44,
        "duration_ms": 900,
        "result_summary": "ok",
        "error": None,
    },
)
create_task(
    fact_db_path,
    title="收口 Wave 7 模块 frontdoor",
    priority="P1",
    due_date=current.date().isoformat(),
    now=current,
)
habit = create_habit(
    fact_db_path,
    name="模块 frontdoor 复盘",
    now=current,
)
check_in_habit(
    fact_db_path,
    habit_id=habit["id"],
    checkin_date=current.date().isoformat(),
    now=current,
)
create_skill_entry(
    fact_db_path,
    topic="Wave 7",
    activity_type="learning",
    note="把模块补全面板收进 command center",
    project="solo-infra",
    recorded_at=current,
    now=current,
)
record_time_block(
    fact_db_path,
    category="focus",
    label="Wave 7 local smoke",
    duration_minutes=60,
    recorded_at=current,
    now=current,
)

mentor = create_contact(
    fact_db_path,
    full_name="韩老师",
    relationship_type="mentor",
    importance="high",
    primary_channel="wechat",
    relationship_goal="保持季度同步",
    maintenance_interval_days=14,
    now=datetime(2026, 2, 20, 9, 0, 0),
)
partner = create_contact(
    fact_db_path,
    full_name="魏总",
    relationship_type="partner",
    importance="high",
    primary_channel="email",
    relationship_goal="推进合作排期",
    maintenance_interval_days=21,
    now=datetime(2026, 3, 10, 9, 0, 0),
)
record_interaction(
    fact_db_path,
    contact_id=mentor["id"],
    channel="wechat",
    summary="上次同步了季度进展",
    occurred_at=datetime(2026, 3, 1, 20, 0, 0),
)
record_interaction(
    fact_db_path,
    contact_id=partner["id"],
    channel="email",
    summary="确认本周给合作排期反馈",
    follow_up_date="2026-04-02",
    occurred_at=datetime(2026, 3, 28, 11, 0, 0),
)
review_session = create_review_session(
    fact_db_path,
    limit=5,
    due_within_days=7,
    now=datetime(2026, 4, 3, 9, 0, 0),
)
persist_relationship_decision(
    fact_db_path,
    session_id=review_session["session"]["id"],
    contact_id=partner["id"],
    decision="now",
    note="今天补发合作排期跟进",
    now=datetime(2026, 4, 3, 9, 10, 0),
)

lifelog_bundle = build_lifelog_review_hub_bundle(runtime_config=runtime_config)
assert lifelog_bundle["status"] == "ok"
assert lifelog_bundle["surface"] == "lifelog_review_hub"
assert lifelog_bundle["summary"]["skill_entry_count"] == 1

netweave_bundle = build_netweave_operator_review_bundle(
    runtime_config=runtime_config,
    session_id=review_session["session"]["id"],
    limit=5,
    due_within_days=7,
)
assert netweave_bundle["status"] == "ok"
assert netweave_bundle["surface"] == "netweave_operator_review"
assert netweave_bundle["summary"]["decision_count"] == 1

command_center_bundle = build_command_center_bundle(
    runtime_config=runtime_config,
    session_id=review_session["session"]["id"],
)
assert command_center_bundle["status"] == "ok"
assert command_center_bundle["module_completion_surfaces"]["summary"]["surface_count"] == 4
assert {
    item["surface"] for item in command_center_bundle["module_completion_surfaces"]["items"]
} == {
    "youtube_intake_review",
    "wealthpulse_review",
    "lifelog_review_hub",
    "netweave_operator_review",
}

server = create_control_plane_server(
    fact_db_path=fact_db_path,
    fastmcp_cls=FakeFastMCP,
    runtime_config=runtime_config,
)
assert "lifelog_review_hub_bundle" in server.tools
assert "netweave_operator_review_bundle" in server.tools
assert "contentmill_session_bundle" not in server.tools

lifelog_payload = server.tools["lifelog_review_hub_bundle"]["func"]()
assert lifelog_payload["shared_contract"]["contract_name"] == "lifelog_review_hub_bundle_v1"

netweave_payload = server.tools["netweave_operator_review_bundle"]["func"](
    session_id=review_session["session"]["id"],
    limit=5,
    due_within_days=7,
)
assert netweave_payload["shared_contract"]["contract_name"] == "netweave_operator_review_bundle_v1"

print("[OK] wave7 module completion local surface passed")
PY
