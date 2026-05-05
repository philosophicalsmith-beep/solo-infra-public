"""Focused tests for knowledge review stats with governance observability (3.3)."""

from datetime import datetime, timedelta, timezone

from services.app.knowledge.review_stats import (
    build_knowledge_review_stats,
    empty_knowledge_review_stats,
)

_now = datetime(2026, 4, 27, 12, 0, 0, tzinfo=timezone.utc)


def _stats_db():
    import sqlite3
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("""
        CREATE TABLE knowledge_objects (
            id TEXT PRIMARY KEY, object_type TEXT, title TEXT,
            canonical_text TEXT, authority_level TEXT, confidence TEXT,
            primary_topic TEXT, facets_json TEXT, source_refs_json TEXT,
            status TEXT, governance_status TEXT,
            reviewed_by TEXT, reviewed_at TEXT, review_note TEXT,
            created_at TEXT, updated_at TEXT
        )
    """)
    return conn


# ── empty state ───────────────────────────────────────────────────────

def test_empty_stats_has_governance_fields():
    stats = empty_knowledge_review_stats(now=_now)
    assert stats["promoted_total"] == 0
    assert stats["rejected_total"] == 0
    assert stats["held_total"] == 0
    assert stats["avg_candidate_age_hours"] == 0.0
    assert stats["today_auto_promoted"] == 0
    assert stats["today_manual_promoted"] == 0


def test_empty_db_returns_zeroed_stats():
    conn = _stats_db()
    stats = build_knowledge_review_stats(conn, now=_now)
    conn.close()
    assert stats["object_total"] == 0
    assert stats["promoted_total"] == 0


# ── governance breakdown ──────────────────────────────────────────────

def test_governance_breakdown_counts():
    conn = _stats_db()
    k = 0
    for gs in ["candidate", "candidate", "promoted", "promoted", "promoted",
               "held", "held", "rejected", "under_review"]:
        k += 1
        conn.execute(
            "INSERT INTO knowledge_objects VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (f"ko-{gs}-{k}", "claim", gs, "", "compiled", "high", "", "{}", "[]",
             "review_pending", gs, None, None, None,
             "2026-04-01T00:00:00+00:00", "2026-04-01T00:00:00+00:00"),
        )
    conn.commit()
    stats = build_knowledge_review_stats(conn, now=_now)
    conn.close()
    assert stats["object_total"] == 9
    assert stats["review_candidate_total"] == 2
    assert stats["review_under_review_total"] == 1
    assert stats["promoted_total"] == 3
    assert stats["held_total"] == 2
    assert stats["rejected_total"] == 1


def test_legacy_status_shadow_maps_to_held():
    conn = _stats_db()
    conn.execute(
        "INSERT INTO knowledge_objects VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        ("ko-shadow", "claim", "旧 shadow", "", "compiled", "low", "", "{}", "[]",
         "shadow", "", None, None, None,
         "2026-04-01T00:00:00+00:00", "2026-04-01T00:00:00+00:00"),
    )
    conn.commit()
    stats = build_knowledge_review_stats(conn, now=_now)
    conn.close()
    assert stats["held_total"] == 1


# ── daily activity ────────────────────────────────────────────────────

def test_today_auto_promoted_count():
    conn = _stats_db()
    today_ts = _now.isoformat()
    conn.execute(
        "INSERT INTO knowledge_objects VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        ("ko-auto-1", "claim", "自动放行", "", "compiled", "high", "AI", "{}", "[]",
         "promoted", "promoted", "operator", today_ts,
         "B1 policy auto-applied: confidence=high topic=AI type=claim",
         "2026-04-01T00:00:00+00:00", today_ts),
    )
    conn.execute(
        "INSERT INTO knowledge_objects VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        ("ko-auto-2", "claim", "也是自动", "", "compiled", "high", "安全", "{}", "[]",
         "promoted", "promoted", "claude", today_ts,
         "B1 policy auto-applied: confidence=high topic=安全 type=claim",
         "2026-04-01T00:00:00+00:00", today_ts),
    )
    conn.commit()
    stats = build_knowledge_review_stats(conn, now=_now)
    conn.close()
    assert stats["today_auto_promoted"] == 2


def test_today_manual_promoted_count():
    conn = _stats_db()
    today_ts = _now.isoformat()
    conn.execute(
        "INSERT INTO knowledge_objects VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        ("ko-manual-1", "claim", "人工放行", "", "compiled", "high", "AI", "{}", "[]",
         "promoted", "promoted", "张三", today_ts,
         "人工审核通过", "2026-04-01T00:00:00+00:00", today_ts),
    )
    conn.commit()
    stats = build_knowledge_review_stats(conn, now=_now)
    conn.close()
    assert stats["today_manual_promoted"] == 1


def test_today_auto_and_manual_dont_overlap():
    conn = _stats_db()
    today_ts = _now.isoformat()
    conn.execute(
        "INSERT INTO knowledge_objects VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        ("ko-auto", "claim", "自动", "", "compiled", "high", "AI", "{}", "[]",
         "promoted", "promoted", "operator", today_ts,
         "B1 policy auto-applied",
         "2026-04-01T00:00:00+00:00", today_ts),
    )
    conn.execute(
        "INSERT INTO knowledge_objects VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        ("ko-manual", "claim", "人工", "", "compiled", "high", "AI", "{}", "[]",
         "promoted", "promoted", "张三", today_ts,
         "人工确认放行", "2026-04-01T00:00:00+00:00", today_ts),
    )
    # yesterday's auto — should NOT count
    yesterday = (_now - timedelta(days=1)).isoformat()
    conn.execute(
        "INSERT INTO knowledge_objects VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        ("ko-old", "claim", "昨天", "", "compiled", "high", "AI", "{}", "[]",
         "promoted", "promoted", "operator", yesterday,
         "B1 policy auto-applied", "2026-04-01T00:00:00+00:00", yesterday),
    )
    conn.commit()
    stats = build_knowledge_review_stats(conn, now=_now)
    conn.close()
    assert stats["today_auto_promoted"] == 1
    assert stats["today_manual_promoted"] == 1


def test_today_held_counted_as_auto():
    conn = _stats_db()
    today_ts = _now.isoformat()
    conn.execute(
        "INSERT INTO knowledge_objects VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        ("ko-held", "event", "影子拒收", "", "compiled", "low", "", "{}", "[]",
         "shadow", "held", "operator", today_ts,
         "B1 policy auto-applied: confidence=low no_topic age=100h",
         "2026-04-01T00:00:00+00:00", today_ts),
    )
    conn.commit()
    stats = build_knowledge_review_stats(conn, now=_now)
    conn.close()
    assert stats["today_auto_held"] == 1


# ── avg candidate age ─────────────────────────────────────────────────

def test_avg_candidate_age_hours():
    conn = _stats_db()
    conn.execute(
        "INSERT INTO knowledge_objects VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        ("ko-1", "claim", "24h前入库", "", "compiled", "mid", "AI", "{}", "[]",
         "review_pending", "candidate", None, None, None,
         (_now - timedelta(hours=24)).isoformat(), _now.isoformat()),
    )
    conn.execute(
        "INSERT INTO knowledge_objects VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        ("ko-2", "claim", "48h前入库", "", "compiled", "mid", "AI", "{}", "[]",
         "review_pending", "candidate", None, None, None,
         (_now - timedelta(hours=48)).isoformat(), _now.isoformat()),
    )
    conn.commit()
    stats = build_knowledge_review_stats(conn, now=_now)
    conn.close()
    assert stats["avg_candidate_age_hours"] == 36.0


def test_avg_candidate_age_skips_non_candidate():
    """Non-candidate KOs should not affect avg age calculation."""
    conn = _stats_db()
    conn.execute(
        "INSERT INTO knowledge_objects VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        ("ko-c", "claim", "候选", "", "compiled", "mid", "AI", "{}", "[]",
         "review_pending", "candidate", None, None, None,
         (_now - timedelta(hours=10)).isoformat(), _now.isoformat()),
    )
    conn.execute(
        "INSERT INTO knowledge_objects VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        ("ko-p", "claim", "已放行", "", "compiled", "high", "AI", "{}", "[]",
         "promoted", "promoted", None, None, None,
         (_now - timedelta(hours=1000)).isoformat(), _now.isoformat()),
    )
    conn.commit()
    stats = build_knowledge_review_stats(conn, now=_now)
    conn.close()
    assert stats["avg_candidate_age_hours"] == 10.0


# ── formal objects excluded from review stats ─────────────────────────

def test_formal_objects_are_separate():
    """formal KOs are tracked in formal_object_total, excluded from review stats."""
    conn = _stats_db()
    conn.execute(
        "INSERT INTO knowledge_objects VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        ("ko-f", "claim", "正式知识", "", "formal", "high", "AI", "{}", "[]",
         "promoted", "promoted", None, None, None,
         "2026-04-01T00:00:00+00:00", "2026-04-01T00:00:00+00:00"),
    )
    conn.commit()
    stats = build_knowledge_review_stats(conn, now=_now)
    conn.close()
    assert stats["object_total"] == 1
    assert stats["formal_object_total"] == 1
    # formal objects excluded from review pending / candidate counts
    assert stats["review_pending_total"] == 0
    assert stats["review_candidate_total"] == 0
    assert stats["promoted_total"] == 1  # governance_status checks all objects


# ── reviewed_at preferred over updated_at for daily activity ──────────

def test_reviewed_at_prevents_rewrite_misattribution():
    """昨天已放行但今天被重写的 KO 不应计入今日放行。"""
    conn = _stats_db()
    yesterday = (_now - timedelta(days=1)).isoformat()
    today_ts = _now.isoformat()
    conn.execute(
        "INSERT INTO knowledge_objects VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        ("ko-r1", "claim", "昨天人工放行今天重索引", "", "compiled", "high", "AI", "{}", "[]",
         "promoted", "promoted", "张三", yesterday,
         "人工审核通过", "2026-04-01T00:00:00+00:00", today_ts),
    )
    conn.commit()
    stats = build_knowledge_review_stats(conn, now=_now)
    conn.close()
    # reviewed_at=yesterday → NOT counted in today's manual
    assert stats["today_manual_promoted"] == 0
    assert stats["today_auto_promoted"] == 0


def test_reviewed_at_falls_back_to_updated_at():
    """没有 reviewed_at 列时降级为 updated_at。"""
    import sqlite3
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    # table without reviewed_at column
    conn.execute("""
        CREATE TABLE knowledge_objects (
            id TEXT PRIMARY KEY, object_type TEXT, title TEXT,
            canonical_text TEXT, authority_level TEXT, confidence TEXT,
            primary_topic TEXT, facets_json TEXT, source_refs_json TEXT,
            status TEXT, governance_status TEXT,
            reviewed_by TEXT, review_note TEXT,
            created_at TEXT, updated_at TEXT
        )
    """)
    today_ts = _now.isoformat()
    conn.execute(
        "INSERT INTO knowledge_objects VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        ("ko-fb", "claim", "无 reviewed_at", "", "compiled", "high", "AI", "{}", "[]",
         "promoted", "promoted", "operator",
         "B1 policy auto-applied", "2026-04-01T00:00:00+00:00", today_ts),
    )
    conn.commit()
    stats = build_knowledge_review_stats(conn, now=_now)
    conn.close()
    assert stats["today_auto_promoted"] == 1


# ── timezone normalization in _is_today ───────────────────────────────

def test_is_today_normalizes_non_utc_timestamps():
    """带本地时区偏移的时间戳应归一化到 UTC 后比较日期。"""
    conn = _stats_db()
    # HK time 2026-04-27 01:00 = UTC 2026-04-26 17:00 → should NOT count as today
    hk_midnight_utc = "2026-04-26T17:00:00+00:00"
    conn.execute(
        "INSERT INTO knowledge_objects VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        ("ko-tz", "claim", "时区测试", "", "compiled", "high", "AI", "{}", "[]",
         "promoted", "promoted", "张三", hk_midnight_utc,
         "人工放行", "2026-04-01T00:00:00+00:00", hk_midnight_utc),
    )
    conn.commit()
    stats = build_knowledge_review_stats(conn, now=_now)
    conn.close()
    # reviewed_at = 2026-04-26T17:00 UTC → date is 2026-04-26, not today (2026-04-27)
    assert stats["today_manual_promoted"] == 0


def test_empty_reviewed_at_does_not_fallback_to_updated_at():
    """legacy promoted 行 reviewed_at 为空时不应因 updated_at 是今天而被误计。"""
    conn = _stats_db()
    today_ts = _now.isoformat()
    conn.execute(
        "INSERT INTO knowledge_objects VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        ("ko-legacy", "claim", "迁移后的老 promoted", "", "compiled", "high", "AI", "{}", "[]",
         "promoted", "promoted", None, "",  # reviewed_at 为空
         "B1 policy auto-applied", "2026-03-01T00:00:00+00:00", today_ts),
    )
    conn.commit()
    stats = build_knowledge_review_stats(conn, now=_now)
    conn.close()
    assert stats["today_auto_promoted"] == 0
    assert stats["today_manual_promoted"] == 0


# ── backward compatibility ────────────────────────────────────────────

def test_legacy_fields_still_present():
    stats = empty_knowledge_review_stats(now=_now)
    for key in ("review_pending_total", "review_under_review_total",
                "review_candidate_total", "object_total", "formal_object_total",
                "merge_suggestion_total", "last_computed_at"):
        assert key in stats, f"missing legacy field: {key}"
