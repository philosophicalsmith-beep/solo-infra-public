"""Attention triage storage tests."""

from datetime import datetime

import pytest

from services.taskforge.attention_triage import (
    decide_triage_item,
    get_pending_triage,
    get_triage_stats,
    list_triage_items,
    record_triage_item,
)


def test_record_and_retrieve_triage_item(tmp_path):
    db_path = str(tmp_path / "fact.db")

    recorded = record_triage_item(
        db_path,
        source_type="briefing",
        title="跟进今日晨报里的安全更新",
        snippet="需要确认是否要转成实际任务",
        source_ref="briefing-001",
        signal_strength=0.6,
        metadata={"category": "security"},
        now=datetime(2026, 4, 7, 9, 0, 0),
    )

    pending = get_pending_triage(db_path)

    assert recorded["id"] > 0
    assert pending[0]["id"] == recorded["id"]
    assert pending[0]["title"] == "跟进今日晨报里的安全更新"
    assert pending[0]["source_type"] == "briefing"
    assert pending[0]["source_ref"] == "briefing-001"
    assert pending[0]["snippet"] == "需要确认是否要转成实际任务"
    assert pending[0]["decision"] == "pending"
    assert pending[0]["metadata"] == {"category": "security"}


def test_pending_items_excludes_decided(tmp_path):
    db_path = str(tmp_path / "fact.db")

    keep = record_triage_item(
        db_path,
        source_type="manual",
        title="保留待判断项",
        now=datetime(2026, 4, 7, 9, 0, 0),
    )
    resolved = record_triage_item(
        db_path,
        source_type="telegram",
        title="已处理项",
        now=datetime(2026, 4, 7, 9, 5, 0),
    )
    decide_triage_item(
        db_path,
        resolved["id"],
        "park",
        now=datetime(2026, 4, 7, 9, 10, 0),
    )

    pending = get_pending_triage(db_path)

    assert [item["id"] for item in pending] == [keep["id"]]


def test_decide_promote_links_task(tmp_path):
    db_path = str(tmp_path / "fact.db")
    item = record_triage_item(
        db_path,
        source_type="email",
        title="需要转成任务的邮件",
        now=datetime(2026, 4, 7, 10, 0, 0),
    )

    decided = decide_triage_item(
        db_path,
        item["id"],
        "promote",
        promoted_task_id="task-123",
        now=datetime(2026, 4, 7, 10, 5, 0),
    )

    assert decided["decision"] == "promote"
    assert decided["promoted_task_id"] == "task-123"
    assert decided["decided_at"].startswith("2026-04-07T10:05:00")


def test_decide_discard(tmp_path):
    db_path = str(tmp_path / "fact.db")
    item = record_triage_item(
        db_path,
        source_type="briefing",
        title="可丢弃项",
        now=datetime(2026, 4, 7, 11, 0, 0),
    )

    decided = decide_triage_item(
        db_path,
        item["id"],
        "discard",
        now=datetime(2026, 4, 7, 11, 1, 0),
    )

    assert decided["decision"] == "discard"
    assert decided["promoted_task_id"] == ""
    assert decided["decided_at"].startswith("2026-04-07T11:01:00")


def test_triage_stats_counts_by_decision(tmp_path):
    db_path = str(tmp_path / "fact.db")
    pending = record_triage_item(
        db_path,
        source_type="briefing",
        title="待定项",
        now=datetime(2026, 4, 7, 9, 0, 0),
    )
    promoted = record_triage_item(
        db_path,
        source_type="telegram",
        title="要提升的项",
        now=datetime(2026, 4, 7, 9, 10, 0),
    )
    parked = record_triage_item(
        db_path,
        source_type="manual",
        title="暂存项",
        now=datetime(2026, 4, 7, 9, 20, 0),
    )
    discarded = record_triage_item(
        db_path,
        source_type="email",
        title="丢弃项",
        now=datetime(2026, 4, 7, 9, 30, 0),
    )

    decide_triage_item(db_path, promoted["id"], "promote", promoted_task_id="task-1", now=datetime(2026, 4, 7, 10, 0, 0))
    decide_triage_item(db_path, parked["id"], "park", now=datetime(2026, 4, 7, 10, 5, 0))
    decide_triage_item(db_path, discarded["id"], "discard", now=datetime(2026, 4, 7, 10, 10, 0))

    stats = get_triage_stats(db_path)

    assert pending["decision"] == "pending"
    assert stats["pending"] == 1
    assert stats["promote"] == 1
    assert stats["park"] == 1
    assert stats["discard"] == 1
    assert stats["total_count"] == 4


def test_list_filters_by_source_type(tmp_path):
    db_path = str(tmp_path / "fact.db")
    record_triage_item(db_path, source_type="briefing", title="晨报项", now=datetime(2026, 4, 7, 9, 0, 0))
    record_triage_item(db_path, source_type="telegram", title="电报项 1", now=datetime(2026, 4, 7, 9, 5, 0))
    record_triage_item(db_path, source_type="telegram", title="电报项 2", now=datetime(2026, 4, 7, 9, 10, 0))

    items = list_triage_items(db_path, source_type="telegram")

    assert [item["title"] for item in items] == ["电报项 2", "电报项 1"]
    assert {item["source_type"] for item in items} == {"telegram"}


def test_signal_strength_persists(tmp_path):
    db_path = str(tmp_path / "fact.db")

    recorded = record_triage_item(
        db_path,
        source_type="briefing",
        title="高信号项",
        signal_strength=0.85,
        now=datetime(2026, 4, 7, 12, 0, 0),
    )

    items = list_triage_items(db_path)

    assert items[0]["id"] == recorded["id"]
    assert items[0]["signal_strength"] == pytest.approx(0.85)
