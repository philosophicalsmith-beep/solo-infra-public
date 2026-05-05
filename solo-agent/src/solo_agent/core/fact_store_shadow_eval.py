"""Eval-sample helpers extracted from fact_store shadow audits."""

import sqlite3
from pathlib import Path

from solo_agent.core.fact_db import connect_fact_db


def table_exists(conn: sqlite3.Connection, table_name: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
        (table_name,),
    ).fetchone()
    return row is not None


def eval_pair_dedup_key(left_title: str, right_title: str) -> str:
    normalized = sorted(
        [
            " ".join(str(left_title or "").strip().lower().split()),
            " ".join(str(right_title or "").strip().lower().split()),
        ]
    )
    return "||".join(normalized)


def load_eval_judgement_candidates(conn: sqlite3.Connection) -> list[dict]:
    rows = conn.execute(
        """
        SELECT
            pairs.run_id,
            pairs.group_id,
            pairs.pair_id,
            pairs.left_event_id,
            pairs.right_event_id,
            pairs.merge_decision,
            pairs.decision_reason,
            pairs.title_similarity,
            left_cluster.title AS left_title,
            right_cluster.title AS right_title
        FROM shadow_soft_merge_judgement_pairs AS pairs
        LEFT JOIN event_clusters AS left_cluster
          ON left_cluster.run_id = pairs.run_id
         AND left_cluster.event_id = pairs.left_event_id
        LEFT JOIN event_clusters AS right_cluster
          ON right_cluster.run_id = pairs.run_id
         AND right_cluster.event_id = pairs.right_event_id
        ORDER BY
            CASE pairs.merge_decision
                WHEN 'needs_review' THEN 0
                WHEN 'would_merge' THEN 1
                ELSE 2
            END,
            pairs.title_similarity DESC,
            pairs.created_at DESC,
            pairs.pair_id ASC
        """
    ).fetchall()
    candidates = []
    for row in rows:
        left_title = str(row["left_title"] or "").strip()
        right_title = str(row["right_title"] or "").strip()
        if not left_title or not right_title:
            continue
        merge_decision = str(row["merge_decision"] or "").strip()
        suggested_label = "distinct" if merge_decision == "keep_separate" else ""
        candidates.append(
            {
                "source_kind": "soft_merge_judgement",
                "run_id": str(row["run_id"] or ""),
                "source_ref": str(row["pair_id"] or ""),
                "left_event_id": str(row["left_event_id"] or ""),
                "right_event_id": str(row["right_event_id"] or ""),
                "left_article_id": "",
                "right_article_id": "",
                "left_title": left_title,
                "right_title": right_title,
                "suggested_label": suggested_label,
                "reason": str(row["decision_reason"] or ""),
                "review_priority": "high" if merge_decision == "needs_review" else "medium",
                "metadata": {
                    "merge_decision": merge_decision,
                    "title_similarity": round(float(row["title_similarity"] or 0.0), 4),
                    "group_id": str(row["group_id"] or ""),
                },
                "dedup_key": eval_pair_dedup_key(left_title, right_title),
            }
        )
    return candidates


def load_eval_near_miss_candidates(conn: sqlite3.Connection) -> list[dict]:
    rows = conn.execute(
        """
        SELECT
            pairs.run_id,
            pairs.pair_id,
            pairs.left_event_id,
            pairs.right_event_id,
            pairs.block_reason,
            pairs.title_similarity,
            left_cluster.title AS left_title,
            right_cluster.title AS right_title
        FROM shadow_soft_merge_near_miss_pairs AS pairs
        LEFT JOIN event_clusters AS left_cluster
          ON left_cluster.run_id = pairs.run_id
         AND left_cluster.event_id = pairs.left_event_id
        LEFT JOIN event_clusters AS right_cluster
          ON right_cluster.run_id = pairs.run_id
         AND right_cluster.event_id = pairs.right_event_id
        ORDER BY
            pairs.title_similarity DESC,
            pairs.created_at DESC,
            pairs.pair_id ASC
        """
    ).fetchall()
    candidates = []
    for row in rows:
        left_title = str(row["left_title"] or "").strip()
        right_title = str(row["right_title"] or "").strip()
        if not left_title or not right_title:
            continue
        candidates.append(
            {
                "source_kind": "soft_merge_near_miss",
                "run_id": str(row["run_id"] or ""),
                "source_ref": str(row["pair_id"] or ""),
                "left_event_id": str(row["left_event_id"] or ""),
                "right_event_id": str(row["right_event_id"] or ""),
                "left_article_id": "",
                "right_article_id": "",
                "left_title": left_title,
                "right_title": right_title,
                "suggested_label": "distinct",
                "reason": str(row["block_reason"] or ""),
                "review_priority": "high",
                "metadata": {
                    "block_reason": str(row["block_reason"] or ""),
                    "title_similarity": round(float(row["title_similarity"] or 0.0), 4),
                },
                "dedup_key": eval_pair_dedup_key(left_title, right_title),
            }
        )
    return candidates


def load_eval_cluster_candidates(conn: sqlite3.Connection) -> list[dict]:
    rows = conn.execute(
        """
        SELECT
            ec.run_id,
            ec.event_id,
            ec.title AS event_title,
            ec.cluster_size,
            ec.duplicate_count,
            ec.incremental_count,
            rep.article_id AS left_article_id,
            rep.title AS left_title,
            member.article_id AS right_article_id,
            member.title AS right_title,
            member.role AS member_role,
            member.title_similarity AS member_title_similarity,
            ec.created_at
        FROM event_clusters AS ec
        JOIN event_cluster_members AS rep
          ON rep.run_id = ec.run_id
         AND rep.event_id = ec.event_id
         AND rep.role = 'representative'
        JOIN event_cluster_members AS member
          ON member.run_id = ec.run_id
         AND member.event_id = ec.event_id
         AND member.article_id != rep.article_id
        WHERE member.role IN ('duplicate', 'incremental')
        ORDER BY
            CASE member.role
                WHEN 'incremental' THEN 0
                ELSE 1
            END,
            member.title_similarity ASC,
            ec.cluster_size DESC,
            ec.created_at DESC,
            ec.event_id ASC
        """
    ).fetchall()
    candidates = []
    for row in rows:
        left_title = str(row["left_title"] or "").strip()
        right_title = str(row["right_title"] or "").strip()
        member_role = str(row["member_role"] or "").strip()
        if not left_title or not right_title or member_role not in {"duplicate", "incremental"}:
            continue
        candidates.append(
            {
                "source_kind": "cluster_member_pair",
                "run_id": str(row["run_id"] or ""),
                "source_ref": f"{row['event_id']}::{row['left_article_id']}::{row['right_article_id']}",
                "left_event_id": str(row["event_id"] or ""),
                "right_event_id": str(row["event_id"] or ""),
                "left_article_id": str(row["left_article_id"] or ""),
                "right_article_id": str(row["right_article_id"] or ""),
                "left_title": left_title,
                "right_title": right_title,
                "suggested_label": member_role,
                "reason": f"cluster_member_role:{member_role}",
                "review_priority": "high" if member_role == "incremental" else "medium",
                "metadata": {
                    "event_title": str(row["event_title"] or ""),
                    "member_role": member_role,
                    "cluster_size": int(row["cluster_size"] or 0),
                    "duplicate_count": int(row["duplicate_count"] or 0),
                    "incremental_count": int(row["incremental_count"] or 0),
                    "title_similarity": round(float(row["member_title_similarity"] or 0.0), 4),
                },
                "dedup_key": eval_pair_dedup_key(left_title, right_title),
            }
        )
    return candidates


def load_eval_relation_candidates(conn: sqlite3.Connection) -> list[dict]:
    rows = conn.execute(
        """
        SELECT
            run_id,
            event_id,
            pair_id,
            representative_article_id,
            member_article_id,
            representative_title,
            member_title,
            relation_recommendation,
            relation_reason,
            title_similarity,
            created_at
        FROM shadow_relation_judgement_pairs
        ORDER BY
            CASE relation_recommendation
                WHEN 'needs_review' THEN 0
                WHEN 'distinct' THEN 1
                WHEN 'incremental' THEN 2
                WHEN 'duplicate' THEN 3
                ELSE 4
            END,
            title_similarity ASC,
            created_at DESC,
            pair_id ASC
        """
    ).fetchall()
    candidates = []
    for row in rows:
        left_title = str(row["representative_title"] or "").strip()
        right_title = str(row["member_title"] or "").strip()
        recommendation = str(row["relation_recommendation"] or "").strip()
        if not left_title or not right_title or recommendation not in {"needs_review", "distinct", "incremental", "duplicate"}:
            continue
        suggested_label = "" if recommendation == "needs_review" else recommendation
        review_priority = "high" if recommendation in {"needs_review", "distinct"} else "medium"
        candidates.append(
            {
                "source_kind": "relation_shadow_pair",
                "run_id": str(row["run_id"] or ""),
                "source_ref": str(row["pair_id"] or ""),
                "left_event_id": str(row["event_id"] or ""),
                "right_event_id": str(row["event_id"] or ""),
                "left_article_id": str(row["representative_article_id"] or ""),
                "right_article_id": str(row["member_article_id"] or ""),
                "left_title": left_title,
                "right_title": right_title,
                "suggested_label": suggested_label,
                "reason": str(row["relation_reason"] or ""),
                "review_priority": review_priority,
                "metadata": {
                    "relation_recommendation": recommendation,
                    "title_similarity": round(float(row["title_similarity"] or 0.0), 4),
                },
                "dedup_key": eval_pair_dedup_key(left_title, right_title),
            }
        )
    return candidates


def build_event_cluster_eval_sample(db_path: str, limit: int = 40) -> dict:
    """Build a small manually-labelable eval sample from existing audit tables."""
    conn = connect_fact_db(str(Path(db_path).expanduser()))
    conn.row_factory = sqlite3.Row

    sample_limit = max(1, min(int(limit or 40), 50))
    has_near_miss = table_exists(conn, "shadow_soft_merge_near_miss_pairs")
    candidate_buckets = {
        "soft_merge_judgement": load_eval_judgement_candidates(conn),
        "soft_merge_near_miss": load_eval_near_miss_candidates(conn) if has_near_miss else [],
        "relation_shadow_pair": load_eval_relation_candidates(conn),
        "cluster_member_pair": load_eval_cluster_candidates(conn),
    }
    conn.close()

    available_counts = {key: len(value) for key, value in candidate_buckets.items()}
    selected_counts = {key: 0 for key in candidate_buckets}
    bucket_count = max(1, len(candidate_buckets))
    per_source_target = min(12, max(6, sample_limit // bucket_count))
    samples: list[dict] = []
    seen_keys: set[str] = set()

    def add_from_bucket(source_key: str, max_items: int | None = None) -> None:
        bucket = candidate_buckets[source_key]
        added = 0
        for item in bucket:
            dedup_key = item.get("dedup_key", "")
            if dedup_key and dedup_key in seen_keys:
                continue
            if dedup_key:
                seen_keys.add(dedup_key)
            sample = dict(item)
            sample.pop("dedup_key", None)
            sample["sample_id"] = f"eval-{len(samples) + 1:03d}"
            sample["label"] = ""
            samples.append(sample)
            selected_counts[source_key] += 1
            added += 1
            if len(samples) >= sample_limit:
                return
            if max_items is not None and added >= max_items:
                return

    for source_key in ("soft_merge_judgement", "soft_merge_near_miss", "relation_shadow_pair", "cluster_member_pair"):
        add_from_bucket(source_key, max_items=per_source_target)
        if len(samples) >= sample_limit:
            break

    if len(samples) < sample_limit:
        for source_key in ("soft_merge_judgement", "soft_merge_near_miss", "relation_shadow_pair", "cluster_member_pair"):
            add_from_bucket(source_key)
            if len(samples) >= sample_limit:
                break

    source_mix = {
        key: {
            "available": available_counts[key],
            "selected": selected_counts[key],
            "selected_ratio": round((selected_counts[key] / max(1, len(samples))), 4),
        }
        for key in candidate_buckets
    }
    coverage_warnings: list[str] = []
    if selected_counts["soft_merge_near_miss"] == 0:
        coverage_warnings.append("near_miss_unavailable_or_empty")
    if selected_counts["soft_merge_judgement"] < min(5, sample_limit):
        coverage_warnings.append("judgement_coverage_thin")
    if selected_counts["relation_shadow_pair"] < min(3, sample_limit):
        coverage_warnings.append("relation_shadow_coverage_thin")
    cluster_ratio = selected_counts["cluster_member_pair"] / max(1, len(samples))
    if cluster_ratio >= 0.7:
        coverage_warnings.append("cluster_member_pairs_dominate")

    return {
        "status": "ok",
        "limit": sample_limit,
        "sample_count": len(samples),
        "dataset_tier": "seed_set",
        "benchmark_ready": False,
        "sampling_strategy": "deterministic_priority_seed",
        "label_schema": ["duplicate", "incremental", "distinct"],
        "available_counts": available_counts,
        "selected_counts": selected_counts,
        "source_mix": source_mix,
        "coverage_warnings": coverage_warnings,
        "samples": samples,
    }
