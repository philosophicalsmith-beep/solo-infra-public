"""TaskForge runtime tool tests."""

import json

from solo_agent.tools.taskforge_tools import TaskForgeRuntime


def test_taskforge_runtime_can_create_and_review_entities(tmp_path):
    runtime = TaskForgeRuntime(
        config={"state": {"human_notes": str(tmp_path / "human" / "notes")}},
        run_id="run-taskforge-tools",
        fact_db_path=str(tmp_path / "fact.db"),
    )
    registry = runtime.build_registry()

    project = json.loads(registry.call("create_project_item", name="TaskForge 主线", priority="P1"))
    task = json.loads(
        registry.call(
            "create_task_item",
            title="推进项目复盘",
            priority="P1",
            project_id=project["id"],
        )
    )
    started = json.loads(registry.call("start_task_item", task_id=task["id"]))
    noted = json.loads(registry.call("note_task_item", task_id=task["id"], note="已开始执行"))
    review = json.loads(registry.call("review_project_item", project_id=project["id"], limit=5))
    weekly = json.loads(registry.call("weekly_review_item"))

    assert started["status"] == "in_progress"
    assert noted["progress_note"] == "已开始执行"
    assert review["project"]["id"] == project["id"]
    assert weekly["output_path"].endswith(".md")


def test_taskforge_runtime_review_task_items_returns_daily_loop(tmp_path):
    runtime = TaskForgeRuntime(
        config={"state": {"human_notes": str(tmp_path / "human" / "notes")}},
        run_id="run-taskforge-review",
        fact_db_path=str(tmp_path / "fact.db"),
    )
    registry = runtime.build_registry()
    json.loads(registry.call("create_task_item", title="高优先级任务", priority="P1"))

    review = json.loads(registry.call("review_task_items", limit=5))

    assert "daily_loop" in review
    assert "message" in review


def test_taskforge_runtime_can_manage_inbox_history_and_delegation(tmp_path):
    runtime = TaskForgeRuntime(
        config={"state": {"human_notes": str(tmp_path / "human" / "notes")}},
        run_id="run-taskforge-runtime-2",
        fact_db_path=str(tmp_path / "fact.db"),
    )
    registry = runtime.build_registry()

    inbox_item = json.loads(registry.call("create_inbox_item", title="先 triage 这条", priority="P1"))
    accepted = json.loads(registry.call("accept_inbox_item", inbox_id=inbox_item["id"]))
    history = json.loads(registry.call("get_task_history_item", task_id=accepted["task"]["id"], limit=10))
    delegated = json.loads(
        registry.call("delegate_task_item", task_id=accepted["task"]["id"], title="拆出的子任务")
    )
    brief = json.loads(registry.call("build_task_execution_brief_item", task_id=accepted["task"]["id"]))
    plan = json.loads(registry.call("plan_today_item", limit=5))

    assert accepted["inbox_item"]["status"] == "accepted"
    assert history[0]["event_type"] in {"inbox_accepted", "task_created"}
    assert delegated["subtask"]["parent_task_id"] == accepted["task"]["id"]
    assert brief["task"]["id"] == accepted["task"]["id"]
    assert "message" in plan


def test_taskforge_runtime_can_review_memory_and_execute_cycle(tmp_path):
    runtime = TaskForgeRuntime(
        config={"state": {"human_notes": str(tmp_path / "human" / "notes")}},
        run_id="run-taskforge-runtime-4",
        fact_db_path=str(tmp_path / "fact.db"),
    )
    registry = runtime.build_registry()

    task = json.loads(registry.call("create_task_item", title="推进 cycle 任务"))
    memory = json.loads(registry.call("review_task_memory_item", task_id=task["id"], limit=10))
    cycle_plan = json.loads(registry.call("plan_task_cycle_item", task_id=task["id"]))
    cycle = json.loads(
        registry.call(
            "execute_task_cycle_item",
            task_id=task["id"],
            note="已经进入第一轮执行",
            complete_when_ready=False,
        )
    )

    assert memory["task"]["id"] == task["id"]
    assert cycle_plan["recommended_action"] == "start"
    assert cycle["task"]["status"] == "in_progress"
    assert "started" in cycle["actions"]
    assert "noted" in cycle["actions"]


def test_taskforge_runtime_can_update_project_operating_system(tmp_path):
    runtime = TaskForgeRuntime(
        config={"state": {"human_notes": str(tmp_path / "human" / "notes")}},
        run_id="run-taskforge-runtime-3",
        fact_db_path=str(tmp_path / "fact.db"),
    )
    registry = runtime.build_registry()

    project = json.loads(registry.call("create_project_item", name="TaskForge OS"))
    updated = json.loads(
        registry.call(
            "update_project_item",
            project_id=project["id"],
            next_action="先处理 scheduler",
            blocked_reason="等待校验",
        )
    )

    assert updated["next_action"] == "先处理 scheduler"
    assert updated["blocked_reason"] == "等待校验"


def test_taskforge_runtime_can_run_reminders_capture_and_bootstrap(tmp_path):
    runtime = TaskForgeRuntime(
        config={"state": {"human_notes": str(tmp_path / "human" / "notes")}},
        run_id="run-taskforge-runtime-5",
        fact_db_path=str(tmp_path / "fact.db"),
    )
    registry = runtime.build_registry()

    project = json.loads(registry.call("capture_taskforge_input_item", text="项目：TaskForge 新项目", default_kind="project"))["project"]
    json.loads(registry.call("create_task_item", title="推进 reminder", priority="P1"))
    reminders = json.loads(registry.call("review_task_reminders_item", limit=10))
    bootstrap = json.loads(registry.call("bootstrap_project_item", project_id=project["id"], goal="先跑通第一条链路"))

    assert "message" in reminders
    assert bootstrap["project"]["id"] == project["id"]


def test_taskforge_runtime_can_record_weekly_commitments(tmp_path):
    runtime = TaskForgeRuntime(
        config={"state": {"human_notes": str(tmp_path / "human" / "notes")}},
        run_id="run-taskforge-runtime-6",
        fact_db_path=str(tmp_path / "fact.db"),
    )
    registry = runtime.build_registry()

    task = json.loads(registry.call("create_task_item", title="周承诺任务", priority="P1"))
    payload = json.loads(registry.call("record_weekly_commitments_item", task_ids_json=json.dumps([task["id"]], ensure_ascii=False)))

    assert payload["record"]["task_count"] == 1
    assert payload["summary"]["total_count"] == 1


def test_taskforge_runtime_can_run_autopilot_and_cross_source_intake(tmp_path):
    note_path = tmp_path / "notes.txt"
    note_path.write_text("推进 autopilot\n", encoding="utf-8")
    runtime = TaskForgeRuntime(
        config={"state": {"human_notes": str(tmp_path / "human" / "notes")}},
        run_id="run-taskforge-runtime-7",
        fact_db_path=str(tmp_path / "fact.db"),
    )
    registry = runtime.build_registry()

    json.loads(registry.call("create_task_item", title="逾期任务", priority="P1", due_date="2026-03-30"))
    daily = json.loads(registry.call("daily_autopilot_item", limit=5))
    weekly = json.loads(registry.call("weekly_autopilot_item", limit=5, since_days=7))
    notes = json.loads(registry.call("ingest_notes_to_inbox_item", note_path=str(note_path), default_priority="P2", limit=5))
    history = json.loads(registry.call("review_autopilot_history_item", scope="all", limit=10))
    control_history = json.loads(registry.call("review_task_control_history_item", scope="all", limit=10))
    control_actions = json.loads(registry.call("review_task_control_actions_item", limit=5, since_days=7))
    control_remediation = json.loads(registry.call("review_task_control_remediation_item", limit=5, since_days=7))
    feedback = json.loads(registry.call("review_project_feedback_item", limit=5, since_days=7))
    inbox_batch_preview = json.loads(registry.call("preview_inbox_batch_item", limit=10, accept_threshold=85))
    inbox_batch_apply = json.loads(registry.call("apply_inbox_batch_item", limit=10, accept_threshold=85))
    dashboard = json.loads(registry.call("review_task_dashboard_item", limit=5, since_days=7))

    assert "today_plan" in daily
    assert "governance" in weekly
    assert len(notes) == 1
    assert history["summary"]["run_count"] >= 2
    assert "summary" in control_history
    assert "summary" in control_actions
    assert "summary" in control_remediation
    assert "items" in feedback
    assert "summary" in inbox_batch_preview
    assert inbox_batch_apply["run_record"]["run_type"] == "inbox_batch_apply"
    assert "autopilot_history" in dashboard
