"""LifeLog skill log store tests."""

from datetime import datetime

from services.lifelog.skill_log import create_skill_entry, list_skill_entries, summarize_skill_window


def test_skill_log_can_record_learning_practice_and_blockers(tmp_path):
    db_path = str(tmp_path / "fact.db")

    learning = create_skill_entry(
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

    items = list_skill_entries(db_path, limit=10)
    summary = summarize_skill_window(
        db_path,
        start_date="2026-04-08",
        end_date="2026-04-08",
    )

    assert learning["topic"] == "Python"
    assert items[0]["activity_type"] == "blocker"
    assert summary["summary"]["entry_count"] == 3
    assert summary["summary"]["blocker_count"] == 1
    assert summary["summary"]["practice_count"] == 1
    assert summary["top_topics"][0]["topic"] in {"Python", "SQLite", "Autonomy"}


def test_summarize_skill_window_returns_unavailable_when_table_missing(tmp_path):
    """空 SQLite 文件（无 lifelog_skill_entries 表）→ summarize_skill_window 必须返回 status=unavailable。
    回归点：之前缺表时 list_skill_entries 吞掉 OperationalError 返回 []，导致 summarize 误判为 ok。"""
    db_path = str(tmp_path / "empty.db")
    # 创建空 SQLite 文件但不初始化表
    import sqlite3
    with sqlite3.connect(db_path) as conn:
        conn.execute("CREATE TABLE IF NOT EXISTS dummy (x INTEGER)")
        conn.commit()

    result = summarize_skill_window(db_path, start_date="2026-04-01", end_date="2026-04-30")

    assert result["status"] == "unavailable"
    assert result["reason"] == "skill_log_schema_not_ready"
    assert result["summary"]["entry_count"] == 0
    assert result["items"] == []
