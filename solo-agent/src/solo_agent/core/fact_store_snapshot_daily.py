"""Daily snapshot planning and serial-run audit helpers for fact_store."""

import json
from pathlib import Path
import sqlite3

from solo_agent.core.fact_db import connect_fact_db

def record_daily_window_audit(db_path: str, run_id: str, skill: str, audit: dict) -> None:
    """Persist daily full-window audit data without changing production behavior."""
    conn = connect_fact_db(str(Path(db_path).expanduser()))
    conn.execute(
        """
        INSERT OR REPLACE INTO daily_window_audits (
            run_id, skill, selected_batch_index, window_article_count, deduped_window_article_count,
            candidate_article_count, window_event_count, candidate_event_count,
            events_outside_candidate_count, alerted_unsettled_article_count,
            alerted_unsettled_event_count, alerted_candidate_event_count,
            alerted_outside_candidate_event_count, max_article_budget
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            run_id,
            skill,
            int(audit.get("selected_batch_index", 1) or 1),
            int(audit.get("window_article_count", 0) or 0),
            int(audit.get("deduped_window_article_count", 0) or 0),
            int(audit.get("candidate_article_count", 0) or 0),
            int(audit.get("window_event_count", 0) or 0),
            int(audit.get("candidate_event_count", 0) or 0),
            int(audit.get("events_outside_candidate_count", 0) or 0),
            int(audit.get("alerted_unsettled_article_count", 0) or 0),
            int(audit.get("alerted_unsettled_event_count", 0) or 0),
            int(audit.get("alerted_candidate_event_count", 0) or 0),
            int(audit.get("alerted_outside_candidate_event_count", 0) or 0),
            int(audit.get("max_article_budget", 0) or 0),
        ),
    )
    conn.executemany(
        """
        INSERT OR REPLACE INTO daily_window_events (
            run_id, event_id, event_title, representative_article_id,
            cluster_size, has_alerted_member, in_candidate_set, excluded_reason
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        [
            (
                run_id,
                event["event_id"],
                event.get("event_title", ""),
                event.get("representative_article_id", ""),
                int(event.get("cluster_size", 0) or 0),
                1 if event.get("has_alerted_member") else 0,
                1 if event.get("in_candidate_set") else 0,
                event.get("excluded_reason", ""),
            )
            for event in audit.get("events", [])
            if str(event.get("event_id", "")).strip()
        ],
    )
    conn.commit()
    conn.close()


def list_recent_daily_window_runs(db_path: str, limit: int = 10) -> list[dict]:
    """Return recent run-level summaries for daily full-window audits."""
    conn = connect_fact_db(str(Path(db_path).expanduser()))
    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        """
        SELECT
            run_id,
            skill,
            created_at AS latest_at,
            selected_batch_index,
            window_article_count,
            deduped_window_article_count,
            candidate_article_count,
            window_event_count,
            candidate_event_count,
            events_outside_candidate_count,
            alerted_unsettled_article_count,
            alerted_unsettled_event_count,
            alerted_candidate_event_count,
            alerted_outside_candidate_event_count,
            max_article_budget
        FROM daily_window_audits
        ORDER BY created_at DESC, run_id DESC
        LIMIT ?
        """,
        (limit,),
    ).fetchall()
    conn.close()
    return [dict(row) for row in rows]


def get_daily_window_run_audit(db_path: str, run_id: str) -> dict | None:
    """Return one run's daily full-window audit payload."""
    conn = connect_fact_db(str(Path(db_path).expanduser()))
    conn.row_factory = sqlite3.Row
    row = conn.execute(
        """
        SELECT
            run_id,
            skill,
            created_at AS latest_at,
            selected_batch_index,
            window_article_count,
            deduped_window_article_count,
            candidate_article_count,
            window_event_count,
            candidate_event_count,
            events_outside_candidate_count,
            alerted_unsettled_article_count,
            alerted_unsettled_event_count,
            alerted_candidate_event_count,
            alerted_outside_candidate_event_count,
            max_article_budget
        FROM daily_window_audits
        WHERE run_id = ?
        LIMIT 1
        """,
        (run_id,),
    ).fetchone()
    if not row:
        conn.close()
        return None
    events = conn.execute(
        """
        SELECT
            event_id,
            event_title,
            representative_article_id,
            cluster_size,
            has_alerted_member,
            in_candidate_set,
            excluded_reason
        FROM daily_window_events
        WHERE run_id = ?
        ORDER BY
            has_alerted_member DESC,
            in_candidate_set ASC,
            cluster_size DESC,
            event_id ASC
        """,
        (run_id,),
    ).fetchall()
    conn.close()
    payload = dict(row)
    payload["events"] = []
    for event in events:
        item = dict(event)
        item["has_alerted_member"] = bool(item.get("has_alerted_member"))
        item["in_candidate_set"] = bool(item.get("in_candidate_set"))
        payload["events"].append(item)
    return payload

def record_shadow_daily_batches(
    db_path: str,
    run_id: str,
    skill: str,
    batches: list[dict],
    batch_size: int,
    selected_batch_index: int = 1,
) -> None:
    """Persist shadow full-window batch planning without changing daily behavior."""
    conn = connect_fact_db(str(Path(db_path).expanduser()))
    conn.execute("DELETE FROM shadow_daily_batch_events WHERE run_id = ?", (run_id,))
    conn.execute("DELETE FROM shadow_daily_batches WHERE run_id = ?", (run_id,))

    total_event_count = sum(int(batch.get("event_count", 0) or 0) for batch in batches)
    current_batch = batches[0] if batches else {}
    current_batch_event_count = int(current_batch.get("event_count", 0) or 0)
    current_batch_alerted_event_count = int(current_batch.get("alerted_event_count", 0) or 0)
    alerted_event_count = sum(int(batch.get("alerted_event_count", 0) or 0) for batch in batches)

    conn.execute(
        """
        INSERT OR REPLACE INTO shadow_daily_batch_audits (
            run_id, skill, selected_batch_index, window_event_count, batch_size, planned_batch_count,
            current_batch_event_count, deferred_event_count, alerted_event_count,
            current_batch_alerted_event_count
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            run_id,
            skill,
            int(selected_batch_index or 1),
            total_event_count,
            int(batch_size or 0),
            len(batches),
            current_batch_event_count,
            max(0, total_event_count - current_batch_event_count),
            alerted_event_count,
            current_batch_alerted_event_count,
        ),
    )

    if not batches:
        conn.commit()
        conn.close()
        return

    conn.executemany(
        """
        INSERT OR REPLACE INTO shadow_daily_batches (
            run_id, skill, batch_index, event_count, alerted_event_count,
            first_published, last_published
        ) VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        [
            (
                run_id,
                skill,
                int(batch.get("batch_index", 0) or 0),
                int(batch.get("event_count", 0) or 0),
                int(batch.get("alerted_event_count", 0) or 0),
                int(batch.get("first_published", 0) or 0),
                int(batch.get("last_published", 0) or 0),
            )
            for batch in batches
        ],
    )
    conn.executemany(
        """
        INSERT OR REPLACE INTO shadow_daily_batch_events (
            run_id, batch_index, batch_position, event_id, event_title,
            representative_article_id, cluster_size, has_alerted_member, published
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        [
            (
                run_id,
                int(batch.get("batch_index", 0) or 0),
                int(event.get("batch_position", 0) or 0),
                event["event_id"],
                event.get("event_title", ""),
                event.get("representative_article_id", ""),
                int(event.get("cluster_size", 0) or 0),
                1 if event.get("has_alerted_member") else 0,
                int(event.get("published", 0) or 0),
            )
            for batch in batches
            for event in batch.get("events", [])
            if str(event.get("event_id", "")).strip()
        ],
    )
    conn.commit()
    conn.close()


def list_recent_daily_batch_runs(db_path: str, limit: int = 10) -> list[dict]:
    """Return recent run-level summaries for shadow daily batch planning."""
    conn = connect_fact_db(str(Path(db_path).expanduser()))
    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        """
        SELECT
            run_id,
            skill,
            created_at AS latest_at,
            selected_batch_index,
            window_event_count,
            batch_size,
            planned_batch_count,
            current_batch_event_count,
            deferred_event_count,
            alerted_event_count,
            current_batch_alerted_event_count
        FROM shadow_daily_batch_audits
        ORDER BY created_at DESC, run_id DESC
        LIMIT ?
        """,
        (limit,),
    ).fetchall()
    conn.close()
    return [dict(row) for row in rows]

def get_daily_batch_run_audit(db_path: str, run_id: str) -> dict | None:
    """Return one run's shadow daily batch plan."""
    conn = connect_fact_db(str(Path(db_path).expanduser()))
    conn.row_factory = sqlite3.Row
    row = conn.execute(
        """
        SELECT
            run_id,
            skill,
            created_at AS latest_at,
            selected_batch_index,
            window_event_count,
            batch_size,
            planned_batch_count,
            current_batch_event_count,
            deferred_event_count,
            alerted_event_count,
            current_batch_alerted_event_count
        FROM shadow_daily_batch_audits
        WHERE run_id = ?
        LIMIT 1
        """,
        (run_id,),
    ).fetchone()
    if not row:
        conn.close()
        return None

    batches = conn.execute(
        """
        SELECT
            batch_index,
            event_count,
            alerted_event_count,
            first_published,
            last_published
        FROM shadow_daily_batches
        WHERE run_id = ?
        ORDER BY batch_index ASC
        """,
        (run_id,),
    ).fetchall()
    events = conn.execute(
        """
        SELECT
            batch_index,
            batch_position,
            event_id,
            event_title,
            representative_article_id,
            cluster_size,
            has_alerted_member,
            published
        FROM shadow_daily_batch_events
        WHERE run_id = ?
        ORDER BY batch_index ASC, batch_position ASC, published DESC
        """,
        (run_id,),
    ).fetchall()
    conn.close()

    events_by_batch: dict[int, list[dict]] = {}
    for event in events:
        item = dict(event)
        item["has_alerted_member"] = bool(item.get("has_alerted_member"))
        events_by_batch.setdefault(int(event["batch_index"]), []).append(item)

    payload = dict(row)
    payload["batches"] = []
    for batch in batches:
        item = dict(batch)
        item["events"] = events_by_batch.get(int(batch["batch_index"]), [])
        payload["batches"].append(item)
    return payload

def record_shadow_daily_serial_run(
    db_path: str,
    parent_run_id: str,
    skill: str,
    summary: dict,
    batches: list[dict],
) -> None:
    """Persist one shadow serial daily summary plus per-batch child runs."""
    conn = connect_fact_db(str(Path(db_path).expanduser()))
    conn.execute("DELETE FROM shadow_daily_serial_batches WHERE parent_run_id = ?", (parent_run_id,))
    conn.execute(
        """
        INSERT OR REPLACE INTO shadow_daily_serial_runs (
            parent_run_id, skill, requested_batch_count, executed_batch_count, completed_batch_count,
            window_event_count, planned_batch_count, cumulative_token_input, cumulative_token_output,
            stopped_reason
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            parent_run_id,
            skill,
            int(summary.get("requested_batch_count", 0) or 0),
            int(summary.get("executed_batch_count", 0) or 0),
            int(summary.get("completed_batch_count", 0) or 0),
            int(summary.get("window_event_count", 0) or 0),
            int(summary.get("planned_batch_count", 0) or 0),
            int(summary.get("cumulative_token_input", 0) or 0),
            int(summary.get("cumulative_token_output", 0) or 0),
            str(summary.get("stopped_reason", "") or ""),
        ),
    )
    if batches:
        conn.executemany(
            """
            INSERT OR REPLACE INTO shadow_daily_serial_batches (
                parent_run_id, batch_index, child_run_id, event_count, preview_item_count,
                handoff_item_count, health_state, token_input, token_output,
                handoff_summary_json, result_summary, error
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    parent_run_id,
                    int(batch.get("batch_index", 0) or 0),
                    str(batch.get("child_run_id", "") or ""),
                    int(batch.get("event_count", 0) or 0),
                    int(batch.get("preview_item_count", 0) or 0),
                    int(batch.get("handoff_item_count", 0) or 0),
                    str(batch.get("health_state", "") or ""),
                    int(batch.get("token_input", 0) or 0),
                    int(batch.get("token_output", 0) or 0),
                    json.dumps(batch.get("handoff_summary", {}) or {}, ensure_ascii=False),
                    str(batch.get("result_summary", "") or ""),
                    str(batch.get("error", "") or ""),
                )
                for batch in batches
            ],
        )
    conn.commit()
    conn.close()


def list_recent_shadow_daily_serial_runs(db_path: str, limit: int = 10) -> list[dict]:
    """Return recent shadow serial daily summaries."""
    conn = connect_fact_db(str(Path(db_path).expanduser()))
    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        """
        SELECT
            parent_run_id AS run_id,
            skill,
            created_at AS latest_at,
            requested_batch_count,
            executed_batch_count,
            completed_batch_count,
            window_event_count,
            planned_batch_count,
            cumulative_token_input,
            cumulative_token_output,
            stopped_reason
        FROM shadow_daily_serial_runs
        ORDER BY created_at DESC, parent_run_id DESC
        LIMIT ?
        """,
        (limit,),
    ).fetchall()
    conn.close()
    return [dict(row) for row in rows]

def get_shadow_daily_serial_run_audit(db_path: str, parent_run_id: str) -> dict | None:
    """Return one shadow serial daily summary and its child batch rows."""
    conn = connect_fact_db(str(Path(db_path).expanduser()))
    conn.row_factory = sqlite3.Row
    row = conn.execute(
        """
        SELECT
            parent_run_id AS run_id,
            skill,
            created_at AS latest_at,
            requested_batch_count,
            executed_batch_count,
            completed_batch_count,
            window_event_count,
            planned_batch_count,
            cumulative_token_input,
            cumulative_token_output,
            stopped_reason
        FROM shadow_daily_serial_runs
        WHERE parent_run_id = ?
        LIMIT 1
        """,
        (parent_run_id,),
    ).fetchone()
    if not row:
        conn.close()
        return None
    batches = conn.execute(
        """
        SELECT
            batch_index,
            child_run_id,
            event_count,
            preview_item_count,
            handoff_item_count,
            health_state,
            token_input,
            token_output,
            handoff_summary_json,
            result_summary,
            error
        FROM shadow_daily_serial_batches
        WHERE parent_run_id = ?
        ORDER BY batch_index ASC
        """,
        (parent_run_id,),
    ).fetchall()
    conn.close()
    payload = dict(row)
    payload["batches"] = []
    for item in batches:
        batch = dict(item)
        raw_summary = batch.pop("handoff_summary_json", "{}")
        try:
            batch["handoff_summary"] = json.loads(raw_summary) if raw_summary else {}
        except json.JSONDecodeError:
            batch["handoff_summary"] = {}
        payload["batches"].append(batch)
    return payload


# ── 判断回溯（§5.7 judgment_log） ──


def record_judgment_entries(db_path: str, entries: list[dict]) -> None:
    """幂等写入 judgment_log，score >= 80 的文章自动入表。

    幂等键: (entity_type, entity_id)
    """
    conn = connect_fact_db(str(Path(db_path).expanduser()))
    for entry in entries:
        conn.execute(
            "INSERT OR REPLACE INTO judgment_log "
            "(entity_type, entity_id, judgment, score, review_after, status) "
            "VALUES (?, ?, ?, ?, ?, 'pending')",
            (
                entry["entity_type"],
                entry["entity_id"],
                entry.get("judgment", "important"),
                entry.get("score", 0),
                entry["review_after"],
            ),
        )
    conn.commit()
    conn.close()


def get_pending_judgment_reviews(db_path: str) -> list[dict]:
    """查询到期待回溯的记录（review_after 已到 + status = pending）。"""
    conn = connect_fact_db(str(Path(db_path).expanduser()))
    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        "SELECT id, entity_type, entity_id, judgment, score, review_after "
        "FROM judgment_log WHERE status = 'pending' AND review_after <= datetime('now') "
        "ORDER BY review_after ASC LIMIT 50"
    ).fetchall()
    results = [dict(r) for r in rows]
    conn.close()
    return results


def update_judgment_review(
    db_path: str, judgment_id: int, result: str, note: str
) -> None:
    """写回回溯结果。"""
    conn = connect_fact_db(str(Path(db_path).expanduser()))
    conn.execute(
        "UPDATE judgment_log SET review_result = ?, review_note = ?, "
        "reviewed_at = datetime('now'), status = 'reviewed' "
        "WHERE id = ?",
        (result, note, judgment_id),
    )
    conn.commit()
    conn.close()


def get_judgment_stats(db_path: str, days: int = 7) -> dict:
    """统计最近 N 天的判断回溯结果。"""
    conn = connect_fact_db(str(Path(db_path).expanduser()))
    row = conn.execute(
        "SELECT COUNT(*) AS total, "
        "COALESCE(SUM(CASE WHEN review_result = 'confirmed' THEN 1 ELSE 0 END), 0) AS confirmed, "
        "COALESCE(SUM(CASE WHEN review_result = 'overrated' THEN 1 ELSE 0 END), 0) AS overrated, "
        "COALESCE(SUM(CASE WHEN review_result = 'underrated' THEN 1 ELSE 0 END), 0) AS underrated, "
        "COALESCE(SUM(CASE WHEN review_result = 'no_followup' THEN 1 ELSE 0 END), 0) AS no_followup, "
        "COALESCE(SUM(CASE WHEN status = 'pending' AND review_after <= datetime('now') THEN 1 ELSE 0 END), 0) AS pending_overdue "
        "FROM judgment_log WHERE created_at >= datetime('now', ? || ' days')",
        (str(-days),),
    ).fetchone()
    stats = dict(row) if row else {}
    conn.close()
    return stats
