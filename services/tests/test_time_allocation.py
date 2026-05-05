"""LifeLog time allocation store tests."""

from datetime import datetime

from services.lifelog.time_allocation import list_time_blocks, record_time_block, summarize_time_allocation


def test_time_allocation_can_record_focus_consumption_and_interruptions(tmp_path):
    db_path = str(tmp_path / "fact.db")

    record_time_block(
        db_path,
        category="focus",
        label="实现 MT-01",
        duration_minutes=90,
        energy="high",
        recorded_at=datetime(2026, 4, 8, 9, 0, 0),
        now=datetime(2026, 4, 8, 9, 0, 0),
    )
    record_time_block(
        db_path,
        category="consumption",
        label="看文档和代码",
        duration_minutes=45,
        energy="medium",
        recorded_at=datetime(2026, 4, 8, 11, 0, 0),
        now=datetime(2026, 4, 8, 11, 0, 0),
    )
    interruption = record_time_block(
        db_path,
        category="interruption",
        label="被 package gate 打断",
        duration_minutes=20,
        energy="low",
        recorded_at=datetime(2026, 4, 8, 11, 50, 0),
        now=datetime(2026, 4, 8, 11, 50, 0),
    )

    items = list_time_blocks(db_path, limit=10)
    summary = summarize_time_allocation(
        db_path,
        start_date="2026-04-08",
        end_date="2026-04-08",
    )

    assert interruption["category"] == "interruption"
    assert items[0]["label"] == "被 package gate 打断"
    assert summary["summary"]["block_count"] == 3
    assert summary["summary"]["focus_minutes"] == 90
    assert summary["summary"]["consumption_minutes"] == 45
    assert summary["summary"]["interruption_minutes"] == 20


def test_summarize_time_allocation_returns_unavailable_when_table_missing(tmp_path):
    """空 SQLite 文件（无 lifelog_time_blocks 表）→ summarize_time_allocation 必须返回 status=unavailable。
    回归点：之前缺表时 list_time_blocks 吞掉 OperationalError 返回 []，导致 summarize 误判为 ok。"""
    db_path = str(tmp_path / "empty.db")
    # 创建空 SQLite 文件但不初始化 lifelog_time_blocks 表
    import sqlite3
    with sqlite3.connect(db_path) as conn:
        conn.execute("CREATE TABLE IF NOT EXISTS dummy (x INTEGER)")
        conn.commit()

    result = summarize_time_allocation(db_path, start_date="2026-04-01", end_date="2026-04-30")

    assert result["status"] == "unavailable"
    assert result["reason"] == "time_allocation_schema_not_ready"
    assert result["summary"]["block_count"] == 0
    assert result["items"] == []
