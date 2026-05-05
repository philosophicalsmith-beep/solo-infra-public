"""TaskForge store tests."""

from datetime import UTC, datetime
import sqlite3

import pytest

from services.taskforge.store import (
    accept_inbox_item,
    add_task_dependency,
    complete_task,
    create_inbox_item,
    create_project,
    create_subtask,
    create_task,
    get_task,
    list_inbox_items,
    list_task_commitments,
    list_task_dependencies,
    list_task_events,
    list_projects,
    list_tasks,
    record_task_run,
    record_task_commitments,
    reopen_task,
    set_task_progress_note,
    set_task_blocked_reason,
    start_task,
    summarize_commitments,
    summarize_inbox,
    summarize_task_blockers,
    summarize_project,
    summarize_task_governance,
    summarize_tasks,
    update_project,
    update_task_status,
)


def test_create_task_persists_task_fields(tmp_path):
    db_path = str(tmp_path / "fact.db")

    task = create_task(
        db_path,
        title="调研 MCP 协议",
        description="看看有没有值得接入 solo-infra 的点",
        priority="P1",
        due_date="2026-04-15",
        source_type="manual",
        source_ref="note-1",
        now=datetime(2026, 3, 31, 10, 0, 0),
    )

    assert task["title"] == "调研 MCP 协议"
    assert task["priority"] == "P1"
    assert task["due_date"] == "2026-04-15"
    assert task["status"] == "pending"
    assert task["source_ref"] == "note-1"


def test_list_tasks_hides_done_by_default(tmp_path):
    db_path = str(tmp_path / "fact.db")
    active = create_task(db_path, title="活跃任务", now=datetime(2026, 3, 31, 9, 0, 0))
    done = create_task(
        db_path,
        title="已完成任务",
        status="done",
        now=datetime(2026, 3, 31, 8, 0, 0),
    )

    listed = list_tasks(db_path)
    listed_with_done = list_tasks(db_path, include_done=True)

    assert [task["id"] for task in listed] == [active["id"]]
    assert {task["id"] for task in listed_with_done} == {active["id"], done["id"]}


def test_update_task_status_sets_completed_at_for_done(tmp_path):
    db_path = str(tmp_path / "fact.db")
    task = create_task(db_path, title="补测试", now=datetime(2026, 3, 31, 9, 0, 0))

    updated = update_task_status(
        db_path,
        task["id"],
        status="done",
        now=datetime(2026, 3, 31, 12, 0, 0),
    )

    assert updated["status"] == "done"
    assert updated["completed_at"].startswith("2026-03-31T12:00:00")
    assert get_task(db_path, task["id"])["completed_at"].startswith("2026-03-31T12:00:00")


def test_summarize_tasks_counts_open_overdue_and_due_soon(tmp_path):
    db_path = str(tmp_path / "fact.db")
    create_task(db_path, title="逾期任务", due_date="2026-03-01", priority="P1")
    create_task(db_path, title="今日任务", due_date="2026-03-31")
    create_task(db_path, title="即将到期", due_date="2099-01-02")
    create_task(db_path, title="完成任务", status="done")

    summary = summarize_tasks(db_path, due_soon_days=36500)

    assert summary["open_count"] == 3
    assert summary["done_count"] == 1
    assert summary["overdue_count"] >= 1
    assert summary["high_priority_open_count"] == 1
    assert summary["due_soon_count"] >= 1


def test_project_listing_and_summary_include_task_counts(tmp_path):
    db_path = str(tmp_path / "fact.db")
    project = create_project(
        db_path,
        name="TaskForge 推进",
        owner="yxc5820",
        milestone="闭环",
        weekly_goal="收口主链路",
        next_action="补 scheduler",
    )
    create_task(db_path, title="接入晨报", project_id=project["id"], priority="P1")
    create_task(db_path, title="补周报", project_id=project["id"], status="done")

    projects = list_projects(db_path)
    summary = summarize_project(db_path, project["id"], limit=5)

    assert projects[0]["task_count"] == 2
    assert projects[0]["open_task_count"] == 1
    assert projects[0]["owner"] == "yxc5820"
    assert summary["summary"]["task_count"] == 2
    assert summary["summary"]["done_task_count"] == 1
    assert summary["focus_tasks"][0]["title"] == "接入晨报"


def test_create_task_dedupes_and_refreshes_seen_timestamps(tmp_path):
    db_path = str(tmp_path / "fact.db")

    first = create_task(
        db_path,
        title="跟进晨报任务",
        dedupe_key="briefing:event:e1:跟进晨报任务",
        now=datetime(2026, 3, 31, 9, 0, 0),
    )
    refreshed = create_task(
        db_path,
        title="跟进晨报任务",
        description="补充说明",
        priority="P1",
        dedupe_key="briefing:event:e1:跟进晨报任务",
        now=datetime(2026, 3, 31, 11, 0, 0),
    )

    assert refreshed["id"] == first["id"]
    assert refreshed["first_seen_at"].startswith("2026-03-31T09:00:00")
    assert refreshed["last_seen_at"].startswith("2026-03-31T11:00:00")
    assert len(list_tasks(db_path, include_done=True)) == 1


def test_task_progress_actions_update_started_completed_and_note(tmp_path):
    db_path = str(tmp_path / "fact.db")
    task = create_task(db_path, title="推进执行闭环", now=datetime(2026, 3, 31, 9, 0, 0))

    started = start_task(db_path, task["id"], now=datetime(2026, 3, 31, 10, 0, 0))
    noted = set_task_progress_note(db_path, task["id"], note="已完成接口联调", now=datetime(2026, 3, 31, 10, 30, 0))
    completed = complete_task(db_path, task["id"], now=datetime(2026, 3, 31, 11, 0, 0))
    reopened = reopen_task(db_path, task["id"], now=datetime(2026, 3, 31, 12, 0, 0))

    assert started["status"] == "in_progress"
    assert started["started_at"].startswith("2026-03-31T10:00:00")
    assert noted["progress_note"] == "已完成接口联调"
    assert completed["completed_at"].startswith("2026-03-31T11:00:00")
    assert reopened["status"] == "pending"
    assert reopened["completed_at"] == ""
    assert reopened["started_at"] == ""
    events = list_task_events(db_path, task["id"], limit=10)
    assert {item["event_type"] for item in events} >= {
        "task_created",
        "task_status_changed",
        "task_noted",
    }


def test_task_governance_summary_counts_runs_and_briefing_completion(tmp_path):
    db_path = str(tmp_path / "fact.db")
    project = create_project(db_path, name="治理主线", priority="P1")
    create_task(
        db_path,
        title="晨报任务 1",
        source_type="briefing",
        dedupe_key="briefing:a1",
        project_id=project["id"],
        now=datetime(2026, 3, 31, 9, 0, 0),
    )
    done_task = create_task(
        db_path,
        title="晨报任务 2",
        source_type="briefing",
        dedupe_key="briefing:a2",
        project_id=project["id"],
        now=datetime(2026, 3, 31, 9, 30, 0),
    )
    update_task_status(db_path, done_task["id"], status="done", now=datetime(2026, 3, 31, 10, 0, 0))
    record_task_run(
        db_path,
        run_id="run-1",
        run_type="governance_audit",
        trigger_source="cli",
        status="success",
        summary={"ok": True},
        item_ids=[project["id"]],
        item_type="project",
        now=datetime(2026, 3, 31, 10, 30, 0),
    )

    summary = summarize_task_governance(
        db_path,
        since_days=7,
        reference_now=datetime(2026, 3, 31, 11, 0, 0),
    )

    assert summary["total_tasks"] == 2
    assert summary["briefing_tasks"] == 2
    assert summary["deduped_tasks"] == 2
    assert summary["done_tasks"] == 1
    assert summary["briefing_completion_rate"] == 0.5
    assert summary["run_count"] == 1
    assert summary["task_event_count"] >= 3


def test_inbox_acceptance_creates_task_and_updates_summary(tmp_path):
    db_path = str(tmp_path / "fact.db")

    item = create_inbox_item(
        db_path,
        title="跟进收件箱任务",
        priority="P1",
        dedupe_key="briefing:event:inbox-1",
        now=datetime(2026, 3, 31, 9, 0, 0),
    )
    accepted = accept_inbox_item(db_path, item["id"], now=datetime(2026, 3, 31, 10, 0, 0))
    summary = summarize_inbox(db_path)

    assert accepted["inbox_item"]["status"] == "accepted"
    assert accepted["task"]["inbox_item_id"] == item["id"]
    assert list_inbox_items(db_path, status="accepted", limit=5)[0]["id"] == item["id"]
    assert summary["accepted_count"] == 1


def test_create_subtask_and_update_project_operating_system(tmp_path):
    db_path = str(tmp_path / "fact.db")
    project = create_project(db_path, name="TaskForge OS", priority="P1")
    parent = create_task(db_path, title="推进主任务", project_id=project["id"], priority="P1")

    subtask = create_subtask(db_path, parent["id"], title="拆出子任务")
    updated_project = update_project(
        db_path,
        project["id"],
        owner="yxc5820",
        milestone="执行闭环",
        weekly_goal="补 inbox 和 scheduler",
        next_action="先跑服务层测试",
        blocked_reason="等待线程切换",
    )

    assert subtask["parent_task_id"] == parent["id"]
    assert updated_project["owner"] == "yxc5820"
    assert updated_project["blocked_reason"] == "等待线程切换"


def test_complete_recurring_task_materializes_next_instance(tmp_path):
    db_path = str(tmp_path / "fact.db")
    recurring = create_task(
        db_path,
        title="每周治理巡检",
        priority="P1",
        due_date="2026-03-31",
        recurrence_rule="weekly",
        recurrence_anchor_date="2026-03-31",
        now=datetime(2026, 3, 31, 9, 0, 0),
    )

    complete_task(db_path, recurring["id"], now=datetime(2026, 3, 31, 18, 0, 0))
    tasks = list_tasks(db_path, include_done=True, limit=10)
    followup = next(item for item in tasks if item["id"] != recurring["id"])

    assert followup["source_type"] == "recurring"
    assert followup["recurrence_source_task_id"] == recurring["id"]
    assert followup["due_date"] == "2026-04-07"


def test_dependency_and_blocked_reason_helpers_expose_blockers(tmp_path):
    db_path = str(tmp_path / "fact.db")
    prerequisite = create_task(db_path, title="先完成前置")
    dependent = create_task(db_path, title="再推进主任务")

    add_task_dependency(db_path, dependent["id"], prerequisite["id"])
    set_task_blocked_reason(db_path, dependent["id"], blocked_reason="等待外部输入")
    blockers = summarize_task_blockers(db_path, dependent["id"])

    assert list_task_dependencies(db_path, dependent["id"])[0]["task"]["id"] == prerequisite["id"]
    assert blockers["is_blocked"] is True
    assert blockers["blocked_reason"] == "等待外部输入"
    assert blockers["dependency_titles"] == ["先完成前置"]


def test_commitment_helpers_record_and_summarize_periods(tmp_path):
    db_path = str(tmp_path / "fact.db")
    done_task = create_task(db_path, title="已承诺且完成")
    open_task = create_task(db_path, title="已承诺但滚入下期")
    complete_task(db_path, done_task["id"], now=datetime(2026, 3, 31, 18, 0, 0))

    record_task_commitments(
        db_path,
        scope="daily",
        period_key="2026-03-31",
        task_ids=[done_task["id"], open_task["id"]],
        now=datetime(2026, 3, 31, 9, 0, 0),
    )
    summary = summarize_commitments(
        db_path,
        scope="daily",
        period_key="2026-03-31",
        reference_now=datetime(2026, 4, 1, 9, 0, 0),
    )

    assert len(list_task_commitments(db_path, scope="daily", period_key="2026-03-31")) == 2
    assert summary["completed_count"] == 1
    assert summary["rolled_over_count"] == 1


def test_init_task_tables_records_schema_version(tmp_path):
    from services.taskforge.store import init_task_tables

    db_path = str(tmp_path / "fact.db")

    init_task_tables(db_path)

    with sqlite3.connect(db_path) as conn:
        row = conn.execute(
            "SELECT version FROM schema_versions WHERE schema_name = ?",
            ("services.taskforge.store",),
        ).fetchone()

    assert row is not None
    assert row[0] == 1


def test_init_task_tables_rejects_future_schema_version(tmp_path):
    from services.taskforge.store import init_task_tables

    db_path = str(tmp_path / "future-fact.db")

    with sqlite3.connect(db_path) as conn:
        conn.execute(
            """
            CREATE TABLE schema_versions (
                schema_name TEXT PRIMARY KEY,
                version INTEGER NOT NULL,
                updated_at TEXT DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        conn.execute(
            "INSERT INTO schema_versions (schema_name, version) VALUES (?, ?)",
            ("services.taskforge.store", 99),
        )
        conn.commit()

    with pytest.raises(RuntimeError, match="schema version"):
        init_task_tables(db_path)


def test_build_run_delta_returns_insufficient_history_when_missing_data():
    from services.taskforge.store import build_run_delta

    delta = build_run_delta(latest=None, previous=None, fields=("queue_count", "governance_score"))
    assert delta["status"] == "insufficient_history"
    assert delta["changes"] == {}


def test_build_run_delta_computes_numeric_differences(tmp_path):
    from services.taskforge.store import build_run_delta, record_task_run, list_task_runs

    db_path = str(tmp_path / "fact.db")
    record_task_run(db_path, run_id="r1", run_type="daily_autopilot", trigger_source="cli", status="success",
                    summary={"queue_count": 5, "governance_score": 70}, now=datetime(2026, 4, 1, 9, 0, 0))
    record_task_run(db_path, run_id="r2", run_type="daily_autopilot", trigger_source="cli", status="success",
                    summary={"queue_count": 7, "governance_score": 65}, now=datetime(2026, 4, 2, 9, 0, 0))

    runs = list_task_runs(db_path, run_type="daily_autopilot", limit=10)
    latest = runs[0]
    previous = runs[1]

    delta = build_run_delta(latest=latest, previous=previous, fields=("queue_count", "governance_score"))
    assert delta["status"] == "ok"
    assert delta["changes"]["queue_count"] == 2
    assert delta["changes"]["governance_score"] == -5


def test_list_task_runs_exported_and_filters_by_type(tmp_path):
    from services.taskforge.store import list_task_runs, record_task_run

    db_path = str(tmp_path / "fact.db")
    record_task_run(db_path, run_id="d1", run_type="daily_autopilot", trigger_source="cli", status="success",
                    now=datetime(2026, 4, 1, 9, 0, 0))
    record_task_run(db_path, run_id="w1", run_type="weekly_autopilot", trigger_source="cli", status="success",
                    now=datetime(2026, 4, 1, 10, 0, 0))
    record_task_run(db_path, run_id="d2", run_type="daily_autopilot", trigger_source="cli", status="success",
                    now=datetime(2026, 4, 2, 9, 0, 0))

    all_runs = list_task_runs(db_path, limit=10)
    daily_runs = list_task_runs(db_path, run_type="daily_autopilot", limit=10)

    assert len(all_runs) == 3
    assert len(daily_runs) == 2
    assert all(r["run_type"] == "daily_autopilot" for r in daily_runs)


def test_summarize_infostream_window_returns_zeroes_when_tables_missing(tmp_path):
    """Returns zeroed counters when traces / archive_decisions tables do not exist yet."""
    from services.taskforge.store import summarize_infostream_window

    db_path = str(tmp_path / "empty.db")

    summary = summarize_infostream_window(db_path, since_days=7)

    assert summary["daily_success_count"] == 0
    assert summary["failed_run_count"] == 0
    assert summary["token_input_total"] == 0
    assert summary["token_output_total"] == 0
    assert summary["archive_decision_count"] == 0


def test_summarize_infostream_window_counts_traces_and_archive(tmp_path):
    """Aggregates traces and archive_decisions correctly when tables exist."""
    import sqlite3
    from services.taskforge.store import summarize_infostream_window

    db_path = str(tmp_path / "fact.db")

    # Create the InfoStream tables that solo-agent manages
    with sqlite3.connect(db_path) as conn:
        conn.execute("""
            CREATE TABLE traces (
                run_id TEXT PRIMARY KEY,
                triggered_at TEXT NOT NULL,
                skill TEXT NOT NULL,
                trigger_source TEXT NOT NULL,
                model TEXT NOT NULL,
                token_input INTEGER,
                token_output INTEGER,
                error TEXT
            )
        """)
        conn.execute("""
            CREATE TABLE archive_decisions (
                run_id TEXT NOT NULL,
                article_id TEXT NOT NULL,
                decision TEXT NOT NULL,
                archive_reason TEXT NOT NULL,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (run_id, article_id)
            )
        """)
        # Successful daily-briefing run
        conn.execute(
            "INSERT INTO traces (run_id, triggered_at, skill, trigger_source, model, token_input, token_output, error) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            ("trace-1", "2026-04-02T08:00:00", "daily-briefing", "cron", "qwen", 100, 50, None),
        )
        # Failed urgent-scan run
        conn.execute(
            "INSERT INTO traces (run_id, triggered_at, skill, trigger_source, model, token_input, token_output, error) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            ("trace-2", "2026-04-02T09:00:00", "urgent-scan", "cli", "qwen", 20, 0, "timeout"),
        )
        # Archive decisions
        conn.execute(
            "INSERT INTO archive_decisions (run_id, article_id, decision, archive_reason, created_at) VALUES (?, ?, ?, ?, ?)",
            ("run-1", "art-1", "archive", "duplicate", "2026-04-02T10:00:00"),
        )
        conn.execute(
            "INSERT INTO archive_decisions (run_id, article_id, decision, archive_reason, created_at) VALUES (?, ?, ?, ?, ?)",
            ("run-1", "art-2", "archive", "low_score", "2026-04-02T10:00:00"),
        )
        conn.commit()

    summary = summarize_infostream_window(db_path, since_days=7, reference_now=datetime(2026, 4, 3, 9, 0, 0))

    assert summary["daily_success_count"] == 1
    assert summary["urgent_success_count"] == 0
    assert summary["failed_run_count"] == 1
    assert summary["token_input_total"] == 120
    assert summary["token_output_total"] == 50
    assert summary["archive_decision_count"] == 2


def test_summarize_infostream_window_with_date_range(tmp_path):
    """Aggregates traces correctly when using start_date/end_date instead of since_days."""
    import sqlite3
    from datetime import date
    from services.taskforge.store import summarize_infostream_window

    db_path = str(tmp_path / "fact.db")

    # Create InfoStream tables
    with sqlite3.connect(db_path) as conn:
        conn.execute("""
            CREATE TABLE traces (
                run_id TEXT PRIMARY KEY,
                triggered_at TEXT NOT NULL,
                skill TEXT NOT NULL,
                trigger_source TEXT NOT NULL,
                model TEXT NOT NULL,
                token_input INTEGER,
                token_output INTEGER,
                error TEXT
            )
        """)
        conn.execute("""
            CREATE TABLE archive_decisions (
                run_id TEXT NOT NULL,
                article_id TEXT NOT NULL,
                decision TEXT NOT NULL,
                archive_reason TEXT NOT NULL,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (run_id, article_id)
            )
        """)
        # December 2025 traces
        conn.execute(
            "INSERT INTO traces (run_id, triggered_at, skill, trigger_source, model, token_input, token_output, error) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            ("trace-dec-1", "2025-12-15T08:00:00", "daily-briefing", "cron", "qwen", 200, 100, None),
        )
        conn.execute(
            "INSERT INTO traces (run_id, triggered_at, skill, trigger_source, model, token_input, token_output, error) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            ("trace-dec-2", "2025-12-20T09:00:00", "urgent-scan", "cli", "qwen", 30, 10, None),
        )
        # January 2026 trace (should be excluded)
        conn.execute(
            "INSERT INTO traces (run_id, triggered_at, skill, trigger_source, model, token_input, token_output, error) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            ("trace-jan-1", "2026-01-05T08:00:00", "daily-briefing", "cron", "qwen", 150, 80, None),
        )
        conn.commit()

    summary = summarize_infostream_window(
        db_path,
        start_date=date(2025, 12, 1),
        end_date=date(2025, 12, 31),
    )

    assert summary["daily_success_count"] == 1
    assert summary["urgent_success_count"] == 1
    assert summary["failed_run_count"] == 0
    assert summary["token_input_total"] == 230
    assert summary["token_output_total"] == 110


def test_summarize_task_window_bounded_counts_tasks_in_range(tmp_path):
    """Counts created/completed within [start, end) and open snapshot at end_date."""
    from datetime import date
    from services.taskforge.store import (
        summarize_task_window_bounded,
        create_task,
        update_task_status,
    )

    db_path = str(tmp_path / "fact.db")

    # Created and completed within December 2025
    done = create_task(
        db_path,
        title="12月完成任务",
        now=datetime(2025, 12, 10, 9, 0, 0),
    )
    update_task_status(db_path, done["id"], status="done", now=datetime(2025, 12, 20, 18, 0, 0))

    # Created in December, still open at end of month
    create_task(
        db_path,
        title="12月未完成任务",
        priority="P1",
        due_date="2025-12-25",
        now=datetime(2025, 12, 15, 9, 0, 0),
    )

    # Created in January (should be excluded from December window)
    create_task(
        db_path,
        title="1月任务",
        now=datetime(2026, 1, 5, 9, 0, 0),
    )

    summary = summarize_task_window_bounded(
        db_path,
        start_date=date(2025, 12, 1),
        end_date=date(2025, 12, 31),
    )

    assert summary["created_count"] == 2
    assert summary["completed_count"] == 1
    assert summary["open_count"] == 1
    assert summary["high_priority_open_count"] == 1
    assert summary["overdue_count"] == 1


def test_summarize_task_window_bounded_handles_missing_table(tmp_path):
    """Returns zeroed counters when tasks table does not exist."""
    from datetime import date
    from services.taskforge.store import summarize_task_window_bounded

    db_path = str(tmp_path / "empty.db")

    summary = summarize_task_window_bounded(
        db_path,
        start_date=date(2025, 12, 1),
        end_date=date(2025, 12, 31),
    )

    assert summary["created_count"] == 0
    assert summary["completed_count"] == 0
    assert summary["open_count"] == 0
    assert summary["high_priority_open_count"] == 0
    assert summary["overdue_count"] == 0


def test_summarize_project_control_derives_health_and_lifecycle(tmp_path):
    """Derives health/lifecycle/next_action from project state via store contract."""
    from services.taskforge.store import (
        create_project,
        create_task,
        summarize_project_control,
    )

    db_path = str(tmp_path / "fact.db")
    project = create_project(db_path, name="治理主线", priority="P1")
    create_task(
        db_path,
        title="推进治理",
        project_id=project["id"],
        priority="P1",
        due_date="2026-03-01",
        now=datetime(2026, 3, 31, 9, 0, 0),
    )

    control = summarize_project_control(
        db_path,
        project_id=project["id"],
        limit=5,
        reference_now=datetime(2026, 3, 31, 11, 0, 0),
    )

    assert control["health"] == "at_risk"
    assert control["lifecycle_stage"] in {"queued", "executing", "shaping"}
    assert "推进治理" in control["next_action"]
    assert control["overdue_count"] == 1
    assert control["focus_count"] == 1


def test_summarize_project_control_handles_missing_project(tmp_path):
    """Raises KeyError when project does not exist."""
    import pytest
    from services.taskforge.store import summarize_project_control

    db_path = str(tmp_path / "empty.db")

    with pytest.raises(KeyError, match="项目不存在"):
        summarize_project_control(db_path, project_id="nonexistent", limit=5)


def test_list_project_controls_returns_batch_controls(tmp_path):
    """Returns control dict for each project in one batch call."""
    from services.taskforge.store import (
        create_project,
        create_task,
        list_project_controls,
    )

    db_path = str(tmp_path / "fact.db")
    p1 = create_project(db_path, name="项目A", priority="P1", next_action="做A")
    p2 = create_project(db_path, name="项目B", priority="P2")
    create_task(db_path, title="A任务", project_id=p1["id"], priority="P1")

    controls = list_project_controls(db_path, limit=10)

    assert len(controls) == 2
    control_map = {c["project"]["id"]: c for c in controls}
    assert control_map[p1["id"]]["control"]["health"] in {"on_track", "at_risk", "blocked", "stalled", "idle"}
    assert control_map[p1["id"]]["control"]["next_action"] == "做A"
    assert "project" in control_map[p2["id"]]
    assert "control" in control_map[p2["id"]]


def test_build_governance_snapshot_returns_scorecard_and_project_controls(tmp_path):
    from services.taskforge.store import build_governance_snapshot, create_project, create_task

    db_path = str(tmp_path / "fact.db")
    project = create_project(db_path, name="治理主线", priority="P1", next_action="推进收口")
    create_task(db_path, title="推进任务", project_id=project["id"], priority="P1")

    snapshot = build_governance_snapshot(db_path, since_days=7, project_limit=5)

    assert "scorecard" in snapshot
    assert snapshot["governance_score"] >= 0
    assert snapshot["project_controls"][0]["project"]["id"] == project["id"]


def test_build_today_plan_snapshot_returns_execution_queue_and_commitment_summary(tmp_path):
    from services.taskforge.store import build_today_plan_snapshot, create_inbox_item, create_project, create_task

    db_path = str(tmp_path / "fact.db")
    project = create_project(db_path, name="TaskForge 主线", priority="P1")
    create_inbox_item(db_path, title="先分流 inbox", priority="P1")
    create_task(db_path, title="进行中任务", project_id=project["id"], priority="P1", status="in_progress")
    create_task(db_path, title="今日收口", project_id=project["id"], priority="P1", due_date="2026-04-01")

    snapshot = build_today_plan_snapshot(
        db_path,
        limit=5,
        now=datetime(2026, 4, 1, 9, 0, 0),
    )

    assert snapshot["inbox_triage"][0]["title"] == "先分流 inbox"
    assert snapshot["execution_queue"][0]["title"] == "今日收口"
    assert snapshot["commitment_summary"]["total_count"] == 0


def test_summarize_execution_classification_classifies_by_due_date(tmp_path):
    """Classifies open tasks into must_do_today / should_progress / can_defer by due date and priority."""
    from services.taskforge.store import create_task, summarize_execution_classification

    db_path = str(tmp_path / "fact.db")
    # Overdue task -> must_do_today
    create_task(db_path, title="逾期任务", priority="P2", due_date="2026-03-01")
    # Due today -> must_do_today
    create_task(db_path, title="今日到期", priority="P2", due_date="2026-04-03")
    # P1 but not due -> should_progress (create before in_progress so it appears first in list)
    create_task(db_path, title="高优未到期", priority="P1")
    # in_progress -> should_progress
    create_task(db_path, title="进行中", priority="P3", status="in_progress")
    # Low priority, no due date -> can_defer
    create_task(db_path, title="低优可暂缓", priority="P3")

    classification = summarize_execution_classification(
        db_path,
        limit=10,
        reference_now=datetime(2026, 4, 3, 9, 0, 0),
    )

    must_do_titles = {t["title"] for t in classification["must_do_today"]}
    assert "逾期任务" in must_do_titles
    assert "今日到期" in must_do_titles
    # Both P1 and in_progress tasks land in should_progress
    should_titles = {t["title"] for t in classification["should_progress_this_week"]}
    assert "高优未到期" in should_titles
    assert "进行中" in should_titles
    assert classification["can_defer"][0]["title"] == "低优可暂缓"


def test_summarize_execution_classification_uses_reference_now(tmp_path):
    """Uses reference_now instead of datetime.now() so a future date is not treated as overdue."""
    from services.taskforge.store import summarize_execution_classification, create_task

    db_path = str(tmp_path / "fact.db")
    # Due date far in the future (not overdue relative to real now)
    create_task(db_path, title="未来到期", priority="P2", due_date="2026-06-01")

    # With a reference_now BEFORE the due date, the task is NOT must_do_today
    classification = summarize_execution_classification(
        db_path,
        limit=10,
        reference_now=datetime(2026, 3, 10, 9, 0, 0),
    )
    must_do_titles = [t["title"] for t in classification["must_do_today"]]
    assert "未来到期" not in must_do_titles

    # With a reference_now AFTER the due date, the date comparison catches it
    classification = summarize_execution_classification(
        db_path,
        limit=10,
        reference_now=datetime(2026, 7, 1, 9, 0, 0),
    )
    must_do_titles = [t["title"] for t in classification["must_do_today"]]
    assert "未来到期" in must_do_titles


def test_summarize_execution_classification_handles_empty_tasks(tmp_path):
    """Returns empty lists when no open tasks exist."""
    from services.taskforge.store import summarize_execution_classification

    db_path = str(tmp_path / "empty.db")

    classification = summarize_execution_classification(
        db_path,
        limit=5,
        reference_now=datetime(2026, 4, 3, 9, 0, 0),
    )

    assert classification["must_do_today"] == []
    assert classification["should_progress_this_week"] == []
    assert classification["can_defer"] == []
    assert classification["must_do_count"] == 0


def test_summarize_execution_classification_low_priority_not_duplicated_in_should_progress(tmp_path):
    """Pure low-priority tasks should NOT appear in both should_progress and can_defer.

    The fallback that promotes focus_tasks into should_progress must only trigger
    when there are high-priority open tasks in the system (high_priority_open_count > 0),
    matching the original consumer-side semantic in task_review.py:191.
    """
    from services.taskforge.store import summarize_execution_classification, create_task

    db_path = str(tmp_path / "fact.db")
    # Single P3 task with no due date — should land ONLY in can_defer
    create_task(db_path, title="纯低优任务", priority="P3")

    classification = summarize_execution_classification(
        db_path,
        limit=10,
        reference_now=datetime(2026, 4, 3, 9, 0, 0),
    )

    # The regression: task appears in both should_progress and can_defer
    should_titles = [t["title"] for t in classification["should_progress_this_week"]]
    defer_titles = [t["title"] for t in classification["can_defer"]]
    assert "纯低优任务" in defer_titles
    assert "纯低优任务" not in should_titles, (
        f"Low-priority task duplicated in both lanes: should_progress={should_titles}, can_defer={defer_titles}"
    )


def test_summarize_taskforge_weekly_aggregates_window_and_current_state(tmp_path):
    """Aggregates time-window counts + current-state summary + focus/done lists."""
    from datetime import timedelta

    from services.taskforge.store import (
        summarize_taskforge_weekly,
        create_task,
        update_task_status,
    )

    db_path = str(tmp_path / "fact.db")
    ref = datetime.now(UTC).replace(tzinfo=None)
    # Tasks created within the window
    create_task(
        db_path,
        title="周内新任务",
        priority="P1",
        due_date="2099-01-01",
        now=ref - timedelta(days=1),
    )
    done = create_task(db_path, title="周内完成", now=ref - timedelta(days=3))
    update_task_status(db_path, done["id"], status="done", now=ref - timedelta(days=1))
    # Task created outside the window (should not affect created_count)
    create_task(db_path, title="历史任务", now=ref - timedelta(days=30))

    weekly = summarize_taskforge_weekly(
        db_path,
        since_days=7,
        reference_now=ref,
    )

    assert weekly["created_count"] == 2
    assert weekly["completed_count"] == 1
    assert weekly["open_count"] >= 1
    assert "focus_tasks" in weekly
    assert "recent_done" in weekly


def test_summarize_taskforge_weekly_handles_empty_db(tmp_path):
    """Returns zeroed counters when no tasks exist."""
    from services.taskforge.store import summarize_taskforge_weekly

    db_path = str(tmp_path / "empty.db")

    weekly = summarize_taskforge_weekly(
        db_path,
        since_days=7,
        reference_now=datetime(2026, 4, 3, 9, 0, 0),
    )

    assert weekly["created_count"] == 0
    assert weekly["completed_count"] == 0
    assert weekly["open_count"] == 0
    assert weekly["focus_tasks"] == []
    assert weekly["recent_done"] == []
