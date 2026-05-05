"""Archive commit audit helpers for fact_store."""

import json
from pathlib import Path
import sqlite3

from solo_agent.core.fact_db import connect_fact_db


def record_shadow_daily_commit_run(
    db_path: str,
    parent_run_id: str,
    skill: str,
    summary: dict,
    items: list[dict],
) -> None:
    """Persist one shadow parent commit plan plus per-event final output rows."""
    conn = connect_fact_db(str(Path(db_path).expanduser()))
    conn.execute("DELETE FROM shadow_daily_commit_items WHERE parent_run_id = ?", (parent_run_id,))
    values = (
        parent_run_id,
        skill,
        str(summary.get("publish_preview_text", "") or ""),
        1 if summary.get("publish_ready") else 0,
        str(summary.get("publish_health_state", "") or ""),
        json.dumps(summary.get("publish_blockers", []), ensure_ascii=False),
        json.dumps(summary.get("publish_warnings", []), ensure_ascii=False),
        1 if summary.get("readback_ready") else 0,
        str(summary.get("readback_health_state", "") or ""),
        json.dumps(summary.get("readback_blockers", []), ensure_ascii=False),
        json.dumps(summary.get("readback_warnings", []), ensure_ascii=False),
        1 if summary.get("settlement_ready") else 0,
        str(summary.get("settlement_health_state", "") or ""),
        json.dumps(summary.get("settlement_blockers", []), ensure_ascii=False),
        json.dumps(summary.get("settlement_warnings", []), ensure_ascii=False),
        1 if summary.get("archive_ready") else 0,
        str(summary.get("archive_health_state", "") or ""),
        json.dumps(summary.get("archive_blockers", []), ensure_ascii=False),
        json.dumps(summary.get("archive_warnings", []), ensure_ascii=False),
        int(summary.get("publish_limit", 0) or 0),
        int(summary.get("planned_batch_count", 0) or 0),
        int(summary.get("selected_batch_count", 0) or 0),
        int(summary.get("unprocessed_batch_count", 0) or 0),
        int(summary.get("processed_event_count", 0) or 0),
        int(summary.get("final_candidate_count", 0) or 0),
        int(summary.get("final_event_count", 0) or 0),
        int(summary.get("would_publish_count", 0) or 0),
        int(summary.get("publish_deferred_count", 0) or 0),
        int(summary.get("would_settle_event_count", 0) or 0),
        int(summary.get("published_settle_event_count", 0) or 0),
        int(summary.get("deferred_settle_event_count", 0) or 0),
        int(summary.get("would_readback_article_count", 0) or 0),
        int(summary.get("published_readback_article_count", 0) or 0),
        int(summary.get("published_incremental_hold_count", 0) or 0),
        int(summary.get("deferred_readback_article_count", 0) or 0),
        int(summary.get("would_archive_count", 0) or 0),
        int(summary.get("published_archive_count", 0) or 0),
        int(summary.get("deferred_archive_count", 0) or 0),
        int(summary.get("batch_watch_count", 0) or 0),
        int(summary.get("batch_attention_count", 0) or 0),
        int(summary.get("batch_error_count", 0) or 0),
        1 if summary.get("commit_ready") else 0,
        str(summary.get("health_state", "") or ""),
        json.dumps(summary.get("health_signals", []), ensure_ascii=False),
        str(summary.get("failure_stage", "") or ""),
        1 if summary.get("publish_applied") else 0,
        str(summary.get("publish_delivery_mode", "") or ""),
        str(summary.get("publish_applied_at", "") or ""),
        str(summary.get("publish_error", "") or ""),
        1 if summary.get("readback_applied") else 0,
        str(summary.get("readback_delivery_mode", "") or ""),
        str(summary.get("readback_applied_at", "") or ""),
        str(summary.get("readback_error", "") or ""),
        1 if summary.get("settlement_applied") else 0,
        str(summary.get("settlement_delivery_mode", "") or ""),
        str(summary.get("settlement_applied_at", "") or ""),
        str(summary.get("settlement_error", "") or ""),
        1 if summary.get("archive_applied") else 0,
        str(summary.get("archive_delivery_mode", "") or ""),
        str(summary.get("archive_applied_at", "") or ""),
        str(summary.get("archive_error", "") or ""),
        1 if summary.get("kb_reconciled") else 0,
        str(summary.get("kb_delivery_mode", "") or ""),
        str(summary.get("kb_reconciled_at", "") or ""),
        str(summary.get("kb_error", "") or ""),
        str(summary.get("kb_receipt_path", "") or ""),
        int(summary.get("kb_imported_count", 0) or 0),
        int(summary.get("kb_skipped_count", 0) or 0),
        int(summary.get("kb_failed_count", 0) or 0),
        str(summary.get("commit_status", "") or ""),
    )
    placeholders = ", ".join(["?"] * len(values))
    conn.execute(
        f"""
        INSERT OR REPLACE INTO shadow_daily_commit_runs (
            parent_run_id, skill, publish_preview_text, publish_ready, publish_health_state,
            publish_blockers_json, publish_warnings_json,
            readback_ready, readback_health_state, readback_blockers_json, readback_warnings_json,
            settlement_ready, settlement_health_state, settlement_blockers_json, settlement_warnings_json,
            archive_ready, archive_health_state, archive_blockers_json, archive_warnings_json,
            publish_limit, planned_batch_count, selected_batch_count,
            unprocessed_batch_count, processed_event_count,
            final_candidate_count, final_event_count, would_publish_count,
            publish_deferred_count,
            would_settle_event_count, published_settle_event_count, deferred_settle_event_count, would_readback_article_count,
            published_readback_article_count, published_incremental_hold_count, deferred_readback_article_count,
            would_archive_count, published_archive_count, deferred_archive_count,
            batch_watch_count, batch_attention_count, batch_error_count,
            commit_ready, health_state, health_signals_json, failure_stage,
            publish_applied, publish_delivery_mode, publish_applied_at, publish_error,
            readback_applied, readback_delivery_mode, readback_applied_at, readback_error,
            settlement_applied, settlement_delivery_mode, settlement_applied_at, settlement_error,
            archive_applied, archive_delivery_mode, archive_applied_at, archive_error,
            kb_reconciled, kb_delivery_mode, kb_reconciled_at, kb_error,
            kb_receipt_path, kb_imported_count, kb_skipped_count, kb_failed_count,
            commit_status
        ) VALUES ({placeholders})
        """,
        values,
    )
    if items:
        conn.executemany(
            """
            INSERT OR REPLACE INTO shadow_daily_commit_items (
                parent_run_id, event_id, selected_rank, publish_rank, source_batch_index,
                representative_article_id, event_title, score, ai_category,
                folded_count, selection_reason, publish_selected, publish_excluded_reason,
                settlement_decision, readback_mode,
                planned_readback_article_count, held_incremental_count,
                archive_decision, archive_reason, summary_text
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    parent_run_id,
                    str(item.get("event_id", "") or ""),
                    int(item.get("selected_rank", 0) or 0),
                    int(item.get("publish_rank", 0) or 0),
                    int(item.get("source_batch_index", 0) or 0),
                    str(item.get("representative_article_id", "") or ""),
                    str(item.get("event_title", "") or ""),
                    int(item.get("score", 0) or 0),
                    str(item.get("ai_category", "") or ""),
                    int(item.get("folded_count", 0) or 0),
                    str(item.get("selection_reason", "") or ""),
                    1 if item.get("publish_selected") else 0,
                    str(item.get("publish_excluded_reason", "") or ""),
                    str(item.get("settlement_decision", "") or ""),
                    str(item.get("readback_mode", "") or ""),
                    int(item.get("planned_readback_article_count", 0) or 0),
                    int(item.get("held_incremental_count", 0) or 0),
                    str(item.get("archive_decision", "") or ""),
                    str(item.get("archive_reason", "") or ""),
                    str(item.get("summary", "") or ""),
                )
                for item in items
                if str(item.get("event_id", "") or "").strip()
            ],
        )
    conn.commit()
    conn.close()


def list_recent_shadow_daily_commit_runs(db_path: str, limit: int = 10) -> list[dict]:
    """Return recent shadow parent commit plans."""
    conn = connect_fact_db(str(Path(db_path).expanduser()))
    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        """
        SELECT
            parent_run_id AS run_id,
            skill,
            created_at AS latest_at,
            publish_preview_text,
            publish_ready,
            publish_health_state,
            publish_blockers_json,
            publish_warnings_json,
            readback_ready,
            readback_health_state,
            readback_blockers_json,
            readback_warnings_json,
            settlement_ready,
            settlement_health_state,
            settlement_blockers_json,
            settlement_warnings_json,
            archive_ready,
            archive_health_state,
            archive_blockers_json,
            archive_warnings_json,
            publish_limit,
            planned_batch_count,
            selected_batch_count,
            unprocessed_batch_count,
            processed_event_count,
            final_candidate_count,
            final_event_count,
            would_publish_count,
            publish_deferred_count,
            would_settle_event_count,
            published_settle_event_count,
            deferred_settle_event_count,
            would_readback_article_count,
            published_readback_article_count,
            published_incremental_hold_count,
            deferred_readback_article_count,
            would_archive_count,
            published_archive_count,
            deferred_archive_count,
            batch_watch_count,
            batch_attention_count,
            batch_error_count,
            commit_ready,
            health_state,
            failure_stage,
            publish_applied,
            publish_delivery_mode,
            publish_applied_at,
            publish_error,
            readback_applied,
            readback_delivery_mode,
            readback_applied_at,
            readback_error,
            settlement_applied,
            settlement_delivery_mode,
            settlement_applied_at,
            settlement_error,
            archive_applied,
            archive_delivery_mode,
            archive_applied_at,
            archive_error,
            kb_reconciled,
            kb_delivery_mode,
            kb_reconciled_at,
            kb_error,
            kb_receipt_path,
            kb_imported_count,
            kb_skipped_count,
            kb_failed_count,
            commit_status
        FROM shadow_daily_commit_runs
        ORDER BY created_at DESC, parent_run_id DESC
        LIMIT ?
        """,
        (limit,),
    ).fetchall()
    conn.close()
    return [_decode_commit_row(dict(row), include_signals=False) for row in rows]


def list_pending_parent_kb_reconciliations(db_path: str, limit: int = 10) -> list[dict]:
    """Return recent parent runs that already exported archive but are not yet KB-reconciled."""
    conn = connect_fact_db(str(Path(db_path).expanduser()))
    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        """
        SELECT
            parent_run_id AS run_id,
            skill,
            created_at AS latest_at,
            published_archive_count,
            archive_applied,
            archive_delivery_mode,
            kb_reconciled,
            kb_receipt_path,
            commit_status
        FROM shadow_daily_commit_runs
        WHERE archive_applied = 1
          AND kb_reconciled = 0
          AND commit_status = 'archive_applied_shadow_kb_pending'
        ORDER BY created_at DESC, parent_run_id DESC
        LIMIT ?
        """,
        (limit,),
    ).fetchall()
    conn.close()
    return [dict(row) for row in rows]


def get_shadow_daily_commit_run_audit(db_path: str, parent_run_id: str) -> dict | None:
    """Return one shadow parent commit plan plus final selected event rows."""
    conn = connect_fact_db(str(Path(db_path).expanduser()))
    conn.row_factory = sqlite3.Row
    row = conn.execute(
        """
        SELECT
            parent_run_id AS run_id,
            skill,
            created_at AS latest_at,
            publish_preview_text,
            publish_ready,
            publish_health_state,
            publish_blockers_json,
            publish_warnings_json,
            readback_ready,
            readback_health_state,
            readback_blockers_json,
            readback_warnings_json,
            settlement_ready,
            settlement_health_state,
            settlement_blockers_json,
            settlement_warnings_json,
            archive_ready,
            archive_health_state,
            archive_blockers_json,
            archive_warnings_json,
            publish_limit,
            planned_batch_count,
            selected_batch_count,
            unprocessed_batch_count,
            processed_event_count,
            final_candidate_count,
            final_event_count,
            would_publish_count,
            publish_deferred_count,
            would_settle_event_count,
            published_settle_event_count,
            deferred_settle_event_count,
            would_readback_article_count,
            published_readback_article_count,
            published_incremental_hold_count,
            deferred_readback_article_count,
            would_archive_count,
            published_archive_count,
            deferred_archive_count,
            batch_watch_count,
            batch_attention_count,
            batch_error_count,
            commit_ready,
            health_state,
            health_signals_json,
            failure_stage,
            publish_applied,
            publish_delivery_mode,
            publish_applied_at,
            publish_error,
            readback_applied,
            readback_delivery_mode,
            readback_applied_at,
            readback_error,
            settlement_applied,
            settlement_delivery_mode,
            settlement_applied_at,
            settlement_error,
            archive_applied,
            archive_delivery_mode,
            archive_applied_at,
            archive_error,
            kb_reconciled,
            kb_delivery_mode,
            kb_reconciled_at,
            kb_error,
            kb_receipt_path,
            kb_imported_count,
            kb_skipped_count,
            kb_failed_count,
            commit_status
        FROM shadow_daily_commit_runs
        WHERE parent_run_id = ?
        LIMIT 1
        """,
        (parent_run_id,),
    ).fetchone()
    if not row:
        conn.close()
        return None
    items = conn.execute(
        """
        SELECT
            event_id,
            selected_rank,
            publish_rank,
            source_batch_index,
            representative_article_id,
            event_title,
            score,
            ai_category,
            folded_count,
            selection_reason,
            publish_selected,
            publish_excluded_reason,
            settlement_decision,
            readback_mode,
            planned_readback_article_count,
            held_incremental_count,
            archive_decision,
            archive_reason,
            summary_text
        FROM shadow_daily_commit_items
        WHERE parent_run_id = ?
        ORDER BY selected_rank ASC, event_id ASC
        """,
        (parent_run_id,),
    ).fetchall()
    conn.close()
    payload = _decode_commit_row(dict(row), include_signals=True)
    payload["items"] = [dict(item) for item in items]
    return payload


def _decode_commit_row(payload: dict, *, include_signals: bool) -> dict:
    payload["publish_blockers"] = _decode_json_field(payload.pop("publish_blockers_json", "[]"), [])
    payload["publish_warnings"] = _decode_json_field(payload.pop("publish_warnings_json", "[]"), [])
    payload["readback_blockers"] = _decode_json_field(payload.pop("readback_blockers_json", "[]"), [])
    payload["readback_warnings"] = _decode_json_field(payload.pop("readback_warnings_json", "[]"), [])
    payload["settlement_blockers"] = _decode_json_field(payload.pop("settlement_blockers_json", "[]"), [])
    payload["settlement_warnings"] = _decode_json_field(payload.pop("settlement_warnings_json", "[]"), [])
    payload["archive_blockers"] = _decode_json_field(payload.pop("archive_blockers_json", "[]"), [])
    payload["archive_warnings"] = _decode_json_field(payload.pop("archive_warnings_json", "[]"), [])
    if include_signals:
        payload["health_signals"] = _decode_json_field(payload.pop("health_signals_json", "[]"), [])
    else:
        payload.pop("health_signals_json", None)
    return payload


def _decode_json_field(raw_value: str, default: list) -> list:
    try:
        return json.loads(raw_value) if raw_value else list(default)
    except json.JSONDecodeError:
        return list(default)
