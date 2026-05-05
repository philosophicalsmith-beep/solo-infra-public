"""Offline eval helpers for world-intelligence governance decisions."""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timezone
import json
import uuid
from typing import Any, Callable

from services.app.world_intelligence_ingest import connect_world_intelligence_db, init_world_intelligence_tables
from services.sqlite_schema import assert_supported_schema_version, ensure_schema_versions_table, record_schema_version


EvalRunner = Callable[[dict[str, Any]], dict[str, Any]]
WORLD_INTEL_EVAL_SCHEMA_NAME = "services.app.world_intelligence_eval"
WORLD_INTEL_EVAL_SCHEMA_VERSION = 1


def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def init_world_intel_eval_tables(db_path: str) -> None:
    init_world_intelligence_tables(db_path)
    with connect_world_intelligence_db(db_path) as conn:
        ensure_schema_versions_table(conn)
        assert_supported_schema_version(conn, WORLD_INTEL_EVAL_SCHEMA_NAME, WORLD_INTEL_EVAL_SCHEMA_VERSION)
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS world_intel_eval_cases (
                case_id TEXT PRIMARY KEY,
                case_type TEXT NOT NULL,
                input_event_json TEXT NOT NULL DEFAULT '{}',
                candidate_events_json TEXT NOT NULL DEFAULT '[]',
                expected_action_json TEXT NOT NULL DEFAULT '{}',
                source TEXT NOT NULL DEFAULT 'manual',
                created_at TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS world_intel_eval_runs (
                run_id TEXT PRIMARY KEY,
                case_count INTEGER NOT NULL DEFAULT 0,
                passed_count INTEGER NOT NULL DEFAULT 0,
                failed_count INTEGER NOT NULL DEFAULT 0,
                metrics_json TEXT NOT NULL DEFAULT '{}',
                case_results_json TEXT NOT NULL DEFAULT '[]',
                created_at TEXT NOT NULL
            )
            """
        )
        record_schema_version(conn, WORLD_INTEL_EVAL_SCHEMA_NAME, WORLD_INTEL_EVAL_SCHEMA_VERSION)
        conn.commit()


def record_world_intel_eval_case(db_path: str, case: dict[str, Any], *, now: str | None = None) -> dict[str, Any]:
    init_world_intel_eval_tables(db_path)
    case_id = str(case.get("case_id") or "").strip()
    if not case_id:
        raise ValueError("case_id is required")
    timestamp = str(now or _now_iso())
    with connect_world_intelligence_db(db_path) as conn:
        conn.execute(
            """
            INSERT INTO world_intel_eval_cases (
                case_id, case_type, input_event_json, candidate_events_json,
                expected_action_json, source, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(case_id) DO UPDATE SET
                case_type = excluded.case_type,
                input_event_json = excluded.input_event_json,
                candidate_events_json = excluded.candidate_events_json,
                expected_action_json = excluded.expected_action_json,
                source = excluded.source
            """,
            (
                case_id,
                str(case.get("case_type") or case.get("expected_action", {}).get("action_type") or "").strip(),
                json.dumps(dict(case.get("input_event") or {}), ensure_ascii=False, sort_keys=True),
                json.dumps(list(case.get("candidate_events") or []), ensure_ascii=False, sort_keys=True),
                json.dumps(dict(case.get("expected_action") or {}), ensure_ascii=False, sort_keys=True),
                str(case.get("source") or "manual").strip() or "manual",
                timestamp,
            ),
        )
        conn.commit()
    return {"status": "ok", "case_id": case_id}


def run_world_intel_governance_eval(
    db_path: str,
    *,
    llm_runner: EvalRunner | None = None,
    limit: int = 100,
    now: str | None = None,
) -> dict[str, Any]:
    init_world_intel_eval_tables(db_path)
    timestamp = str(now or _now_iso())
    runner = llm_runner or _default_noop_runner
    with connect_world_intelligence_db(db_path, read_only=True) as conn:
        rows = conn.execute(
            """
            SELECT case_id, case_type, input_event_json, candidate_events_json, expected_action_json, source, created_at
            FROM world_intel_eval_cases
            ORDER BY created_at ASC, case_id ASC
            LIMIT ?
            """,
            (max(int(limit or 0), 1),),
        ).fetchall()

    case_results: list[dict[str, Any]] = []
    for row in rows:
        payload = {
            "case_id": str(row[0] or ""),
            "case_type": str(row[1] or ""),
            "input_event": _loads_json_object(row[2]),
            "candidate_events": _loads_json_array(row[3]),
            "expected_action": _loads_json_object(row[4]),
            "source": str(row[5] or ""),
        }
        actual = dict(runner(payload) or {})
        comparison = _compare_actions(expected=payload["expected_action"], actual=actual)
        case_results.append(
            {
                "case_id": payload["case_id"],
                "case_type": payload["case_type"],
                "passed": not comparison,
                "expected_action": payload["expected_action"],
                "actual_action": actual,
                "mismatches": comparison,
            }
        )

    passed_count = sum(1 for item in case_results if item["passed"])
    failed_count = len(case_results) - passed_count
    metrics = _build_metrics(case_results)
    run_id = "wie_" + uuid.uuid4().hex[:12]
    with connect_world_intelligence_db(db_path) as conn:
        conn.execute(
            """
            INSERT INTO world_intel_eval_runs (
                run_id, case_count, passed_count, failed_count,
                metrics_json, case_results_json, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                run_id,
                len(case_results),
                passed_count,
                failed_count,
                json.dumps(metrics, ensure_ascii=False, sort_keys=True),
                json.dumps(case_results, ensure_ascii=False, sort_keys=True),
                timestamp,
            ),
        )
        conn.commit()
    return {
        "status": "ok",
        "run_id": run_id,
        "case_count": len(case_results),
        "passed_count": passed_count,
        "failed_count": failed_count,
        "metrics": metrics,
        "case_results": case_results,
    }


def summarize_world_intel_eval_report(db_path: str, *, limit: int = 20) -> dict[str, Any]:
    init_world_intel_eval_tables(db_path)
    with connect_world_intelligence_db(db_path, read_only=True) as conn:
        rows = conn.execute(
            """
            SELECT run_id, case_count, passed_count, failed_count, metrics_json, created_at
            FROM world_intel_eval_runs
            ORDER BY created_at DESC, run_id DESC
            LIMIT ?
            """,
            (max(int(limit or 0), 1),),
        ).fetchall()
    runs = [
        {
            "run_id": str(row[0] or ""),
            "case_count": int(row[1] or 0),
            "passed_count": int(row[2] or 0),
            "failed_count": int(row[3] or 0),
            "metrics": _loads_json_object(row[4]),
            "created_at": str(row[5] or ""),
        }
        for row in rows
    ]
    return {
        "status": "ok",
        "run_count": len(runs),
        "latest_run": runs[0] if runs else {},
        "runs": runs,
    }


def _default_noop_runner(payload: dict[str, Any]) -> dict[str, Any]:
    event = dict(payload.get("input_event") or {})
    return {"action_type": "noop", "source_event_id": str(event.get("event_id") or "")}


def _compare_actions(*, expected: dict[str, Any], actual: dict[str, Any]) -> list[str]:
    expected_action = _normalize_action_type(expected.get("action_type"))
    actual_action = _normalize_action_type(actual.get("action_type"))
    mismatches: list[str] = []
    if expected_action != actual_action:
        mismatches.append("action_type")
        return mismatches
    keys_by_action = {
        "merge": ["source_event_id", "target_event_id"],
        "relink_as_increment": ["source_event_id", "target_event_id"],
        "reclassify": ["source_event_id", "new_geo", "new_category", "new_importance"],
        "canonical_title_fix": ["source_event_id", "new_title_cn", "canonical_title_cn"],
        "noop": ["source_event_id"],
    }
    for key in keys_by_action.get(expected_action, ["source_event_id"]):
        expected_value = str(expected.get(key) or "").strip()
        if not expected_value:
            continue
        actual_value = str(actual.get(key) or "").strip()
        if actual_value != expected_value:
            mismatches.append(key)
    return mismatches


def _build_metrics(case_results: list[dict[str, Any]]) -> dict[str, Any]:
    total = len(case_results)
    passed = sum(1 for item in case_results if item["passed"])
    by_expected: dict[str, dict[str, int]] = defaultdict(lambda: {"total": 0, "passed": 0, "failed": 0})
    for item in case_results:
        action_type = _normalize_action_type(dict(item.get("expected_action") or {}).get("action_type"))
        bucket = by_expected[action_type or "unknown"]
        bucket["total"] += 1
        if item["passed"]:
            bucket["passed"] += 1
        else:
            bucket["failed"] += 1
    return {
        "total": total,
        "passed": passed,
        "failed": total - passed,
        "accuracy": 0.0 if total == 0 else passed / total,
        "by_expected_action": {key: dict(value) for key, value in sorted(by_expected.items())},
    }


def _normalize_action_type(value: Any) -> str:
    action = str(value or "").strip().lower()
    return "relink_as_increment" if action == "relink" else action


def _loads_json_object(value: Any) -> dict[str, Any]:
    try:
        payload = json.loads(value or "{}")
    except (TypeError, json.JSONDecodeError):
        return {}
    return dict(payload or {}) if isinstance(payload, dict) else {}


def _loads_json_array(value: Any) -> list[Any]:
    try:
        payload = json.loads(value or "[]")
    except (TypeError, json.JSONDecodeError):
        return []
    return list(payload or []) if isinstance(payload, list) else []
