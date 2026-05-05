from __future__ import annotations

import sqlite3

from services.app.world_intelligence_duplicate_candidates import (
    DUPLICATE_OPEN_THRESHOLD,
    count_open_duplicate_candidates_by_event,
    inspect_world_intel_duplicate_candidate_reconciliation,
    list_world_intel_duplicate_candidates,
    mark_world_intel_duplicate_candidate_dismissed,
    mark_world_intel_duplicate_candidate_resolved,
    reconcile_world_intel_duplicate_candidates_resolved_by_merge,
    refresh_world_intel_duplicate_candidates,
)
from services.app.world_intelligence_ingest import init_world_intelligence_tables, connect_world_intelligence_db


def _insert_event(
    conn: sqlite3.Connection,
    *,
    event_id: str,
    title_cn: str,
    title_original: str = "Some title",
    main_category: str = "国际",
    primary_geo: str = "global",
    source_count: int = 2,
    last_seen_at: str = "2026-04-15T08:00:00Z",
    last_material_update_at: str = "2026-04-15T08:00:00Z",
    merged_into_event_id: str = "",
    governance_state: str = "stable",
    topic_tags_json: str = "[]",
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
            topic_tags_json,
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


def _insert_source(conn, event_id: str, url: str, publisher: str = "Reuters") -> None:
    conn.execute(
        """
        INSERT INTO world_intel_event_sources (
            event_id, publisher, url, source_type, published_at, title_original
        ) VALUES (?, ?, ?, ?, ?, ?)
        """,
        (event_id, publisher, url, "legacy_feed", "2026-04-15T07:55:00Z", "Source title"),
    )


def _insert_duplicate_candidate(
    conn: sqlite3.Connection,
    *,
    candidate_id: str,
    source_event_id: str,
    target_event_id: str,
    status: str = "open",
    score: float = 0.91,
    updated_at: str = "2026-04-15T09:00:00Z",
) -> None:
    conn.execute(
        """
        INSERT INTO world_intel_duplicate_candidates (
            candidate_id, source_event_id, target_event_id, score, reason_json,
            status, created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            candidate_id,
            source_event_id,
            target_event_id,
            score,
            '{"reason":"test"}',
            status,
            "2026-04-15T09:00:00Z",
            updated_at,
        ),
    )


def test_two_high_similarity_events_produce_open_candidate(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    title = "美国与俄罗斯外长就乌克兰停火展开会谈"
    with sqlite3.connect(db_path) as conn:
        _insert_event(conn, event_id="wi-x", title_cn=title)
        _insert_event(conn, event_id="wi-y", title_cn=title + "（最新）")
        _insert_source(conn, "wi-x", "https://example.com/x1")
        _insert_source(conn, "wi-x", "https://example.com/x2", publisher="AP")
        _insert_source(conn, "wi-y", "https://example.com/y1")
        _insert_source(conn, "wi-y", "https://example.com/y2", publisher="AP")
        conn.commit()

    result = refresh_world_intel_duplicate_candidates(db_path, lookback_hours=72, now="2026-04-15T10:00:00Z")
    assert result["opened_or_updated"] >= 1
    assert result["evaluated_pairs"] >= 1

    open_list = list_world_intel_duplicate_candidates(db_path, status="open")
    assert len(open_list) == 1
    candidate = open_list[0]
    assert {candidate["source_event_id"], candidate["target_event_id"]} == {"wi-x", "wi-y"}
    assert candidate["score"] >= DUPLICATE_OPEN_THRESHOLD
    # 稳定排序：source < target
    assert candidate["source_event_id"] < candidate["target_event_id"]
    assert candidate["status"] == "open"


def test_duplicate_candidate_list_includes_endpoint_merge_state(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    with sqlite3.connect(db_path) as conn:
        _insert_event(
            conn,
            event_id="wi-source",
            title_cn="已合并来源事件",
            merged_into_event_id="wi-root",
            governance_state="merged",
        )
        _insert_event(conn, event_id="wi-target", title_cn="仍然活跃目标事件")
        _insert_duplicate_candidate(
            conn,
            candidate_id="cand-merge-state",
            source_event_id="wi-source",
            target_event_id="wi-target",
        )
        conn.commit()

    candidates = list_world_intel_duplicate_candidates(db_path, status="open")

    assert candidates[0]["candidate_id"] == "cand-merge-state"
    assert candidates[0]["source_merged_into"] == "wi-root"
    assert candidates[0]["target_merged_into"] == ""
    assert candidates[0]["source_merged_into_event_id"] == "wi-root"
    assert candidates[0]["target_merged_into_event_id"] == ""
    assert candidates[0]["is_zombie_candidate"] is True
    assert candidates[0]["zombie_reason"] == "source_endpoint_merged"


def test_duplicate_candidate_zombie_filter_supports_include_exclude_and_only(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    with sqlite3.connect(db_path) as conn:
        _insert_event(conn, event_id="wi-live-a", title_cn="活跃候选 A")
        _insert_event(conn, event_id="wi-live-b", title_cn="活跃候选 B")
        _insert_duplicate_candidate(
            conn,
            candidate_id="cand-live",
            source_event_id="wi-live-a",
            target_event_id="wi-live-b",
            score=0.93,
        )
        _insert_event(
            conn,
            event_id="wi-one-merged",
            title_cn="单边已合并",
            merged_into_event_id="wi-live-b",
            governance_state="merged",
        )
        _insert_duplicate_candidate(
            conn,
            candidate_id="cand-one-sided-zombie",
            source_event_id="wi-one-merged",
            target_event_id="wi-live-b",
            score=0.92,
        )
        _insert_event(
            conn,
            event_id="wi-both-source",
            title_cn="双边来源",
            merged_into_event_id="wi-root",
            governance_state="merged",
        )
        _insert_event(
            conn,
            event_id="wi-both-target",
            title_cn="双边目标",
            merged_into_event_id="wi-root",
            governance_state="merged",
        )
        _insert_event(conn, event_id="wi-root", title_cn="共同 canonical root")
        _insert_duplicate_candidate(
            conn,
            candidate_id="cand-same-root-zombie",
            source_event_id="wi-both-source",
            target_event_id="wi-both-target",
            score=0.91,
        )
        conn.commit()

    include = list_world_intel_duplicate_candidates(db_path, status="open", zombie_filter="include")
    exclude = list_world_intel_duplicate_candidates(db_path, status="open", zombie_filter="exclude")
    only = list_world_intel_duplicate_candidates(db_path, status="open", zombie_filter="only")

    assert {item["candidate_id"] for item in include} == {
        "cand-live",
        "cand-one-sided-zombie",
        "cand-same-root-zombie",
    }
    assert [item["candidate_id"] for item in exclude] == ["cand-live"]
    assert {item["candidate_id"] for item in only} == {
        "cand-one-sided-zombie",
        "cand-same-root-zombie",
    }
    same_root = next(item for item in only if item["candidate_id"] == "cand-same-root-zombie")
    assert same_root["source_canonical_event_id"] == "wi-root"
    assert same_root["target_canonical_event_id"] == "wi-root"
    assert same_root["zombie_reason"] == "endpoints_share_canonical_root"

    reconciliation = inspect_world_intel_duplicate_candidate_reconciliation(db_path)
    assert set(reconciliation["zombie_candidate_ids"]) == {
        "cand-one-sided-zombie",
        "cand-same-root-zombie",
    }
    assert {item["candidate_id"] for item in reconciliation["zombie_samples"]} == {
        "cand-one-sided-zombie",
        "cand-same-root-zombie",
    }


def test_low_similarity_events_do_not_produce_open_candidate(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    with sqlite3.connect(db_path) as conn:
        _insert_event(conn, event_id="wi-low-a", title_cn="奥运会开幕式精彩纷呈", main_category="体育")
        _insert_event(conn, event_id="wi-low-b", title_cn="某地区冰雹灾害最新通报", main_category="社会")
        _insert_source(conn, "wi-low-a", "https://example.com/a")
        _insert_source(conn, "wi-low-b", "https://other.com/b")
        conn.commit()

    result = refresh_world_intel_duplicate_candidates(db_path, lookback_hours=72, now="2026-04-15T10:00:00Z")
    assert result["opened_or_updated"] == 0
    assert list_world_intel_duplicate_candidates(db_path, status="open") == []


def test_refresh_does_not_reopen_dismissed_candidate(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    title = "全球科技巨头联合发布新一代AI芯片标准"
    with sqlite3.connect(db_path) as conn:
        _insert_event(conn, event_id="wi-d-a", title_cn=title, main_category="科技")
        _insert_event(conn, event_id="wi-d-b", title_cn=title + " 详情", main_category="科技")
        _insert_source(conn, "wi-d-a", "https://example.com/a")
        _insert_source(conn, "wi-d-b", "https://example.com/b")
        conn.commit()

    refresh_world_intel_duplicate_candidates(db_path, lookback_hours=72, now="2026-04-15T10:00:00Z")
    open_list = list_world_intel_duplicate_candidates(db_path, status="open")
    assert len(open_list) == 1
    candidate_id = open_list[0]["candidate_id"]

    assert mark_world_intel_duplicate_candidate_dismissed(db_path, candidate_id) is True
    assert list_world_intel_duplicate_candidates(db_path, status="open") == []

    # 再次 refresh，已 dismissed 的不应回到 open
    refresh_world_intel_duplicate_candidates(db_path, lookback_hours=72, now="2026-04-15T10:00:00Z")
    assert list_world_intel_duplicate_candidates(db_path, status="open") == []
    dismissed = list_world_intel_duplicate_candidates(db_path, status="dismissed")
    assert any(c["candidate_id"] == candidate_id for c in dismissed)


def test_refresh_skips_already_merged_pair(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    title = "国际能源会议达成突破性减排协议"
    with sqlite3.connect(db_path) as conn:
        _insert_event(conn, event_id="wi-m-a", title_cn=title, main_category="国际")
        _insert_event(
            conn,
            event_id="wi-m-b",
            title_cn=title + " 后续",
            main_category="国际",
            merged_into_event_id="wi-m-a",
        )
        _insert_source(conn, "wi-m-a", "https://example.com/a")
        _insert_source(conn, "wi-m-b", "https://example.com/b")
        conn.commit()

    result = refresh_world_intel_duplicate_candidates(db_path, lookback_hours=72, now="2026-04-15T10:00:00Z")
    assert result["skipped_already_merged"] >= 1
    assert list_world_intel_duplicate_candidates(db_path, status="open") == []


def test_pair_ordering_is_stable_across_refreshes(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    title = "中欧贸易谈判取得阶段性成果"
    with sqlite3.connect(db_path) as conn:
        _insert_event(conn, event_id="wi-p-zzz", title_cn=title)
        _insert_event(conn, event_id="wi-p-aaa", title_cn=title + " 更新")
        _insert_source(conn, "wi-p-zzz", "https://example.com/z")
        _insert_source(conn, "wi-p-aaa", "https://example.com/a")
        conn.commit()

    refresh_world_intel_duplicate_candidates(db_path, lookback_hours=72, now="2026-04-15T10:00:00Z")
    refresh_world_intel_duplicate_candidates(db_path, lookback_hours=72, now="2026-04-15T10:00:00Z")
    open_list = list_world_intel_duplicate_candidates(db_path, status="open")
    assert len(open_list) == 1
    cand = open_list[0]
    assert cand["source_event_id"] == "wi-p-aaa"
    assert cand["target_event_id"] == "wi-p-zzz"


def test_resolved_candidate_marker_updates_status(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    title = "亚太多国签署新一轮关税协定"
    with sqlite3.connect(db_path) as conn:
        _insert_event(conn, event_id="wi-r-a", title_cn=title)
        _insert_event(conn, event_id="wi-r-b", title_cn=title + " 详细")
        _insert_source(conn, "wi-r-a", "https://example.com/a")
        _insert_source(conn, "wi-r-b", "https://example.com/b")
        conn.commit()

    refresh_world_intel_duplicate_candidates(db_path, lookback_hours=72, now="2026-04-15T10:00:00Z")
    open_list = list_world_intel_duplicate_candidates(db_path, status="open")
    cid = open_list[0]["candidate_id"]
    assert mark_world_intel_duplicate_candidate_resolved(db_path, cid) is True
    assert list_world_intel_duplicate_candidates(db_path, status="open") == []
    resolved = list_world_intel_duplicate_candidates(db_path, status="resolved")
    assert any(c["candidate_id"] == cid for c in resolved)


def test_manual_merge_resolves_open_duplicate_candidates(tmp_path):
    """手动 merge 后，对应 source/target 的 open candidate 必须自动 resolved。"""
    from services.app.world_intelligence_manual_ops import manual_merge_events

    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    title = "美国财政部宣布新一轮制裁"
    with sqlite3.connect(db_path) as conn:
        _insert_event(conn, event_id="wi-m-a", title_cn=title)
        _insert_event(conn, event_id="wi-m-b", title_cn=title + " 后续")
        _insert_source(conn, "wi-m-a", "https://example.com/a")
        _insert_source(conn, "wi-m-b", "https://example.com/b")
        conn.commit()

    refresh_world_intel_duplicate_candidates(db_path, lookback_hours=72, now="2026-04-15T10:00:00Z")
    open_before = list_world_intel_duplicate_candidates(db_path, status="open")
    assert len(open_before) == 1

    result = manual_merge_events(db_path, source_event_id="wi-m-a", target_event_id="wi-m-b")
    assert result.get("ok") is True

    open_after = list_world_intel_duplicate_candidates(db_path, status="open")
    assert open_after == []
    resolved = list_world_intel_duplicate_candidates(db_path, status="resolved")
    assert len(resolved) == 1
    assert result["resolved_duplicate_candidate_count"] == 1
    assert result["resolved_duplicate_candidate_ids"] == [open_before[0]["candidate_id"]]


def test_manual_relink_resolves_open_duplicate_candidates(tmp_path):
    """relink_as_increment 也会让 source 进入 merged 状态，相关 candidate 必须自动 resolved。"""
    from services.app.world_intelligence_manual_ops import manual_relink_as_increment

    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    with sqlite3.connect(db_path) as conn:
        _insert_event(conn, event_id="wi-r-a", title_cn="增量事件")
        _insert_event(conn, event_id="wi-r-b", title_cn="主线事件")
        _insert_duplicate_candidate(
            conn,
            candidate_id="cand-relink",
            source_event_id="wi-r-a",
            target_event_id="wi-r-b",
        )
        conn.commit()

    result = manual_relink_as_increment(db_path, source_event_id="wi-r-a", target_event_id="wi-r-b")

    assert result.get("ok") is True
    assert result["resolved_duplicate_candidate_count"] == 1
    assert result["resolved_duplicate_candidate_ids"] == ["cand-relink"]
    assert list_world_intel_duplicate_candidates(db_path, status="open") == []
    resolved = list_world_intel_duplicate_candidates(db_path, status="resolved")
    assert resolved[0]["reason"]["operator_actions"][-1]["action"] == "resolved_by_merge"


def test_manual_merge_does_not_resolve_unrelated_zombie_duplicate_candidates(tmp_path):
    from services.app.world_intelligence_manual_ops import manual_merge_events

    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    with sqlite3.connect(db_path) as conn:
        _insert_event(conn, event_id="wi-source", title_cn="本次源事件")
        _insert_event(conn, event_id="wi-target", title_cn="本次目标事件")
        _insert_duplicate_candidate(
            conn,
            candidate_id="cand-current",
            source_event_id="wi-source",
            target_event_id="wi-target",
        )
        _insert_event(conn, event_id="wi-other-root", title_cn="无关主事件")
        _insert_event(
            conn,
            event_id="wi-other-a",
            title_cn="无关A",
            merged_into_event_id="wi-other-root",
            governance_state="merged",
        )
        _insert_event(
            conn,
            event_id="wi-other-b",
            title_cn="无关B",
            merged_into_event_id="wi-other-root",
            governance_state="merged",
        )
        _insert_duplicate_candidate(
            conn,
            candidate_id="cand-unrelated-zombie",
            source_event_id="wi-other-a",
            target_event_id="wi-other-b",
        )
        conn.commit()

    result = manual_merge_events(db_path, source_event_id="wi-source", target_event_id="wi-target")

    assert result.get("ok") is True
    assert result["resolved_duplicate_candidate_ids"] == ["cand-current"]
    open_candidates = list_world_intel_duplicate_candidates(db_path, status="open")
    assert [item["candidate_id"] for item in open_candidates] == ["cand-unrelated-zombie"]
    resolved = list_world_intel_duplicate_candidates(db_path, status="resolved")
    assert [item["candidate_id"] for item in resolved] == ["cand-current"]


def test_list_exclude_zombies_filters_before_limit(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    with sqlite3.connect(db_path) as conn:
        _insert_event(conn, event_id="wi-root", title_cn="主事件")
        for index in range(2):
            _insert_event(
                conn,
                event_id=f"wi-zombie-{index}-a",
                title_cn=f"zombie-a-{index}",
                merged_into_event_id="wi-root",
                governance_state="merged",
            )
            _insert_event(
                conn,
                event_id=f"wi-zombie-{index}-b",
                title_cn=f"zombie-b-{index}",
                merged_into_event_id="wi-root",
                governance_state="merged",
            )
            _insert_duplicate_candidate(
                conn,
                candidate_id=f"cand-zombie-{index}",
                source_event_id=f"wi-zombie-{index}-a",
                target_event_id=f"wi-zombie-{index}-b",
                score=0.99 - index * 0.01,
                updated_at=f"2026-04-15T09:0{index}:00Z",
            )
        _insert_event(conn, event_id="wi-active-a", title_cn="active-a")
        _insert_event(conn, event_id="wi-active-b", title_cn="active-b")
        _insert_duplicate_candidate(
            conn,
            candidate_id="cand-active",
            source_event_id="wi-active-a",
            target_event_id="wi-active-b",
            score=0.80,
            updated_at="2026-04-15T08:00:00Z",
        )
        conn.commit()

    visible = list_world_intel_duplicate_candidates(
        db_path,
        status="open",
        limit=1,
        exclude_zombies=True,
    )

    assert [item["candidate_id"] for item in visible] == ["cand-active"]


def test_count_open_duplicate_candidates_excludes_zombies_by_default(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    with sqlite3.connect(db_path) as conn:
        _insert_event(conn, event_id="wi-root", title_cn="主事件")
        _insert_event(
            conn,
            event_id="wi-z-a",
            title_cn="z-a",
            merged_into_event_id="wi-root",
            governance_state="merged",
        )
        _insert_event(
            conn,
            event_id="wi-z-b",
            title_cn="z-b",
            merged_into_event_id="wi-root",
            governance_state="merged",
        )
        _insert_duplicate_candidate(
            conn,
            candidate_id="cand-zombie-count",
            source_event_id="wi-z-a",
            target_event_id="wi-z-b",
        )
        _insert_event(conn, event_id="wi-active-a", title_cn="active-a")
        _insert_event(conn, event_id="wi-active-b", title_cn="active-b")
        _insert_duplicate_candidate(
            conn,
            candidate_id="cand-active-count",
            source_event_id="wi-active-a",
            target_event_id="wi-active-b",
        )
        conn.commit()

    default_counts = count_open_duplicate_candidates_by_event(
        db_path,
        ["wi-z-a", "wi-active-a", "wi-active-b"],
    )
    raw_counts = count_open_duplicate_candidates_by_event(
        db_path,
        ["wi-z-a", "wi-active-a", "wi-active-b"],
        exclude_zombies=False,
    )

    assert default_counts == {"wi-z-a": 0, "wi-active-a": 1, "wi-active-b": 1}
    assert raw_counts == {"wi-z-a": 1, "wi-active-a": 1, "wi-active-b": 1}


def test_reconciliation_resolves_zombie_when_both_sides_share_canonical_root(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    with sqlite3.connect(db_path) as conn:
        _insert_event(conn, event_id="wi-root", title_cn="主事件")
        _insert_event(conn, event_id="wi-source", title_cn="源事件", merged_into_event_id="wi-root", governance_state="merged")
        _insert_event(conn, event_id="wi-target", title_cn="目标事件", merged_into_event_id="wi-root", governance_state="merged")
        _insert_duplicate_candidate(
            conn,
            candidate_id="cand-zombie",
            source_event_id="wi-source",
            target_event_id="wi-target",
        )
        conn.commit()

    before = inspect_world_intel_duplicate_candidate_reconciliation(db_path)
    assert before["zombie_duplicate_count"] == 1
    assert before["active_open_duplicate_count"] == 0

    result = reconcile_world_intel_duplicate_candidates_resolved_by_merge(
        db_path,
        actor="maintenance",
        now="2026-04-15T10:00:00Z",
    )

    assert result == {
        "status": "ok",
        "resolved_duplicate_candidate_count": 1,
        "resolved_duplicate_candidate_ids": ["cand-zombie"],
    }
    assert list_world_intel_duplicate_candidates(db_path, status="open") == []
    resolved = list_world_intel_duplicate_candidates(db_path, status="resolved")
    assert resolved[0]["candidate_id"] == "cand-zombie"
    assert resolved[0]["reason"]["operator_actions"][-1]["action"] == "resolved_by_merge_reconciliation"


def test_reconciliation_closes_stale_candidates_with_any_merged_endpoint(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    with sqlite3.connect(db_path) as conn:
        _insert_event(conn, event_id="wi-root-a", title_cn="主事件A")
        _insert_event(conn, event_id="wi-root-b", title_cn="主事件B")
        _insert_event(conn, event_id="wi-source", title_cn="源事件", merged_into_event_id="wi-root-a", governance_state="merged")
        _insert_event(conn, event_id="wi-target", title_cn="目标事件", merged_into_event_id="wi-root-b", governance_state="merged")
        _insert_duplicate_candidate(
            conn,
            candidate_id="cand-active",
            source_event_id="wi-source",
            target_event_id="wi-target",
        )
        conn.commit()

    result = reconcile_world_intel_duplicate_candidates_resolved_by_merge(
        db_path,
        now="2026-04-15T10:00:00Z",
    )

    assert result["resolved_duplicate_candidate_count"] == 1
    assert result["resolved_duplicate_candidate_ids"] == ["cand-active"]
    assert list_world_intel_duplicate_candidates(db_path, status="open") == []
    resolved = list_world_intel_duplicate_candidates(db_path, status="resolved")
    assert resolved[0]["reason"]["operator_actions"][-1]["action"] == "resolved_by_merge_reconciliation"


def test_reconciliation_is_idempotent_for_resolved_zombies(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    with sqlite3.connect(db_path) as conn:
        _insert_event(conn, event_id="wi-root", title_cn="主事件")
        _insert_event(conn, event_id="wi-source", title_cn="源事件", merged_into_event_id="wi-root", governance_state="merged")
        _insert_event(conn, event_id="wi-target", title_cn="目标事件", merged_into_event_id="wi-root", governance_state="merged")
        _insert_duplicate_candidate(
            conn,
            candidate_id="cand-idempotent",
            source_event_id="wi-source",
            target_event_id="wi-target",
        )
        conn.commit()

    first = reconcile_world_intel_duplicate_candidates_resolved_by_merge(
        db_path,
        now="2026-04-15T10:00:00Z",
    )
    second = reconcile_world_intel_duplicate_candidates_resolved_by_merge(
        db_path,
        now="2026-04-15T10:05:00Z",
    )

    assert first["resolved_duplicate_candidate_count"] == 1
    assert second["resolved_duplicate_candidate_count"] == 0
    resolved = list_world_intel_duplicate_candidates(db_path, status="resolved")
    actions = resolved[0]["reason"]["operator_actions"]
    assert [item["action"] for item in actions] == ["resolved_by_merge_reconciliation"]


def test_mark_resolved_records_operator_audit_in_reason_json(tmp_path):
    """resolve / dismiss 必须把 actor + note + at 追加到 reason_json.operator_actions。"""
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    title = "中东局势出现新动向"
    with sqlite3.connect(db_path) as conn:
        _insert_event(conn, event_id="wi-aud-a", title_cn=title)
        _insert_event(conn, event_id="wi-aud-b", title_cn=title + " 续报")
        _insert_source(conn, "wi-aud-a", "https://example.com/a")
        _insert_source(conn, "wi-aud-b", "https://example.com/b")
        conn.commit()

    refresh_world_intel_duplicate_candidates(db_path, lookback_hours=72, now="2026-04-15T10:00:00Z")
    cid = list_world_intel_duplicate_candidates(db_path, status="open")[0]["candidate_id"]

    assert mark_world_intel_duplicate_candidate_resolved(
        db_path, cid, actor="alice", note="人工已合并", now="2026-04-20T08:30:00Z"
    ) is True

    resolved = list_world_intel_duplicate_candidates(db_path, status="resolved")
    actions = list((resolved[0]["reason"] or {}).get("operator_actions") or [])
    assert actions and actions[-1]["action"] == "resolved"
    assert actions[-1]["actor"] == "alice"
    assert actions[-1]["note"] == "人工已合并"
    assert actions[-1]["at"].startswith("2026-04-20T08:30")


def test_mark_dismissed_appends_to_existing_audit_history(tmp_path):
    """连续 mark 同一 candidate 时，operator_actions 必须保留历史顺序。"""
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    title = "欧洲央行年度议息会议"
    with sqlite3.connect(db_path) as conn:
        _insert_event(conn, event_id="wi-hist-a", title_cn=title)
        _insert_event(conn, event_id="wi-hist-b", title_cn=title + " 解读")
        _insert_source(conn, "wi-hist-a", "https://example.com/a")
        _insert_source(conn, "wi-hist-b", "https://example.com/b")
        conn.commit()

    refresh_world_intel_duplicate_candidates(db_path, lookback_hours=72, now="2026-04-15T10:00:00Z")
    cid = list_world_intel_duplicate_candidates(db_path, status="open")[0]["candidate_id"]

    mark_world_intel_duplicate_candidate_resolved(db_path, cid, actor="alice", note="r1", now="2026-04-20T09:00:00Z")
    mark_world_intel_duplicate_candidate_dismissed(db_path, cid, actor="bob", note="撤回", now="2026-04-20T10:00:00Z")

    rows = list_world_intel_duplicate_candidates(db_path, status="dismissed")
    actions = list((rows[0]["reason"] or {}).get("operator_actions") or [])
    assert [a["action"] for a in actions] == ["resolved", "dismissed"]
    assert [a["actor"] for a in actions] == ["alice", "bob"]


def test_concurrent_mark_status_does_not_lose_audit_entries(tmp_path):
    """两个线程同时 resolve/dismiss 同一 candidate，两条 audit 都必须保留。

    回归 SELECT-then-UPDATE 的 last-write-wins race。
    """
    import threading

    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    title = "G7 财长会议联合声明"
    with sqlite3.connect(db_path) as conn:
        _insert_event(conn, event_id="wi-race-a", title_cn=title)
        _insert_event(conn, event_id="wi-race-b", title_cn=title + " 续报")
        _insert_source(conn, "wi-race-a", "https://example.com/a")
        _insert_source(conn, "wi-race-b", "https://example.com/b")
        conn.commit()

    refresh_world_intel_duplicate_candidates(db_path, lookback_hours=72, now="2026-04-15T10:00:00Z")
    cid = list_world_intel_duplicate_candidates(db_path, status="open")[0]["candidate_id"]

    barrier = threading.Barrier(2)
    errors: list[BaseException] = []

    def _hit(actor: str, action_fn) -> None:
        try:
            barrier.wait(timeout=5)
            for attempt in range(20):
                try:
                    action_fn(db_path, cid, actor=actor, note=f"{actor}-attempt-{attempt}")
                    return
                except sqlite3.OperationalError as exc:
                    if "locked" not in str(exc).lower() and "busy" not in str(exc).lower():
                        raise
            raise RuntimeError(f"{actor} could not acquire write lock")
        except BaseException as exc:  # pragma: no cover - re-raised below
            errors.append(exc)

    t1 = threading.Thread(target=_hit, args=("alice", mark_world_intel_duplicate_candidate_resolved))
    t2 = threading.Thread(target=_hit, args=("bob", mark_world_intel_duplicate_candidate_dismissed))
    t1.start()
    t2.start()
    t1.join(timeout=10)
    t2.join(timeout=10)
    assert not errors, f"thread errors: {errors}"

    rows = (
        list_world_intel_duplicate_candidates(db_path, status="resolved")
        + list_world_intel_duplicate_candidates(db_path, status="dismissed")
    )
    assert rows, "candidate must end in a terminal state"
    actions = list((rows[0]["reason"] or {}).get("operator_actions") or [])
    actors = [a["actor"] for a in actions]
    assert "alice" in actors and "bob" in actors, f"both audit entries must survive: {actions}"


def test_refresh_does_not_overwrite_operator_actions_on_resolved(tmp_path):
    """resolve 后再跑 refresh，operator_actions 必须保留，不能被新的 reason_json 覆盖。

    回归 _upsert_candidate ON CONFLICT 把 reason_json 整块替换的 race。
    """
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    title = "联合国大会通过气候决议"
    with sqlite3.connect(db_path) as conn:
        _insert_event(conn, event_id="wi-keep-a", title_cn=title)
        _insert_event(conn, event_id="wi-keep-b", title_cn=title + " 详细")
        _insert_source(conn, "wi-keep-a", "https://example.com/a")
        _insert_source(conn, "wi-keep-b", "https://example.com/b")
        conn.commit()

    refresh_world_intel_duplicate_candidates(db_path, lookback_hours=72, now="2026-04-15T10:00:00Z")
    cid = list_world_intel_duplicate_candidates(db_path, status="open")[0]["candidate_id"]
    assert mark_world_intel_duplicate_candidate_resolved(
        db_path, cid, actor="alice", note="人工已合并", now="2026-04-15T10:30:00Z"
    ) is True

    # 再跑 refresh —— 新一轮打分会再次产生同一对的 candidate（同 candidate_id），
    # 此时不能把 alice 的 audit 抹掉。
    refresh_world_intel_duplicate_candidates(db_path, lookback_hours=72, now="2026-04-15T11:00:00Z")

    resolved = list_world_intel_duplicate_candidates(db_path, status="resolved")
    assert resolved and resolved[0]["candidate_id"] == cid
    actions = list((resolved[0]["reason"] or {}).get("operator_actions") or [])
    assert any(a["actor"] == "alice" for a in actions), f"refresh must preserve audit: {actions}"


# ---------------------------------------------------------------------------
# 新增测试：增强后的 entity/keyword/anchor overlap 评分
# ---------------------------------------------------------------------------

def test_duplicate_candidate_entity_overlap_in_reason_json(tmp_path):
    """两个事件共享实体时，reason_json 应包含 entity_overlap。"""
    db_path = str(tmp_path / "test_entity.db")
    init_world_intelligence_tables(db_path)
    with connect_world_intelligence_db(db_path) as conn:
        _insert_event(conn, event_id="wi-ent-a", title_cn="伊朗核谈判取得新进展",
                      main_category="国际", source_count=2, last_seen_at="2026-04-30T10:00:00Z")
        _insert_event(conn, event_id="wi-ent-b", title_cn="伊朗与六国达成新共识",
                      main_category="国际", source_count=2, last_seen_at="2026-04-30T10:30:00Z")
        _insert_source(conn, "wi-ent-a", "https://example.com/a1")
        _insert_source(conn, "wi-ent-b", "https://example.com/b1")
        # 插入共享实体链接
        for eid in ("wi-ent-a", "wi-ent-b"):
            for ent_id, ent_name in [("ent-iran", "伊朗"), ("ent-nuclear", "核问题")]:
                conn.execute(
                    "INSERT OR IGNORE INTO world_intel_entities (entity_id, name_canonical, entity_type, created_at) VALUES (?, ?, 'place', '2026-04-30T08:00:00Z')",
                    (ent_id, ent_name),
                )
                conn.execute(
                    "INSERT OR IGNORE INTO world_intel_entity_links (entity_id, event_id, created_at) VALUES (?, ?, '2026-04-30T08:00:00Z')",
                    (ent_id, eid),
                )
        conn.commit()

    result = refresh_world_intel_duplicate_candidates(db_path, lookback_hours=72, now="2026-04-30T11:00:00Z")
    assert result["evaluated_pairs"] >= 1
    open_candidates = list_world_intel_duplicate_candidates(db_path, status="open")
    assert len(open_candidates) >= 1
    reason = open_candidates[0].get("reason") or {}
    assert reason.get("entity_overlap", 0) >= 1, f"应检测到实体重叠: {reason}"
    assert reason.get("keyword_overlap", 0) >= 0


def test_duplicate_candidate_keyword_overlap_in_reason_json(tmp_path):
    """中文改写导致标题相似度低，但 CJK 关键词有重叠。"""
    db_path = str(tmp_path / "test_kw.db")
    init_world_intelligence_tables(db_path)
    with connect_world_intelligence_db(db_path) as conn:
        _insert_event(conn, event_id="wi-kw-a", title_cn="驻德美军开始撤离部署方案公布",
                      main_category="军事", source_count=2, last_seen_at="2026-04-30T10:00:00Z")
        _insert_event(conn, event_id="wi-kw-b", title_cn="驻德美军撤离部署方案公布详情",
                      main_category="军事", source_count=2, last_seen_at="2026-04-30T10:30:00Z")
        _insert_source(conn, "wi-kw-a", "https://example.com/a2")
        _insert_source(conn, "wi-kw-b", "https://example.com/b2")
        conn.commit()

    refresh_world_intel_duplicate_candidates(db_path, lookback_hours=72, now="2026-04-30T11:00:00Z")
    open_candidates = list_world_intel_duplicate_candidates(db_path, status="open")
    assert len(open_candidates) >= 1
    reason = open_candidates[0].get("reason") or {}
    assert reason.get("keyword_overlap", 0) >= 1, f"应检测到关键词重叠: {reason}"


def test_duplicate_candidate_anchor_overlap_in_reason_json(tmp_path):
    """同义锚点归一化后应识别锚点重叠。"""
    db_path = str(tmp_path / "test_anchor.db")
    init_world_intelligence_tables(db_path)
    with connect_world_intelligence_db(db_path) as conn:
        _insert_event(conn, event_id="wi-an-a", title_cn="伊朗战争导致霍尔木兹封锁升级报道",
                      main_category="军事", topic_tags_json='["伊朗","霍尔木兹","战争"]',
                      source_count=2, last_seen_at="2026-04-30T10:00:00Z")
        _insert_event(conn, event_id="wi-an-b", title_cn="伊朗战争霍尔木兹封锁局势更新报道",
                      main_category="军事", topic_tags_json='["伊朗","霍尔木兹","封锁"]',
                      source_count=2, last_seen_at="2026-04-30T10:30:00Z")
        _insert_source(conn, "wi-an-a", "https://example.com/a3")
        _insert_source(conn, "wi-an-b", "https://example.com/b3")
        conn.commit()

    refresh_world_intel_duplicate_candidates(db_path, lookback_hours=72, now="2026-04-30T11:00:00Z")
    open_candidates = list_world_intel_duplicate_candidates(db_path, status="open")
    assert len(open_candidates) >= 1
    reason = open_candidates[0].get("reason") or {}
    assert reason.get("anchor_overlap", 0) >= 1, f"应检测到锚点重叠: {reason}"
    components = reason.get("components") or {}
    assert components.get("anchor", 0) > 0, f"anchor component 应有值: {components}"


def test_duplicate_candidate_iran_proposal_regression(tmp_path):
    """回归测试：伊朗提案类事件（原始漏检标题）应召回 candidate，seed 实体/topic 后 reason_json 含 enhanced 字段。"""
    db_path = str(tmp_path / "test_iran.db")
    init_world_intelligence_tables(db_path)
    # 原始漏检标题：序列表相似度差异大
    titles = (
        ("wi-iran-1", "伊朗向联合国提交核协议新提案"),
        ("wi-iran-2", "伊朗提出伊核问题解决方案框架"),
    )
    with connect_world_intelligence_db(db_path) as conn:
        for eid, title in titles:
            _insert_event(conn, event_id=eid, title_cn=title,
                          main_category="国际", primary_geo="iran",
                          topic_tags_json='["伊朗","核","外交"]',
                          source_count=2, last_seen_at="2026-04-30T10:00:00Z")
            # seed 共享实体
            for ent_id, ent_name in [("ent-iran", "伊朗"), ("ent-nuclear", "核问题")]:
                conn.execute(
                    "INSERT OR IGNORE INTO world_intel_entities (entity_id, name_canonical, entity_type, created_at) VALUES (?, ?, 'place', '2026-04-30T08:00:00Z')",
                    (ent_id, ent_name),
                )
                conn.execute(
                    "INSERT OR IGNORE INTO world_intel_entity_links (entity_id, event_id, created_at) VALUES (?, ?, '2026-04-30T08:00:00Z')",
                    (ent_id, eid),
                )
        _insert_source(conn, "wi-iran-1", "https://example.com/iran1")
        _insert_source(conn, "wi-iran-2", "https://example.com/iran2")
        conn.commit()

    refresh_world_intel_duplicate_candidates(db_path, lookback_hours=72, now="2026-04-30T11:00:00Z")
    open_candidates = list_world_intel_duplicate_candidates(db_path, status="open")
    assert len(open_candidates) >= 1, "伊朗提案类事件应召回至少一个 duplicate candidate"
    reason = open_candidates[0].get("reason") or {}
    assert reason.get("entity_overlap", 0) >= 1, f"应检测到实体重叠: {reason}"
    assert reason.get("anchor_overlap", 0) >= 1, f"应检测到锚点重叠: {reason}"


def test_duplicate_candidate_germany_troops_regression(tmp_path):
    """回归测试：驻德美军类事件（原始漏检标题），seed geo + entity + topic 后应召回。"""
    db_path = str(tmp_path / "test_germany.db")
    init_world_intelligence_tables(db_path)
    titles = (
        ("wi-ger-1", "美军计划从德国撤离部分驻军"),
        ("wi-ger-2", "驻德美军撤军方案更新"),
    )
    with connect_world_intelligence_db(db_path) as conn:
        for eid, title in titles:
            _insert_event(conn, event_id=eid, title_cn=title,
                          main_category="军事", primary_geo="germany",
                          topic_tags_json='["军事","德国","北约"]',
                          source_count=2, last_seen_at="2026-04-30T10:00:00Z")
            for ent_id, ent_name in [("ent-germany", "德国"), ("ent-us-military", "美军")]:
                conn.execute(
                    "INSERT OR IGNORE INTO world_intel_entities (entity_id, name_canonical, entity_type, created_at) VALUES (?, ?, 'place', '2026-04-30T08:00:00Z')",
                    (ent_id, ent_name),
                )
                conn.execute(
                    "INSERT OR IGNORE INTO world_intel_entity_links (entity_id, event_id, created_at) VALUES (?, ?, '2026-04-30T08:00:00Z')",
                    (ent_id, eid),
                )
        _insert_source(conn, "wi-ger-1", "https://example.com/ger1")
        _insert_source(conn, "wi-ger-2", "https://example.com/ger2")
        conn.commit()

    refresh_world_intel_duplicate_candidates(db_path, lookback_hours=72, now="2026-04-30T11:00:00Z")
    open_candidates = list_world_intel_duplicate_candidates(db_path, status="open")
    assert len(open_candidates) >= 1, "驻德美军类事件应召回至少一个 duplicate candidate"
    reason = open_candidates[0].get("reason") or {}
    assert reason.get("entity_overlap", 0) >= 1


def test_duplicate_candidate_whale_regression(tmp_path):
    """回归测试：座头鲸蒂米类事件（原始漏检标题），seed topic + keyword 后应召回。"""
    db_path = str(tmp_path / "test_whale.db")
    init_world_intelligence_tables(db_path)
    titles = (
        ("wi-whale-1", "座头鲸蒂米再次出现在东海海域"),
        ("wi-whale-2", "东海观测记录到座头鲸蒂米踪迹"),
    )
    with connect_world_intelligence_db(db_path) as conn:
        for eid, title in titles:
            _insert_event(conn, event_id=eid, title_cn=title,
                          main_category="国际", primary_geo="east-china-sea",
                          topic_tags_json='["东海","生态","海洋"]',
                          source_count=2, last_seen_at="2026-04-30T10:00:00Z")
            for ent_id, ent_name in [("ent-whale", "座头鲸"), ("ent-east-sea", "东海")]:
                conn.execute(
                    "INSERT OR IGNORE INTO world_intel_entities (entity_id, name_canonical, entity_type, created_at) VALUES (?, ?, 'place', '2026-04-30T08:00:00Z')",
                    (ent_id, ent_name),
                )
                conn.execute(
                    "INSERT OR IGNORE INTO world_intel_entity_links (entity_id, event_id, created_at) VALUES (?, ?, '2026-04-30T08:00:00Z')",
                    (ent_id, eid),
                )
        _insert_source(conn, "wi-whale-1", "https://example.com/whale1")
        _insert_source(conn, "wi-whale-2", "https://example.com/whale2")
        conn.commit()

    refresh_world_intel_duplicate_candidates(db_path, lookback_hours=72, now="2026-04-30T11:00:00Z")
    open_candidates = list_world_intel_duplicate_candidates(db_path, status="open")
    assert len(open_candidates) >= 1, "座头鲸蒂米类事件应召回至少一个 duplicate candidate"
    reason = open_candidates[0].get("reason") or {}
    assert reason.get("keyword_overlap", 0) >= 1
