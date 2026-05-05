"""TaskForge CLI integration tests."""

from pathlib import Path
import json

import solo_agent.interfaces.cli as cli
import solo_agent.interfaces.cli_taskforge as cli_taskforge
from services.app.topic_research.storage import persist_research_bundle
from solo_agent.tracing.tracer import init_trace_db


def _config(tmp_path):
    return {
        "state": {"fact_db": str(tmp_path / "fact.db")},
        "llm": {"model": "qwen-test", "api_key": "key", "base_url": "http://llm.local"},
        "paths": {"legacy_runtime": "/tmp/legacy", "skills": "/tmp", "profiles": "/tmp"},
        "agent": {"max_rounds": 10},
        "prefilter": {"fetch_limit": 1000, "skip_already_pushed": True, "max_articles": 50, "dedup_title_threshold": 0.8},
        "daily_commit": {
            "max_publish_events": 10,
            "max_readback_articles": 15,
            "max_archive_exports": 10,
            "parent_archive_staging_dir": str(tmp_path / "parent-staging"),
            "parent_archive_receipts_dir": str(tmp_path / "parent-staging" / "receipts"),
        },
        "freshrss": {"url": "", "user": "", "api_password": ""},
        "telegram": {"bot_token": "", "chat_id": ""},
    }


def test_cli_can_create_and_list_tasks(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(cli, "load_runtime_config", lambda: _config(tmp_path))
    monkeypatch.setattr(cli, "init_trace_db", lambda db_path: None)
    monkeypatch.setattr(cli.sys, "argv", ["solo-agent", "--task-create", "调研 TaskForge MVP", "--task-priority", "P1"])

    cli.main()

    created_payload = json.loads(capsys.readouterr().out)
    assert created_payload["status"] == "created"
    created_task_id = created_payload["task"]["id"]

    monkeypatch.setattr(cli.sys, "argv", ["solo-agent", "--task-list", "--task-include-done"])
    cli.main()

    listed_payload = json.loads(capsys.readouterr().out)
    assert listed_payload["status"] == "ok"
    assert listed_payload["tasks"][0]["id"] == created_task_id


def test_cli_can_update_task_status(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(cli, "load_runtime_config", lambda: _config(tmp_path))
    monkeypatch.setattr(cli, "init_trace_db", lambda db_path: None)
    monkeypatch.setattr(cli.sys, "argv", ["solo-agent", "--task-create", "收口 TaskForge"])

    cli.main()
    created_payload = json.loads(capsys.readouterr().out)

    monkeypatch.setattr(
        cli.sys,
        "argv",
        ["solo-agent", "--task-id", created_payload["task"]["id"], "--task-set-status", "done"],
    )
    cli.main()

    updated_payload = json.loads(capsys.readouterr().out)
    assert updated_payload["status"] == "updated"
    assert updated_payload["task"]["status"] == "done"
    assert updated_payload["task"]["completed_at"] != ""


def test_cli_can_extract_tasks_from_briefing_json(monkeypatch, tmp_path, capsys):
    briefing_path = Path(tmp_path / "briefing.json")
    briefing_path.write_text(
        json.dumps(
            [
                {
                    "event_id": "event-1",
                    "event_title": "OpenAI 发布 Agents SDK",
                    "summary": "可能影响现有编排设计。",
                    "score": 91,
                    "ai_category": "technology",
                }
            ],
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(cli, "load_runtime_config", lambda: _config(tmp_path))
    monkeypatch.setattr(cli, "init_trace_db", lambda db_path: None)
    monkeypatch.setattr(
        cli.sys,
        "argv",
        ["solo-agent", "--task-extract-briefing-json", str(briefing_path), "--limit", "3"],
    )

    cli.main()

    payload = json.loads(capsys.readouterr().out)
    assert payload["status"] == "created"
    assert payload["created_count"] == 1
    assert payload["tasks"][0]["title"] == "调研：OpenAI 发布 Agents SDK"


def test_cli_can_generate_task_review_and_notify(monkeypatch, tmp_path, capsys):
    notified = {}
    monkeypatch.setattr(cli, "load_runtime_config", lambda: _config(tmp_path) | {"telegram": {"bot_token": "bot", "chat_id": "chat"}})
    monkeypatch.setattr(cli, "init_trace_db", lambda db_path: None)
    monkeypatch.setattr(
        "solo_agent.interfaces.cli_taskforge.publish_task_review",
        lambda *, bot_token, chat_id, review: notified.update(
            {"bot_token": bot_token, "chat_id": chat_id, "message": review["message"]}
        ) or {"notified": True, "message": review["message"]},
    )
    monkeypatch.setattr(cli.sys, "argv", ["solo-agent", "--task-create", "推进 TaskForge review", "--task-priority", "P1"])
    cli.main()
    capsys.readouterr()

    monkeypatch.setattr(
        cli.sys,
        "argv",
        ["solo-agent", "--task-review", "--task-review-notify", "--task-review-include-done"],
    )
    cli.main()

    payload = json.loads(capsys.readouterr().out)
    assert payload["status"] == "ok"
    assert payload["notification"]["notified"] is True
    assert notified["bot_token"] == "bot"
    assert "TaskForge 日报" in notified["message"]


def test_cli_can_create_list_and_review_projects(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(cli, "load_runtime_config", lambda: _config(tmp_path))
    monkeypatch.setattr(cli, "init_trace_db", lambda db_path: None)

    monkeypatch.setattr(
        cli.sys,
        "argv",
        ["solo-agent", "--project-create", "TaskForge 主线", "--project-description", "推进执行闭环"],
    )
    cli.main()
    created_project = json.loads(capsys.readouterr().out)["project"]

    monkeypatch.setattr(
        cli.sys,
        "argv",
        ["solo-agent", "--task-create", "接入晨报自动建任务", "--task-project-id", created_project["id"]],
    )
    cli.main()
    capsys.readouterr()

    monkeypatch.setattr(cli.sys, "argv", ["solo-agent", "--project-list"])
    cli.main()
    projects_payload = json.loads(capsys.readouterr().out)
    assert projects_payload["projects"][0]["id"] == created_project["id"]

    monkeypatch.setattr(
        cli.sys,
        "argv",
        ["solo-agent", "--project-review", "--project-id", created_project["id"]],
    )
    cli.main()
    review_payload = json.loads(capsys.readouterr().out)
    assert review_payload["project_review"]["project"]["id"] == created_project["id"]
    assert review_payload["project_review"]["focus_tasks"][0]["title"] == "接入晨报自动建任务"


def test_cli_can_generate_weekly_review(monkeypatch, tmp_path, capsys):
    init_trace_db(str(tmp_path / "fact.db"))
    monkeypatch.setattr(
        cli,
        "load_runtime_config",
        lambda: _config(tmp_path)
        | {
            "state": {
                "fact_db": str(tmp_path / "fact.db"),
                "human_notes": str(tmp_path / "human" / "notes"),
            }
        },
    )

    monkeypatch.setattr(cli.sys, "argv", ["solo-agent", "--task-create", "推进 weekly review"])
    cli.main()
    capsys.readouterr()

    monkeypatch.setattr(cli.sys, "argv", ["solo-agent", "--weekly-review-lite"])
    cli.main()

    payload = json.loads(capsys.readouterr().out)
    assert payload["status"] == "ok"
    assert payload["weekly_review"]["output_path"].endswith(".md")
    assert "## TaskForge" in payload["weekly_review"]["markdown"]


def test_cli_can_start_note_complete_and_reopen_task(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(cli, "load_runtime_config", lambda: _config(tmp_path))
    monkeypatch.setattr(cli, "init_trace_db", lambda db_path: None)
    monkeypatch.setattr(cli.sys, "argv", ["solo-agent", "--task-create", "串行推进 phase"])

    cli.main()
    task = json.loads(capsys.readouterr().out)["task"]

    monkeypatch.setattr(cli.sys, "argv", ["solo-agent", "--task-id", task["id"], "--task-start"])
    cli.main()
    started = json.loads(capsys.readouterr().out)

    monkeypatch.setattr(cli.sys, "argv", ["solo-agent", "--task-id", task["id"], "--task-note", "已完成一半"])
    cli.main()
    noted = json.loads(capsys.readouterr().out)

    monkeypatch.setattr(cli.sys, "argv", ["solo-agent", "--task-id", task["id"], "--task-complete"])
    cli.main()
    completed = json.loads(capsys.readouterr().out)

    monkeypatch.setattr(cli.sys, "argv", ["solo-agent", "--task-id", task["id"], "--task-reopen"])
    cli.main()
    reopened = json.loads(capsys.readouterr().out)

    assert started["task"]["status"] == "in_progress"
    assert noted["task"]["progress_note"] == "已完成一半"
    assert completed["task"]["status"] == "done"
    assert reopened["task"]["status"] == "pending"


def test_cli_can_run_task_audit(monkeypatch, tmp_path, capsys):
    init_trace_db(str(tmp_path / "fact.db"))
    monkeypatch.setattr(cli, "load_runtime_config", lambda: _config(tmp_path))
    monkeypatch.setattr(cli.sys, "argv", ["solo-agent", "--task-create", "治理任务"])
    cli.main()
    capsys.readouterr()

    monkeypatch.setattr(cli.sys, "argv", ["solo-agent", "--task-audit", "--task-audit-days", "14"])
    cli.main()

    payload = json.loads(capsys.readouterr().out)
    assert payload["status"] == "ok"
    assert "message" in payload["task_audit"]


def test_cli_can_dispatch_task_agent_skill(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(cli, "load_runtime_config", lambda: _config(tmp_path))
    monkeypatch.setattr(cli, "init_trace_db", lambda db_path: None)
    monkeypatch.setattr(
        "solo_agent.interfaces.cli_taskforge._run_task_agent_skill",
        lambda **kwargs: {"status": "ok", "run_id": "run-skill", "agent_result": {"final_text": "done"}},
    )
    monkeypatch.setattr(
        cli.sys,
        "argv",
        ["solo-agent", "--task-agent-skill", "task-review", "--task-agent-input", "今天我该推进什么"],
    )

    cli.main()

    payload = json.loads(capsys.readouterr().out)
    assert payload["status"] == "ok"
    assert payload["run_id"] == "run-skill"


def test_cli_can_manage_inbox_and_today_plan(monkeypatch, tmp_path, capsys):
    briefing_path = Path(tmp_path / "briefing.json")
    briefing_path.write_text(
        json.dumps(
            [
                {
                    "event_id": "event-inbox-1",
                    "event_title": "需要先进入 inbox 的事件",
                    "summary": "先 triage 再接收。",
                    "score": 95,
                    "ai_category": "technology",
                }
            ],
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(
        cli,
        "load_runtime_config",
        lambda: _config(tmp_path)
        | {"state": {"fact_db": str(tmp_path / "fact.db"), "human_notes": str(tmp_path / "human" / "notes")}},
    )
    monkeypatch.setattr(cli, "init_trace_db", lambda db_path: None)

    monkeypatch.setattr(
        cli.sys,
        "argv",
        ["solo-agent", "--task-inbox-from-briefing-json", str(briefing_path)],
    )
    cli.main()
    created = json.loads(capsys.readouterr().out)
    inbox_id = created["items"][0]["id"]

    monkeypatch.setattr(cli.sys, "argv", ["solo-agent", "--task-inbox-list"])
    cli.main()
    listed = json.loads(capsys.readouterr().out)

    monkeypatch.setattr(cli.sys, "argv", ["solo-agent", "--task-inbox-accept", "--task-inbox-id", inbox_id])
    cli.main()
    accepted = json.loads(capsys.readouterr().out)

    monkeypatch.setattr(cli.sys, "argv", ["solo-agent", "--task-plan-today", "--task-plan-write"])
    cli.main()
    plan = json.loads(capsys.readouterr().out)

    assert listed["summary"]["new_count"] == 1
    assert accepted["inbox_acceptance"]["inbox_item"]["status"] == "accepted"
    assert plan["today_plan"]["output_path"].endswith(".md")


def test_cli_can_show_history_delegate_and_execution_brief(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(cli, "load_runtime_config", lambda: _config(tmp_path))
    monkeypatch.setattr(cli, "init_trace_db", lambda db_path: None)
    monkeypatch.setattr(cli.sys, "argv", ["solo-agent", "--task-create", "推进主任务", "--task-priority", "P1"])
    cli.main()
    task = json.loads(capsys.readouterr().out)["task"]

    monkeypatch.setattr(cli.sys, "argv", ["solo-agent", "--task-id", task["id"], "--task-note", "先补基础能力"])
    cli.main()
    capsys.readouterr()

    monkeypatch.setattr(
        cli.sys,
        "argv",
        ["solo-agent", "--task-id", task["id"], "--task-delegate", "补 delegation 子任务"],
    )
    cli.main()
    delegated = json.loads(capsys.readouterr().out)

    monkeypatch.setattr(cli.sys, "argv", ["solo-agent", "--task-id", task["id"], "--task-history"])
    cli.main()
    history = json.loads(capsys.readouterr().out)

    monkeypatch.setattr(cli.sys, "argv", ["solo-agent", "--task-id", task["id"], "--task-execution-brief"])
    cli.main()
    brief = json.loads(capsys.readouterr().out)

    assert delegated["delegation"]["subtask"]["parent_task_id"] == task["id"]
    assert len(history["events"]) >= 2
    assert brief["execution_brief"]["task"]["id"] == task["id"]


def test_cli_can_review_task_memory_and_run_cycle(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(cli, "load_runtime_config", lambda: _config(tmp_path))
    monkeypatch.setattr(cli, "init_trace_db", lambda db_path: None)
    monkeypatch.setattr(cli.sys, "argv", ["solo-agent", "--task-create", "推进 cycle", "--task-priority", "P1"])
    cli.main()
    task = json.loads(capsys.readouterr().out)["task"]

    monkeypatch.setattr(cli.sys, "argv", ["solo-agent", "--task-id", task["id"], "--task-memory"])
    cli.main()
    memory = json.loads(capsys.readouterr().out)

    monkeypatch.setattr(
        cli.sys,
        "argv",
        ["solo-agent", "--task-id", task["id"], "--task-cycle", "--task-cycle-note", "补完第一轮推进"],
    )
    cli.main()
    cycle = json.loads(capsys.readouterr().out)

    assert memory["task_memory"]["task"]["id"] == task["id"]
    assert cycle["task_cycle"]["task"]["status"] == "in_progress"
    assert "started" in cycle["task_cycle"]["actions"]
    assert "noted" in cycle["task_cycle"]["actions"]


def test_cli_can_update_project_operating_system(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(cli, "load_runtime_config", lambda: _config(tmp_path))
    monkeypatch.setattr(cli, "init_trace_db", lambda db_path: None)
    monkeypatch.setattr(cli.sys, "argv", ["solo-agent", "--project-create", "TaskForge OS"])
    cli.main()
    project = json.loads(capsys.readouterr().out)["project"]

    monkeypatch.setattr(
        cli.sys,
        "argv",
        [
            "solo-agent",
            "--project-update",
            "--project-id",
            project["id"],
            "--project-owner",
            "yxc5820",
            "--project-next-action",
            "先处理 inbox",
            "--project-blocked-reason",
            "等待上游输入",
        ],
    )
    cli.main()

    updated = json.loads(capsys.readouterr().out)
    assert updated["project"]["owner"] == "yxc5820"
    assert updated["project"]["blocked_reason"] == "等待上游输入"


def test_cli_can_manage_blockers_and_generate_reminders(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(cli, "load_runtime_config", lambda: _config(tmp_path))
    monkeypatch.setattr(cli, "init_trace_db", lambda db_path: None)

    monkeypatch.setattr(cli.sys, "argv", ["solo-agent", "--task-create", "前置任务", "--task-priority", "P1"])
    cli.main()
    prerequisite = json.loads(capsys.readouterr().out)["task"]

    monkeypatch.setattr(cli.sys, "argv", ["solo-agent", "--task-create", "主任务", "--task-priority", "P1"])
    cli.main()
    task = json.loads(capsys.readouterr().out)["task"]

    monkeypatch.setattr(
        cli.sys,
        "argv",
        ["solo-agent", "--task-id", task["id"], "--task-depend-on", prerequisite["id"]],
    )
    cli.main()
    dependency = json.loads(capsys.readouterr().out)

    monkeypatch.setattr(
        cli.sys,
        "argv",
        ["solo-agent", "--task-id", task["id"], "--task-blocked-reason", "等待外部输入"],
    )
    cli.main()
    blocked = json.loads(capsys.readouterr().out)

    monkeypatch.setattr(cli.sys, "argv", ["solo-agent", "--task-reminders"])
    cli.main()
    reminders = json.loads(capsys.readouterr().out)

    assert dependency["dependency"]["depends_on_task"]["id"] == prerequisite["id"]
    assert blocked["task"]["blocked_reason"] == "等待外部输入"
    assert reminders["task_reminders"]["reminders"][0]["reminder_type"] == "blocked"


def test_cli_can_record_plan_commitments_and_bootstrap_project(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(cli, "load_runtime_config", lambda: _config(tmp_path))
    monkeypatch.setattr(cli, "init_trace_db", lambda db_path: None)

    monkeypatch.setattr(cli.sys, "argv", ["solo-agent", "--project-create", "TaskForge 自动驾驶"])
    cli.main()
    project = json.loads(capsys.readouterr().out)["project"]

    monkeypatch.setattr(
        cli.sys,
        "argv",
        ["solo-agent", "--task-create", "推进自动驾驶主链", "--task-project-id", project["id"], "--task-priority", "P1"],
    )
    cli.main()
    capsys.readouterr()

    monkeypatch.setattr(
        cli.sys,
        "argv",
        ["solo-agent", "--task-plan-today", "--task-plan-commit"],
    )
    cli.main()
    plan = json.loads(capsys.readouterr().out)

    monkeypatch.setattr(
        cli.sys,
        "argv",
        ["solo-agent", "--project-bootstrap", "--project-id", project["id"], "--project-bootstrap-goal", "收口第一条自动推进链"],
    )
    cli.main()
    bootstrap = json.loads(capsys.readouterr().out)

    assert plan["today_plan"]["commitment_record"]["task_count"] >= 1
    assert bootstrap["project_bootstrap"]["tasks"]


def test_cli_can_preview_and_execute_task_capture(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(cli, "load_runtime_config", lambda: _config(tmp_path))
    monkeypatch.setattr(cli, "init_trace_db", lambda db_path: None)

    monkeypatch.setattr(
        cli.sys,
        "argv",
        ["solo-agent", "--task-capture", "任务：P1 明天 @TaskForge 推进 reminder engine", "--task-capture-preview"],
    )
    cli.main()
    preview = json.loads(capsys.readouterr().out)

    monkeypatch.setattr(
        cli.sys,
        "argv",
        ["solo-agent", "--task-capture", "项目：TaskForge Capture 项目"],
    )
    cli.main()
    created = json.loads(capsys.readouterr().out)

    assert preview["task_capture"]["priority"] == "P1"
    assert created["task_capture"]["project"]["name"] == "TaskForge Capture 项目"


def test_cli_can_create_recurring_task_and_record_weekly_commitments(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(cli, "load_runtime_config", lambda: _config(tmp_path))
    monkeypatch.setattr(cli, "init_trace_db", lambda db_path: None)

    monkeypatch.setattr(
        cli.sys,
        "argv",
        ["solo-agent", "--task-create", "每周巡检", "--task-recur", "weekly", "--task-due", "2026-04-01"],
    )
    cli.main()
    recurring = json.loads(capsys.readouterr().out)["task"]

    monkeypatch.setattr(cli.sys, "argv", ["solo-agent", "--task-id", recurring["id"], "--task-complete"])
    cli.main()
    capsys.readouterr()

    monkeypatch.setattr(cli.sys, "argv", ["solo-agent", "--task-weekly-commit"])
    cli.main()
    weekly = json.loads(capsys.readouterr().out)

    monkeypatch.setattr(cli.sys, "argv", ["solo-agent", "--task-list", "--task-include-done"])
    cli.main()
    listed = json.loads(capsys.readouterr().out)

    assert weekly["weekly_commitment_record"]["task_count"] >= 1
    assert len(listed["tasks"]) >= 2


def test_cli_can_run_daily_and_weekly_autopilot(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(
        cli,
        "load_runtime_config",
        lambda: _config(tmp_path)
        | {"state": {"fact_db": str(tmp_path / "fact.db"), "human_notes": str(tmp_path / "human" / "notes")}},
    )
    monkeypatch.setattr(cli, "init_trace_db", lambda db_path: None)

    monkeypatch.setattr(cli.sys, "argv", ["solo-agent", "--task-create", "自动驾驶任务", "--task-priority", "P1"])
    cli.main()
    capsys.readouterr()

    monkeypatch.setattr(cli.sys, "argv", ["solo-agent", "--task-daily-autopilot"])
    cli.main()
    daily = json.loads(capsys.readouterr().out)

    monkeypatch.setattr(cli.sys, "argv", ["solo-agent", "--task-weekly-autopilot"])
    cli.main()
    weekly = json.loads(capsys.readouterr().out)

    assert daily["daily_autopilot"]["today_plan"]["commitment_record"]["task_count"] >= 1
    assert daily["daily_autopilot"]["run_record"]["run_type"] == "daily_autopilot"
    assert weekly["weekly_autopilot"]["weekly_commitment_record"]["task_count"] >= 1
    assert weekly["weekly_autopilot"]["run_record"]["run_type"] == "weekly_autopilot"


def test_cli_can_ingest_cross_source_items_into_inbox(monkeypatch, tmp_path, capsys):
    note_path = Path(tmp_path / "notes.txt")
    note_path.write_text("推进 autopilot\n补 governance\n", encoding="utf-8")
    monkeypatch.setattr(cli, "load_runtime_config", lambda: _config(tmp_path))
    monkeypatch.setattr(cli, "init_trace_db", lambda db_path: None)

    monkeypatch.setattr(cli.sys, "argv", ["solo-agent", "--task-create", "逾期任务", "--task-due", "2026-03-30", "--task-priority", "P1"])
    cli.main()
    capsys.readouterr()

    monkeypatch.setattr(cli.sys, "argv", ["solo-agent", "--task-inbox-from-review"])
    cli.main()
    review_items = json.loads(capsys.readouterr().out)

    monkeypatch.setattr(cli.sys, "argv", ["solo-agent", "--task-inbox-from-notes", str(note_path)])
    cli.main()
    note_items = json.loads(capsys.readouterr().out)

    assert review_items["created_count"] >= 1
    assert note_items["created_count"] == 2


def test_cli_task_agent_guardrails_detect_missing_reads():
    guardrail = cli_taskforge._validate_task_agent_guardrails(
        skill_name="task-execute",
        result={
            "tool_calls": [
                {"tool": "start_task_item", "error": None},
                {"tool": "delegate_task_item", "error": None},
            ]
        },
    )

    assert guardrail["status"] == "warning"
    assert "first_write_missing_execution_brief" in guardrail["violations"]


def test_cli_task_agent_recovery_suggests_next_steps():
    recovery = cli_taskforge._build_task_agent_recovery(
        skill_name="task-execute",
        guardrail={"status": "warning", "violations": ["first_write_missing_execution_brief", "multiple_write_tools_same_round"]},
    )

    assert recovery["status"] == "retryable"
    assert len(recovery["next_steps"]) == 2
    assert "execution brief" in recovery["suggested_prompt"]


def test_cli_can_review_autopilot_history_project_feedback_and_dashboard(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(
        cli,
        "load_runtime_config",
        lambda: _config(tmp_path)
        | {"state": {"fact_db": str(tmp_path / "fact.db"), "human_notes": str(tmp_path / "human" / "notes")}},
    )
    monkeypatch.setattr(cli, "init_trace_db", lambda db_path: None)

    monkeypatch.setattr(cli.sys, "argv", ["solo-agent", "--project-create", "TaskForge 控制面"])
    cli.main()
    project = json.loads(capsys.readouterr().out)["project"]

    monkeypatch.setattr(
        cli.sys,
        "argv",
        ["solo-agent", "--task-create", "控制面任务", "--task-project-id", project["id"], "--task-priority", "P1"],
    )
    cli.main()
    capsys.readouterr()

    monkeypatch.setattr(cli.sys, "argv", ["solo-agent", "--task-daily-autopilot"])
    cli.main()
    capsys.readouterr()

    monkeypatch.setattr(cli.sys, "argv", ["solo-agent", "--task-autopilot-history"])
    cli.main()
    history = json.loads(capsys.readouterr().out)

    monkeypatch.setattr(cli.sys, "argv", ["solo-agent", "--task-control-history"])
    cli.main()
    control_history = json.loads(capsys.readouterr().out)

    monkeypatch.setattr(cli.sys, "argv", ["solo-agent", "--task-control-actions"])
    cli.main()
    control_actions = json.loads(capsys.readouterr().out)

    monkeypatch.setattr(cli.sys, "argv", ["solo-agent", "--task-control-remediation"])
    cli.main()
    control_remediation = json.loads(capsys.readouterr().out)

    monkeypatch.setattr(cli.sys, "argv", ["solo-agent", "--task-project-feedback"])
    cli.main()
    feedback = json.loads(capsys.readouterr().out)

    monkeypatch.setattr(cli.sys, "argv", ["solo-agent", "--task-inbox-batch"])
    cli.main()
    inbox_batch = json.loads(capsys.readouterr().out)

    monkeypatch.setattr(cli.sys, "argv", ["solo-agent", "--task-dashboard", "--task-dashboard-write"])
    cli.main()
    dashboard = json.loads(capsys.readouterr().out)

    assert history["autopilot_history"]["summary"]["run_count"] >= 1
    assert "summary" in control_history["task_control_history"]
    assert "summary" in control_actions["task_control_actions"]
    assert "summary" in control_remediation["task_control_remediation"]
    assert "items" in feedback["project_feedback"]
    assert "summary" in inbox_batch["inbox_batch"]
    assert dashboard["task_dashboard"]["output_path"].endswith(".md")


def test_cli_can_preview_and_ingest_topic_research_findings_into_inbox(monkeypatch, tmp_path, capsys):
    db_path = str(tmp_path / "fact.db")
    persist_research_bundle(
        db_path,
        {
            "run_id": "research-run-cli",
            "parent_run_id": "",
            "topic": "AI infra",
            "locale": "en",
            "run_type": "manual_topic_research",
            "watchlist_set": "",
            "window_days": 30,
            "depth": "standard",
            "delivery_mode": "kb_only",
            "status": "ok",
            "summary": {},
            "report_json": {},
            "report_markdown": "# Topic Research Report",
            "findings": [
                {
                    "finding_id": "finding-cli-1",
                    "run_id": "research-run-cli",
                    "topic": "AI infra",
                    "locale": "en",
                    "platform": "reddit",
                    "title": "AI infra demand stays strong",
                    "summary": "GPU infra and agent frameworks keep accelerating.",
                    "url": "https://example.com/research-cli",
                    "score": 91,
                    "source": "LocalLLaMA",
                    "relevance": "high",
                    "rank_index": 1,
                }
            ],
            "kb_candidates": [],
        },
    )
    monkeypatch.setattr(cli, "load_runtime_config", lambda: _config(tmp_path) | {"state": {"fact_db": db_path}})
    monkeypatch.setattr(cli, "init_trace_db", lambda db_path: None)

    monkeypatch.setattr(
        cli.sys,
        "argv",
        ["solo-agent", "--task-inbox-preview-topic-research-run", "research-run-cli", "--task-min-score", "80"],
    )
    cli.main()
    preview_payload = json.loads(capsys.readouterr().out)

    monkeypatch.setattr(
        cli.sys,
        "argv",
        ["solo-agent", "--task-inbox-from-topic-research-run", "research-run-cli", "--task-min-score", "80"],
    )
    cli.main()
    intake_payload = json.loads(capsys.readouterr().out)

    assert preview_payload["status"] == "ok"
    assert preview_payload["topic_research_inbox_preview"]["summary"]["selected_count"] == 1
    assert intake_payload["status"] == "created"
    assert intake_payload["created_count"] == 1
    assert intake_payload["items"][0]["source_type"] == "topic_research"
