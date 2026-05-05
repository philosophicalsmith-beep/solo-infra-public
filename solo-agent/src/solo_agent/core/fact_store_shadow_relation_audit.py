"""Relation audit read helpers extracted from fact_store shadow."""

import json
from pathlib import Path
import sqlite3

from solo_agent.core.fact_db import connect_fact_db


RELATION_LLM_JUDGEMENT_SUMMARY_SQL = """
    SELECT
        run_id,
        skill,
        created_at AS latest_at,
        eligible_pair_count,
        attempted_pair_count,
        scored_pair_count,
        duplicate_pair_count,
        incremental_pair_count,
        distinct_pair_count,
        needs_review_pair_count,
        timeout_pair_count,
        unavailable_pair_count,
        invalid_output_pair_count,
        skipped_pair_count
    FROM shadow_relation_llm_judgement_audits
"""


def _connect(db_path: str) -> sqlite3.Connection:
    conn = connect_fact_db(str(Path(db_path).expanduser()))
    conn.row_factory = sqlite3.Row
    return conn


def _list_relation_llm_judgement_summaries(conn: sqlite3.Connection, limit: int) -> list[sqlite3.Row]:
    return conn.execute(
        f"""
        {RELATION_LLM_JUDGEMENT_SUMMARY_SQL}
        ORDER BY latest_at DESC, run_id DESC
        LIMIT ?
        """,
        (limit,),
    ).fetchall()


def _get_relation_llm_judgement_summary(conn: sqlite3.Connection, run_id: str) -> sqlite3.Row | None:
    return conn.execute(
        f"""
        {RELATION_LLM_JUDGEMENT_SUMMARY_SQL}
        WHERE run_id = ?
        LIMIT 1
        """,
        (run_id,),
    ).fetchone()


def list_recent_shadow_relation_runs(db_path: str, limit: int = 10) -> list[dict]:
    """Return recent run-level summaries for Stage C shadow relation judgements."""
    conn = _connect(db_path)
    rows = conn.execute(
        """
        SELECT
            run_id,
            skill,
            judged_event_count,
            judged_pair_count,
            duplicate_pair_count,
            incremental_pair_count,
            distinct_pair_count,
            needs_review_pair_count,
            created_at
        FROM shadow_relation_judgement_audits
        ORDER BY created_at DESC, run_id DESC
        LIMIT ?
        """,
        (limit,),
    ).fetchall()
    conn.close()
    return [dict(row) for row in rows]


def list_recent_shadow_relation_llm_runs(db_path: str, limit: int = 10) -> list[dict]:
    """Return recent run-level summaries for relation-layer LLM shadow judgements."""
    conn = _connect(db_path)
    rows = _list_relation_llm_judgement_summaries(conn, limit)
    conn.close()
    return [dict(row) for row in rows]


def get_shadow_relation_run_audit(db_path: str, run_id: str) -> dict | None:
    """Return one run's Stage C shadow relation judgements."""
    conn = _connect(db_path)
    row = conn.execute(
        """
        SELECT
            run_id,
            skill,
            judged_event_count,
            judged_pair_count,
            duplicate_pair_count,
            incremental_pair_count,
            distinct_pair_count,
            needs_review_pair_count,
            created_at
        FROM shadow_relation_judgement_audits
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
            event_id,
            pair_id,
            representative_article_id,
            member_article_id,
            representative_title,
            member_title,
            current_member_role,
            same_event_basis,
            relation_recommendation,
            relation_reason,
            title_similarity,
            left_action_hint,
            right_action_hint,
            left_topic_hint,
            right_topic_hint,
            left_primary_entity,
            right_primary_entity,
            shared_entity_hints_json,
            new_numeric_hints_json,
            new_detail_hints_json,
            new_focus_hints_json
        FROM shadow_relation_judgement_pairs
        WHERE run_id = ?
        ORDER BY
            CASE relation_recommendation
                WHEN 'needs_review' THEN 0
                WHEN 'distinct' THEN 1
                WHEN 'incremental' THEN 2
                ELSE 3
            END,
            title_similarity DESC,
            pair_id ASC
        """,
        (run_id,),
    ).fetchall()
    conn.close()
    payload = dict(row)
    payload["pairs"] = []
    for pair in pairs:
        item = dict(pair)
        for key, field in (
            ("shared_entity_hints", "shared_entity_hints_json"),
            ("new_numeric_hints", "new_numeric_hints_json"),
            ("new_detail_hints", "new_detail_hints_json"),
            ("new_focus_hints", "new_focus_hints_json"),
        ):
            raw = item.pop(field, "[]")
            default = {} if key == "shared_entity_hints" else []
            try:
                item[key] = json.loads(raw) if raw else default
            except json.JSONDecodeError:
                item[key] = default
        payload["pairs"].append(item)
    return payload


def get_shadow_relation_llm_run_audit(db_path: str, run_id: str) -> dict | None:
    """Return one run's relation-layer LLM shadow judgements."""
    conn = _connect(db_path)
    row = _get_relation_llm_judgement_summary(conn, run_id)
    if not row:
        conn.close()
        return None
    pairs = conn.execute(
        """
        SELECT
            event_id,
            pair_id,
            representative_article_id,
            member_article_id,
            representative_title,
            member_title,
            current_member_role,
            same_event_basis,
            rule_relation_recommendation,
            rule_relation_reason,
            title_similarity,
            left_action_hint,
            right_action_hint,
            left_topic_hint,
            right_topic_hint,
            left_primary_entity,
            right_primary_entity,
            shared_entity_hints_json,
            new_numeric_hints_json,
            new_detail_hints_json,
            new_focus_hints_json,
            llm_status,
            llm_model,
            llm_prompt_version,
            llm_relation_recommendation,
            llm_confidence,
            llm_reason,
            llm_evidence_summary_json,
            trace_run_id,
            input_payload_json,
            response_json
        FROM shadow_relation_llm_judgement_pairs
        WHERE run_id = ?
        ORDER BY
            CASE
                WHEN llm_status = 'scored' AND llm_relation_recommendation != rule_relation_recommendation THEN 0
                WHEN llm_status = 'scored' THEN 1
                WHEN llm_status = 'invalid_output' THEN 2
                WHEN llm_status = 'timeout' THEN 3
                WHEN llm_status = 'unavailable' THEN 4
                ELSE 5
            END,
            CASE llm_confidence
                WHEN 'high' THEN 0
                WHEN 'medium' THEN 1
                ELSE 2
            END,
            title_similarity DESC,
            pair_id ASC
        """,
        (run_id,),
    ).fetchall()
    conn.close()
    payload = dict(row)
    payload["pairs"] = []
    for pair in pairs:
        item = dict(pair)
        for key, field in (
            ("shared_entity_hints", "shared_entity_hints_json"),
            ("new_numeric_hints", "new_numeric_hints_json"),
            ("new_detail_hints", "new_detail_hints_json"),
            ("new_focus_hints", "new_focus_hints_json"),
            ("llm_evidence_summary", "llm_evidence_summary_json"),
            ("input_payload", "input_payload_json"),
            ("response_payload", "response_json"),
        ):
            raw = item.pop(field, "{}" if key in {"shared_entity_hints", "input_payload", "response_payload"} else "[]")
            item[key] = json.loads(raw or ("{}" if key in {"shared_entity_hints", "input_payload", "response_payload"} else "[]"))
        payload["pairs"].append(item)
    return payload
