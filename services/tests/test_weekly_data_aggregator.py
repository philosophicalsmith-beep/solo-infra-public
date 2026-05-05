"""Weekly data aggregator tests."""

from datetime import datetime
import sqlite3

from services.lifelog.habits import check_in_habit, create_habit
from services.taskforge.attention_triage import decide_triage_item, record_triage_item
from services.taskforge.store import create_task, update_task_status

from services.app.weekly_data_aggregator import aggregate_weekly_data


def test_aggregate_weekly_data_across_modules(tmp_path):
    db_path = str(tmp_path / "fact.db")
    _seed_archive_decisions(
        db_path,
        [
            {
                "run_id": "run-weekly",
                "article_id": "art-1",
                "decision": "archived",
                "archive_reason": "high_score",
                "score": 92,
                "ai_category": "AI",
                "created_at": "2026-04-01T08:00:00",
            },
            {
                "run_id": "run-weekly",
                "article_id": "art-2",
                "decision": "archived",
                "archive_reason": "kept",
                "score": 65,
                "ai_category": "Security",
                "created_at": "2026-04-02T08:00:00",
            },
            {
                "run_id": "run-weekly",
                "article_id": "art-3",
                "decision": "archived",
                "archive_reason": "high_score",
                "score": 88,
                "ai_category": "AI",
                "created_at": "2026-04-03T08:00:00",
            },
        ],
    )

    blocked = create_task(
        db_path,
        title="修复周回顾数据口径",
        priority="P1",
        due_date="2026-04-02",
        blocked_reason="等待上游字段确认",
        now=datetime(2026, 4, 1, 9, 0, 0),
    )
    done_created_in_week = create_task(
        db_path,
        title="补齐 weekly review 结构化输入",
        status="done",
        priority="P2",
        now=datetime(2026, 4, 3, 10, 0, 0),
    )
    done_completed_in_week = create_task(
        db_path,
        title="收口旧 triage 项",
        priority="P2",
        now=datetime(2026, 3, 29, 10, 0, 0),
    )
    update_task_status(
        db_path,
        done_completed_in_week["id"],
        status="done",
        now=datetime(2026, 4, 4, 11, 0, 0),
    )

    promoted = record_triage_item(
        db_path,
        source_type="briefing",
        title="推进 weekly review",
        source_ref="brief-1",
        now=datetime(2026, 4, 2, 8, 0, 0),
    )
    discarded = record_triage_item(
        db_path,
        source_type="telegram",
        title="低价值噪音",
        source_ref="msg-1",
        now=datetime(2026, 4, 2, 9, 0, 0),
    )
    record_triage_item(
        db_path,
        source_type="manual",
        title="仍待人工判断",
        source_ref="manual-1",
        now=datetime(2026, 4, 5, 9, 0, 0),
    )
    decide_triage_item(
        db_path,
        promoted["id"],
        "promote",
        promoted_task_id=blocked["id"],
        now=datetime(2026, 4, 4, 9, 30, 0),
    )
    decide_triage_item(
        db_path,
        discarded["id"],
        "discard",
        now=datetime(2026, 4, 4, 10, 0, 0),
    )

    habit = create_habit(
        db_path,
        name="每日复盘",
        target_count=1,
        now=datetime(2026, 3, 30, 7, 0, 0),
    )
    for log_date in ("2026-03-30", "2026-03-31", "2026-04-01", "2026-04-03"):
        check_in_habit(
            db_path,
            habit_id=habit["id"],
            checkin_date=log_date,
            now=datetime(2026, 4, 3, 21, 0, 0),
        )

    weekly = aggregate_weekly_data(db_path, week_start="2026-03-30", week_end="2026-04-05")

    assert weekly["period"] == {"start": "2026-03-30", "end": "2026-04-05"}
    assert weekly["infostream"]["articles_processed"] == 3
    assert weekly["infostream"]["high_score_count"] == 2
    assert weekly["infostream"]["top_topics"] == [
        {"topic": "AI", "count": 2},
        {"topic": "Security", "count": 1},
    ]
    assert weekly["taskforge"]["tasks_created"] == 2
    assert weekly["taskforge"]["tasks_completed"] == 2
    assert weekly["taskforge"]["overdue_count"] == 1
    assert weekly["taskforge"]["blockers"] == [
        {
            "task_id": blocked["id"],
            "title": "修复周回顾数据口径",
            "priority": "P1",
            "due_date": "2026-04-02",
            "blocked_reason": "等待上游字段确认",
        }
    ]
    assert weekly["triage"] == {"items_triaged": 2, "promote_rate": 0.5}
    assert weekly["lifelog"]["active_habit_count"] == 1
    assert weekly["lifelog"]["total_checkins"] == 4
    assert weekly["lifelog"]["completion_rate"] == 0.571


def test_aggregate_weekly_data_handles_missing_optional_tables(tmp_path):
    db_path = str(tmp_path / "empty.db")

    weekly = aggregate_weekly_data(db_path, week_start="2026-03-30", week_end="2026-04-05")

    assert weekly["infostream"] == {
        "articles_processed": 0,
        "top_topics": [],
        "high_score_count": 0,
    }
    assert weekly["taskforge"] == {
        "tasks_created": 0,
        "tasks_completed": 0,
        "overdue_count": 0,
        "blockers": [],
    }
    assert weekly["triage"] == {"items_triaged": 0, "promote_rate": 0.0}
    assert weekly["lifelog"]["active_habit_count"] == 0
    assert weekly["lifelog"]["total_checkins"] == 0


def test_aggregate_weekly_data_respects_window_bounds(tmp_path):
    db_path = str(tmp_path / "fact.db")
    _seed_archive_decisions(
        db_path,
        [
            {
                "run_id": "run-window",
                "article_id": "inside",
                "decision": "archived",
                "archive_reason": "high_score",
                "score": 90,
                "ai_category": "AI",
                "created_at": "2026-04-03T08:00:00",
            },
            {
                "run_id": "run-old",
                "article_id": "outside",
                "decision": "archived",
                "archive_reason": "high_score",
                "score": 99,
                "ai_category": "Security",
                "created_at": "2026-04-07T08:00:00",
            },
        ],
    )

    inside_task = create_task(
        db_path,
        title="窗口内任务",
        priority="P1",
        now=datetime(2026, 4, 2, 9, 0, 0),
    )
    outside_task = create_task(
        db_path,
        title="窗口外任务",
        priority="P1",
        now=datetime(2026, 4, 7, 9, 0, 0),
    )
    update_task_status(
        db_path,
        inside_task["id"],
        status="done",
        now=datetime(2026, 4, 4, 10, 0, 0),
    )
    update_task_status(
        db_path,
        outside_task["id"],
        status="done",
        now=datetime(2026, 4, 7, 10, 0, 0),
    )

    inside_triage = record_triage_item(
        db_path,
        source_type="briefing",
        title="窗口内 triage",
        now=datetime(2026, 4, 2, 8, 0, 0),
    )
    outside_triage = record_triage_item(
        db_path,
        source_type="briefing",
        title="窗口外 triage",
        now=datetime(2026, 4, 7, 8, 0, 0),
    )
    decide_triage_item(
        db_path,
        inside_triage["id"],
        "promote",
        promoted_task_id=inside_task["id"],
        now=datetime(2026, 4, 4, 9, 0, 0),
    )
    decide_triage_item(
        db_path,
        outside_triage["id"],
        "discard",
        now=datetime(2026, 4, 7, 9, 0, 0),
    )

    habit = create_habit(
        db_path,
        name="每周复盘",
        frequency="weekly",
        target_count=1,
        now=datetime(2026, 3, 30, 7, 0, 0),
    )
    check_in_habit(
        db_path,
        habit_id=habit["id"],
        checkin_date="2026-04-03",
        now=datetime(2026, 4, 3, 20, 0, 0),
    )
    check_in_habit(
        db_path,
        habit_id=habit["id"],
        checkin_date="2026-04-08",
        now=datetime(2026, 4, 8, 20, 0, 0),
    )

    weekly = aggregate_weekly_data(db_path, week_start="2026-03-30", week_end="2026-04-05")

    assert weekly["infostream"]["articles_processed"] == 1
    assert weekly["infostream"]["high_score_count"] == 1
    assert weekly["taskforge"]["tasks_created"] == 1
    assert weekly["taskforge"]["tasks_completed"] == 1
    assert weekly["triage"] == {"items_triaged": 1, "promote_rate": 1.0}
    assert weekly["lifelog"]["total_checkins"] == 1


def _seed_archive_decisions(db_path: str, rows: list[dict]) -> None:
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS archive_decisions (
                run_id TEXT NOT NULL,
                article_id TEXT NOT NULL,
                decision TEXT NOT NULL,
                archive_reason TEXT NOT NULL,
                score INTEGER DEFAULT 0,
                ai_category TEXT DEFAULT '',
                representative_id TEXT DEFAULT '',
                created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (run_id, article_id)
            )
            """
        )
        conn.executemany(
            """
            INSERT OR REPLACE INTO archive_decisions (
                run_id,
                article_id,
                decision,
                archive_reason,
                score,
                ai_category,
                representative_id,
                created_at
            ) VALUES (?, ?, ?, ?, ?, ?, '', ?)
            """,
            [
                (
                    row["run_id"],
                    row["article_id"],
                    row["decision"],
                    row["archive_reason"],
                    int(row.get("score", 0) or 0),
                    str(row.get("ai_category", "") or ""),
                    row["created_at"],
                )
                for row in rows
            ],
        )
        conn.commit()
