"""Task triage tool tests."""

from __future__ import annotations

from datetime import datetime

from services.taskforge.attention_triage import list_triage_items, record_triage_item
from services.taskforge.store import list_tasks
from solo_agent.tools.triage_tools import (
    decide_triage_batch,
    get_overdue_report,
    review_pending_triage,
    run_attention_triage,
)


def test_run_triage_end_to_end(tmp_path):
    db_path = str(tmp_path / "fact.db")
    record_triage_item(
        db_path,
        source_type="manual",
        title="地方体育采访摘要",
        snippet="只有赛后采访，没有后续动作。",
        now=datetime(2026, 2, 1, 9, 0, 0),
    )

    result = run_attention_triage(
        db_path,
        interests_path="profiles/interests.yaml",
        briefing_items=[
            {
                "id": "briefing-1",
                "title": "AI Agent 漏洞修复截止今天",
                "summary": "需要确认 Python 基础设施修复和上线节奏",
                "score": 9,
                "category": "action",
            }
        ],
    )

    triage_items = list_triage_items(db_path, limit=20)
    tasks = list_tasks(db_path, include_done=True, limit=20)
    promoted = next(item for item in triage_items if item["decision"] == "promote")
    discarded = next(item for item in triage_items if item["decision"] == "discard")

    assert result["candidate_count"] == 1
    assert result["written_count"] == 1
    assert result["summary"]["promoted"] == 1
    assert result["summary"]["discarded"] == 1
    assert result["summary"]["pending"] == 0
    assert promoted["promoted_task_id"]
    assert discarded["title"] == "地方体育采访摘要"
    assert len(tasks) == 1
    assert tasks[0]["id"] == promoted["promoted_task_id"]
    assert tasks[0]["title"] == promoted["title"]


def test_review_pending_returns_items(tmp_path):
    db_path = str(tmp_path / "fact.db")
    pending = record_triage_item(
        db_path,
        source_type="briefing",
        title="待人工决定的事项",
        snippet="需要补更多上下文。",
        now=datetime(2026, 4, 8, 9, 0, 0),
    )
    decided = record_triage_item(
        db_path,
        source_type="briefing",
        title="已经处理过的事项",
        snippet="直接丢弃。",
        now=datetime(2026, 4, 8, 8, 0, 0),
    )
    decide_triage_batch(
        db_path,
        decisions=[{"item_id": decided["id"], "decision": "discard"}],
    )

    items = review_pending_triage(db_path, limit=20)

    assert [item["id"] for item in items] == [pending["id"]]
    assert items[0]["decision"] == "pending"


def test_decide_batch_updates_store(tmp_path):
    db_path = str(tmp_path / "fact.db")
    promote_item = record_triage_item(
        db_path,
        source_type="briefing",
        title="需要推进的上线动作",
        snippet="建议本周完成发布。",
        now=datetime(2026, 4, 8, 9, 30, 0),
        metadata={"suggested_priority": "P1"},
    )
    park_item = record_triage_item(
        db_path,
        source_type="telegram",
        title="先放入观察区",
        snippet="信号还不够强。",
        now=datetime(2026, 4, 8, 9, 31, 0),
    )

    result = decide_triage_batch(
        db_path,
        decisions=[
            {"item_id": promote_item["id"], "decision": "promote"},
            {"item_id": park_item["id"], "decision": "park"},
        ],
    )

    items = list_triage_items(db_path, limit=20)
    promoted = next(item for item in items if item["id"] == promote_item["id"])
    parked = next(item for item in items if item["id"] == park_item["id"])
    tasks = list_tasks(db_path, include_done=True, limit=20)

    assert result["updated_count"] == 2
    assert result["decision_counts"] == {"promote": 1, "park": 1}
    assert promoted["decision"] == "promote"
    assert promoted["promoted_task_id"] == tasks[0]["id"]
    assert tasks[0]["priority"] == "P1"
    assert parked["decision"] == "park"


def test_overdue_report_format(tmp_path):
    db_path = str(tmp_path / "fact.db")
    decisions = decide_triage_batch(db_path, decisions=[])
    assert decisions["updated_count"] == 0

    from services.taskforge.store import create_task

    create_task(db_path, title="旧债", priority="P1", due_date="2026-03-20")
    create_task(db_path, title="今天收口", priority="P0", due_date="2026-04-08")

    report = get_overdue_report(db_path, now=datetime(2026, 4, 8, 9, 0, 0))

    assert report["summary"]["total_count"] == 2
    assert "TaskForge 逾期提醒" in report["message"]
    assert "Critical" in report["message"]
    assert "Approaching" in report["message"]
    assert "旧债" in report["message"]
    assert "今天收口" in report["message"]
