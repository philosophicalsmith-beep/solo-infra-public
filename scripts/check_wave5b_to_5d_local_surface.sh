#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TMP_DIR="$(mktemp -d)"
trap 'rm -rf "$TMP_DIR"' EXIT

FACT_DB_PATH="$TMP_DIR/fact.db"
ARTIFACT_ROOT="$TMP_DIR/control-plane-artifacts"

mkdir -p "$ARTIFACT_ROOT/resume"

cd "$ROOT_DIR"

cat > "$ARTIFACT_ROOT/resume/latest.json" <<'JSON'
{"contract_name":"control_plane_operator_resume_pack_v1","generated_at":"2026-04-10T23:50:00+0800"}
JSON

FACT_DB_PATH="$FACT_DB_PATH" ARTIFACT_ROOT="$ARTIFACT_ROOT" uv run python - <<'PY'
import json
import os

from solo_agent.control_plane.client_smoke import run_local_client_smoke
from solo_agent.control_plane.command_center_bundle import build_command_center_bundle
from solo_agent.control_plane.read_models import command_center_bundle_data
from solo_agent.control_plane.server import create_control_plane_server


def mail_payload() -> dict:
    return {
        "status": "ok",
        "surface": "mail_triage",
        "write_mode": "preview_only",
        "summary": {"reply_needed_count": 1},
        "triage_results": [],
        "action_candidates": [],
        "recommended_next_steps": [{"tool_name": "mail_triage_status_bundle"}],
    }


def calendar_payload() -> dict:
    return {
        "status": "ok",
        "surface": "calendar_time",
        "write_mode": "read_only",
        "summary": {"event_count": 2},
        "free_busy": {"busy_count": 1},
        "calendar": {"events": []},
        "time_allocation": {"summary": {"focus_minutes": 25}, "items": []},
        "recommended_next_steps": [{"tool_name": "calendar_time_status_bundle"}],
    }


def lifelog_payload() -> dict:
    return {
        "status": "ok",
        "surface": "lifelog_skill",
        "write_mode": "read_only",
        "generated_at": "2026-04-10T23:55:00+08:00",
        "target_date": "2026-04-10",
        "summary": {"entry_count": 3},
        "items": [],
        "top_topics": [],
        "recommended_next_steps": [{"tool_name": "lifelog_skill_status_bundle"}],
    }


def build_command_center_payload(*, runtime_config: dict, artifact_root: str) -> dict:
    return build_command_center_bundle(
        runtime_config=runtime_config,
        artifact_root=artifact_root,
        principal_id="hermes-bot",
        capability_profile="hermes_operator",
        cockpit_name="hermes_operator",
        session_id="session-hermes-1",
        gate_handler=lambda **kwargs: {
            "status": "ok",
            "summary": {"overall_status": "passed"},
            "operator_summary": {"recommended_action": "metadata_gate_passed"},
        },
        actions_handler=lambda **kwargs: {
            "status": "ok",
            "summary": {"pending_approval_count": 0},
            "recommended_tools": [],
        },
        governance_handler=lambda **kwargs: {
            "status": "ok",
            "summary": {"pending_lane_count": 0},
            "recommended_tools": [],
            "recommended_focus_lane": {},
        },
        transcript_handler=lambda fact_db_path, limit=10, audit_handler=None: {
            "status": "unavailable",
            "reason": "trace_schema_not_ready",
            "runs": [],
        },
        resume_bundle_builder=lambda **kwargs: {
            "status": "ok",
            "summary": {"resume_mode": "continue_cli_triage"},
        },
        mail_triage_bundle_builder=lambda **kwargs: mail_payload(),
        calendar_time_bundle_builder=lambda **kwargs: calendar_payload(),
        lifelog_skill_bundle_builder=lambda **kwargs: lifelog_payload(),
    )


fact_db_path = os.environ["FACT_DB_PATH"]
artifact_root = os.environ["ARTIFACT_ROOT"]
runtime_config = {"state": {"fact_db": fact_db_path}}

bundle = build_command_center_payload(
    runtime_config=runtime_config,
    artifact_root=artifact_root,
)
assert bundle["status"] == "ok"
assert bundle["high_frequency_surfaces"]["summary"] == {
    "available_count": 3,
    "surface_count": 3,
}
assert {item["surface"] for item in bundle["high_frequency_surfaces"]["items"]} == {
    "mail_triage",
    "calendar_time",
    "lifelog_skill",
}

payload = command_center_bundle_data(
    runtime_config=runtime_config,
    artifact_root=artifact_root,
    principal_id="hermes-bot",
    capability_profile="hermes_operator",
    cockpit_name="hermes_operator",
    session_id="session-hermes-1",
    bundle_handler=lambda runtime_config, artifact_root="", **kwargs: build_command_center_payload(
        runtime_config=runtime_config,
        artifact_root=artifact_root,
    ),
)
assert payload["shared_contract"]["contract_name"] == "command_center_bundle_v1"
assert payload["operator_surface"]["tool_name"] == "command_center_bundle"
assert payload["high_frequency_surfaces"]["summary"]["available_count"] == 3

smoke = run_local_client_smoke(
    runtime_config=runtime_config,
    profile="metadata-only",
    principal_id="hermes-bot",
    capability_profile="hermes_operator",
    cockpit_name="hermes_operator",
    session_id="session-hermes-1",
    server_builder=lambda **kwargs: create_control_plane_server(
        fastmcp_cls=kwargs["fastmcp_cls"],
        fact_db_path=kwargs["fact_db_path"],
        runtime_config=kwargs["runtime_config"],
        principal_id=kwargs["principal_id"],
        capability_profile=kwargs["capability_profile"],
        cockpit_name=kwargs["cockpit_name"],
        session_id=kwargs["session_id"],
        control_plane_artifact_root=artifact_root,
        command_center_bundle_handler=lambda runtime_config, artifact_root="", **tool_kwargs: build_command_center_payload(
            runtime_config=runtime_config,
            artifact_root=artifact_root or artifact_root,
        ),
        control_plane_operator_gate_handler=lambda runtime_config, profile="metadata-only", max_gap_hours=28, **tool_kwargs: {
            "status": "ok",
            "profile": profile,
            "summary": {"overall_status": "passed", "health_status": "healthy", "failed_tools": []},
            "operator_summary": {
                "recommended_action": "metadata_gate_passed",
                "health_status": "healthy",
                "failed_tools": [],
                "run_id": None,
                "trace_status": None,
                "stop_reason": None,
            },
        },
        daily_briefing_health_handler=lambda fact_db_path, max_gap_hours=28: {
            "status": "healthy",
            "alerts": [],
            "gap_hours": 2.5,
        },
        taskforge_dashboard_handler=lambda fact_db_path, limit=5, since_days=7: {
            "generated_at": "2026-04-10T23:58:00+08:00",
            "drift_alerts": [],
        },
        private_knowledge_base_search_handler=lambda query, **tool_kwargs: {
            "query": query,
            "result_count": 1,
            "results": [{"title": "command center doc"}],
        },
        daily_briefing_dry_run_handler=lambda runtime_config, prompt=None, serial_mode=False, full_window=False, max_batches=2, max_cumulative_tokens=None, **tool_kwargs: {
            "status": "ok",
            "run_id": "run-dry",
            "trace_status": "completed",
            "stop_reason": "completed",
            "result_summary": "ok",
            "final_text": "",
        },
        preview_taskforge_inbox_batch_apply_handler=lambda runtime_config, limit=20, accept_threshold=85, **tool_kwargs: {
            "status": "ok",
            "lane": "taskforge_inbox_batch",
            "parent_run_id": "run-preview",
            "preview": {"summary": {"candidate_accept_count": 1}},
            "approval_request": {"request_id": "req-1"},
            "approval_verdict": {"verdict": "approved"},
            "execution_lease": {"lease_id": "lease-1"},
        },
        topic_research_history_handler=lambda fact_db_path, limit=10, run_type="", locale="": {
            "status": "ok",
            "count": 0,
            "items": [],
        },
        topic_research_run_detail_handler=lambda fact_db_path, run_id: {
            "status": "ok",
            "run": {"run_id": run_id},
        },
        topic_research_findings_handler=lambda fact_db_path, run_id="", topic="", locale="", limit=20: {
            "status": "ok",
            "count": 0,
            "items": [],
        },
        topic_watchlist_registry_handler=lambda fact_db_path, watchlist_set="default", enabled_only=True, limit=20: {
            "status": "ok",
            "watchlist_set": watchlist_set,
            "count": 0,
            "items": [],
        },
        topic_research_kb_candidates_handler=lambda fact_db_path, run_id="", status="", limit=20: {
            "status": "ok",
            "count": 0,
            "items": [],
        },
        monthly_topic_landscape_status_handler=lambda fact_db_path, run_type="", locale="", limit=10: {
            "status": "ok",
            "count": 0,
            "items": [],
        },
        mail_triage_bundle_handler=lambda runtime_config, source="fixture", fixture_dir="", limit=20, unread_only=True, **tool_kwargs: mail_payload(),
        calendar_time_bundle_handler=lambda runtime_config, target_date="", **tool_kwargs: calendar_payload(),
        lifelog_skill_bundle_handler=lambda runtime_config, target_date="", **tool_kwargs: lifelog_payload(),
    ),
)

assert smoke["summary"]["overall_status"] == "passed"
checks_by_tool = {check["tool"]: check for check in smoke["checks"]}
assert checks_by_tool["command_center_bundle"]["ok"] is True
assert checks_by_tool["mail_triage_status_bundle"]["ok"] is True
assert checks_by_tool["calendar_time_status_bundle"]["ok"] is True
assert checks_by_tool["lifelog_skill_status_bundle"]["ok"] is True

print("[OK] wave5b-5d local surface passed")
PY
