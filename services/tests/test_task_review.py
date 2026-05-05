"""Task review read-model tests."""

from services.app.task_review import execute, render_task_review
from services.taskforge.store import create_inbox_item, create_task


def test_task_review_execute_includes_focus_and_overdue(tmp_path):
    db_path = str(tmp_path / "fact.db")
    create_inbox_item(db_path, title="分流一条收件箱", priority="P1")
    create_task(db_path, title="修复任务提醒", priority="P1", due_date="2026-03-01")
    create_task(db_path, title="补 TaskForge review", status="done")

    review = execute(
        db_path,
        limit=5,
        include_done=True,
        due_soon_days=7,
    )

    assert review["summary"]["open_count"] == 1
    assert review["overdue_tasks"][0]["title"] == "修复任务提醒"
    assert review["recent_done"][0]["title"] == "补 TaskForge review"
    assert review["inbox_summary"]["new_count"] == 1
    # Pure read model: no render output in return dict
    assert "message" not in review


def test_render_task_review_is_human_readable():
    message = render_task_review(
        summary={
            "open_count": 3,
            "in_progress_count": 1,
            "pending_count": 2,
            "overdue_count": 1,
            "due_today_count": 0,
            "due_soon_count": 2,
            "high_priority_open_count": 1,
            "deduped_task_count": 1,
            "due_soon_days": 3,
        },
        focus_tasks=[],
        overdue_tasks=[
            {"priority": "P2", "title": "补回归测试", "status": "pending", "due_date": "2026-03-29"}
        ],
        recent_done=[],
        daily_loop={
            "must_do_today": [
                {"priority": "P1", "title": "调研 TaskForge", "status": "in_progress", "due_date": "2026-04-02"}
            ],
            "should_progress_this_week": [],
            "can_defer": [],
            "must_do_count": 1,
        },
        project_focus=[
            {"priority": "P1", "name": "TaskForge 主线", "status": "active", "open_task_count": 2}
        ],
        inbox_summary={
            "total_count": 2,
            "new_count": 1,
            "accepted_count": 1,
            "rejected_count": 0,
            "high_priority_new_count": 1,
        },
        inbox_items=[
            {"priority": "P1", "title": "分流收件箱任务"}
        ],
    )

    assert "今天必须处理" in message
    assert "逾期任务" in message
    assert "项目焦点" in message
    assert "收件箱待分流" in message
    assert "[P1] 调研 TaskForge" in message
