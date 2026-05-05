"""Cluster and settlement audit helpers for fact_store."""

import json
from pathlib import Path
import sqlite3

from solo_agent.core.fact_db import connect_fact_db


CLUSTER_SUMMARY_SQL = """
    SELECT
        run_id,
        skill,
        MAX(created_at) AS latest_at,
        COUNT(*) AS cluster_count,
        COALESCE(SUM(CASE WHEN event_lifecycle = 'new_event' THEN 1 ELSE 0 END), 0) AS new_event_count,
        COALESCE(SUM(CASE WHEN event_lifecycle = 'updated_event' THEN 1 ELSE 0 END), 0) AS updated_event_count,
        COALESCE(SUM(cluster_size), 0) AS member_count,
        COALESCE(SUM(duplicate_count), 0) AS duplicate_count,
        COALESCE(SUM(incremental_count), 0) AS incremental_count,
        COALESCE(SUM(new_member_count), 0) AS new_member_count,
        COALESCE(SUM(new_duplicate_member_count), 0) AS new_duplicate_member_count,
        COALESCE(SUM(new_incremental_member_count), 0) AS new_incremental_member_count,
        COALESCE(SUM(CASE WHEN alerted_at != '' THEN 1 ELSE 0 END), 0) AS alerted_cluster_count,
        COALESCE(SUM(CASE WHEN settled_at != '' THEN 1 ELSE 0 END), 0) AS settled_cluster_count,
        COALESCE(SUM(CASE WHEN pushed_at != '' THEN 1 ELSE 0 END), 0) AS pushed_cluster_count,
        COALESCE(SUM(CASE WHEN alerted_at = '' AND settled_at = '' AND pushed_at = '' THEN 1 ELSE 0 END), 0) AS candidate_only_cluster_count,
        COALESCE(SUM(CASE WHEN alerted_at != '' AND settled_at = '' THEN 1 ELSE 0 END), 0) AS alerted_only_cluster_count,
        COALESCE(SUM(CASE WHEN settled_at != '' AND pushed_at = '' THEN 1 ELSE 0 END), 0) AS settled_only_cluster_count,
        COALESCE(SUM(CASE WHEN settled_at != '' AND pushed_at != '' THEN 1 ELSE 0 END), 0) AS settled_pushed_cluster_count
    FROM event_clusters
"""


EVENT_SETTLEMENT_SUMMARY_SQL = """
    SELECT
        run_id,
        skill,
        MAX(created_at) AS latest_at,
        COUNT(*) AS planned_event_count,
        COALESCE(SUM(CASE WHEN settlement_decision = 'would_settle' THEN 1 ELSE 0 END), 0) AS would_settle_event_count,
        COALESCE(SUM(CASE WHEN settlement_decision != 'would_settle' THEN 1 ELSE 0 END), 0) AS would_skip_event_count,
        COALESCE(SUM(planned_readback_article_count), 0) AS would_readback_article_count,
        COALESCE(SUM(held_incremental_count), 0) AS incremental_held_count
    FROM shadow_event_settlement_plans
"""


def record_event_clusters(db_path: str, run_id: str, skill: str, clusters: list[dict]) -> None:
    """Persist deterministic shadow event clusters for one run."""
    if not clusters:
        return
    conn = connect_fact_db(str(Path(db_path).expanduser()))
    conn.executemany(
        """
        INSERT OR REPLACE INTO event_clusters (
            run_id, skill, event_id, title, representative_article_id,
            event_lifecycle, reused_existing_event,
            cluster_size, duplicate_count, incremental_count,
            new_member_count, new_duplicate_member_count, new_incremental_member_count
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        [
            (
                run_id,
                skill,
                cluster["event_id"],
                cluster["title"],
                cluster["representative_article_id"],
                str(cluster.get("event_lifecycle", "") or ""),
                1 if cluster.get("reused_existing_event") else 0,
                int(cluster.get("cluster_size", 0) or 0),
                int(cluster.get("duplicate_count", 0) or 0),
                int(cluster.get("incremental_count", 0) or 0),
                int(cluster.get("new_member_count", 0) or 0),
                int(cluster.get("new_duplicate_member_count", 0) or 0),
                int(cluster.get("new_incremental_member_count", 0) or 0),
            )
            for cluster in clusters
        ],
    )
    conn.executemany(
        """
        INSERT OR REPLACE INTO event_cluster_members (
            run_id, event_id, article_id, role, title, published, title_similarity
        ) VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        [
            (
                run_id,
                cluster["event_id"],
                member["article_id"],
                member["role"],
                member.get("title", ""),
                int(member.get("published", 0) or 0),
                float(member.get("title_similarity", 0) or 0),
            )
            for cluster in clusters
            for member in cluster.get("members", [])
        ],
    )
    conn.commit()
    conn.close()


def record_event_resolver_run_audit(db_path: str, run_id: str, skill: str, audit: dict) -> None:
    """Persist one run's event resolver audit payload."""
    if not audit:
        return
    conn = connect_fact_db(str(Path(db_path).expanduser()))
    conn.execute(
        """
        INSERT OR REPLACE INTO event_cluster_run_audits (
            run_id, skill, audit_json
        ) VALUES (?, ?, ?)
        """,
        (
            run_id,
            skill,
            json.dumps(dict(audit), ensure_ascii=False, sort_keys=True),
        ),
    )
    conn.commit()
    conn.close()


def mark_event_clusters_alerted(db_path: str, run_id: str, article_ids: list[str]) -> None:
    """Mark event clusters alerted when urgent-scan pushes representative articles."""
    _mark_event_clusters_from_articles(
        db_path=db_path,
        run_id=run_id,
        article_ids=article_ids,
        timestamp_column="alerted_at",
    )


def mark_event_clusters_settled(db_path: str, run_id: str) -> None:
    """Mark all clusters in a daily settlement run as settled."""
    conn = connect_fact_db(str(Path(db_path).expanduser()))
    conn.execute(
        """
        UPDATE event_clusters
        SET settled_at = CURRENT_TIMESTAMP
        WHERE run_id = ?
        """,
        (run_id,),
    )
    conn.commit()
    conn.close()


def mark_event_clusters_settled_for_articles(db_path: str, run_id: str, article_ids: list[str]) -> None:
    """Mark only clusters touched by selected article IDs as settled for one run."""
    _mark_event_clusters_from_articles(
        db_path=db_path,
        run_id=run_id,
        article_ids=article_ids,
        timestamp_column="settled_at",
    )


def mark_event_clusters_pushed(db_path: str, run_id: str, article_ids: list[str]) -> None:
    """Mark clusters that had one or more selected articles pushed in this run."""
    normalized_ids = [
        str(article_id).strip()
        for article_id in article_ids
        if str(article_id).strip()
    ]
    if not normalized_ids:
        return
    conn = connect_fact_db(str(Path(db_path).expanduser()))
    placeholders = ",".join("?" for _ in normalized_ids)
    rows = conn.execute(
        f"""
        SELECT event_id, COUNT(*) AS pushed_article_count
        FROM event_cluster_members
        WHERE run_id = ? AND article_id IN ({placeholders})
        GROUP BY event_id
        """,
        [run_id, *normalized_ids],
    ).fetchall()
    conn.executemany(
        """
        UPDATE event_clusters
        SET pushed_at = CURRENT_TIMESTAMP, pushed_article_count = ?
        WHERE run_id = ? AND event_id = ?
        """,
        [
            (int(row[1] or 0), run_id, row[0])
            for row in rows
        ],
    )
    conn.commit()
    conn.close()


def list_recent_cluster_runs(db_path: str, limit: int = 10) -> list[dict]:
    """Return recent run-level event cluster summaries."""
    conn = connect_fact_db(str(Path(db_path).expanduser()))
    conn.row_factory = sqlite3.Row
    rows = _list_cluster_summaries(conn, limit)
    conn.close()
    return [dict(row) for row in rows]


def get_cluster_run_audit(db_path: str, run_id: str) -> dict | None:
    """Return one run's event cluster summary."""
    conn = connect_fact_db(str(Path(db_path).expanduser()))
    conn.row_factory = sqlite3.Row
    row = _get_cluster_summary(conn, run_id)
    if not row:
        conn.close()
        return None
    clusters = conn.execute(
        """
        SELECT
            event_id,
            title,
            representative_article_id,
            event_lifecycle,
            reused_existing_event,
            cluster_size,
            duplicate_count,
            incremental_count,
            new_member_count,
            new_duplicate_member_count,
            new_incremental_member_count,
            alerted_at,
            settled_at,
            pushed_at,
            pushed_article_count
        FROM event_clusters
        WHERE run_id = ?
        ORDER BY cluster_size DESC, event_id ASC
        """,
        (run_id,),
    ).fetchall()
    members = conn.execute(
        """
        SELECT
            event_id,
            article_id,
            role,
            title,
            published,
            title_similarity
        FROM event_cluster_members
        WHERE run_id = ?
        ORDER BY
            event_id ASC,
            CASE role
                WHEN 'representative' THEN 0
                WHEN 'incremental' THEN 1
                ELSE 2
            END ASC,
            published DESC
        """,
        (run_id,),
    ).fetchall()
    conn.close()
    by_event_id: dict[str, list[dict]] = {}
    for member in members:
        by_event_id.setdefault(member["event_id"], []).append(dict(member))
    payload = dict(row)
    payload["clusters"] = []
    for cluster in clusters:
        cluster_payload = dict(cluster)
        cluster_payload["reused_existing_event"] = bool(cluster_payload.get("reused_existing_event"))
        cluster_payload["event_lifecycle"] = _normalize_cluster_event_lifecycle(cluster_payload)
        cluster_payload["event_state"] = _derive_cluster_event_state(cluster_payload)
        cluster_payload["delivery_state"] = "pushed" if cluster_payload.get("pushed_at") else "not_pushed"
        cluster_payload["members"] = by_event_id.get(cluster["event_id"], [])
        payload["clusters"].append(cluster_payload)
    return payload


def get_event_resolver_run_audit(db_path: str, run_id: str) -> dict | None:
    """Return one run's event resolver audit payload."""
    conn = connect_fact_db(str(Path(db_path).expanduser()))
    conn.row_factory = sqlite3.Row
    row = conn.execute(
        """
        SELECT run_id, skill, audit_json, created_at
        FROM event_cluster_run_audits
        WHERE run_id = ?
        LIMIT 1
        """,
        (run_id,),
    ).fetchone()
    conn.close()
    if not row:
        return None
    payload = json.loads(str(row["audit_json"] or "{}") or "{}")
    payload["run_id"] = row["run_id"]
    payload["skill"] = row["skill"]
    payload["created_at"] = row["created_at"]
    return payload


def record_shadow_event_settlement_plans(db_path: str, run_id: str, skill: str, plans: list[dict]) -> None:
    """Persist shadow event-settlement plans without changing production side effects."""
    if not plans:
        return
    conn = connect_fact_db(str(Path(db_path).expanduser()))
    conn.executemany(
        """
        INSERT OR REPLACE INTO shadow_event_settlement_plans (
            run_id, skill, event_id, event_title, representative_article_id, cluster_size,
            settlement_decision, decision_reason, readback_mode,
            planned_readback_article_count, held_incremental_count
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        [
            (
                run_id,
                skill,
                item["event_id"],
                item.get("event_title", ""),
                item.get("representative_article_id", ""),
                int(item.get("cluster_size", 0) or 0),
                item.get("settlement_decision", "would_skip"),
                item.get("decision_reason", ""),
                item.get("readback_mode", ""),
                int(item.get("planned_readback_article_count", 0) or 0),
                int(item.get("held_incremental_count", 0) or 0),
            )
            for item in plans
        ],
    )
    conn.executemany(
        """
        INSERT OR REPLACE INTO shadow_event_settlement_members (
            run_id, event_id, article_id, member_role, title, published,
            would_settle, would_readback, decision_reason
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        [
            (
                run_id,
                item["event_id"],
                member["article_id"],
                member.get("member_role", ""),
                member.get("title", ""),
                int(member.get("published", 0) or 0),
                1 if member.get("would_settle") else 0,
                1 if member.get("would_readback") else 0,
                member.get("decision_reason", ""),
            )
            for item in plans
            for member in item.get("members", [])
        ],
    )
    conn.commit()
    conn.close()


def list_recent_event_settlement_runs(db_path: str, limit: int = 10) -> list[dict]:
    """Return recent run-level summaries for shadow event-settlement plans."""
    conn = connect_fact_db(str(Path(db_path).expanduser()))
    conn.row_factory = sqlite3.Row
    rows = _list_event_settlement_summaries(conn, limit)
    conn.close()
    return [dict(row) for row in rows]


def get_event_settlement_run_audit(db_path: str, run_id: str) -> dict | None:
    """Return one run's shadow event-settlement audit payload."""
    conn = connect_fact_db(str(Path(db_path).expanduser()))
    conn.row_factory = sqlite3.Row
    row = _get_event_settlement_summary(conn, run_id)
    if not row:
        conn.close()
        return None
    plans = conn.execute(
        """
        SELECT
            event_id,
            event_title,
            representative_article_id,
            cluster_size,
            settlement_decision,
            decision_reason,
            readback_mode,
            planned_readback_article_count,
            held_incremental_count
        FROM shadow_event_settlement_plans
        WHERE run_id = ?
        ORDER BY
            CASE settlement_decision
                WHEN 'would_settle' THEN 0
                ELSE 1
            END ASC,
            cluster_size DESC,
            event_id ASC
        """,
        (run_id,),
    ).fetchall()
    members = conn.execute(
        """
        SELECT
            event_id,
            article_id,
            member_role,
            title,
            published,
            would_settle,
            would_readback,
            decision_reason
        FROM shadow_event_settlement_members
        WHERE run_id = ?
        ORDER BY
            event_id ASC,
            CASE member_role
                WHEN 'representative' THEN 0
                WHEN 'incremental' THEN 1
                ELSE 2
            END ASC,
            published DESC
        """,
        (run_id,),
    ).fetchall()
    conn.close()

    by_event_id: dict[str, list[dict]] = {}
    for member in members:
        member_payload = dict(member)
        member_payload["would_settle"] = bool(member_payload.get("would_settle"))
        member_payload["would_readback"] = bool(member_payload.get("would_readback"))
        by_event_id.setdefault(member["event_id"], []).append(member_payload)

    payload = dict(row)
    payload["events"] = []
    for plan in plans:
        event_payload = dict(plan)
        event_payload["members"] = by_event_id.get(plan["event_id"], [])
        payload["events"].append(event_payload)
    return payload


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


def _mark_event_clusters_from_articles(
    db_path: str,
    run_id: str,
    article_ids: list[str],
    timestamp_column: str,
) -> None:
    normalized_ids = [
        str(article_id).strip()
        for article_id in article_ids
        if str(article_id).strip()
    ]
    if not normalized_ids:
        return
    conn = connect_fact_db(str(Path(db_path).expanduser()))
    placeholders = ",".join("?" for _ in normalized_ids)
    event_ids = [
        row[0]
        for row in conn.execute(
            f"""
            SELECT DISTINCT event_id
            FROM event_cluster_members
            WHERE run_id = ? AND article_id IN ({placeholders})
            """,
            [run_id, *normalized_ids],
        ).fetchall()
    ]
    if event_ids:
        conn.executemany(
            f"UPDATE event_clusters SET {timestamp_column} = CURRENT_TIMESTAMP WHERE run_id = ? AND event_id = ?",
            [(run_id, event_id) for event_id in event_ids],
        )
    conn.commit()
    conn.close()


def _derive_cluster_event_state(cluster: dict) -> str:
    if cluster.get("settled_at"):
        return "settled"
    if cluster.get("alerted_at"):
        return "alerted"
    return "candidate"


def _normalize_cluster_event_lifecycle(cluster: dict) -> str:
    lifecycle = str(cluster.get("event_lifecycle", "") or "").strip()
    if lifecycle in {"new_event", "updated_event"}:
        return lifecycle
    return "unspecified"
