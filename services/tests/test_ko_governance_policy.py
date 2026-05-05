"""Focused tests for B1 KO governance policy evaluation.

Tests the policy rules from ko_governance_policy.py:
  - auto_promote: compiled/formal + high confidence + topic + valid object_type
  - recommended_promote: same but with mid confidence
  - shadow_reject: low confidence + no topic + age >= 72h
  - candidate: fallthrough (doesn't match any rule)
  - Edge cases: missing fields, already-resolved KOs, empty strings
"""

from datetime import datetime, timedelta, timezone

import pytest
from services.app.knowledge_pipeline.ko_governance_policy import (
    apply_ko_policy,
    evaluate_ko_policy,
    run_policy_preview,
    AUTO_PROMOTE_AUTHORITY_LEVELS,
    AUTO_PROMOTE_CONFIDENCE_LEVELS,
    AUTO_PROMOTE_OBJECT_TYPES,
    RECOMMENDED_PROMOTE_CONFIDENCE_LEVELS,
    SHADOW_REJECT_CONFIDENCE_LEVELS,
    SHADOW_REJECT_AGE_HOURS_MIN,
)


_now = datetime(2026, 4, 27, 12, 0, 0, tzinfo=timezone.utc)


def _ko(**overrides):
    """Build a minimal KO dict for testing."""
    base = {
        "id": "ko-test-001",
        "title": "测试知识对象",
        "object_type": "claim",
        "authority_level": "compiled",
        "confidence": "high",
        "primary_topic": "测试主题",
        "governance_status": "candidate",
        "status": "review_pending",
        "created_at": (_now - timedelta(hours=1)).isoformat(),
        "updated_at": _now.isoformat(),
    }
    base.update(overrides)
    return base


# ── auto_promote ────────────────────────────────────────────────────

def test_auto_promote_matches_standard():
    result = evaluate_ko_policy(_ko(), now=_now)
    assert result["decision"] == "auto_promote"


@pytest.mark.parametrize("authority", sorted(AUTO_PROMOTE_AUTHORITY_LEVELS))
def test_auto_promote_authority_levels(authority):
    result = evaluate_ko_policy(_ko(authority_level=authority), now=_now)
    assert result["decision"] == "auto_promote"


@pytest.mark.parametrize("confidence", sorted(AUTO_PROMOTE_CONFIDENCE_LEVELS))
def test_auto_promote_confidence_levels(confidence):
    result = evaluate_ko_policy(_ko(confidence=confidence), now=_now)
    assert result["decision"] == "auto_promote"


@pytest.mark.parametrize("object_type", sorted(AUTO_PROMOTE_OBJECT_TYPES))
def test_auto_promote_object_types(object_type):
    result = evaluate_ko_policy(_ko(object_type=object_type), now=_now)
    assert result["decision"] == "auto_promote"


def test_auto_promote_requires_topic():
    result = evaluate_ko_policy(_ko(primary_topic=""), now=_now)
    assert result["decision"] != "auto_promote"


def test_auto_promote_rejects_wrong_object_type():
    result = evaluate_ko_policy(_ko(object_type="unknown_type"), now=_now)
    assert result["decision"] != "auto_promote"


def test_auto_promote_rejects_raw_authority():
    result = evaluate_ko_policy(_ko(authority_level="raw"), now=_now)
    assert result["decision"] != "auto_promote"


def test_auto_promote_accepts_formal_authority():
    result = evaluate_ko_policy(_ko(authority_level="formal"), now=_now)
    assert result["decision"] == "auto_promote"


# ── recommended_promote ─────────────────────────────────────────────

def test_recommended_promote_with_mid_confidence():
    result = evaluate_ko_policy(_ko(confidence="mid"), now=_now)
    assert result["decision"] == "recommended_promote"


@pytest.mark.parametrize("confidence", sorted(RECOMMENDED_PROMOTE_CONFIDENCE_LEVELS))
def test_recommended_promote_confidence_levels(confidence):
    result = evaluate_ko_policy(_ko(confidence=confidence), now=_now)
    assert result["decision"] == "recommended_promote"


def test_recommended_promote_requires_topic():
    result = evaluate_ko_policy(_ko(confidence="mid", primary_topic=""), now=_now)
    assert result["decision"] != "recommended_promote"


def test_recommended_promote_rejects_wrong_object_type():
    result = evaluate_ko_policy(_ko(confidence="mid", object_type="unknown_type"), now=_now)
    assert result["decision"] != "recommended_promote"


# ── shadow_reject ───────────────────────────────────────────────────

def test_shadow_reject_matches():
    ko = _ko(
        confidence="low",
        primary_topic="",
        created_at=(_now - timedelta(hours=100)).isoformat(),
    )
    result = evaluate_ko_policy(ko, now=_now)
    assert result["decision"] == "shadow_reject"


def test_shadow_reject_needs_low_confidence():
    ko = _ko(
        confidence="mid",
        primary_topic="",
        created_at=(_now - timedelta(hours=100)).isoformat(),
    )
    result = evaluate_ko_policy(ko, now=_now)
    assert result["decision"] != "shadow_reject"


def test_shadow_reject_needs_empty_topic():
    ko = _ko(
        confidence="low",
        primary_topic="有主题",
        created_at=(_now - timedelta(hours=100)).isoformat(),
    )
    result = evaluate_ko_policy(ko, now=_now)
    assert result["decision"] != "shadow_reject"


def test_shadow_reject_needs_age():
    ko = _ko(
        confidence="low",
        primary_topic="",
        created_at=(_now - timedelta(hours=10)).isoformat(),
    )
    result = evaluate_ko_policy(ko, now=_now)
    assert result["decision"] != "shadow_reject"


def test_shadow_reject_at_exact_boundary():
    ko = _ko(
        confidence="low",
        primary_topic="",
        created_at=(_now - timedelta(hours=SHADOW_REJECT_AGE_HOURS_MIN)).isoformat(),
    )
    result = evaluate_ko_policy(ko, now=_now)
    assert result["decision"] == "shadow_reject"


def test_shadow_reject_just_below_boundary():
    ko = _ko(
        confidence="low",
        primary_topic="",
        created_at=(_now - timedelta(hours=SHADOW_REJECT_AGE_HOURS_MIN - 1)).isoformat(),
    )
    result = evaluate_ko_policy(ko, now=_now)
    assert result["decision"] != "shadow_reject"


# ── candidate (fallthrough) ─────────────────────────────────────────

def test_candidate_fallthrough_mid_conf_no_topic():
    ko = _ko(confidence="mid", primary_topic="")
    result = evaluate_ko_policy(ko, now=_now)
    assert result["decision"] == "candidate"


def test_candidate_fallthrough_low_conf_with_topic():
    ko = _ko(confidence="low", primary_topic="有主题")
    result = evaluate_ko_policy(ko, now=_now)
    assert result["decision"] == "candidate"


def test_candidate_fallthrough_raw_authority():
    ko = _ko(authority_level="raw")
    result = evaluate_ko_policy(ko, now=_now)
    assert result["decision"] == "candidate"


# ── already-resolved KOs ────────────────────────────────────────────

@pytest.mark.parametrize("status", ["promoted", "rejected", "held"])
def test_already_resolved_is_skipped(status):
    ko = _ko(governance_status=status)
    result = evaluate_ko_policy(ko, now=_now)
    assert result["skipped"] is True
    assert result["decision"] == status


# ── edge cases ──────────────────────────────────────────────────────

def test_missing_optional_fields_defaults():
    """KOs with empty/missing fields should fall through to candidate."""
    ko = {
        "id": "ko-test-missing",
        "title": "",
        "object_type": "",
        "authority_level": "",
        "confidence": "",
        "primary_topic": "",
        "governance_status": "candidate",
        "created_at": "",
    }
    result = evaluate_ko_policy(ko, now=_now)
    assert result["decision"] == "candidate"


def test_empty_created_at_age_zero():
    """Missing created_at should result in age=0, so shadow_reject won't fire."""
    ko = _ko(confidence="low", primary_topic="", created_at="")
    result = evaluate_ko_policy(ko, now=_now)
    assert result["decision"] == "candidate"


def test_result_includes_ko_id_and_title():
    result = evaluate_ko_policy(_ko(), now=_now)
    assert result["ko_id"] == "ko-test-001"
    assert "title" in result
    assert "reason" in result


def test_confidence_lowercase_normalized():
    """Confidence values are .lower()-normalized for robust matching."""
    result = evaluate_ko_policy(_ko(confidence="HIGH"), now=_now)
    assert result["decision"] == "auto_promote"


# ── integration: run_policy_preview with in-memory DB ────────────────

def test_preview_with_empty_db():
    import sqlite3
    conn = sqlite3.connect(":memory:")
    conn.execute("""
        CREATE TABLE knowledge_objects (
            id TEXT PRIMARY KEY, object_type TEXT, title TEXT,
            canonical_text TEXT, authority_level TEXT, confidence TEXT,
            primary_topic TEXT, facets_json TEXT, source_refs_json TEXT,
            status TEXT, governance_status TEXT, created_at TEXT, updated_at TEXT
        )
    """)
    report = run_policy_preview(conn, now=_now)
    conn.close()
    assert report["total_candidate"] == 0


def test_preview_categorizes_correctly():
    import sqlite3
    conn = sqlite3.connect(":memory:")
    conn.execute("""
        CREATE TABLE knowledge_objects (
            id TEXT PRIMARY KEY, object_type TEXT, title TEXT,
            canonical_text TEXT, authority_level TEXT, confidence TEXT,
            primary_topic TEXT, facets_json TEXT, source_refs_json TEXT,
            status TEXT, governance_status TEXT, created_at TEXT, updated_at TEXT
        )
    """)
    # auto_promote candidate
    conn.execute(
        "INSERT INTO knowledge_objects VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
        ("ko-ap", "claim", "自动放行测试", "text", "compiled", "high",
         "AI", "{}", "[]", "review_pending", "candidate",
         (_now - timedelta(hours=2)).isoformat(), _now.isoformat()),
    )
    # recommended_promote candidate
    conn.execute(
        "INSERT INTO knowledge_objects VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
        ("ko-rp", "procedure", "推荐放行测试", "text", "compiled", "mid",
         "AI", "{}", "[]", "review_pending", "candidate",
         (_now - timedelta(hours=5)).isoformat(), _now.isoformat()),
    )
    # shadow_reject candidate
    conn.execute(
        "INSERT INTO knowledge_objects VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
        ("ko-sr", "event", "影子拒收测试", "text", "compiled", "low",
         "", "{}", "[]", "review_pending", "candidate",
         (_now - timedelta(hours=100)).isoformat(), _now.isoformat()),
    )
    # already promoted (should be skipped)
    conn.execute(
        "INSERT INTO knowledge_objects VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
        ("ko-done", "claim", "已放行测试", "text", "formal", "high",
         "AI", "{}", "[]", "promoted", "promoted",
         (_now - timedelta(hours=200)).isoformat(), _now.isoformat()),
    )
    conn.commit()
    report = run_policy_preview(conn, now=_now, sample_limit=5)
    conn.close()

    assert report["status"] == "ok"
    categories = report["categories"]
    assert categories["auto_promote"]["count"] == 1
    assert categories["recommended_promote"]["count"] == 1
    assert categories["shadow_reject"]["count"] == 1
    # promoted KO is excluded by SQL WHERE clause (not in candidate/under_review/'')
    # so total_candidate reflects only the 3 rows that matched the query
    assert report["total_candidate"] == 3


def test_preview_result_fields():
    """Verify preview report has all expected top-level fields."""
    import sqlite3
    conn = sqlite3.connect(":memory:")
    conn.execute("""
        CREATE TABLE knowledge_objects (
            id TEXT PRIMARY KEY, object_type TEXT, title TEXT,
            canonical_text TEXT, authority_level TEXT, confidence TEXT,
            primary_topic TEXT, facets_json TEXT, source_refs_json TEXT,
            status TEXT, governance_status TEXT, created_at TEXT, updated_at TEXT
        )
    """)
    report = run_policy_preview(conn, now=_now, sample_limit=5)
    conn.close()
    assert "status" in report
    assert "mode" in report
    assert report["mode"] == "preview"
    assert "total_candidate" in report
    assert "categories" in report


# ── integration: apply_ko_policy with in-memory DB ───────────────────

def _apply_db():
    """Create an in-memory DB with knowledge_objects table for apply tests."""
    import sqlite3
    conn = sqlite3.connect(":memory:")
    conn.execute("""
        CREATE TABLE knowledge_objects (
            id TEXT PRIMARY KEY, object_type TEXT, title TEXT,
            canonical_text TEXT, authority_level TEXT, confidence TEXT,
            primary_topic TEXT, facets_json TEXT, source_refs_json TEXT,
            status TEXT, governance_status TEXT, created_at TEXT, updated_at TEXT,
            processing_status TEXT, index_sync_status TEXT,
            reviewed_by TEXT, reviewed_at TEXT, review_note TEXT
        )
    """)
    conn.execute("""
        CREATE TABLE knowledge_index_dirty (
            object_id TEXT PRIMARY KEY,
            dirty_since TEXT NOT NULL,
            mutation_type TEXT NOT NULL DEFAULT 'upsert'
        )
    """)
    return conn


def test_apply_auto_promote_writes_promoted():
    conn = _apply_db()
    conn.execute(
        """INSERT INTO knowledge_objects (id, object_type, title, canonical_text, authority_level, confidence, primary_topic, facets_json, source_refs_json, status, governance_status, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        ("ko-ap", "claim", "自动放行", "text", "compiled", "high",
         "AI", "{}", "[]", "review_pending", "candidate",
         (_now - timedelta(hours=2)).isoformat(), _now.isoformat()),
    )
    conn.commit()
    report = apply_ko_policy(conn, limit=10, reviewed_by="test", now=_now)
    assert report["total_applied"] == 1
    assert report["applied"]["auto_promote"]["count"] == 1
    row = conn.execute("SELECT governance_status, status FROM knowledge_objects WHERE id='ko-ap'").fetchone()
    assert row[0] == "promoted"
    assert row[1] == "promoted"
    conn.close()


def test_apply_recommended_promote_writes_under_review():
    conn = _apply_db()
    conn.execute(
        """INSERT INTO knowledge_objects (id, object_type, title, canonical_text, authority_level, confidence, primary_topic, facets_json, source_refs_json, status, governance_status, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        ("ko-rp", "topic", "推荐放行", "text", "compiled", "mid",
         "AI", "{}", "[]", "review_pending", "candidate",
         (_now - timedelta(hours=5)).isoformat(), _now.isoformat()),
    )
    conn.commit()
    report = apply_ko_policy(conn, limit=10, reviewed_by="test", now=_now)
    assert report["total_applied"] == 1
    assert report["applied"]["recommended_promote"]["count"] == 1
    row = conn.execute("SELECT governance_status, status FROM knowledge_objects WHERE id='ko-rp'").fetchone()
    assert row[0] == "under_review"
    assert row[1] == "review_pending"
    conn.close()


def test_apply_shadow_reject_writes_held():
    conn = _apply_db()
    conn.execute(
        """INSERT INTO knowledge_objects (id, object_type, title, canonical_text, authority_level, confidence, primary_topic, facets_json, source_refs_json, status, governance_status, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        ("ko-sr", "event", "影子拒收", "text", "compiled", "low",
         "", "{}", "[]", "review_pending", "candidate",
         (_now - timedelta(hours=100)).isoformat(), _now.isoformat()),
    )
    conn.commit()
    report = apply_ko_policy(conn, limit=10, reviewed_by="test", now=_now)
    assert report["total_applied"] == 1
    assert report["applied"]["shadow_reject"]["count"] == 1
    row = conn.execute("SELECT governance_status, status FROM knowledge_objects WHERE id='ko-sr'").fetchone()
    assert row[0] == "held"
    assert row[1] == "shadow"
    conn.close()


def test_apply_skips_candidate():
    conn = _apply_db()
    conn.execute(
        """INSERT INTO knowledge_objects (id, object_type, title, canonical_text, authority_level, confidence, primary_topic, facets_json, source_refs_json, status, governance_status, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        ("ko-c", "event", "候选", "text", "raw", "mid",
         "", "{}", "[]", "review_pending", "candidate",
         (_now - timedelta(hours=10)).isoformat(), _now.isoformat()),
    )
    conn.commit()
    report = apply_ko_policy(conn, limit=10, reviewed_by="test", now=_now)
    assert report["total_applied"] == 0
    assert report["total_skipped"] == 1
    conn.close()


def test_apply_skips_already_resolved():
    conn = _apply_db()
    conn.execute(
        """INSERT INTO knowledge_objects (id, object_type, title, canonical_text, authority_level, confidence, primary_topic, facets_json, source_refs_json, status, governance_status, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        ("ko-done", "claim", "已放行", "text", "compiled", "high",
         "AI", "{}", "[]", "promoted", "promoted",
         (_now - timedelta(hours=200)).isoformat(), _now.isoformat()),
    )
    conn.commit()
    report = apply_ko_policy(conn, limit=10, reviewed_by="test", now=_now)
    assert report["total_applied"] == 0
    conn.close()


def test_apply_respects_limit():
    conn = _apply_db()
    for i in range(5):
        conn.execute(
            """INSERT INTO knowledge_objects (id, object_type, title, canonical_text, authority_level, confidence, primary_topic, facets_json, source_refs_json, status, governance_status, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (f"ko-{i}", "claim", f"KO {i}", "text", "compiled", "high",
             "AI", "{}", "[]", "review_pending", "candidate",
             (_now - timedelta(hours=i)).isoformat(), _now.isoformat()),
        )
    conn.commit()
    report = apply_ko_policy(conn, limit=3, reviewed_by="test", now=_now)
    assert report["total_candidate_scanned"] == 3
    assert report["total_applied"] == 3
    conn.close()


def test_apply_report_fields():
    conn = _apply_db()
    report = apply_ko_policy(conn, limit=10, reviewed_by="test", now=_now)
    conn.close()
    assert report["status"] == "ok"
    assert report["mode"] == "apply"
    assert "applied_at" in report
    assert report["reviewed_by"] == "test"
    assert "total_applied" in report
    assert "applied" in report


def test_apply_idempotent():
    """Running apply twice should not double-count."""
    conn = _apply_db()
    conn.execute(
        """INSERT INTO knowledge_objects (id, object_type, title, canonical_text, authority_level, confidence, primary_topic, facets_json, source_refs_json, status, governance_status, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        ("ko-ap", "claim", "自动放行", "text", "compiled", "high",
         "AI", "{}", "[]", "review_pending", "candidate",
         (_now - timedelta(hours=2)).isoformat(), _now.isoformat()),
    )
    conn.commit()
    r1 = apply_ko_policy(conn, limit=10, reviewed_by="test", now=_now)
    assert r1["total_applied"] == 1
    r2 = apply_ko_policy(conn, limit=10, reviewed_by="test", now=_now)
    assert r2["total_applied"] == 0  # already promoted → skipped
    conn.close()


def test_apply_writes_audit_fields():
    conn = _apply_db()
    conn.execute(
        """INSERT INTO knowledge_objects (id, object_type, title, canonical_text, authority_level, confidence, primary_topic, facets_json, source_refs_json, status, governance_status, created_at, updated_at, processing_status, index_sync_status, reviewed_by, reviewed_at, review_note) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        ("ko-ap", "claim", "审计测试", "text", "compiled", "high",
         "AI", "{}", "[]", "review_pending", "candidate",
         (_now - timedelta(hours=2)).isoformat(), _now.isoformat(),
         None, None, None, None, None),
    )
    conn.commit()
    apply_ko_policy(conn, limit=10, reviewed_by="auditor", now=_now)
    row = conn.execute(
        "SELECT reviewed_by, review_note, index_sync_status, processing_status FROM knowledge_objects WHERE id='ko-ap'"
    ).fetchone()
    assert row[0] == "auditor"
    assert "B1 policy" in row[1]
    assert row[2] == "pending"
    assert row[3] == "written"
    conn.close()
