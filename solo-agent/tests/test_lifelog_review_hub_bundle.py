from __future__ import annotations

from datetime import datetime

from services.lifelog.habits import check_in_habit, create_habit
from services.lifelog.skill_log import create_skill_entry
from services.lifelog.time_allocation import record_time_block
from services.taskforge.store import create_task, init_task_tables
from solo_agent.control_plane.lifelog_review_hub_bundle import build_lifelog_review_hub_bundle
from solo_agent.tracing.tracer import init_trace_db, save_trace


def test_build_lifelog_review_hub_bundle_returns_read_only_review_hub(tmp_path):
    fact_db_path = str(tmp_path / "fact.db")
    human_notes_path = str(tmp_path / "human" / "notes")
    current = datetime.now().replace(microsecond=0)

    init_trace_db(fact_db_path)
    init_task_tables(fact_db_path)
    save_trace(
        fact_db_path,
        {
            "run_id": "run-lifelog-review-bundle",
            "triggered_at": current.isoformat(),
            "skill": "daily-briefing",
            "trigger_source": "cli",
            "model": "qwen-test",
            "tool_calls_json": "[]",
            "token_input": 120,
            "token_output": 44,
            "duration_ms": 900,
            "result_summary": "ok",
            "error": None,
        },
    )
    create_task(
        fact_db_path,
        title="推进 Wave 7",
        priority="P1",
        due_date=current.date().isoformat(),
        now=current,
    )
    habit = create_habit(
        fact_db_path,
        name="每日复盘",
        now=current,
    )
    check_in_habit(
        fact_db_path,
        habit_id=habit["id"],
        checkin_date=current.date().isoformat(),
        now=current,
    )
    create_skill_entry(
        fact_db_path,
        topic="Wave 7",
        activity_type="learning",
        note="补齐模块 frontdoor",
        project="solo-infra",
        recorded_at=current,
        now=current,
    )
    record_time_block(
        fact_db_path,
        category="focus",
        label="实现 Wave 7",
        duration_minutes=90,
        recorded_at=current,
        now=current,
    )

    bundle = build_lifelog_review_hub_bundle(
        runtime_config={
            "state": {
                "fact_db": fact_db_path,
                "human_notes": human_notes_path,
            }
        }
    )

    assert bundle["status"] == "ok"
    assert bundle["surface"] == "lifelog_review_hub"
    assert bundle["write_mode"] == "read_only"
    assert bundle["summary"]["weekly_available"] is True
    assert bundle["summary"]["skill_entry_count"] == 1
    assert bundle["summary"]["time_block_count"] == 1
    assert bundle["recommended_next_steps"][0]["tool_name"] == "lifelog_review_hub_bundle"
