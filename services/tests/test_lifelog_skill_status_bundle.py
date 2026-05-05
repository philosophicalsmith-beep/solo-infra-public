"""LifeLog skill status bundle tests."""

from __future__ import annotations

from datetime import UTC, datetime

import services.app.lifelog_skill_status_bundle as bundle_module
from services.app.lifelog_skill_status_bundle import build_lifelog_skill_status_bundle
from services.lifelog.skill_log import create_skill_entry


def test_build_lifelog_skill_status_bundle_summarizes_skill_window_and_recommendations(tmp_path):
    db_path = str(tmp_path / "fact.db")
    create_skill_entry(
        db_path,
        topic="Python",
        activity_type="learning",
        note="复习 pytest fixture 用法",
        project="solo-infra",
        intensity="medium",
        recorded_at=datetime(2026, 4, 8, 9, 0, 0),
        now=datetime(2026, 4, 8, 9, 0, 0),
    )
    create_skill_entry(
        db_path,
        topic="SQLite",
        activity_type="practice",
        note="补 schema guard 适配",
        project="solo-infra",
        intensity="high",
        recorded_at=datetime(2026, 4, 8, 11, 0, 0),
        now=datetime(2026, 4, 8, 11, 0, 0),
    )
    create_skill_entry(
        db_path,
        topic="Autonomy",
        activity_type="blocker",
        note="package gate 过严导致自动流程中断",
        project="solo-infra",
        intensity="high",
        recorded_at=datetime(2026, 4, 8, 12, 0, 0),
        now=datetime(2026, 4, 8, 12, 0, 0),
    )

    bundle = build_lifelog_skill_status_bundle(
        db_path=db_path,
        target_date="2026-04-08",
        now=datetime(2026, 4, 8, 21, 0, 0),
    )

    assert bundle["status"] == "ok"
    assert bundle["surface"] == "lifelog_skill"
    assert bundle["write_mode"] == "read_only"
    assert bundle["summary"]["entry_count"] == 3
    assert bundle["summary"]["blocker_count"] == 1
    assert bundle["top_topics"][0]["topic"] in {"Python", "SQLite", "Autonomy"}
    assert bundle["recommended_next_steps"][0]["tool_name"] == "lifelog_skill_status_bundle"


def test_build_lifelog_skill_status_bundle_degrades_without_fact_db():
    bundle = build_lifelog_skill_status_bundle(
        db_path="",
        target_date="2026-04-08",
    )

    assert bundle["status"] == "unavailable"
    assert bundle["reason"] == "fact_db_not_configured"
    assert bundle["surface"] == "lifelog_skill"
    assert bundle["write_mode"] == "read_only"


def test_build_lifelog_skill_status_bundle_uses_utc_now_when_target_date_missing(monkeypatch):
    captured = {}

    class FakeDateTime:
        UTC = UTC

        @classmethod
        def now(cls, tz=None):
            captured["tz"] = tz
            return datetime(2026, 4, 8, 21, 0, 0, tzinfo=tz)

    monkeypatch.setattr(bundle_module, "datetime", FakeDateTime)

    bundle = build_lifelog_skill_status_bundle(
        db_path="/tmp/fact.db",
        summary_handler=lambda db_path, start_date, end_date, limit=10: captured.update(
            {
                "start_date": start_date,
                "end_date": end_date,
                "limit": limit,
            }
        )
        or {
            "window": {"start_date": start_date, "end_date": end_date},
            "summary": {"entry_count": 0, "learning_count": 0, "practice_count": 0, "blocker_count": 0},
            "items": [],
            "top_topics": [],
        },
    )

    assert bundle["target_date"] == "2026-04-08"
    assert captured["tz"] is UTC
    assert captured["start_date"] == "2026-04-08"
    assert captured["end_date"] == "2026-04-08"
    assert bundle["generated_at"].endswith("+00:00")


def test_skill_bundle_propagates_degraded_when_summarize_returns_unavailable():
    """summarize 层返回 status=unavailable → bundle 顶层必须是 status=degraded。
    回归点：之前缺表时 summarize 返回 status=ok，bundle 层完全不可见异常。"""
    bundle = build_lifelog_skill_status_bundle(
        db_path="/tmp/fact.db",
        target_date="2026-04-08",
        summary_handler=lambda db_path, start_date, end_date, limit=10: {
            "status": "unavailable",
            "reason": "skill_log_schema_not_ready",
            "window": {"start_date": start_date, "end_date": end_date},
            "summary": {"entry_count": 0, "learning_count": 0, "practice_count": 0, "blocker_count": 0},
            "items": [],
            "top_topics": [],
        },
    )

    assert bundle["status"] == "degraded"
    assert bundle["summary"]["entry_count"] == 0
