"""SQLite-backed runtime tracing helpers.

Spine S1 owner: Runtime Ledger.
This module is the code owner for persisted runtime traces, resume provenance,
continuation metadata, and operator-facing ledger reads.
"""

import json
from pathlib import Path
import sqlite3

from services.sqlite_schema import (
    assert_supported_schema_version,
    ensure_table_column,
    ensure_schema_versions_table,
    record_schema_version,
)
from solo_agent.core.fact_db import connect_fact_db


TRACE_SCHEMA_NAME = "solo_agent.traces"
TRACE_SCHEMA_VERSION = 6
RESUME_RECOVERY_STATUSES = frozenset({"incomplete", "failed", "timeout", "interrupted", "blocked"})


def init_trace_db(db_path: str) -> None:
    """Initialize the trace table."""
    path = Path(db_path).expanduser()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = connect_fact_db(str(path), busy_timeout_ms=5000)
    ensure_schema_versions_table(conn)
    assert_supported_schema_version(conn, TRACE_SCHEMA_NAME, TRACE_SCHEMA_VERSION)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS traces (
            run_id TEXT PRIMARY KEY,
            triggered_at TEXT NOT NULL,
            skill TEXT NOT NULL,
            trigger_source TEXT NOT NULL,
            model TEXT NOT NULL,
            tool_calls_json TEXT,
            token_input INTEGER,
            token_output INTEGER,
            duration_ms INTEGER,
            status TEXT DEFAULT 'completed',
            stop_reason TEXT DEFAULT '',
            recovery_point_json TEXT DEFAULT '{}',
            resume_context_json TEXT DEFAULT '{}',
            transcript_json TEXT DEFAULT '[]',
            continuation_entrypoint_json TEXT DEFAULT '{}',
            tool_state_snapshot_json TEXT DEFAULT '{}',
            round_count INTEGER,
            tool_call_count INTEGER DEFAULT 0,
            current_phase TEXT DEFAULT '',
            result_summary TEXT,
            error TEXT,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        )
    """)
    ensure_table_column(conn, "traces", "status", "TEXT DEFAULT 'completed'")
    ensure_table_column(conn, "traces", "stop_reason", "TEXT DEFAULT ''")
    ensure_table_column(conn, "traces", "recovery_point_json", "TEXT DEFAULT '{}'")
    ensure_table_column(conn, "traces", "resume_context_json", "TEXT DEFAULT '{}'")
    ensure_table_column(conn, "traces", "transcript_json", "TEXT DEFAULT '[]'")
    ensure_table_column(conn, "traces", "continuation_entrypoint_json", "TEXT DEFAULT '{}'")
    ensure_table_column(conn, "traces", "tool_state_snapshot_json", "TEXT DEFAULT '{}'")
    ensure_table_column(conn, "traces", "round_count", "INTEGER")
    ensure_table_column(conn, "traces", "tool_call_count", "INTEGER DEFAULT 0")
    ensure_table_column(conn, "traces", "current_phase", "TEXT DEFAULT ''")
    record_schema_version(conn, TRACE_SCHEMA_NAME, TRACE_SCHEMA_VERSION)
    conn.commit()
    conn.close()


def save_trace(db_path: str, payload: dict) -> None:
    """Insert or replace a trace row."""
    path = Path(db_path).expanduser()
    conn = connect_fact_db(str(path))
    conn.execute(
        """
        INSERT OR REPLACE INTO traces (
            run_id, triggered_at, skill, trigger_source, model, tool_calls_json,
            token_input, token_output, duration_ms, status, stop_reason,
            recovery_point_json, resume_context_json, transcript_json, continuation_entrypoint_json,
            tool_state_snapshot_json,
            round_count, tool_call_count, current_phase, result_summary, error
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            payload["run_id"],
            payload["triggered_at"],
            payload["skill"],
            payload["trigger_source"],
            payload.get("model", ""),
            payload.get("tool_calls_json", "[]"),
            payload.get("token_input"),
            payload.get("token_output"),
            payload.get("duration_ms"),
            payload.get("status", "completed"),
            payload.get("stop_reason", ""),
            payload.get("recovery_point_json", "{}"),
            payload.get("resume_context_json", "{}"),
            payload.get("transcript_json", "[]"),
            payload.get("continuation_entrypoint_json", "{}"),
            payload.get("tool_state_snapshot_json", "{}"),
            payload.get("round_count"),
            payload.get("tool_call_count", 0),
            payload.get("current_phase", ""),
            payload.get("result_summary", ""),
            payload.get("error"),
        ),
    )
    conn.commit()
    conn.close()


def list_runs(db_path: str, limit: int = 20) -> list[dict]:
    """List recent trace rows."""
    path = Path(db_path).expanduser()
    conn = connect_fact_db(str(path))
    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        "SELECT * FROM traces ORDER BY triggered_at DESC LIMIT ?",
        (limit,),
    ).fetchall()
    conn.close()
    return [_decorate_trace_row(dict(row)) for row in rows]


def list_resume_runs(
    db_path: str,
    *,
    source_run_id: str | None = None,
    limit: int = 20,
) -> list[dict]:
    """List recent controlled resume runs, optionally scoped to one source run."""
    path = Path(db_path).expanduser()
    conn = connect_fact_db(str(path))
    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        "SELECT * FROM traces WHERE trigger_source = 'cli-resume' ORDER BY triggered_at DESC",
    ).fetchall()
    conn.close()
    decorated_rows = [_decorate_trace_row(dict(row)) for row in rows]
    if source_run_id:
        decorated_rows = [
            row for row in decorated_rows if str(row.get("resume_source_run_id", "") or "") == source_run_id
        ]
    return decorated_rows[:limit]


def list_incomplete_runs(
    db_path: str,
    *,
    run_id: str | None = None,
    limit: int = 20,
) -> list[dict]:
    """List incomplete trace rows with parsed recovery metadata."""
    path = Path(db_path).expanduser()
    conn = connect_fact_db(str(path))
    conn.row_factory = sqlite3.Row
    if run_id:
        rows = conn.execute(
            "SELECT * FROM traces WHERE status = 'incomplete' AND run_id = ? ORDER BY triggered_at DESC LIMIT 1",
            (run_id,),
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT * FROM traces WHERE status = 'incomplete' ORDER BY triggered_at DESC LIMIT ?",
            (limit,),
        ).fetchall()
    conn.close()
    return [_decorate_trace_row(dict(row)) for row in rows]


def build_resume_candidate_from_trace_row(row: dict, *, retry_count: int = 0) -> dict | None:
    """Adapt one recoverable trace row into the Spine resume-policy candidate contract."""
    normalized_row = dict(row or {})
    status = str(normalized_row.get("status", "") or "").strip().lower()
    if status not in RESUME_RECOVERY_STATUSES:
        return None

    run_id = str(normalized_row.get("run_id", "") or "").strip()
    if not run_id:
        return None

    resume_context = dict(normalized_row.get("resume_context") or {})
    recovery_point = normalized_row.get("recovery_point") or {}
    resume_key = str(resume_context.get("skill", "") or run_id).strip() or run_id
    updated_at = str(
        normalized_row.get("updated_at")
        or normalized_row.get("triggered_at")
        or normalized_row.get("created_at")
        or ""
    ).strip()
    return {
        "run_id": run_id,
        "resume_key": resume_key,
        "status": status,
        "updated_at": updated_at,
        "retry_count": max(int(retry_count or 0), 0),
        "recovery_point": _serialize_resume_recovery_point(recovery_point),
        "resume_context": resume_context,
        "stop_reason": str(normalized_row.get("stop_reason", "") or "").strip(),
        "current_phase": str(normalized_row.get("current_phase", "") or "").strip(),
    }


def list_resume_recovery_candidates(
    db_path: str,
    *,
    run_id: str | None = None,
    limit: int = 20,
) -> list[dict]:
    """List recoverable trace rows as resume-policy candidates with retry counts."""
    path = Path(db_path).expanduser()
    conn = connect_fact_db(str(path))
    conn.row_factory = sqlite3.Row
    normalized_limit = max(int(limit or 20), 1)
    if run_id:
        rows = conn.execute(
            "SELECT * FROM traces WHERE run_id = ? LIMIT 1",
            (run_id,),
        ).fetchall()
    else:
        placeholders = ",".join("?" for _ in RESUME_RECOVERY_STATUSES)
        rows = conn.execute(
            f"SELECT * FROM traces WHERE status IN ({placeholders}) ORDER BY triggered_at DESC LIMIT ?",
            (*sorted(RESUME_RECOVERY_STATUSES), normalized_limit),
        ).fetchall()
    conn.close()

    candidates: list[dict] = []
    for row in rows:
        decorated = _decorate_trace_row(dict(row))
        resume_runs = list_resume_runs(db_path, source_run_id=str(decorated.get("run_id", "") or ""), limit=50)
        retry_count = len(resume_runs)
        latest_resume_attempt_at = ""
        if resume_runs:
            latest_resume_attempt_at = str(
                resume_runs[0].get("triggered_at")
                or resume_runs[0].get("created_at")
                or ""
            ).strip()
        candidate = build_resume_candidate_from_trace_row(
            {
                **decorated,
                "updated_at": latest_resume_attempt_at or decorated.get("updated_at") or decorated.get("triggered_at"),
            },
            retry_count=retry_count,
        )
        if candidate is not None:
            candidates.append(candidate)
    return candidates[:normalized_limit]


def list_resume_recovery_runs(
    db_path: str,
    *,
    run_id: str | None = None,
    run_ids: list[str] | None = None,
    limit: int = 20,
) -> list[dict]:
    """List recoverable trace rows across all non-terminal resume statuses."""
    path = Path(db_path).expanduser()
    conn = connect_fact_db(str(path))
    conn.row_factory = sqlite3.Row
    normalized_limit = max(int(limit or 20), 1)
    if run_id:
        placeholders = ",".join("?" for _ in RESUME_RECOVERY_STATUSES)
        rows = conn.execute(
            f"SELECT * FROM traces WHERE run_id = ? AND status IN ({placeholders}) LIMIT 1",
            (run_id, *sorted(RESUME_RECOVERY_STATUSES)),
        ).fetchall()
    elif run_ids:
        normalized_run_ids = [str(item or "").strip() for item in run_ids if str(item or "").strip()]
        if not normalized_run_ids:
            rows = []
        else:
            id_placeholders = ",".join("?" for _ in normalized_run_ids)
            status_placeholders = ",".join("?" for _ in RESUME_RECOVERY_STATUSES)
            rows = conn.execute(
                f"SELECT * FROM traces WHERE run_id IN ({id_placeholders}) AND status IN ({status_placeholders})",
                (*normalized_run_ids, *sorted(RESUME_RECOVERY_STATUSES)),
            ).fetchall()
    else:
        placeholders = ",".join("?" for _ in RESUME_RECOVERY_STATUSES)
        rows = conn.execute(
            f"SELECT * FROM traces WHERE status IN ({placeholders}) ORDER BY triggered_at DESC LIMIT ?",
            (*sorted(RESUME_RECOVERY_STATUSES), normalized_limit),
        ).fetchall()
    conn.close()
    return [_decorate_trace_row(dict(row)) for row in rows]


def _decorate_trace_row(row: dict) -> dict:
    result = dict(row)
    result["recovery_point"] = _load_json_payload(result.get("recovery_point_json"), {})
    result["resume_context"] = _load_json_payload(result.get("resume_context_json"), {})
    result["transcript"] = _load_json_list(result.get("transcript_json"))
    result["continuation_entrypoint"] = _load_json_payload(result.get("continuation_entrypoint_json"), {})
    result["continuation_entrypoint"] = _normalize_continuation_entrypoint(result["continuation_entrypoint"])
    result["tool_state_snapshot"] = _load_json_payload(result.get("tool_state_snapshot_json"), {})
    result["recovery_point_recorded"] = bool(result["recovery_point"])
    result["resume_context_recorded"] = bool(result["resume_context"])
    result["transcript_recorded"] = bool(result["transcript"])
    result["continuation_entrypoint_recorded"] = bool(result["continuation_entrypoint"])
    result["tool_state_snapshot_recorded"] = bool(result["tool_state_snapshot"])
    result["resume_source_run_id"] = str(result["resume_context"].get("resume_source_run_id", "") or "")
    result["resume_mode"] = str(result["resume_context"].get("resume_mode", "") or "")
    result["is_resume_run"] = bool(result["resume_source_run_id"])
    snapshot_summary = _build_snapshot_coverage_summary(result)
    result.update(snapshot_summary)
    result["restart_blockers"] = _build_restart_blockers(result)
    result["restart_ready"] = not result["restart_blockers"]
    result["continuation_blockers"] = _build_continuation_blockers(result)
    result["continuation_ready"] = not result["continuation_blockers"]
    return result


def _build_restart_blockers(row: dict) -> list[str]:
    blockers: list[str] = []
    if not row.get("resume_context_recorded"):
        blockers.append("resume_context_missing")
    if not row.get("recovery_point_recorded"):
        blockers.append("recovery_point_missing")
    if row.get("resume_context_recorded"):
        skill = str((row.get("resume_context") or {}).get("skill", "") or "").strip()
        if not skill:
            blockers.append("resume_skill_missing")
    return blockers


def _build_continuation_blockers(row: dict) -> list[str]:
    blockers: list[str] = []
    if not row.get("transcript_recorded"):
        blockers.append("transcript_missing")
    if not row.get("continuation_entrypoint_recorded"):
        blockers.append("continuation_entrypoint_missing")
    if blockers:
        return blockers

    if not row.get("pending_tool_contracts_valid", False):
        blockers.append("pending_tool_contracts_missing")
        return blockers

    if not row.get("snapshot_valid", True):
        blockers.append("tool_state_snapshot_invalid")

    missing_snapshot_tools = list(row.get("missing_snapshot_tools") or [])
    incomplete_snapshot_fields_by_tool = dict(row.get("missing_snapshot_fields_by_tool") or {})
    for tool_name in missing_snapshot_tools:
        blockers.append(f"tool_state_snapshot_missing:{tool_name}")
    for tool_name, fields in incomplete_snapshot_fields_by_tool.items():
        if not fields:
            continue
        blockers.append(f"tool_state_snapshot_incomplete:{tool_name}:{','.join(fields)}")
    return blockers


def _build_snapshot_coverage_summary(row: dict) -> dict:
    continuation_entrypoint = dict(row.get("continuation_entrypoint") or {})
    pending_tool_call_ids = [
        str(tool_call_id or "").strip()
        for tool_call_id in list(continuation_entrypoint.get("pending_tool_call_ids") or [])
        if str(tool_call_id or "").strip()
    ]
    pending_tool_contracts = continuation_entrypoint.get("pending_tool_contracts") or {}
    pending_tool_contracts_valid = isinstance(pending_tool_contracts, dict)
    if not pending_tool_contracts_valid:
        pending_tool_contracts = {}

    missing_contract_ids = [
        tool_call_id
        for tool_call_id in pending_tool_call_ids
        if not isinstance(pending_tool_contracts.get(tool_call_id), dict)
    ]

    pending_snapshot_required_tool_names: list[str] = []
    snapshot_required_ids: list[str] = []
    if not missing_contract_ids:
        for tool_call_id in pending_tool_call_ids:
            contract = dict(pending_tool_contracts.get(tool_call_id) or {})
            if str(contract.get("continuation_mode", "") or "") == "replay_safe":
                continue
            snapshot_required_ids.append(tool_call_id)
            tool_name = str(contract.get("tool_name", "") or "").strip() or tool_call_id
            if tool_name not in pending_snapshot_required_tool_names:
                pending_snapshot_required_tool_names.append(tool_name)

    tool_state_snapshot = dict(row.get("tool_state_snapshot") or {})
    snapshot_version = tool_state_snapshot.get("version")
    tool_state_calls = tool_state_snapshot.get("tool_calls") or {}
    snapshot_valid = True
    if tool_state_snapshot:
        if snapshot_version != 1:
            snapshot_valid = False
        if not isinstance(tool_state_calls, dict):
            snapshot_valid = False
            tool_state_calls = {}
    elif not isinstance(tool_state_calls, dict):
        tool_state_calls = {}

    missing_snapshot_tools: list[str] = []
    incomplete_snapshot_tools: list[str] = []
    missing_snapshot_fields_by_tool: dict[str, list[str]] = {}
    if snapshot_required_ids:
        for tool_call_id in snapshot_required_ids:
            contract = dict(pending_tool_contracts.get(tool_call_id) or {})
            tool_name = str(contract.get("tool_name", "") or "").strip() or tool_call_id
            snapshot_entry = tool_state_calls.get(tool_call_id)
            if not snapshot_valid or not isinstance(snapshot_entry, dict):
                if tool_name not in missing_snapshot_tools:
                    missing_snapshot_tools.append(tool_name)
                continue

            required_fields = [
                str(field or "").strip()
                for field in list(contract.get("snapshot_fields_required") or [])
                if str(field or "").strip()
            ]
            missing_fields = [field for field in required_fields if field not in snapshot_entry]
            if not missing_fields:
                continue
            if tool_name not in incomplete_snapshot_tools:
                incomplete_snapshot_tools.append(tool_name)
            missing_snapshot_fields_by_tool[tool_name] = missing_fields

    return {
        "pending_tool_contracts_valid": not missing_contract_ids and pending_tool_contracts_valid,
        "pending_snapshot_required_tools": pending_snapshot_required_tool_names,
        "missing_snapshot_tools": missing_snapshot_tools,
        "incomplete_snapshot_tools": incomplete_snapshot_tools,
        "missing_snapshot_fields_by_tool": missing_snapshot_fields_by_tool,
        "snapshot_valid": snapshot_valid,
        "snapshot_ready": bool(snapshot_valid and not missing_snapshot_tools and not incomplete_snapshot_tools),
    }


def _normalize_continuation_entrypoint(entrypoint: dict) -> dict:
    normalized = dict(entrypoint or {})
    if not normalized:
        return {}
    pending_tool_contracts = normalized.get("pending_tool_contracts") or {}
    if not isinstance(pending_tool_contracts, dict):
        normalized["pending_tool_contracts"] = {}
        return normalized
    normalized_contracts: dict[str, dict] = {}
    for tool_call_id, contract in pending_tool_contracts.items():
        if not isinstance(contract, dict):
            continue
        tool_name = str(contract.get("tool_name", "") or "").strip()
        kind = str(contract.get("kind", "") or "").strip()
        continuation_mode = str(contract.get("continuation_mode", "") or "").strip()
        snapshot_fields_required = contract.get("snapshot_fields_required")
        if not isinstance(snapshot_fields_required, list):
            snapshot_fields_required = _default_snapshot_fields_required(continuation_mode)
        normalized_contracts[str(tool_call_id)] = {
            **contract,
            "tool_name": tool_name,
            "kind": kind,
            "continuation_mode": continuation_mode,
            "snapshot_fields_required": [
                str(field or "").strip()
                for field in snapshot_fields_required
                if str(field or "").strip()
            ],
        }
    normalized["pending_tool_contracts"] = normalized_contracts
    return normalized


def _default_snapshot_fields_required(continuation_mode: str) -> list[str]:
    if continuation_mode == "snapshot_required":
        return ["args", "result", "round", "phase"]
    return []


def _load_json_payload(raw_value: object, default: dict) -> dict:
    text = str(raw_value or "").strip()
    if not text:
        return dict(default)
    try:
        loaded = json.loads(text)
    except json.JSONDecodeError:
        return dict(default)
    if not isinstance(loaded, dict):
        return dict(default)
    return loaded


def _load_json_list(raw_value: object) -> list[dict]:
    text = str(raw_value or "").strip()
    if not text:
        return []
    try:
        loaded = json.loads(text)
    except json.JSONDecodeError:
        return []
    if not isinstance(loaded, list):
        return []
    return [item for item in loaded if isinstance(item, dict)]


def _serialize_resume_recovery_point(recovery_point: object) -> str:
    if isinstance(recovery_point, str):
        return recovery_point.strip()
    if not recovery_point:
        return ""
    return json.dumps(recovery_point, ensure_ascii=False, sort_keys=True)
