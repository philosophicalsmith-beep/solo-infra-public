"""Weekly review markdown renderer tests."""

from datetime import datetime
from pathlib import Path

import services.app.weekly_report_renderer as weekly_report_renderer


def test_build_weekly_review_report_renders_aggregated_sections(monkeypatch):
    weekly_data = {
        "infostream": {
            "articles_processed": 12,
            "top_topics": [
                {"topic": "AI", "count": 7},
                {"topic": "Security", "count": 3},
            ],
            "high_score_count": 4,
        },
        "taskforge": {
            "tasks_created": 5,
            "tasks_completed": 3,
            "overdue_count": 2,
            "blockers": [
                {
                    "task_id": "task-1",
                    "title": "收口 weekly review 入口",
                    "priority": "P1",
                    "due_date": "2026-04-04",
                    "blocked_reason": "等待 tool surface",
                }
            ],
        },
        "triage": {"items_triaged": 6, "promote_rate": 0.5},
        "lifelog": {
            "active_habit_count": 2,
            "total_checkins": 9,
            "completion_rate": 0.643,
            "best_streak_days": 4,
            "checked_habit_count": 2,
        },
        "period": {"start": "2026-03-30", "end": "2026-04-05"},
    }

    monkeypatch.setattr(
        weekly_report_renderer,
        "aggregate_weekly_data",
        lambda db_path, week_start, week_end: weekly_data,
    )

    report = weekly_report_renderer.build_weekly_review_report(
        "ignored.db",
        week_start="2026-03-30",
        week_end="2026-04-05",
        now=datetime(2026, 4, 6, 9, 30, 0),
    )

    assert report["period_label"] == "2026-W14"
    assert report["generated_at"] == "2026-04-06T09:30:00"
    assert report["weekly_data"] == weekly_data
    assert "# Weekly Review · 2026-W14" in report["markdown"]
    assert "## 本周概览" in report["markdown"]
    assert "## InfoStream" in report["markdown"]
    assert "## TaskForge" in report["markdown"]
    assert "## Attention Triage" in report["markdown"]
    assert "## LifeLog" in report["markdown"]
    assert "## 下周建议" in report["markdown"]
    assert "AI(7)" in report["markdown"]
    assert "收口 weekly review 入口" in report["markdown"]
    assert "50.0%" in report["markdown"]


def test_render_weekly_report_handles_empty_sections():
    markdown = weekly_report_renderer.render_weekly_report(
        weekly_data={
            "infostream": {
                "articles_processed": 0,
                "top_topics": [],
                "high_score_count": 0,
            },
            "taskforge": {
                "tasks_created": 0,
                "tasks_completed": 0,
                "overdue_count": 0,
                "blockers": [],
            },
            "triage": {"items_triaged": 0, "promote_rate": 0.0},
            "lifelog": {
                "active_habit_count": 0,
                "total_checkins": 0,
                "completion_rate": 0.0,
                "best_streak_days": 0,
                "checked_habit_count": 0,
            },
            "period": {"start": "2026-03-30", "end": "2026-04-05"},
        },
        period_label="2026-W14",
        generated_at="2026-04-06T09:30:00",
    )

    assert "本周没有进入归档统计的信息条目。" in markdown
    assert "本周没有新增阻塞项。" in markdown
    assert "本周还没有完成 triage 决策。" in markdown
    assert "本周还没有习惯打卡记录。" in markdown
    assert "先恢复输入节奏，再决定是否需要新增任务。" in markdown


def test_weekly_review_skill_exists_and_defines_workflow():
    skill_path = Path("skills/weekly-review.md")

    assert skill_path.exists()

    content = skill_path.read_text(encoding="utf-8")
    assert "# Weekly Review" in content
    assert "## 触发条件" in content
    assert "## 工作流" in content
    assert "build_weekly_review_report" in content
    assert "TaskForge" in content
    assert "Attention Triage" in content
