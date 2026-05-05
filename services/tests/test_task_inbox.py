"""Task inbox tests."""

from services.app.task_inbox import evaluate_inbox_policy, execute, ingest_briefing_items, triage_inbox_item
from services.taskforge.store import create_project


def test_ingest_briefing_items_creates_inbox_items(tmp_path):
    db_path = str(tmp_path / "fact.db")

    items = ingest_briefing_items(
        db_path,
        [
            {
                "event_id": "event-1",
                "event_title": "OpenAI 发布新工具",
                "summary": "值得进入待分流队列。",
                "score": 95,
                "ai_category": "technology",
            }
        ],
    )

    assert len(items) == 1
    assert items[0]["status"] == "new"


def test_execute_and_triage_inbox_item(tmp_path):
    db_path = str(tmp_path / "fact.db")
    created = ingest_briefing_items(
        db_path,
        [
            {
                "event_id": "event-2",
                "event_title": "需要跟进的事件",
                "summary": "进入 inbox。",
                "score": 96,
                "ai_category": "technology",
            }
        ],
    )[0]

    review = execute(db_path, limit=5)
    accepted = triage_inbox_item(db_path, created["id"], accept=True)

    assert review["summary"]["new_count"] == 1
    assert "TaskForge Inbox" in review["message"]
    assert accepted["inbox_item"]["status"] == "accepted"
    assert accepted["task"]["title"]


def test_inbox_policy_recommends_project_and_similarity_merge(tmp_path):
    db_path = str(tmp_path / "fact.db")
    project = create_project(
        db_path,
        name="TaskForge 主线",
        milestone="执行闭环",
        weekly_goal="收 inbox",
        next_action="推进 TaskForge 今日计划",
    )
    first = ingest_briefing_items(
        db_path,
        [
            {
                "event_id": "event-10",
                "event_title": "TaskForge 今日计划需要收口",
                "summary": "与 TaskForge 主线直接相关。",
                "score": 96,
                "ai_category": "technology",
            }
        ],
    )[0]
    second = ingest_briefing_items(
        db_path,
        [
            {
                "id": "a-duplicate",
                "title": "TaskForge 今日计划需要收口",
                "summary": "重复进入 inbox。",
                "score": 96,
                "ai_category": "technology",
                "follow_up": "TaskForge 今日计划需要收口",
            }
        ],
    )[0]
    review = execute(db_path, limit=5)

    assert first["policy_action"] == "accept"
    assert first["recommended_project_id"] == project["id"]
    assert second["id"] == first["id"]
    assert second["merge_count"] >= 2
    assert review["summary"]["merged_duplicate_count"] >= 1


def test_evaluate_inbox_policy_can_reject_noise():
    policy = evaluate_inbox_policy(
        item={"title": "体育促销广告", "description": "低价值噪音", "priority": "P3", "source_type": "manual"},
        projects=[],
        default_priority="P2",
    )

    assert policy["policy_action"] == "reject"
