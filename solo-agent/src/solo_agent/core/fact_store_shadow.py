"""Shadow soft-merge / relation audit helpers for fact_store."""

import json
from pathlib import Path
import sqlite3

from solo_agent.core.fact_store_cluster_events import CLUSTER_SUMMARY_SQL, EVENT_SETTLEMENT_SUMMARY_SQL
from solo_agent.core.fact_db import connect_fact_db
from solo_agent.core import fact_store_shadow_eval as _eval
from solo_agent.core import fact_store_shadow_relation_audit as _relation_audit
from solo_agent.core import fact_store_shadow_soft_merge_audit as _soft_merge_audit
from solo_agent.core.fact_store_snapshot_ingest import SNAPSHOT_EVENT_SUMMARY_SQL


def _list_snapshot_event_summaries(conn: sqlite3.Connection, limit: int) -> list[sqlite3.Row]:
    return conn.execute(
        f"""
        {SNAPSHOT_EVENT_SUMMARY_SQL}
        GROUP BY run_id, skill
        ORDER BY latest_at DESC, run_id DESC
        LIMIT ?
        """,
        (limit,),
    ).fetchall()


def _get_snapshot_event_summary(conn: sqlite3.Connection, run_id: str) -> sqlite3.Row | None:
    return conn.execute(
        f"""
        {SNAPSHOT_EVENT_SUMMARY_SQL}
        WHERE run_id = ?
        GROUP BY run_id, skill
        LIMIT 1
        """,
        (run_id,),
    ).fetchone()


def _list_cluster_summaries(conn: sqlite3.Connection, limit: int) -> list[sqlite3.Row]:
    return conn.execute(
        f"""
        {CLUSTER_SUMMARY_SQL}
        GROUP BY run_id, skill
        ORDER BY latest_at DESC, run_id DESC
        LIMIT ?
        """,
        (limit,),
    ).fetchall()


def _get_cluster_summary(conn: sqlite3.Connection, run_id: str) -> sqlite3.Row | None:
    return conn.execute(
        f"""
        {CLUSTER_SUMMARY_SQL}
        WHERE run_id = ?
        GROUP BY run_id, skill
        LIMIT 1
        """,
        (run_id,),
    ).fetchone()


def _list_event_settlement_summaries(conn: sqlite3.Connection, limit: int) -> list[sqlite3.Row]:
    return conn.execute(
        f"""
        {EVENT_SETTLEMENT_SUMMARY_SQL}
        GROUP BY run_id, skill
        ORDER BY latest_at DESC, run_id DESC
        LIMIT ?
        """,
        (limit,),
    ).fetchall()


def _get_event_settlement_summary(conn: sqlite3.Connection, run_id: str) -> sqlite3.Row | None:
    return conn.execute(
        f"""
        {EVENT_SETTLEMENT_SUMMARY_SQL}
        WHERE run_id = ?
        GROUP BY run_id, skill
        LIMIT 1
        """,
        (run_id,),
    ).fetchone()


def _table_exists(conn: sqlite3.Connection, table_name: str) -> bool:
    return _eval.table_exists(conn, table_name)


def _load_eval_judgement_candidates(conn: sqlite3.Connection) -> list[dict]:
    return _eval.load_eval_judgement_candidates(conn)


def _load_eval_near_miss_candidates(conn: sqlite3.Connection) -> list[dict]:
    return _eval.load_eval_near_miss_candidates(conn)


def _load_eval_cluster_candidates(conn: sqlite3.Connection) -> list[dict]:
    return _eval.load_eval_cluster_candidates(conn)


def _load_eval_relation_candidates(conn: sqlite3.Connection) -> list[dict]:
    return _eval.load_eval_relation_candidates(conn)


def _eval_pair_dedup_key(left_title: str, right_title: str) -> str:
    return _eval.eval_pair_dedup_key(left_title, right_title)

def record_shadow_soft_merge_groups(db_path: str, run_id: str, skill: str, groups: list[dict]) -> None:
    """Persist Stage 2 shadow soft-merge candidate pools without changing event state."""
    conn = connect_fact_db(str(Path(db_path).expanduser()))
    conn.execute("DELETE FROM shadow_soft_merge_group_members WHERE run_id = ?", (run_id,))
    conn.execute("DELETE FROM shadow_soft_merge_groups WHERE run_id = ?", (run_id,))
    conn.execute(
        """
        INSERT OR REPLACE INTO shadow_soft_merge_audits (
            run_id, skill, candidate_group_count, candidate_event_count,
            candidate_pair_count, largest_group_size
        ) VALUES (?, ?, ?, ?, ?, ?)
        """,
        (
            run_id,
            skill,
            len(groups),
            sum(int(item.get("event_count", 0) or 0) for item in groups),
            sum(int(item.get("candidate_pair_count", 0) or 0) for item in groups),
            max((int(item.get("event_count", 0) or 0) for item in groups), default=0),
        ),
    )
    if not groups:
        conn.commit()
        conn.close()
        return
    conn.executemany(
        """
        INSERT OR REPLACE INTO shadow_soft_merge_groups (
            run_id, skill, group_id, candidate_reason, event_count,
            candidate_pair_count, max_title_similarity, shared_anchor_hints_json
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        [
            (
                run_id,
                skill,
                item["group_id"],
                item.get("candidate_reason", ""),
                int(item.get("event_count", 0) or 0),
                int(item.get("candidate_pair_count", 0) or 0),
                float(item.get("max_title_similarity", 0.0) or 0.0),
                json.dumps(item.get("shared_anchor_hints", []), ensure_ascii=False),
            )
            for item in groups
        ],
    )
    conn.executemany(
        """
        INSERT OR REPLACE INTO shadow_soft_merge_group_members (
            run_id, group_id, event_id, event_title, representative_article_id,
            cluster_size, source_count, published
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        [
            (
                run_id,
                item["group_id"],
                member["event_id"],
                member.get("event_title", ""),
                member.get("representative_article_id", ""),
                int(member.get("cluster_size", 0) or 0),
                int(member.get("source_count", 0) or 0),
                int(member.get("published", 0) or 0),
            )
            for item in groups
            for member in item.get("members", [])
            if str(member.get("event_id", "")).strip()
        ],
    )
    conn.commit()
    conn.close()


def list_recent_soft_merge_runs(db_path: str, limit: int = 10) -> list[dict]:
    """Return recent run-level summaries for Stage 2 shadow soft-merge candidate pools."""
    return _soft_merge_audit.list_recent_soft_merge_runs(db_path, limit=limit)


def get_soft_merge_run_audit(db_path: str, run_id: str) -> dict | None:
    """Return one run's shadow soft-merge candidate groups."""
    return _soft_merge_audit.get_soft_merge_run_audit(db_path, run_id)


def record_shadow_soft_merge_judgements(db_path: str, run_id: str, skill: str, groups: list[dict]) -> None:
    """Persist Stage 2 shadow soft-merge judgement results without changing event state."""
    conn = connect_fact_db(str(Path(db_path).expanduser()))
    conn.execute("DELETE FROM shadow_soft_merge_judgement_pairs WHERE run_id = ?", (run_id,))
    conn.execute("DELETE FROM shadow_soft_merge_judgement_groups WHERE run_id = ?", (run_id,))
    conn.execute(
        """
        INSERT OR REPLACE INTO shadow_soft_merge_judgement_audits (
            run_id, skill, judged_group_count, judged_event_count, judged_pair_count,
            would_merge_pair_count, keep_separate_pair_count, needs_review_pair_count
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            run_id,
            skill,
            len(groups),
            sum(int(item.get("event_count", 0) or 0) for item in groups),
            sum(int(item.get("pair_count", 0) or 0) for item in groups),
            sum(int(item.get("would_merge_pair_count", 0) or 0) for item in groups),
            sum(int(item.get("keep_separate_pair_count", 0) or 0) for item in groups),
            sum(int(item.get("needs_review_pair_count", 0) or 0) for item in groups),
        ),
    )
    if not groups:
        conn.commit()
        conn.close()
        return
    conn.executemany(
        """
        INSERT OR REPLACE INTO shadow_soft_merge_judgement_groups (
            run_id, skill, group_id, group_decision, event_count, pair_count,
            would_merge_pair_count, keep_separate_pair_count, needs_review_pair_count
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        [
            (
                run_id,
                skill,
                item["group_id"],
                item.get("group_decision", ""),
                int(item.get("event_count", 0) or 0),
                int(item.get("pair_count", 0) or 0),
                int(item.get("would_merge_pair_count", 0) or 0),
                int(item.get("keep_separate_pair_count", 0) or 0),
                int(item.get("needs_review_pair_count", 0) or 0),
            )
            for item in groups
        ],
    )
    conn.executemany(
        """
        INSERT OR REPLACE INTO shadow_soft_merge_judgement_pairs (
            run_id, group_id, pair_id, left_event_id, right_event_id,
            merge_decision, decision_reason, title_similarity, shared_anchor_hints_json,
            shared_shadow_lexical_tokens_json, shadow_lexical_overlap, shadow_lexical_mode,
            shared_entity_hints_json, left_primary_entity, right_primary_entity,
            embedding_status, embedding_model, embedding_score, embedding_recommendation, embedding_reason,
            same_event_recommendation, same_event_reason, left_event_title, right_event_title
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        [
            (
                run_id,
                item["group_id"],
                pair["pair_id"],
                pair.get("left_event_id", ""),
                pair.get("right_event_id", ""),
                pair.get("merge_decision", ""),
                pair.get("decision_reason", ""),
                float(pair.get("title_similarity", 0.0) or 0.0),
                json.dumps(pair.get("shared_anchor_hints", []), ensure_ascii=False),
                json.dumps(pair.get("shared_shadow_lexical_tokens", []), ensure_ascii=False),
                float(pair.get("shadow_lexical_overlap", 0.0) or 0.0),
                str(pair.get("shadow_lexical_mode", "") or ""),
                json.dumps(pair.get("shared_entity_hints", {}) or {}, ensure_ascii=False),
                str(pair.get("left_primary_entity", "") or ""),
                str(pair.get("right_primary_entity", "") or ""),
                str(pair.get("embedding_status", "not_run") or "not_run"),
                str(pair.get("embedding_model", "") or ""),
                pair.get("embedding_score"),
                str(pair.get("embedding_recommendation", pair.get("same_event_recommendation", "not_run")) or "not_run"),
                str(pair.get("embedding_reason", pair.get("same_event_reason", "")) or ""),
                str(pair.get("same_event_recommendation", pair.get("embedding_recommendation", "not_run")) or "not_run"),
                str(pair.get("same_event_reason", pair.get("embedding_reason", "")) or ""),
                str(pair.get("left_event_title", "") or ""),
                str(pair.get("right_event_title", "") or ""),
            )
            for item in groups
            for pair in item.get("pairs", [])
            if str(pair.get("pair_id", "")).strip()
        ],
    )
    conn.commit()
    conn.close()


def record_shadow_soft_merge_near_misses(db_path: str, run_id: str, skill: str, pairs: list[dict]) -> None:
    """Persist Stage 2 near-miss pairs that were blocked before candidate-group formation."""
    conn = connect_fact_db(str(Path(db_path).expanduser()))
    conn.execute("DELETE FROM shadow_soft_merge_near_miss_pairs WHERE run_id = ?", (run_id,))
    conn.execute(
        """
        INSERT OR REPLACE INTO shadow_soft_merge_near_miss_audits (
            run_id, skill, blocked_pair_count, topic_conflict_count, action_conflict_count,
            weak_signal_count, largest_title_similarity
        ) VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (
            run_id,
            skill,
            len(pairs),
            sum(1 for item in pairs if item.get("block_reason") == "topic_lane_conflict"),
            sum(1 for item in pairs if item.get("block_reason") == "action_hint_conflict"),
            sum(1 for item in pairs if item.get("block_reason") == "weak_overlap_only"),
            max((float(item.get("title_similarity", 0.0) or 0.0) for item in pairs), default=0.0),
        ),
    )
    if not pairs:
        conn.commit()
        conn.close()
        return
    conn.executemany(
        """
        INSERT OR REPLACE INTO shadow_soft_merge_near_miss_pairs (
            run_id, skill, pair_id, left_event_id, right_event_id, block_reason, title_similarity,
            distinct_shared_anchor_count, substantive_shared_anchor_count, shared_anchor_hints_json, shared_focus_hints_json,
            shared_shadow_lexical_tokens_json, shadow_lexical_overlap, shadow_lexical_mode,
            shared_entity_hints_json, left_primary_entity, right_primary_entity
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        [
            (
                run_id,
                skill,
                item.get("pair_id", ""),
                item.get("left_event_id", ""),
                item.get("right_event_id", ""),
                item.get("block_reason", ""),
                float(item.get("title_similarity", 0.0) or 0.0),
                int(item.get("distinct_shared_anchor_count", 0) or 0),
                int(item.get("substantive_shared_anchor_count", 0) or 0),
                json.dumps(item.get("shared_anchor_tokens", []), ensure_ascii=False),
                json.dumps(item.get("shared_focus_hints", []), ensure_ascii=False),
                json.dumps(item.get("shared_shadow_lexical_tokens", []), ensure_ascii=False),
                float(item.get("shadow_lexical_overlap", 0.0) or 0.0),
                str(item.get("shadow_lexical_mode", "") or ""),
                json.dumps(item.get("shared_entity_hints", {}) or {}, ensure_ascii=False),
                str(item.get("left_primary_entity", "") or ""),
                str(item.get("right_primary_entity", "") or ""),
            )
            for item in pairs
            if str(item.get("pair_id", "")).strip()
        ],
    )
    conn.commit()
    conn.close()


def record_shadow_relation_judgements(db_path: str, run_id: str, skill: str, pairs: list[dict]) -> None:
    """Persist Stage C shadow relation judgements without changing cluster member roles."""
    conn = connect_fact_db(str(Path(db_path).expanduser()))
    conn.execute("DELETE FROM shadow_relation_judgement_pairs WHERE run_id = ?", (run_id,))
    conn.execute(
        """
        INSERT OR REPLACE INTO shadow_relation_judgement_audits (
            run_id, skill, judged_event_count, judged_pair_count, duplicate_pair_count,
            incremental_pair_count, distinct_pair_count, needs_review_pair_count
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            run_id,
            skill,
            len({str(item.get("event_id", "") or "") for item in pairs if str(item.get("event_id", "") or "")}),
            len(pairs),
            sum(1 for item in pairs if item.get("relation_recommendation") == "duplicate"),
            sum(1 for item in pairs if item.get("relation_recommendation") == "incremental"),
            sum(1 for item in pairs if item.get("relation_recommendation") == "distinct"),
            sum(1 for item in pairs if item.get("relation_recommendation") == "needs_review"),
        ),
    )
    if not pairs:
        conn.commit()
        conn.close()
        return
    conn.executemany(
        """
        INSERT OR REPLACE INTO shadow_relation_judgement_pairs (
            run_id, skill, event_id, pair_id, representative_article_id, member_article_id,
            representative_title, member_title, current_member_role, same_event_basis,
            relation_recommendation, relation_reason, title_similarity,
            left_action_hint, right_action_hint, left_topic_hint, right_topic_hint,
            left_primary_entity, right_primary_entity, shared_entity_hints_json,
            new_numeric_hints_json, new_detail_hints_json, new_focus_hints_json
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        [
            (
                run_id,
                skill,
                str(item.get("event_id", "") or ""),
                str(item.get("pair_id", "") or ""),
                str(item.get("representative_article_id", "") or ""),
                str(item.get("member_article_id", "") or ""),
                str(item.get("representative_title", "") or ""),
                str(item.get("member_title", "") or ""),
                str(item.get("current_member_role", "") or ""),
                str(item.get("same_event_basis", "") or ""),
                str(item.get("relation_recommendation", "") or ""),
                str(item.get("relation_reason", "") or ""),
                float(item.get("title_similarity", 0.0) or 0.0),
                str(item.get("left_action_hint", "") or ""),
                str(item.get("right_action_hint", "") or ""),
                str(item.get("left_topic_hint", "") or ""),
                str(item.get("right_topic_hint", "") or ""),
                str(item.get("left_primary_entity", "") or ""),
                str(item.get("right_primary_entity", "") or ""),
                json.dumps(item.get("shared_entity_hints", {}) or {}, ensure_ascii=False),
                json.dumps(item.get("new_numeric_hints", []), ensure_ascii=False),
                json.dumps(item.get("new_detail_hints", []), ensure_ascii=False),
                json.dumps(item.get("new_focus_hints", []), ensure_ascii=False),
            )
            for item in pairs
            if str(item.get("pair_id", "")).strip()
        ],
    )
    conn.commit()
    conn.close()


def record_shadow_relation_llm_judgements(db_path: str, run_id: str, skill: str, pairs: list[dict]) -> None:
    """Persist narrow relation-layer LLM shadow judgements."""
    conn = connect_fact_db(str(Path(db_path).expanduser()))
    conn.execute("DELETE FROM shadow_relation_llm_judgement_pairs WHERE run_id = ?", (run_id,))
    conn.execute(
        """
        INSERT OR REPLACE INTO shadow_relation_llm_judgement_audits (
            run_id, skill, eligible_pair_count, attempted_pair_count, scored_pair_count,
            duplicate_pair_count, incremental_pair_count, distinct_pair_count, needs_review_pair_count,
            timeout_pair_count, unavailable_pair_count, invalid_output_pair_count, skipped_pair_count
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            run_id,
            skill,
            len(pairs),
            sum(1 for item in pairs if item.get("llm_status") not in {"not_run", "skipped"}),
            sum(1 for item in pairs if item.get("llm_status") == "scored"),
            sum(1 for item in pairs if item.get("llm_relation_recommendation") == "duplicate"),
            sum(1 for item in pairs if item.get("llm_relation_recommendation") == "incremental"),
            sum(1 for item in pairs if item.get("llm_relation_recommendation") == "distinct"),
            sum(1 for item in pairs if item.get("llm_relation_recommendation") == "needs_review"),
            sum(1 for item in pairs if item.get("llm_status") == "timeout"),
            sum(1 for item in pairs if item.get("llm_status") == "unavailable"),
            sum(1 for item in pairs if item.get("llm_status") == "invalid_output"),
            sum(1 for item in pairs if item.get("llm_status") == "skipped"),
        ),
    )
    if not pairs:
        conn.commit()
        conn.close()
        return
    conn.executemany(
        """
        INSERT OR REPLACE INTO shadow_relation_llm_judgement_pairs (
            run_id, skill, event_id, pair_id, representative_article_id, member_article_id,
            representative_title, member_title, current_member_role, same_event_basis,
            rule_relation_recommendation, rule_relation_reason, title_similarity,
            left_action_hint, right_action_hint, left_topic_hint, right_topic_hint,
            left_primary_entity, right_primary_entity, shared_entity_hints_json,
            new_numeric_hints_json, new_detail_hints_json, new_focus_hints_json,
            llm_status, llm_model, llm_prompt_version, llm_relation_recommendation,
            llm_confidence, llm_reason, llm_evidence_summary_json, trace_run_id,
            input_payload_json, response_json
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        [
            (
                run_id,
                skill,
                str(item.get("event_id", "") or ""),
                str(item.get("pair_id", "") or ""),
                str(item.get("representative_article_id", "") or ""),
                str(item.get("member_article_id", "") or ""),
                str(item.get("representative_title", "") or ""),
                str(item.get("member_title", "") or ""),
                str(item.get("current_member_role", "") or ""),
                str(item.get("same_event_basis", "") or ""),
                str(item.get("rule_relation_recommendation", "") or ""),
                str(item.get("rule_relation_reason", "") or ""),
                float(item.get("title_similarity", 0.0) or 0.0),
                str(item.get("left_action_hint", "") or ""),
                str(item.get("right_action_hint", "") or ""),
                str(item.get("left_topic_hint", "") or ""),
                str(item.get("right_topic_hint", "") or ""),
                str(item.get("left_primary_entity", "") or ""),
                str(item.get("right_primary_entity", "") or ""),
                json.dumps(item.get("shared_entity_hints", {}) or {}, ensure_ascii=False),
                json.dumps(item.get("new_numeric_hints", []) or [], ensure_ascii=False),
                json.dumps(item.get("new_detail_hints", []) or [], ensure_ascii=False),
                json.dumps(item.get("new_focus_hints", []) or [], ensure_ascii=False),
                str(item.get("llm_status", "not_run") or "not_run"),
                str(item.get("llm_model", "") or ""),
                str(item.get("llm_prompt_version", "") or ""),
                str(item.get("llm_relation_recommendation", "needs_review") or "needs_review"),
                str(item.get("llm_confidence", "low") or "low"),
                str(item.get("llm_reason", "") or ""),
                json.dumps(item.get("llm_evidence_summary", []) or [], ensure_ascii=False),
                str(item.get("trace_run_id", "") or ""),
                json.dumps(item.get("input_payload", {}) or {}, ensure_ascii=False),
                json.dumps(item.get("response_payload", {}) or {}, ensure_ascii=False),
            )
            for item in pairs
            if str(item.get("pair_id", "")).strip()
        ],
    )
    conn.commit()
    conn.close()


def record_relation_llm_full_judgements(db_path: str, run_id: str, skill: str, pairs: list[dict]) -> None:
    """Persist full-cluster relation-layer LLM judgements."""
    print(f"record_relation_llm_full_judgements: writing {len(pairs)} pairs")
    conn = connect_fact_db(str(Path(db_path).expanduser()))
    conn.execute("DELETE FROM relation_llm_full_judgement_audits WHERE run_id = ?", (run_id,))
    conn.execute(
        """
        INSERT OR REPLACE INTO relation_llm_full_judgement_audits (
            run_id, skill, eligible_pair_count, attempted_pair_count, scored_pair_count,
            duplicate_pair_count, incremental_pair_count, distinct_pair_count, needs_review_pair_count,
            timeout_pair_count, unavailable_pair_count, invalid_output_pair_count, skipped_pair_count
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            run_id,
            skill,
            len(pairs),
            sum(1 for item in pairs if item.get("llm_status") not in {"not_run", "skipped"}),
            sum(1 for item in pairs if item.get("llm_status") == "scored"),
            sum(1 for item in pairs if item.get("llm_relation_recommendation") == "duplicate"),
            sum(1 for item in pairs if item.get("llm_relation_recommendation") == "incremental"),
            sum(1 for item in pairs if item.get("llm_relation_recommendation") == "distinct"),
            sum(1 for item in pairs if item.get("llm_relation_recommendation") == "needs_review"),
            sum(1 for item in pairs if item.get("llm_status") == "timeout"),
            sum(1 for item in pairs if item.get("llm_status") == "unavailable"),
            sum(1 for item in pairs if item.get("llm_status") == "invalid_output"),
            sum(1 for item in pairs if item.get("llm_status") == "skipped"),
        ),
    )
    if not pairs:
        conn.commit()
        conn.close()
        return
    conn.executemany(
        """
        INSERT OR REPLACE INTO shadow_relation_llm_judgement_pairs (
            run_id, skill, event_id, pair_id, representative_article_id, member_article_id,
            representative_title, member_title, current_member_role, same_event_basis,
            rule_relation_recommendation, rule_relation_reason, title_similarity,
            left_action_hint, right_action_hint, left_topic_hint, right_topic_hint,
            left_primary_entity, right_primary_entity, shared_entity_hints_json,
            new_numeric_hints_json, new_detail_hints_json, new_focus_hints_json,
            llm_status, llm_model, llm_prompt_version, llm_relation_recommendation,
            llm_confidence, llm_reason, llm_evidence_summary_json, trace_run_id,
            input_payload_json, response_json, judge_mode
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        [
            (
                run_id,
                skill,
                str(item.get("event_id", "") or ""),
                str(item.get("pair_id", "") or ""),
                str(item.get("representative_article_id", "") or ""),
                str(item.get("member_article_id", "") or ""),
                str(item.get("representative_title", "") or ""),
                str(item.get("member_title", "") or ""),
                str(item.get("current_member_role", "") or ""),
                str(item.get("same_event_basis", "") or ""),
                str(item.get("rule_relation_recommendation", "") or ""),
                str(item.get("rule_relation_reason", "") or ""),
                float(item.get("title_similarity", 0.0) or 0.0),
                str(item.get("left_action_hint", "") or ""),
                str(item.get("right_action_hint", "") or ""),
                str(item.get("left_topic_hint", "") or ""),
                str(item.get("right_topic_hint", "") or ""),
                str(item.get("left_primary_entity", "") or ""),
                str(item.get("right_primary_entity", "") or ""),
                json.dumps(item.get("shared_entity_hints", {}) or {}, ensure_ascii=False),
                json.dumps(item.get("new_numeric_hints", []) or [], ensure_ascii=False),
                json.dumps(item.get("new_detail_hints", []) or [], ensure_ascii=False),
                json.dumps(item.get("new_focus_hints", []) or [], ensure_ascii=False),
                str(item.get("llm_status", "not_run") or "not_run"),
                str(item.get("llm_model", "") or ""),
                str(item.get("llm_prompt_version", "") or ""),
                str(item.get("llm_relation_recommendation", "needs_review") or "needs_review"),
                str(item.get("llm_confidence", "low") or "low"),
                str(item.get("llm_reason", "") or ""),
                json.dumps(item.get("llm_evidence_summary", []) or [], ensure_ascii=False),
                str(item.get("trace_run_id", "") or ""),
                json.dumps(item.get("input_payload", {}) or {}, ensure_ascii=False),
                json.dumps(item.get("response_payload", {}) or {}, ensure_ascii=False),
                "full_cluster",
            )
            for item in pairs
            if str(item.get("pair_id", "")).strip()
        ],
    )
    conn.commit()
    conn.close()
    print(f"record_relation_llm_full_judgements: wrote {len(pairs)} pairs")


def list_recent_soft_merge_judgement_runs(db_path: str, limit: int | None = 10) -> list[dict]:
    """Return recent run-level summaries for Stage 2 shadow soft-merge judgements."""
    return _soft_merge_audit.list_recent_soft_merge_judgement_runs(db_path, limit=limit)


def list_recent_soft_merge_near_miss_runs(db_path: str, limit: int = 10) -> list[dict]:
    """Return recent run-level summaries for Stage 2 blocked near-miss pairs."""
    return _soft_merge_audit.list_recent_soft_merge_near_miss_runs(db_path, limit=limit)


def get_soft_merge_near_miss_run_audit(db_path: str, run_id: str) -> dict | None:
    """Return one run's blocked soft-merge near-miss pairs."""
    return _soft_merge_audit.get_soft_merge_near_miss_run_audit(db_path, run_id)


def get_soft_merge_judgement_run_audit(db_path: str, run_id: str) -> dict | None:
    """Return one run's shadow soft-merge judgement results."""
    return _soft_merge_audit.get_soft_merge_judgement_run_audit(db_path, run_id)


def list_recent_shadow_relation_runs(db_path: str, limit: int = 10) -> list[dict]:
    """Return recent run-level summaries for Stage C shadow relation judgements."""
    return _relation_audit.list_recent_shadow_relation_runs(db_path, limit=limit)


def list_recent_shadow_relation_llm_runs(db_path: str, limit: int = 10) -> list[dict]:
    """Return recent run-level summaries for relation-layer LLM shadow judgements."""
    return _relation_audit.list_recent_shadow_relation_llm_runs(db_path, limit=limit)


def get_shadow_relation_run_audit(db_path: str, run_id: str) -> dict | None:
    """Return one run's Stage C shadow relation judgements."""
    return _relation_audit.get_shadow_relation_run_audit(db_path, run_id)


def get_shadow_relation_llm_run_audit(db_path: str, run_id: str) -> dict | None:
    """Return one run's relation-layer LLM shadow judgements."""
    return _relation_audit.get_shadow_relation_llm_run_audit(db_path, run_id)


def build_event_cluster_eval_sample(db_path: str, limit: int = 40) -> dict:
    """Build a small manually-labelable eval sample from existing audit tables."""
    return _eval.build_event_cluster_eval_sample(db_path, limit=limit)
