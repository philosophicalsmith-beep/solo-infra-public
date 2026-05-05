"""Soft-merge audit read helpers extracted from fact_store shadow."""

import json
from pathlib import Path
import sqlite3

from solo_agent.core.fact_db import connect_fact_db


SOFT_MERGE_SUMMARY_SQL = """
    SELECT
        run_id,
        skill,
        created_at AS latest_at,
        candidate_group_count,
        candidate_event_count,
        candidate_pair_count,
        largest_group_size
    FROM shadow_soft_merge_audits
"""


SOFT_MERGE_JUDGEMENT_SUMMARY_SQL = """
    SELECT
        run_id,
        skill,
        created_at AS latest_at,
        judged_group_count,
        judged_event_count,
        judged_pair_count,
        would_merge_pair_count,
        keep_separate_pair_count,
        needs_review_pair_count
    FROM shadow_soft_merge_judgement_audits
"""


def _connect(db_path: str) -> sqlite3.Connection:
    conn = connect_fact_db(str(Path(db_path).expanduser()))
    conn.row_factory = sqlite3.Row
    return conn


def _list_soft_merge_summaries(conn: sqlite3.Connection, limit: int) -> list[sqlite3.Row]:
    return conn.execute(
        f"""
        {SOFT_MERGE_SUMMARY_SQL}
        ORDER BY latest_at DESC, run_id DESC
        LIMIT ?
        """,
        (limit,),
    ).fetchall()


def _list_soft_merge_judgement_summaries(conn: sqlite3.Connection, limit: int) -> list[sqlite3.Row]:
    return conn.execute(
        f"""
        {SOFT_MERGE_JUDGEMENT_SUMMARY_SQL}
        ORDER BY latest_at DESC, run_id DESC
        LIMIT ?
        """,
        (limit,),
    ).fetchall()


def _get_soft_merge_summary(conn: sqlite3.Connection, run_id: str) -> sqlite3.Row | None:
    return conn.execute(
        f"""
        {SOFT_MERGE_SUMMARY_SQL}
        WHERE run_id = ?
        LIMIT 1
        """,
        (run_id,),
    ).fetchone()


def _get_soft_merge_judgement_summary(conn: sqlite3.Connection, run_id: str) -> sqlite3.Row | None:
    return conn.execute(
        f"""
        {SOFT_MERGE_JUDGEMENT_SUMMARY_SQL}
        WHERE run_id = ?
        LIMIT 1
        """,
        (run_id,),
    ).fetchone()


def list_recent_soft_merge_runs(db_path: str, limit: int = 10) -> list[dict]:
    """Return recent run-level summaries for Stage 2 shadow soft-merge candidate pools."""
    conn = _connect(db_path)
    rows = _list_soft_merge_summaries(conn, limit)
    conn.close()
    return [dict(row) for row in rows]


def get_soft_merge_run_audit(db_path: str, run_id: str) -> dict | None:
    """Return one run's shadow soft-merge candidate groups."""
    conn = _connect(db_path)
    row = _get_soft_merge_summary(conn, run_id)
    if not row:
        conn.close()
        return None
    groups = conn.execute(
        """
        SELECT
            group_id,
            candidate_reason,
            event_count,
            candidate_pair_count,
            max_title_similarity,
            shared_anchor_hints_json
        FROM shadow_soft_merge_groups
        WHERE run_id = ?
        ORDER BY
            event_count DESC,
            max_title_similarity DESC,
            group_id ASC
        """,
        (run_id,),
    ).fetchall()
    members = conn.execute(
        """
        SELECT
            group_id,
            event_id,
            event_title,
            representative_article_id,
            cluster_size,
            source_count,
            published
        FROM shadow_soft_merge_group_members
        WHERE run_id = ?
        ORDER BY
            group_id ASC,
            published DESC,
            event_id ASC
        """,
        (run_id,),
    ).fetchall()
    conn.close()

    by_group_id: dict[str, list[dict]] = {}
    for member in members:
        by_group_id.setdefault(member["group_id"], []).append(dict(member))

    payload = dict(row)
    payload["groups"] = []
    for group in groups:
        group_payload = dict(group)
        hints_json = group_payload.pop("shared_anchor_hints_json", "[]")
        try:
            group_payload["shared_anchor_hints"] = json.loads(hints_json) if hints_json else []
        except json.JSONDecodeError:
            group_payload["shared_anchor_hints"] = []
        group_payload["members"] = by_group_id.get(group["group_id"], [])
        payload["groups"].append(group_payload)
    return payload


def list_recent_soft_merge_judgement_runs(db_path: str, limit: int = 10) -> list[dict]:
    """Return recent run-level summaries for Stage 2 shadow soft-merge judgements."""
    conn = _connect(db_path)
    rows = _list_soft_merge_judgement_summaries(conn, limit)
    conn.close()
    return [dict(row) for row in rows]


def list_recent_soft_merge_near_miss_runs(db_path: str, limit: int = 10) -> list[dict]:
    """Return recent run-level summaries for Stage 2 blocked near-miss pairs."""
    conn = _connect(db_path)
    rows = conn.execute(
        """
        SELECT
            run_id,
            skill,
            blocked_pair_count,
            topic_conflict_count,
            action_conflict_count,
            weak_signal_count,
            largest_title_similarity,
            created_at
        FROM shadow_soft_merge_near_miss_audits
        ORDER BY created_at DESC, run_id DESC
        LIMIT ?
        """,
        (limit,),
    ).fetchall()
    conn.close()
    return [dict(row) for row in rows]


def get_soft_merge_near_miss_run_audit(db_path: str, run_id: str) -> dict | None:
    """Return one run's blocked soft-merge near-miss pairs."""
    conn = _connect(db_path)
    row = conn.execute(
        """
        SELECT
            run_id,
            skill,
            blocked_pair_count,
            topic_conflict_count,
            action_conflict_count,
            weak_signal_count,
            largest_title_similarity,
            created_at
        FROM shadow_soft_merge_near_miss_audits
        WHERE run_id = ?
        """,
        (run_id,),
    ).fetchone()
    if not row:
        conn.close()
        return None
    pairs = conn.execute(
        """
        SELECT
            pair_id,
            left_event_id,
            right_event_id,
            block_reason,
            title_similarity,
            distinct_shared_anchor_count,
            substantive_shared_anchor_count,
            shared_anchor_hints_json,
            shared_focus_hints_json,
            shared_shadow_lexical_tokens_json,
            shadow_lexical_overlap,
            shadow_lexical_mode,
            shared_entity_hints_json,
            left_primary_entity,
            right_primary_entity
        FROM shadow_soft_merge_near_miss_pairs
        WHERE run_id = ?
        ORDER BY title_similarity DESC, pair_id ASC
        """,
        (run_id,),
    ).fetchall()
    conn.close()
    payload = dict(row)
    payload["pairs"] = []
    for pair in pairs:
        item = dict(pair)
        for key, field in (
            ("shared_anchor_hints", "shared_anchor_hints_json"),
            ("shared_focus_hints", "shared_focus_hints_json"),
            ("shared_shadow_lexical_tokens", "shared_shadow_lexical_tokens_json"),
        ):
            raw = item.pop(field, "[]")
            try:
                item[key] = json.loads(raw) if raw else []
            except json.JSONDecodeError:
                item[key] = []
        raw_entity_hints = item.pop("shared_entity_hints_json", "{}")
        try:
            item["shared_entity_hints"] = json.loads(raw_entity_hints) if raw_entity_hints else {}
        except json.JSONDecodeError:
            item["shared_entity_hints"] = {}
        payload["pairs"].append(item)
    return payload


def get_soft_merge_judgement_run_audit(db_path: str, run_id: str) -> dict | None:
    """Return one run's shadow soft-merge judgement results."""
    conn = _connect(db_path)
    row = _get_soft_merge_judgement_summary(conn, run_id)
    if not row:
        conn.close()
        return None
    groups = conn.execute(
        """
        SELECT
            group_id,
            group_decision,
            event_count,
            pair_count,
            would_merge_pair_count,
            keep_separate_pair_count,
            needs_review_pair_count
        FROM shadow_soft_merge_judgement_groups
        WHERE run_id = ?
        ORDER BY
            needs_review_pair_count DESC,
            would_merge_pair_count DESC,
            group_id ASC
        """,
        (run_id,),
    ).fetchall()
    pairs = conn.execute(
        """
        SELECT
            group_id,
            pair_id,
            left_event_id,
            right_event_id,
            left_event_title,
            right_event_title,
            merge_decision,
            decision_reason,
            title_similarity,
            shared_anchor_hints_json,
            shared_shadow_lexical_tokens_json,
            shadow_lexical_overlap,
            shadow_lexical_mode,
            shared_entity_hints_json,
            left_primary_entity,
            right_primary_entity,
            embedding_status,
            embedding_model,
            embedding_score,
            same_event_recommendation,
            same_event_reason
        FROM shadow_soft_merge_judgement_pairs
        WHERE run_id = ?
        ORDER BY
            group_id ASC,
            title_similarity DESC,
            pair_id ASC
        """,
        (run_id,),
    ).fetchall()
    event_rows = conn.execute(
        """
        SELECT event_id, title
        FROM event_clusters
        WHERE run_id = ?
        """,
        (run_id,),
    ).fetchall()
    conn.close()

    event_title_by_id = {
        str(item["event_id"] or ""): str(item["title"] or "")
        for item in event_rows
        if str(item["event_id"] or "")
    }
    by_group_id: dict[str, list[dict]] = {}
    for pair in pairs:
        pair_payload = dict(pair)
        for key, field in (
            ("shared_anchor_hints", "shared_anchor_hints_json"),
            ("shared_shadow_lexical_tokens", "shared_shadow_lexical_tokens_json"),
        ):
            raw = pair_payload.pop(field, "[]")
            try:
                pair_payload[key] = json.loads(raw) if raw else []
            except json.JSONDecodeError:
                pair_payload[key] = []
        raw_entity_hints = pair_payload.pop("shared_entity_hints_json", "{}")
        try:
            pair_payload["shared_entity_hints"] = json.loads(raw_entity_hints) if raw_entity_hints else {}
        except json.JSONDecodeError:
            pair_payload["shared_entity_hints"] = {}
        pair_payload["same_event_recommendation"] = str(pair_payload.get("same_event_recommendation", "not_run") or "not_run")
        pair_payload["same_event_reason"] = str(pair_payload.get("same_event_reason", "") or "")
        if not str(pair_payload.get("left_event_title", "") or "").strip():
            pair_payload["left_event_title"] = event_title_by_id.get(str(pair_payload.get("left_event_id", "") or ""), "")
        if not str(pair_payload.get("right_event_title", "") or "").strip():
            pair_payload["right_event_title"] = event_title_by_id.get(str(pair_payload.get("right_event_id", "") or ""), "")
        by_group_id.setdefault(pair["group_id"], []).append(pair_payload)

    payload = dict(row)
    payload["groups"] = []
    for group in groups:
        group_payload = dict(group)
        group_payload["pairs"] = by_group_id.get(group["group_id"], [])
        payload["groups"].append(group_payload)
    return payload
