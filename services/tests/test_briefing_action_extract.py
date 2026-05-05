"""Briefing to action extraction tests."""

from datetime import datetime

from services.app.briefing_action_extract import bridge_to_triage, extract_action_candidates
from services.taskforge.attention_triage import list_triage_items


def test_high_score_action_category_extracted():
    candidates = extract_action_candidates(
        [
            {
                "id": "briefing-1",
                "title": "需要拍板新的 agent 路线",
                "summary": "今天需要决定是继续收敛还是扩展。",
                "score": 9,
                "category": "team-action",
            }
        ]
    )

    assert len(candidates) == 1
    assert candidates[0]["title"] == "需要拍板新的 agent 路线"
    assert candidates[0]["source_ref"] == "briefing-1"
    assert candidates[0]["urgency"] == "medium"
    assert candidates[0]["suggested_priority"] == "P2"


def test_trigger_words_extracted():
    candidates = extract_action_candidates(
        [
            {
                "id": "briefing-2",
                "title": "核心依赖漏洞修复截止今晚",
                "summary": "存在公开 CVE，需要决定是否紧急处理。",
                "score": 3,
                "category": "news",
            }
        ]
    )

    assert len(candidates) == 1
    assert candidates[0]["source_ref"] == "briefing-2"
    assert candidates[0]["urgency"] == "high"
    assert candidates[0]["suggested_priority"] == "P1"
    assert "漏洞" in candidates[0]["reason"]


def test_low_score_items_skipped():
    candidates = extract_action_candidates(
        [
            {
                "id": "briefing-3",
                "title": "普通行业观察",
                "summary": "只有一般性信息，没有明确行动信号。",
                "score": 6,
                "category": "actionable",
            }
        ]
    )

    assert candidates == []


def test_max_candidates_capped_at_10():
    briefing_items = [
        {
            "id": f"briefing-{index}",
            "title": f"第 {index} 条上线提醒",
            "summary": "需要跟进上线事项。",
            "score": 9,
            "category": "action",
        }
        for index in range(12)
    ]

    candidates = extract_action_candidates(briefing_items)

    assert len(candidates) == 10
    assert candidates[0]["source_ref"] == "briefing-0"
    assert candidates[-1]["source_ref"] == "briefing-9"


def test_bridge_writes_to_triage_store(tmp_path):
    db_path = str(tmp_path / "fact.db")

    records = bridge_to_triage(
        db_path,
        [
            {
                "title": "跟进新的上线窗口",
                "reason": "标题包含上线触发词，需要确认发布节奏。",
                "urgency": "high",
                "source_ref": "briefing-bridge-1",
                "suggested_priority": "P1",
            }
        ],
        now=datetime(2026, 4, 7, 15, 0, 0),
    )
    stored = list_triage_items(db_path)

    assert len(records) == 1
    assert len(stored) == 1
    assert stored[0]["id"] == records[0]["id"]
    assert stored[0]["source_type"] == "briefing"
    assert stored[0]["source_ref"] == "briefing-bridge-1"
    assert stored[0]["snippet"] == "标题包含上线触发词，需要确认发布节奏。"
    assert stored[0]["signal_strength"] == 0.9
    assert stored[0]["metadata"]["urgency"] == "high"
    assert stored[0]["metadata"]["suggested_priority"] == "P1"


def test_duplicate_source_ref_not_duplicated(tmp_path):
    db_path = str(tmp_path / "fact.db")
    candidates = [
        {
            "title": "跟进发布窗口",
            "reason": "需要在正式发布前确认动作。",
            "urgency": "medium",
            "source_ref": "briefing-duplicate-1",
            "suggested_priority": "P2",
        }
    ]

    first = bridge_to_triage(db_path, candidates, now=datetime(2026, 4, 7, 16, 0, 0))
    second = bridge_to_triage(db_path, candidates, now=datetime(2026, 4, 7, 16, 5, 0))
    stored = list_triage_items(db_path)

    assert len(first) == 1
    assert len(second) == 1
    assert second[0]["id"] == first[0]["id"]
    assert len(stored) == 1
