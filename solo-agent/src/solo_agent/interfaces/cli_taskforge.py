"""CLI routing helpers for TaskForge MVP commands.

[V4.5 Freeze]
- This shell is frozen as CLI routing only.
- New TaskForge business semantics must land in services.app.* or services.taskforge.store, not here.
"""

from __future__ import annotations

import argparse
import json
from datetime import datetime
from pathlib import Path
import os

from services.app.task_capture import execute_capture, parse_capture_input
from services.app.task_autopilot_history import execute as review_autopilot_history
from services.app.task_control_actions import execute as review_task_control_actions
from services.app.task_control_history import execute as review_task_control_history
from services.app.task_control_remediation import execute as review_task_control_remediation
from services.app.task_cross_source_intake import ingest_from_governance, ingest_from_note_lines, ingest_from_task_review
from services.app.task_daily_autopilot import execute as run_daily_autopilot
from services.app.task_dashboard import execute as build_task_dashboard
from services.app.task_inbox_batch import execute as run_inbox_batch
from services.app.task_commitments import record_weekly_commitments, summarize_weekly_commitments
from services.app.task_delegation import delegate_task, execute as build_task_execution_brief
from services.app.task_execution_cycle import execute_cycle as execute_task_cycle
from services.app.task_inbox import execute as review_inbox, ingest_briefing_items
from services.app.project_review import execute as review_project_control
from services.app.task_project_feedback import execute as review_project_feedback
from services.app.task_extract import execute as extract_tasks_from_briefing
from services.app.task_governance import execute as run_task_governance
from services.app.task_memory import execute as review_task_memory
from services.app.task_project_bootstrap import execute as bootstrap_project
from services.app.task_reminders import execute as build_task_reminders
from services.app.task_review import execute as review_tasks
from services.app.task_artifacts import publish_task_review
from services.app.task_scheduler import execute as build_today_plan
from services.app.task_topic_research_intake import ingest_from_topic_research_run, preview_topic_research_inbox_items
from services.app.task_weekly_autopilot import execute as run_weekly_autopilot
from services.app.task_weekly_review import execute as generate_weekly_review, notify_weekly_review
from services.taskforge.store import (
    INBOX_STATUSES,
    PROJECT_STATUSES,
    TASK_AGENT_SKILLS,
    TASK_PRIORITIES,
    TASK_STATUSES,
    accept_inbox_item,
    add_task_dependency,
    cancel_task,
    complete_task,
    create_inbox_item,
    create_project,
    create_task,
    list_projects,
    list_task_events,
    list_tasks,
    record_task_run,
    reject_inbox_item,
    reopen_task,
    set_task_blocked_reason,
    set_task_progress_note,
    start_task,
    summarize_inbox,
    update_project,
    update_task_status,
)
from solo_agent.core.llm import LlmClient
from solo_agent.core.orchestrator import Orchestrator
from solo_agent.core.profile_loader import load_profile, render_profile_for_prompt
from solo_agent.core.skill_loader import load_skill
from solo_agent.tools.taskforge_tools import TaskForgeRuntime
from solo_agent.tracing.tracer import save_trace


TASKFORGE_ARGUMENTS = (
    ("--task-create", {"metavar": "TITLE", "help": "创建一个 TaskForge 任务"}),
    ("--task-description", {"help": "配合 --task-create 使用：任务说明"}),
    ("--task-priority", {"choices": TASK_PRIORITIES, "help": "配合任务创建/提取使用：优先级"}),
    ("--task-due", {"help": "配合 --task-create 使用：截止日期，格式 YYYY-MM-DD"}),
    ("--task-project-id", {"help": "配合 --task-create 使用：项目 ID"}),
    ("--task-source-type", {"default": "manual", "help": "配合 --task-create 使用：来源类型"}),
    ("--task-source-ref", {"help": "配合 --task-create 使用：来源引用"}),
    ("--task-recur", {"choices": ("daily", "weekly", "monthly"), "help": "配合 --task-create 使用：重复规则"}),
    ("--task-list", {"action": "store_true", "help": "列出 TaskForge 任务"}),
    ("--task-filter-status", {"choices": TASK_STATUSES, "help": "配合 --task-list 使用：按状态过滤"}),
    ("--task-filter-project", {"help": "配合 --task-list 使用：按项目 ID 过滤"}),
    ("--task-include-done", {"action": "store_true", "help": "配合 --task-list 使用：包含 done/cancelled"}),
    ("--task-overdue-only", {"action": "store_true", "help": "配合 --task-list 使用：只看逾期任务"}),
    ("--task-id", {"help": "配合 --task-set-status 使用：目标任务 ID"}),
    ("--task-set-status", {"choices": TASK_STATUSES, "help": "更新任务状态"}),
    ("--task-start", {"action": "store_true", "help": "把任务切到 in_progress"}),
    ("--task-complete", {"action": "store_true", "help": "把任务切到 done"}),
    ("--task-cancel", {"action": "store_true", "help": "把任务切到 cancelled"}),
    ("--task-reopen", {"action": "store_true", "help": "把任务重新打开为 pending"}),
    ("--task-note", {"help": "给任务写一条进展备注"}),
    ("--task-blocked-reason", {"help": "配合 --task-id 使用：设置任务阻塞原因"}),
    ("--task-clear-blocked-reason", {"action": "store_true", "help": "配合 --task-id 使用：清空任务阻塞原因"}),
    ("--task-depend-on", {"metavar": "TASK_ID", "help": "配合 --task-id 使用：添加依赖任务"}),
    ("--task-history", {"action": "store_true", "help": "查看任务的记忆时间线"}),
    ("--task-memory", {"action": "store_true", "help": "查看任务的记忆摘要"}),
    ("--task-event-limit", {"type": int, "default": 10, "help": "配合 --task-history / --task-execution-brief 使用：返回事件条数"}),
    ("--task-delegate", {"metavar": "TITLE", "help": "配合 --task-id 使用：创建一个子任务"}),
    ("--task-execution-brief", {"action": "store_true", "help": "查看任务执行简报"}),
    ("--task-cycle", {"action": "store_true", "help": "执行一次受控 task cycle"}),
    ("--task-cycle-note", {"help": "配合 --task-cycle 使用：写入本轮进展备注"}),
    ("--task-cycle-complete-ready", {"action": "store_true", "help": "配合 --task-cycle 使用：如果准备好则自动完成任务"}),
    ("--task-extract-briefing-json", {"metavar": "PATH", "help": "从简报 JSON 文件提取并创建任务"}),
    ("--task-inbox-from-briefing-json", {"metavar": "PATH", "help": "把简报候选先写入 TaskForge Inbox"}),
    ("--task-inbox-from-review", {"action": "store_true", "help": "把 task review 结论投影进 TaskForge Inbox"}),
    ("--task-inbox-from-governance", {"action": "store_true", "help": "把 governance 风险投影进 TaskForge Inbox"}),
    ("--task-inbox-from-notes", {"metavar": "PATH", "help": "把笔记行投影进 TaskForge Inbox"}),
    ("--task-inbox-preview-topic-research-run", {"metavar": "RUN_ID", "help": "预览把某次 topic research run 导入 TaskForge Inbox 的候选"}),
    ("--task-inbox-from-topic-research-run", {"metavar": "RUN_ID", "help": "把某次 topic research run 的 findings 导入 TaskForge Inbox"}),
    ("--task-inbox-create", {"metavar": "TITLE", "help": "手动创建一个 Inbox 条目"}),
    ("--task-inbox-id", {"help": "配合 Inbox 命令使用：Inbox 条目 ID"}),
    ("--task-inbox-list", {"action": "store_true", "help": "查看 TaskForge Inbox"}),
    ("--task-inbox-batch", {"action": "store_true", "help": "按 policy 批量预览或执行 Inbox triage"}),
    ("--task-inbox-batch-apply", {"action": "store_true", "help": "配合 --task-inbox-batch 使用：真正执行 accept/reject"}),
    ("--task-inbox-batch-accept-threshold", {"type": int, "default": 85, "help": "配合 --task-inbox-batch 使用：自动 accept 的 urgency 阈值"}),
    ("--task-inbox-status", {"choices": INBOX_STATUSES, "help": "配合 --task-inbox-list 使用：按状态过滤"}),
    ("--task-inbox-project-hint", {"help": "配合 Inbox 创建使用：项目提示"}),
    ("--task-inbox-accept", {"action": "store_true", "help": "接收一个 Inbox 条目并创建任务"}),
    ("--task-inbox-reject", {"action": "store_true", "help": "拒绝一个 Inbox 条目"}),
    ("--task-min-score", {"type": int, "default": 85, "help": "配合 --task-extract-briefing-json 使用：最低分数阈值"}),
    ("--task-review", {"action": "store_true", "help": "生成 TaskForge 日常复盘摘要"}),
    ("--task-review-include-done", {"action": "store_true", "help": "配合 --task-review 使用：包含最近完成任务"}),
    ("--task-review-notify", {"action": "store_true", "help": "配合 --task-review 使用：发送 Telegram 摘要"}),
    ("--task-review-write", {"action": "store_true", "help": "配合 --task-review 使用：把日报写入 human notes"}),
    ("--task-due-soon-days", {"type": int, "default": 3, "help": "配合 --task-review 使用：未来多少天内算即将到期"}),
    ("--task-reminders", {"action": "store_true", "help": "生成 reminder 和 escalation 摘要"}),
    ("--task-reminders-write", {"action": "store_true", "help": "配合 --task-reminders 使用：写入 human notes"}),
    ("--task-reminders-notify", {"action": "store_true", "help": "配合 --task-reminders 使用：发送 Telegram 摘要"}),
    ("--task-reminder-stale-days", {"type": int, "default": 5, "help": "配合 --task-reminders 使用：多少天无进展算 stale"}),
    ("--task-plan-today", {"action": "store_true", "help": "生成 Today Plan"}),
    ("--task-plan-write", {"action": "store_true", "help": "配合 --task-plan-today 使用：写入 human notes"}),
    ("--task-plan-commit", {"action": "store_true", "help": "配合 --task-plan-today 使用：把执行队列记入 daily commitment ledger"}),
    ("--task-daily-autopilot", {"action": "store_true", "help": "一口气运行 daily inbox/reminders/plan/review bundle"}),
    ("--task-daily-autopilot-notify", {"action": "store_true", "help": "配合 --task-daily-autopilot 使用：发送 Telegram 摘要"}),
    ("--task-autopilot-history", {"action": "store_true", "help": "查看 daily / weekly autopilot 运行历史"}),
    ("--task-autopilot-scope", {"choices": ("all", "daily", "weekly"), "default": "all", "help": "配合 --task-autopilot-history 使用：查看范围"}),
    ("--task-control-history", {"action": "store_true", "help": "查看 dashboard / feedback / inbox batch / autopilot 的控制面历史"}),
    ("--task-control-scope", {"choices": ("all", "autopilot", "dashboard", "project-feedback", "inbox-batch"), "default": "all", "help": "配合 --task-control-history 使用：查看控制面范围"}),
    ("--task-control-actions", {"action": "store_true", "help": "输出 TaskForge 控制面 action board"}),
    ("--task-control-remediation", {"action": "store_true", "help": "输出 TaskForge 控制面 remediation preview hooks"}),
    ("--task-weekly-commit", {"action": "store_true", "help": "记录当前 open tasks 的 weekly commitment ledger"}),
    ("--task-weekly-autopilot", {"action": "store_true", "help": "一口气运行 weekly commitments/review/governance bundle"}),
    ("--task-weekly-autopilot-notify", {"action": "store_true", "help": "配合 --task-weekly-autopilot 使用：发送 Telegram 摘要"}),
    ("--task-project-feedback", {"action": "store_true", "help": "查看或应用 project control feedback"}),
    ("--task-project-feedback-apply", {"action": "store_true", "help": "配合 --task-project-feedback 使用：把候选 next action 回写到项目 operating system"}),
    ("--task-dashboard", {"action": "store_true", "help": "生成 TaskForge 控制面 dashboard"}),
    ("--task-dashboard-write", {"action": "store_true", "help": "配合 --task-dashboard 使用：写入 human notes"}),
    ("--project-create", {"metavar": "NAME", "help": "创建一个 TaskForge 项目"}),
    ("--project-update", {"action": "store_true", "help": "更新一个 TaskForge 项目"}),
    ("--project-description", {"help": "配合 --project-create 使用：项目说明"}),
    ("--project-status", {"choices": PROJECT_STATUSES, "help": "配合项目命令使用：项目状态"}),
    ("--project-priority", {"choices": TASK_PRIORITIES, "help": "配合 --project-create 使用：项目优先级"}),
    ("--project-target-date", {"help": "配合 --project-create 使用：目标日期，格式 YYYY-MM-DD"}),
    ("--project-id", {"help": "配合 --project-review 使用：项目 ID"}),
    ("--project-owner", {"help": "配合项目命令使用：负责人"}),
    ("--project-milestone", {"help": "配合项目命令使用：当前里程碑"}),
    ("--project-weekly-goal", {"help": "配合项目命令使用：本周目标"}),
    ("--project-next-action", {"help": "配合项目命令使用：下一步动作"}),
    ("--project-blocked-reason", {"help": "配合项目命令使用：阻塞原因"}),
    ("--project-filter-status", {"choices": PROJECT_STATUSES, "help": "配合 --project-list 使用：按状态过滤"}),
    ("--project-list", {"action": "store_true", "help": "列出 TaskForge 项目"}),
    ("--project-include-archived", {"action": "store_true", "help": "配合 --project-list 使用：包含 archived"}),
    ("--project-review", {"action": "store_true", "help": "输出单个项目的任务视图"}),
    ("--project-bootstrap", {"action": "store_true", "help": "给项目生成 bootstrap milestone 与 starter tasks"}),
    ("--project-bootstrap-goal", {"help": "配合 --project-bootstrap 使用：项目 bootstrap 目标"}),
    ("--weekly-review-lite", {"action": "store_true", "help": "生成 InfoStream + TaskForge 的轻量周回顾"}),
    ("--weekly-review-notify", {"action": "store_true", "help": "配合 --weekly-review-lite 使用：发送 Telegram 摘要"}),
    ("--weekly-review-days", {"type": int, "default": 7, "help": "配合 --weekly-review-lite 使用：统计窗口天数"}),
    ("--task-audit", {"action": "store_true", "help": "输出 TaskForge 治理审计摘要"}),
    ("--task-audit-days", {"type": int, "default": 7, "help": "配合 --task-audit 使用：统计窗口天数"}),
    ("--task-audit-write", {"action": "store_true", "help": "配合 --task-audit 使用：把治理摘要写入 human notes"}),
    ("--task-capture", {"metavar": "TEXT", "help": "自然语言快速录入 task / inbox / project"}),
    ("--task-capture-kind", {"choices": ("task", "inbox", "project"), "help": "配合 --task-capture 使用：默认捕获类型"}),
    ("--task-capture-preview", {"action": "store_true", "help": "配合 --task-capture 使用：只解析不写入"}),
    ("--task-agent-skill", {"choices": TASK_AGENT_SKILLS, "help": "运行 TaskForge agent skill"}),
    ("--task-agent-input", {"help": "配合 --task-agent-skill 使用：用户输入"}),
)


def register_arguments(parser: argparse.ArgumentParser) -> None:
    """Register TaskForge flags onto the main parser."""
    for option, kwargs in TASKFORGE_ARGUMENTS:
        parser.add_argument(option, **kwargs)


def maybe_handle_command(
    args: argparse.Namespace,
    *,
    fact_db_path: str,
    telegram_config: dict | None = None,
    human_notes_path: str = "",
) -> dict | None:
    """Dispatch TaskForge commands."""
    selected_commands = [
        bool(args.task_create),
        bool(args.task_list),
        bool(args.task_set_status),
        bool(args.task_start),
        bool(args.task_complete),
        bool(args.task_cancel),
        bool(args.task_reopen),
        bool(args.task_note),
        bool(args.task_blocked_reason),
        bool(args.task_clear_blocked_reason),
        bool(args.task_depend_on),
        bool(args.task_history),
        bool(args.task_memory),
        bool(args.task_delegate),
        bool(args.task_execution_brief),
        bool(args.task_cycle),
        bool(args.task_extract_briefing_json),
        bool(args.task_inbox_from_briefing_json),
        bool(args.task_inbox_from_review),
        bool(args.task_inbox_from_governance),
        bool(args.task_inbox_from_notes),
        bool(args.task_inbox_preview_topic_research_run),
        bool(args.task_inbox_from_topic_research_run),
        bool(args.task_inbox_create),
        bool(args.task_inbox_list),
        bool(args.task_inbox_batch),
        bool(args.task_inbox_accept),
        bool(args.task_inbox_reject),
        bool(args.task_review),
        bool(args.task_reminders),
        bool(args.task_plan_today),
        bool(args.task_daily_autopilot),
        bool(args.task_autopilot_history),
        bool(args.task_control_history),
        bool(args.task_control_actions),
        bool(args.task_control_remediation),
        bool(args.task_weekly_commit),
        bool(args.task_weekly_autopilot),
        bool(args.task_project_feedback),
        bool(args.task_dashboard),
        bool(args.project_create),
        bool(args.project_update),
        bool(args.project_list),
        bool(args.project_review),
        bool(args.project_bootstrap),
        bool(args.weekly_review_lite),
        bool(args.task_audit),
        bool(args.task_capture),
        bool(args.task_agent_skill),
    ]
    if sum(selected_commands) > 1:
        raise SystemExit("TaskForge 命令一次只能执行一种：task/project 单命令")

    if args.task_create:
        return {
            "status": "created",
            "task": create_task(
                fact_db_path,
                title=args.task_create,
                description=args.task_description or "",
                priority=args.task_priority or "P2",
                due_date=args.task_due,
                project_id=args.task_project_id or "",
                source_type=args.task_source_type,
                source_ref=args.task_source_ref or "",
                recurrence_rule=args.task_recur or "",
            ),
        }

    if args.task_list:
        return {
            "status": "ok",
            "tasks": list_tasks(
                fact_db_path,
                status=args.task_filter_status,
                limit=args.limit,
                include_done=args.task_include_done,
                overdue_only=args.task_overdue_only,
                project_id=args.task_filter_project,
            ),
        }

    if args.task_set_status:
        return {
            "status": "updated",
            "task": update_task_status(
                fact_db_path,
                _require_arg(args.task_id, flag="--task-id", command="--task-set-status"),
                status=args.task_set_status,
            ),
        }

    if args.task_start:
        return {"status": "updated", "task": start_task(fact_db_path, _require_arg(args.task_id, flag="--task-id", command="--task-start"))}

    if args.task_complete:
        return {
            "status": "updated",
            "task": complete_task(fact_db_path, _require_arg(args.task_id, flag="--task-id", command="--task-complete")),
        }

    if args.task_cancel:
        return {"status": "updated", "task": cancel_task(fact_db_path, _require_arg(args.task_id, flag="--task-id", command="--task-cancel"))}

    if args.task_reopen:
        return {"status": "updated", "task": reopen_task(fact_db_path, _require_arg(args.task_id, flag="--task-id", command="--task-reopen"))}

    if args.task_note:
        return {
            "status": "updated",
            "task": set_task_progress_note(
                fact_db_path,
                _require_arg(args.task_id, flag="--task-id", command="--task-note"),
                note=args.task_note,
            ),
        }

    if args.task_blocked_reason or args.task_clear_blocked_reason:
        return {
            "status": "updated",
            "task": set_task_blocked_reason(
                fact_db_path,
                _require_arg(args.task_id, flag="--task-id", command="--task-blocked-reason"),
                blocked_reason="" if args.task_clear_blocked_reason else str(args.task_blocked_reason or ""),
            ),
        }

    if args.task_depend_on:
        return {
            "status": "updated",
            "dependency": add_task_dependency(
                fact_db_path,
                _require_arg(args.task_id, flag="--task-id", command="--task-depend-on"),
                args.task_depend_on,
            ),
        }

    if args.task_history:
        return {
            "status": "ok",
            "task_id": _require_arg(args.task_id, flag="--task-id", command="--task-history"),
            "events": list_task_events(
                fact_db_path,
                _require_arg(args.task_id, flag="--task-id", command="--task-history"),
                limit=args.task_event_limit,
            ),
        }

    if args.task_memory:
        return {
            "status": "ok",
            "task_memory": review_task_memory(
                fact_db_path,
                task_id=_require_arg(args.task_id, flag="--task-id", command="--task-memory"),
                limit=args.task_event_limit,
            ),
        }

    if args.task_delegate:
        return {
            "status": "created",
            "delegation": delegate_task(
                fact_db_path,
                task_id=_require_arg(args.task_id, flag="--task-id", command="--task-delegate"),
                title=args.task_delegate,
                description=args.task_description or "",
                priority=args.task_priority or "",
                due_date=args.task_due or "",
            ),
        }

    if args.task_execution_brief:
        return {
            "status": "ok",
            "execution_brief": build_task_execution_brief(
                fact_db_path,
                task_id=_require_arg(args.task_id, flag="--task-id", command="--task-execution-brief"),
                event_limit=args.task_event_limit,
            ),
        }

    if args.task_cycle:
        return {
            "status": "ok",
            "task_cycle": execute_task_cycle(
                fact_db_path,
                task_id=_require_arg(args.task_id, flag="--task-id", command="--task-cycle"),
                note=args.task_cycle_note or "",
                complete_when_ready=args.task_cycle_complete_ready,
            ),
        }

    if args.task_extract_briefing_json:
        briefing_items = _load_briefing_items(args.task_extract_briefing_json)
        tasks = extract_tasks_from_briefing(
            fact_db_path,
            briefing_items,
            min_score=args.task_min_score,
            max_tasks=args.limit,
            default_priority=args.task_priority or "P2",
        )
        return {
            "status": "created",
            "created_count": len(tasks),
            "tasks": tasks,
        }

    if args.task_inbox_from_briefing_json:
        briefing_items = _load_briefing_items(args.task_inbox_from_briefing_json)
        items = ingest_briefing_items(
            fact_db_path,
            briefing_items,
            min_score=args.task_min_score,
            max_items=args.limit,
            default_priority=args.task_priority or "P2",
        )
        return {"status": "created", "created_count": len(items), "items": items}

    if args.task_inbox_from_review:
        items = ingest_from_task_review(
            fact_db_path,
            limit=args.limit,
        )
        return {"status": "created", "created_count": len(items), "items": items}

    if args.task_inbox_from_governance:
        items = ingest_from_governance(
            fact_db_path,
            limit=args.limit,
        )
        return {"status": "created", "created_count": len(items), "items": items}

    if args.task_inbox_from_notes:
        items = ingest_from_note_lines(
            fact_db_path,
            args.task_inbox_from_notes,
            default_priority=args.task_priority or "P2",
            limit=args.limit,
        )
        return {"status": "created", "created_count": len(items), "items": items}

    if args.task_inbox_preview_topic_research_run:
        return {
            "status": "ok",
            "topic_research_inbox_preview": preview_topic_research_inbox_items(
                fact_db_path,
                run_id=args.task_inbox_preview_topic_research_run,
                min_score=args.task_min_score,
                limit=args.limit,
            ),
        }

    if args.task_inbox_from_topic_research_run:
        result = ingest_from_topic_research_run(
            fact_db_path,
            run_id=args.task_inbox_from_topic_research_run,
            min_score=args.task_min_score,
            limit=args.limit,
        )
        return {
            "status": "created",
            "created_count": result["summary"]["created_count"],
            "topic_research_inbox_intake": result,
            "items": result["items"],
        }

    if args.task_inbox_create:
        return {
            "status": "created",
            "inbox_item": create_inbox_item(
                fact_db_path,
                title=args.task_inbox_create,
                description=args.task_description or "",
                priority=args.task_priority or "P2",
                source_type=args.task_source_type,
                source_ref=args.task_source_ref or "",
                project_hint=args.task_inbox_project_hint or "",
            ),
        }

    if args.task_inbox_list:
        inbox_items = list_inbox_items(
            fact_db_path,
            status=args.task_inbox_status,
            limit=args.limit,
        )
        return {
            "status": "ok",
            "summary": summarize_inbox(fact_db_path),
            "items": inbox_items,
            "message": review_inbox(fact_db_path, limit=args.limit)["message"],
        }

    if args.task_inbox_batch:
        return {
            "status": "ok",
            "inbox_batch": run_inbox_batch(
                fact_db_path,
                limit=args.limit,
                accept_threshold=args.task_inbox_batch_accept_threshold,
                apply_changes=args.task_inbox_batch_apply,
            ),
        }

    if args.task_inbox_accept:
        return {
            "status": "updated",
            "inbox_acceptance": accept_inbox_item(
                fact_db_path,
                _require_arg(args.task_inbox_id, flag="--task-inbox-id", command="--task-inbox-accept"),
                project_id=args.task_project_id or "",
                due_date=args.task_due,
            ),
        }

    if args.task_inbox_reject:
        return {
            "status": "updated",
            "inbox_item": reject_inbox_item(
                fact_db_path,
                _require_arg(args.task_inbox_id, flag="--task-inbox-id", command="--task-inbox-reject"),
            ),
        }

    if args.task_review:
        review = review_tasks(
            fact_db_path,
            limit=args.limit,
            include_done=args.task_review_include_done,
            due_soon_days=args.task_due_soon_days,
        )
        result = {"status": "ok", "review": review}
        if args.task_review_notify:
            from services.app.task_review import render_task_review as _render_task_review
            rendered_review = _render_task_review(
                summary=review["summary"],
                focus_tasks=review["focus_tasks"],
                overdue_tasks=review["overdue_tasks"],
                recent_done=review.get("recent_done", []),
                daily_loop=review["daily_loop"],
                project_focus=review["project_focus"],
                inbox_summary=review["inbox_summary"],
                inbox_items=review.get("inbox_items", []),
            )
            notification = publish_task_review(
                bot_token=str((telegram_config or {}).get("bot_token", "") or ""),
                chat_id=str((telegram_config or {}).get("chat_id", "") or ""),
                review={"message": rendered_review},
            )
            result["notification"] = notification
        if args.task_review_write:
            from services.app.task_artifacts import write_review_artifact
            from datetime import datetime as _dt
            stem = _dt.now().astimezone().strftime("%Y%m%d")
            # Render the message for artifact writing
            from services.app.task_review import render_task_review as _render
            rendered = _render(
                summary=review["summary"],
                focus_tasks=review["focus_tasks"],
                overdue_tasks=review["overdue_tasks"],
                recent_done=review.get("recent_done", []),
                daily_loop=review["daily_loop"],
                project_focus=review["project_focus"],
                inbox_summary=review["inbox_summary"],
                inbox_items=review.get("inbox_items", []),
            )
            output_path = write_review_artifact(
                human_notes_path=human_notes_path or "~/.solo-infra/human/notes",
                stem=stem,
                content=rendered + "\n",
            )
            result["output_path"] = str(output_path)
        return result

    if args.task_reminders:
        reminders = build_task_reminders(
            fact_db_path,
            due_soon_days=args.task_due_soon_days,
            stale_days=args.task_reminder_stale_days,
            limit=args.limit,
            human_notes_path=human_notes_path or "~/.solo-infra/human/notes",
            write_artifact=args.task_reminders_write,
        )
        result = {
            "status": "ok",
            "task_reminders": reminders,
        }
        if args.task_reminders_notify:
            result["notification"] = publish_task_review(
                bot_token=str((telegram_config or {}).get("bot_token", "") or ""),
                chat_id=str((telegram_config or {}).get("chat_id", "") or ""),
                review={"message": reminders["message"]},
            )
        return result

    if args.task_plan_today:
        return {
            "status": "ok",
            "today_plan": build_today_plan(
                fact_db_path,
                limit=args.limit,
                human_notes_path=human_notes_path or "~/.solo-infra/human/notes",
                write_artifact=args.task_plan_write,
                record_commitments=args.task_plan_commit,
                source_run_id=_build_task_run_id("today-plan") if args.task_plan_commit else "",
            ),
        }

    if args.task_daily_autopilot:
        bundle = run_daily_autopilot(
            fact_db_path,
            limit=args.limit,
            due_soon_days=args.task_due_soon_days,
            stale_days=args.task_reminder_stale_days,
            human_notes_path=human_notes_path or "~/.solo-infra/human/notes",
            write_artifact=True,
        )
        result = {"status": "ok", "daily_autopilot": bundle}
        if args.task_daily_autopilot_notify:
            result["notification"] = publish_task_review(
                bot_token=str((telegram_config or {}).get("bot_token", "") or ""),
                chat_id=str((telegram_config or {}).get("chat_id", "") or ""),
                review={"message": bundle["message"]},
            )
            # 完成反馈推送
            feedback = bundle.get("completion_feedback")
            if feedback and feedback.get("this_week_completed"):
                from services.app.task_daily_autopilot import notify_completion_feedback
                try:
                    notify_completion_feedback(
                        feedback=feedback,
                        bot_token=str((telegram_config or {}).get("bot_token", "") or ""),
                        chat_id=str((telegram_config or {}).get("chat_id", "") or ""),
                    )
                except Exception:
                    pass  # 反馈推送失败不影响主流程
        return result

    if args.task_autopilot_history:
        return {
            "status": "ok",
            "autopilot_history": review_autopilot_history(
                fact_db_path,
                scope=args.task_autopilot_scope,
                limit=args.limit,
            ),
        }

    if args.task_control_history:
        return {
            "status": "ok",
            "task_control_history": review_task_control_history(
                fact_db_path,
                scope=args.task_control_scope,
                limit=args.limit,
            ),
        }

    if args.task_control_actions:
        return {
            "status": "ok",
            "task_control_actions": review_task_control_actions(
                fact_db_path,
                limit=args.limit,
                since_days=args.task_audit_days,
            ),
        }

    if args.task_control_remediation:
        return {
            "status": "ok",
            "task_control_remediation": review_task_control_remediation(
                fact_db_path,
                limit=args.limit,
                since_days=args.task_audit_days,
            ),
        }

    if args.task_weekly_commit:
        focus_tasks = list_tasks(fact_db_path, limit=args.limit, include_done=False)
        record = record_weekly_commitments(
            fact_db_path,
            task_ids=[item["id"] for item in focus_tasks],
            source_run_id=_build_task_run_id("weekly-commit"),
        )
        return {
            "status": "ok",
            "weekly_commitment_record": record,
            "weekly_commitment_summary": summarize_weekly_commitments(fact_db_path),
        }

    if args.task_weekly_autopilot:
        bundle = run_weekly_autopilot(
            fact_db_path,
            limit=args.limit,
            since_days=args.weekly_review_days,
            human_notes_path=human_notes_path or "~/.solo-infra/human/notes",
            write_artifact=True,
        )
        result = {"status": "ok", "weekly_autopilot": bundle}
        if args.task_weekly_autopilot_notify:
            result["notification"] = publish_task_review(
                bot_token=str((telegram_config or {}).get("bot_token", "") or ""),
                chat_id=str((telegram_config or {}).get("chat_id", "") or ""),
                review={"message": bundle["message"]},
            )
        return result

    if args.task_project_feedback:
        return {
            "status": "ok",
            "project_feedback": review_project_feedback(
                fact_db_path,
                since_days=args.task_audit_days,
                limit=args.limit,
                apply_updates=args.task_project_feedback_apply,
            ),
        }

    if args.task_dashboard:
        dashboard = build_task_dashboard(
            fact_db_path,
            limit=args.limit,
            since_days=args.task_audit_days,
        )
        result = {
            "status": "ok",
            "task_dashboard": dashboard,
        }
        if args.task_dashboard_write:
            from services.app.task_artifacts import (
                record_dashboard_run,
                render_task_dashboard,
                write_dashboard_artifact,
            )
            from services.app.task_publish import load_taskforge_artifact_index

            generated_at = str(dashboard.get("generated_at", "") or "")
            generated_time = datetime.fromisoformat(generated_at) if generated_at else datetime.now().astimezone().replace(microsecond=0)
            rendered = render_task_dashboard(
                generated_at=dashboard["generated_at"],
                inbox=dashboard["inbox"],
                reminders=dashboard["reminders"],
                today_plan=dashboard["today_plan"],
                governance=dashboard["governance"],
                autopilot_history=dashboard["autopilot_history"],
                control_history=dashboard["control_history"],
                control_actions=dashboard["control_actions"],
                control_remediation=dashboard["control_remediation"],
                project_feedback=dashboard["project_feedback"],
                inbox_batch_preview=dashboard["inbox_batch_preview"],
                drift_alerts=dashboard["drift_alerts"],
                artifact_index=load_taskforge_artifact_index(
                    human_notes_path=human_notes_path or "~/.solo-infra/human/notes"
                ),
            )
            output_path = write_dashboard_artifact(
                human_notes_path=human_notes_path or "~/.solo-infra/human/notes",
                stem=generated_time.strftime("%Y%m%d"),
                content=rendered + "\n",
            )
            dashboard["message"] = rendered
            dashboard["output_path"] = str(output_path)
            dashboard["run_record"] = record_dashboard_run(
                fact_db_path,
                run_id=f"{generated_time.strftime('%Y%m%d-%H%M%S')}-task-dashboard",
                governance_score=int(dashboard.get("governance", {}).get("governance_score", 0) or 0),
                queue_count=len(list(dashboard.get("today_plan", {}).get("execution_queue", []) or [])),
                blocked_count=len(list(dashboard.get("today_plan", {}).get("blocked_tasks", []) or [])),
                alert_count=len(list(dashboard.get("drift_alerts", []) or [])),
                feedback_count=len(list(dashboard.get("project_feedback", {}).get("items", []) or [])),
                batch_accept_count=int(dashboard.get("inbox_batch_preview", {}).get("summary", {}).get("accepted_count", 0) or 0),
                action_count=int(dashboard.get("control_actions", {}).get("summary", {}).get("total_count", 0) or 0),
                remediation_count=int(dashboard.get("control_remediation", {}).get("summary", {}).get("total_count", 0) or 0),
                output_path=str(output_path),
                project_item_ids=[
                    item["project"]["id"]
                    for item in list(dashboard.get("governance", {}).get("project_controls", []) or [])
                    if item.get("project", {}).get("id")
                ],
                now=generated_time,
            )
        return result

    if args.project_create:
        return {
            "status": "created",
            "project": create_project(
                fact_db_path,
                name=args.project_create,
                description=args.project_description or "",
                status=args.project_status or "active",
                priority=args.project_priority or "P2",
                target_date=args.project_target_date,
                owner=args.project_owner or "",
                milestone=args.project_milestone or "",
                weekly_goal=args.project_weekly_goal or "",
                next_action=args.project_next_action or "",
                blocked_reason=args.project_blocked_reason or "",
            ),
        }

    if args.project_update:
        return {
            "status": "updated",
            "project": update_project(
                fact_db_path,
                _require_arg(args.project_id, flag="--project-id", command="--project-update"),
                description=args.project_description,
                status=args.project_status,
                priority=args.project_priority,
                target_date=args.project_target_date,
                owner=args.project_owner,
                milestone=args.project_milestone,
                weekly_goal=args.project_weekly_goal,
                next_action=args.project_next_action,
                blocked_reason=args.project_blocked_reason,
            ),
        }

    if args.project_list:
        return {
            "status": "ok",
            "projects": list_projects(
                fact_db_path,
                status=args.project_filter_status,
                limit=args.limit,
                include_archived=args.project_include_archived,
            ),
        }

    if args.project_review:
        return {
            "status": "ok",
            "project_review": review_project_control(
                fact_db_path,
                project_id=_require_arg(args.project_id or args.task_project_id, flag="--project-id", command="--project-review"),
                limit=args.limit,
            ),
        }

    if args.project_bootstrap:
        return {
            "status": "ok",
            "project_bootstrap": bootstrap_project(
                fact_db_path,
                project_id=_require_arg(args.project_id, flag="--project-id", command="--project-bootstrap"),
                goal=args.project_bootstrap_goal or "",
            ),
        }

    if args.weekly_review_lite:
        review = generate_weekly_review(
            fact_db_path,
            human_notes_path=human_notes_path or "~/.solo-infra/human/notes",
            since_days=args.weekly_review_days,
        )
        result = {
            "status": "ok",
            "weekly_review": review,
        }
        if args.weekly_review_notify:
            result["notification"] = notify_weekly_review(
                bot_token=str((telegram_config or {}).get("bot_token", "") or ""),
                chat_id=str((telegram_config or {}).get("chat_id", "") or ""),
                review=review,
            )
        return result

    if args.task_audit:
        run_id = _build_task_run_id("task-audit")
        governance = run_task_governance(
            fact_db_path,
            since_days=args.task_audit_days,
            run_id=run_id,
            human_notes_path=human_notes_path or "~/.solo-infra/human/notes",
            write_artifact=args.task_audit_write,
        )
        return {
            "status": "ok",
            "task_audit": governance,
        }

    if args.task_capture:
        if args.task_capture_preview:
            return {
                "status": "ok",
                "task_capture": parse_capture_input(
                    args.task_capture,
                    default_kind=args.task_capture_kind or "task",
                ),
            }
        return {
            "status": "created",
            "task_capture": execute_capture(
                fact_db_path,
                text=args.task_capture,
                default_kind=args.task_capture_kind or "task",
            ),
        }

    if args.task_agent_skill:
        return _run_task_agent_skill(
            fact_db_path=fact_db_path,
            config=_default_agent_runtime_config(human_notes_path=human_notes_path),
            skill_name=args.task_agent_skill,
            user_input=args.task_agent_input or args.prompt or "",
        )

    return None


def _build_task_run_id(kind: str) -> str:
    timestamp = datetime.now().astimezone().strftime("%Y%m%d-%H%M%S")
    return f"{timestamp}-{kind}"


def _require_arg(value: str | None, *, flag: str, command: str) -> str:
    if not value:
        raise SystemExit(f"{command} 必须与 {flag} 一起使用")
    return value


def _run_task_agent_skill(
    *,
    fact_db_path: str,
    config: dict,
    skill_name: str,
    user_input: str,
) -> dict:
    llm_config = dict(config.get("llm", {}) or {})
    if not llm_config.get("api_key"):
        raise ValueError("QWEN_API_KEY 未设置，无法运行 TaskForge agent skill")
    run_id = _build_task_run_id(skill_name)
    try:
        skill = load_skill(skill_name, config["paths"]["skills"])
        profile = load_profile(skill.get("profiles_required", ["interests"])[0], config["paths"]["profiles"])
        runtime = TaskForgeRuntime(config=config, run_id=run_id, fact_db_path=fact_db_path)
        registry = runtime.build_registry()
        client = LlmClient(
            api_key=llm_config["api_key"],
            base_url=llm_config["base_url"],
            model=llm_config["model"],
            max_tokens=llm_config.get("max_tokens"),
            temperature=llm_config.get("temperature", 0.3),
        )
        orchestrator = Orchestrator(
            llm_client=client,
            tool_registry=registry,
            skill=skill,
            profile_text=render_profile_for_prompt(profile),
            run_id=run_id,
            max_rounds=int(skill.get("max_rounds") or config.get("agent", {}).get("max_rounds", 8)),
            token_budget=config.get("agent", {}).get("token_budget"),
        )
        result = orchestrator.run(_build_task_agent_user_input(skill_name=skill_name, user_input=user_input))
    except Exception as exc:
        record_task_run(
            fact_db_path,
            run_id=run_id,
            run_type="agent_skill",
            trigger_source="cli",
            skill_name=skill_name,
            status="failed",
            summary={"error": str(exc)},
        )
        raise
    guardrail = _validate_task_agent_guardrails(skill_name=skill_name, result=result)
    recovery = _build_task_agent_recovery(skill_name=skill_name, guardrail=guardrail)
    result["guardrail"] = guardrail
    result["recovery"] = recovery

    record_task_run(
        fact_db_path,
        run_id=run_id,
        run_type="agent_skill",
        trigger_source="cli",
        skill_name=skill_name,
        status="success",
        summary={
            "final_text": result.get("final_text", ""),
            "tool_call_count": len(result.get("tool_calls", [])),
            "guardrail_status": guardrail["status"],
            "guardrail_violation_count": len(guardrail["violations"]),
            "recovery_status": recovery["status"],
        },
    )
    save_trace(
        fact_db_path,
        {
            "run_id": run_id,
            "triggered_at": datetime.now().astimezone().isoformat(),
            "skill": skill_name,
            "trigger_source": "cli_taskforge",
            "model": llm_config["model"],
            "tool_calls_json": json.dumps(result.get("tool_calls", []), ensure_ascii=False),
            "token_input": result.get("token_input"),
            "token_output": result.get("token_output"),
            "duration_ms": 0,
            "result_summary": result.get("final_text", ""),
            "error": None,
        },
    )
    return {
        "status": "ok",
        "run_id": run_id,
        "agent_result": result,
        "guardrail": guardrail,
        "recovery": recovery,
    }


def _build_task_agent_user_input(*, skill_name: str, user_input: str) -> str:
    if skill_name != "task-execute":
        return user_input
    return (
        "TaskForge task-execute guardrails:\n"
        "1. 写操作前，必须先读取 execution brief。\n"
        "2. 第一条写操作前，至少再读取 memory 或 cycle plan 其中之一。\n"
        "3. 如果任务存在 blocker 或 dependency，先解释阻塞，不要硬推执行。\n"
        "4. 整个 run 内最多创建 3 个子任务。\n"
        "5. 如果无法推进，应停止写操作并给出结论。\n\n"
        f"用户输入:\n{user_input}"
    )


def _validate_task_agent_guardrails(*, skill_name: str, result: dict) -> dict:
    if skill_name != "task-execute":
        return {"status": "not_applicable", "violations": []}
    tool_calls = list(result.get("tool_calls", []) or [])
    write_tools = {
        "create_task_item",
        "start_task_item",
        "complete_task_item",
        "cancel_task_item",
        "reopen_task_item",
        "note_task_item",
        "block_task_item",
        "add_task_dependency_item",
        "create_project_item",
        "update_project_item",
        "create_inbox_item",
        "accept_inbox_item",
        "reject_inbox_item",
        "execute_task_cycle_item",
        "delegate_task_item",
        "record_weekly_commitments_item",
        "bootstrap_project_item",
        "capture_taskforge_input_item",
        "apply_project_feedback_item",
        "apply_inbox_batch_item",
    }
    read_before_write = {"build_task_execution_brief_item"}
    memory_or_cycle = {"review_task_memory_item", "get_task_history_item", "plan_task_cycle_item"}
    violations: list[str] = []
    first_write_index = next((idx for idx, item in enumerate(tool_calls) if item.get("tool") in write_tools and not item.get("error")), None)
    if first_write_index is not None:
        prior_tools = {str(item.get("tool", "") or "") for item in tool_calls[:first_write_index] if not item.get("error")}
        if not read_before_write.issubset(prior_tools):
            violations.append("first_write_missing_execution_brief")
        if not prior_tools.intersection(memory_or_cycle):
            violations.append("first_write_missing_memory_or_cycle_plan")
    delegate_count = sum(1 for item in tool_calls if item.get("tool") == "delegate_task_item" and not item.get("error"))
    if delegate_count > 3:
        violations.append("delegation_count_exceeded")
    if any(str(item.get("error", "") or "") == "每轮最多只能调用 1 次 Write Tool" for item in tool_calls):
        violations.append("multiple_write_tools_same_round")
    return {
        "status": "ok" if not violations else "warning",
        "violations": violations,
    }


def _build_task_agent_recovery(*, skill_name: str, guardrail: dict) -> dict:
    if skill_name != "task-execute":
        return {"status": "not_applicable", "next_steps": [], "suggested_prompt": ""}
    violations = list(guardrail.get("violations", []) or [])
    if not violations:
        return {"status": "not_needed", "next_steps": [], "suggested_prompt": ""}
    step_map = {
        "first_write_missing_execution_brief": "先调用 build_task_execution_brief_item，确认 blocker、依赖和最近上下文。",
        "first_write_missing_memory_or_cycle_plan": "在第一次写操作前补读 review_task_memory_item、get_task_history_item 或 plan_task_cycle_item 其中之一。",
        "delegation_count_exceeded": "把委派子任务压缩到 3 个以内，优先收口主任务而不是继续拆分。",
        "multiple_write_tools_same_round": "把执行改成多轮小步推进，每轮只保留 1 次 Write Tool。",
    }
    next_steps = [step_map[item] for item in violations if item in step_map]
    if not next_steps:
        next_steps.append("停止继续写操作，先回到 execution brief / memory / cycle plan 重新建立执行面。")
    return {
        "status": "retryable",
        "next_steps": next_steps,
        "suggested_prompt": "请先读取 execution brief 与 memory/cycle plan，再只做一轮单写操作推进。",
    }


def _default_agent_runtime_config(*, human_notes_path: str) -> dict:
    project_root = Path(__file__).resolve().parents[4]
    return {
        "llm": {
            "api_key": os.getenv("QWEN_API_KEY", ""),
            "base_url": os.getenv("QWEN_BASE_URL", "https://coding.dashscope.aliyuncs.com/v1"),
            "model": os.getenv("QWEN_MODEL", "qwen3.5-plus"),
            "max_tokens": None,
            "temperature": 0.3,
        },
        "paths": {
            "skills": str(project_root / "skills"),
            "profiles": str(project_root / "profiles"),
        },
        "state": {"human_notes": human_notes_path or "~/.solo-infra/human/notes"},
        "agent": {"max_rounds": 8, "token_budget": 120000},
    }


def _load_briefing_items(path_text: str) -> list[dict]:
    payload = json.loads(Path(path_text).expanduser().read_text(encoding="utf-8"))
    if isinstance(payload, list):
        return payload
    if isinstance(payload, dict):
        for key in ("items", "articles", "scored_articles"):
            value = payload.get(key)
            if isinstance(value, list):
                return value
    raise ValueError("简报 JSON 必须是数组，或包含 items/articles/scored_articles 数组字段")


def list_inbox_items(
    db_path: str,
    *,
    status: str | None = None,
    limit: int = 20,
) -> list[dict]:
    """Wrapper kept local to avoid widening import lists above the fold."""
    from services.taskforge.store import list_inbox_items as _list_inbox_items

    return _list_inbox_items(db_path, status=status, limit=limit)
