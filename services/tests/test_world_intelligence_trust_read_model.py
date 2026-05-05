from __future__ import annotations

import sqlite3

from services.app.world_intelligence_duplicate_candidates import (
    DUPLICATE_OPEN_THRESHOLD,
    list_world_intel_duplicate_candidates,
    refresh_world_intel_duplicate_candidates,
)
from services.app.world_intelligence_ingest import init_world_intelligence_tables
from services.app.world_intelligence_trust_read_model import (
    build_world_intel_event_trust_index,
    build_world_intel_event_trust_snapshot,
)


def _insert_event(
    conn: sqlite3.Connection,
    *,
    event_id: str,
    title_cn: str = "默认标题",
    title_original: str = "Default Title",
    main_category: str = "科技",
    primary_geo: str = "global",
    source_count: int = 1,
    governance_state: str = "stable",
    last_material_update_at: str = "2026-04-15T08:00:00Z",
    last_seen_at: str = "2026-04-15T08:00:00Z",
    merged_into_event_id: str = "",
) -> None:
    conn.execute(
        """
        INSERT INTO world_intel_events (
            event_id, run_id, story_key, window_start, window_end, title_cn, title_original,
            summary_cn, main_category, topic_tags_json, source_count, rough_authority_count,
            importance_judgement, continuity_state, why_included, classification_confidence,
            merge_confidence, source_mix_json, rank_bucket, rank_tuple_json, read_state,
            attention_state, first_seen_at, last_seen_at, last_material_update_at,
            material_update_reason, last_read_at, read_version, active_in_window,
            window_bucket_day, window_bucket_week, window_bucket_month, created_at,
            primary_geo, governance_state, merged_into_event_id
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            event_id,
            "processor-1",
            f"story-{event_id}",
            "2026-04-14T08:00:00Z",
            "2026-04-15T08:00:00Z",
            title_cn,
            title_original,
            "默认摘要",
            main_category,
            "[]",
            source_count,
            1,
            "high",
            "new",
            "test",
            0.9,
            0.8,
            "[\"legacy_feed\"]",
            "high",
            "[3,2,1,2]",
            "unread",
            "fresh",
            "2026-04-15T08:00:00Z",
            last_seen_at,
            last_material_update_at,
            "new_event",
            "",
            0,
            1,
            "2026-04-15",
            "2026-W16",
            "2026-04",
            "2026-04-15T08:00:00Z",
            primary_geo,
            governance_state,
            merged_into_event_id,
        ),
    )


def _insert_source(
    conn: sqlite3.Connection,
    *,
    event_id: str,
    url: str,
    publisher: str = "Reuters",
    title_original: str = "Source Title",
    published_at: str = "2026-04-15T07:55:00Z",
) -> None:
    conn.execute(
        """
        INSERT INTO world_intel_event_sources (
            event_id, publisher, url, source_type, published_at, title_original
        ) VALUES (?, ?, ?, ?, ?, ?)
        """,
        (event_id, publisher, url, "legacy_feed", published_at, title_original),
    )


def _insert_governance_job(
    conn: sqlite3.Connection,
    *,
    event_id: str,
    job_status: str = "pending",
    job_type: str = "geo_review",
    idempotency_key: str | None = None,
) -> None:
    conn.execute(
        """
        INSERT INTO world_intel_governance_jobs (
            job_id, event_id, job_type, job_status, idempotency_key,
            created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (
            f"job-{event_id}-{job_status}",
            event_id,
            job_type,
            job_status,
            idempotency_key or f"key-{event_id}-{job_status}",
            "2026-04-15T08:00:00Z",
            "2026-04-15T08:00:00Z",
        ),
    )


# ---------- trust read model ----------


def test_multi_source_event_returns_confirmed(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    with sqlite3.connect(db_path) as conn:
        _insert_event(conn, event_id="wi-multi", source_count=3)
        _insert_source(conn, event_id="wi-multi", url="https://a.example.com/x")
        _insert_source(conn, event_id="wi-multi", url="https://b.example.com/x", publisher="AP")
        conn.commit()

    snapshot = build_world_intel_event_trust_snapshot(db_path, "wi-multi")
    assert snapshot["trust_state"] == "confirmed"
    kinds = {b["kind"] for b in snapshot["badges"]}
    assert "multi_source_confirmed" in kinds
    assert snapshot["source_count"] == 2


def test_single_source_event_returns_single_source_observation(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    with sqlite3.connect(db_path) as conn:
        _insert_event(conn, event_id="wi-single", source_count=1)
        _insert_source(conn, event_id="wi-single", url="https://a.example.com/x")
        conn.commit()

    snapshot = build_world_intel_event_trust_snapshot(db_path, "wi-single")
    assert snapshot["trust_state"] == "single_source_observation"
    kinds = {b["kind"] for b in snapshot["badges"]}
    assert "single_source_observation" in kinds


def test_pending_governance_job_returns_needs_governance(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    with sqlite3.connect(db_path) as conn:
        _insert_event(conn, event_id="wi-prov", source_count=2, governance_state="stable")
        _insert_source(conn, event_id="wi-prov", url="https://a.example.com/x")
        _insert_source(conn, event_id="wi-prov", url="https://b.example.com/x", publisher="AP")
        _insert_governance_job(conn, event_id="wi-prov", job_status="pending")
        conn.commit()

    snapshot = build_world_intel_event_trust_snapshot(db_path, "wi-prov")
    assert snapshot["trust_state"] == "needs_governance"
    kinds = {b["kind"] for b in snapshot["badges"]}
    assert "needs_governance" in kinds
    assert snapshot["pending_governance_job_count"] == 1


def test_no_source_event_marks_summary_lag_and_warning(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    with sqlite3.connect(db_path) as conn:
        _insert_event(conn, event_id="wi-empty", source_count=0)
        conn.commit()

    snapshot = build_world_intel_event_trust_snapshot(db_path, "wi-empty")
    kinds = {b["kind"] for b in snapshot["badges"]}
    assert "no_traceable_source" in kinds
    assert "summary_may_lag" in kinds
    assert snapshot["trust_state"] == "summary_may_lag"


def test_summary_lag_when_latest_source_newer_than_event_update(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    with sqlite3.connect(db_path) as conn:
        _insert_event(
            conn,
            event_id="wi-lag",
            source_count=2,
            last_material_update_at="2026-04-15T00:00:00Z",
            last_seen_at="2026-04-15T00:00:00Z",
        )
        _insert_source(
            conn, event_id="wi-lag", url="https://a.example.com/x", published_at="2026-04-15T20:00:00Z"
        )
        _insert_source(
            conn, event_id="wi-lag", url="https://b.example.com/x", publisher="AP", published_at="2026-04-15T20:00:00Z"
        )
        conn.commit()

    snapshot = build_world_intel_event_trust_snapshot(db_path, "wi-lag")
    kinds = {b["kind"] for b in snapshot["badges"]}
    assert "summary_may_lag" in kinds
    assert snapshot["trust_state"] == "summary_may_lag"


def test_index_returns_snapshot_for_each_event(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    with sqlite3.connect(db_path) as conn:
        _insert_event(conn, event_id="wi-a", source_count=2)
        _insert_event(conn, event_id="wi-b", source_count=1)
        _insert_source(conn, event_id="wi-a", url="https://a/1")
        _insert_source(conn, event_id="wi-a", url="https://a/2", publisher="AP")
        _insert_source(conn, event_id="wi-b", url="https://b/1")
        conn.commit()

    index = build_world_intel_event_trust_index(db_path, event_ids=["wi-a", "wi-b"])
    assert set(index.keys()) == {"wi-a", "wi-b"}
    assert index["wi-a"]["trust_state"] == "confirmed"
    assert index["wi-b"]["trust_state"] == "single_source_observation"


def test_stable_event_with_open_duplicate_candidate_marks_suspected_duplicate(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    base_title_cn = "美俄外长会晤讨论乌克兰局势"
    base_title_orig = "Russia US foreign ministers meet on Ukraine"
    with sqlite3.connect(db_path) as conn:
        _insert_event(
            conn,
            event_id="wi-dup-a",
            source_count=2,
            title_cn=base_title_cn,
            title_original=base_title_orig,
            main_category="国际",
            primary_geo="global",
        )
        _insert_event(
            conn,
            event_id="wi-dup-b",
            source_count=2,
            title_cn=base_title_cn + "（更新）",
            title_original=base_title_orig + " (update)",
            main_category="国际",
            primary_geo="global",
        )
        for eid in ("wi-dup-a", "wi-dup-b"):
            _insert_source(conn, event_id=eid, url=f"https://a.example.com/{eid}-1")
            _insert_source(conn, event_id=eid, url=f"https://b.example.com/{eid}-2", publisher="AP")
        conn.commit()

    refresh_result = refresh_world_intel_duplicate_candidates(db_path, lookback_hours=72, now="2026-04-15T10:00:00Z")
    assert refresh_result["opened_or_updated"] >= 1

    snapshot = build_world_intel_event_trust_snapshot(db_path, "wi-dup-a")
    kinds = {b["kind"] for b in snapshot["badges"]}
    assert "suspected_duplicate" in kinds
    assert snapshot["trust_state"] == "suspected_duplicate"
    assert snapshot["unresolved_duplicate_count"] >= 1


def test_trust_snapshot_uses_actual_sources_table_count_not_events_column(tmp_path):
    """events.source_count=2 but sources table only has 0 rows ⇒ snapshot must
    treat as no_traceable_source/single_source_observation, not multi-source."""
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    with sqlite3.connect(db_path) as conn:
        _insert_event(
            conn,
            event_id="wi-mismatch",
            title_cn="历史数据 source_count 与 sources 不一致",
            source_count=2,
        )
        conn.commit()

    snap = build_world_intel_event_trust_snapshot(db_path, "wi-mismatch", now="2026-04-15T10:00:00Z")
    assert snap["source_count"] == 0
    badge_kinds = {b["kind"] for b in snap["badges"]}
    assert "multi_source_confirmed" not in badge_kinds
    assert "no_traceable_source" in badge_kinds or "single_source_observation" in badge_kinds
