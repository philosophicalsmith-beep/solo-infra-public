"""Agent-facing TaskForge tool runtime."""

from __future__ import annotations

import json
from dataclasses import dataclass

from services.app.task_autopilot_history import execute as review_autopilot_history
from services.app.task_capture import execute_capture as capture_taskforge_input
from services.app.task_control_actions import execute as review_task_control_actions
from services.app.task_control_history import execute as review_task_control_history
from services.app.task_control_remediation import execute as review_task_control_remediation
from services.app.task_cross_source_intake import ingest_from_governance, ingest_from_note_lines, ingest_from_task_review
from services.app.task_daily_autopilot import execute as run_daily_autopilot
from services.app.task_dashboard import execute as build_task_dashboard
from services.app.task_inbox_batch import execute as run_inbox_batch
from services.app.task_commitments import record_weekly_commitments, summarize_weekly_commitments
from services.app.task_delegation import delegate_task, execute as build_task_execution_brief
from services.app.task_execution_cycle import execute_cycle as execute_task_cycle, plan_cycle as plan_task_cycle
from services.app.task_inbox import execute as review_inbox
from services.app.task_memory import execute as review_task_memory
from services.app.project_review import execute as review_project_control
from services.app.task_project_feedback import execute as review_project_feedback
from services.app.task_project_bootstrap import execute as bootstrap_project
from services.app.task_reminders import execute as review_task_reminders
from services.app.task_review import execute as review_tasks
from services.app.task_scheduler import execute as build_today_plan
from services.app.task_weekly_autopilot import execute as run_weekly_autopilot
from services.app.task_weekly_review import execute as generate_weekly_review
from services.taskforge.store import (
    accept_inbox_item,
    add_task_dependency,
    cancel_task,
    complete_task,
    create_inbox_item,
    create_project,
    create_task,
    get_task,
    list_inbox_items,
    list_task_events,
    list_projects,
    list_tasks,
    reject_inbox_item,
    reopen_task,
    set_task_blocked_reason,
    set_task_progress_note,
    snooze_task,
    start_task,
    update_project,
    update_task_estimated_minutes,
    update_task_tags,
)
from solo_agent.tools.registry import ToolRegistry


@dataclass
class TaskForgeRuntime:
    config: dict
    run_id: str
    fact_db_path: str

    def build_registry(self) -> ToolRegistry:
        registry = ToolRegistry()

        @registry.register(description="创建一个 TaskForge 任务", kind="write")
        def create_task_item(
            title: str,
            description: str = "",
            priority: str = "P2",
            due_date: str = "",
            project_id: str = "",
            recurrence_rule: str = "",
            tags: str = "",
            estimated_minutes: int = 0,
        ) -> str:
            task = create_task(
                self.fact_db_path,
                title=title,
                description=description,
                priority=priority,
                due_date=due_date or None,
                project_id=project_id,
                source_type="taskforge_agent",
                source_ref=self.run_id,
                recurrence_rule=recurrence_rule,
                tags=tags,
                estimated_minutes=estimated_minutes,
            )
            return json.dumps(task, ensure_ascii=False)

        @registry.register(description="查看任务列表", kind="read")
        def list_task_items(limit: int = 10, status: str = "", project_id: str = "", keyword: str = "", tag: str = "") -> str:
            tasks = list_tasks(
                self.fact_db_path,
                limit=limit,
                status=status or None,
                project_id=project_id or None,
                include_done=not bool(status),
                keyword=keyword or None,
                tag=tag or None,
            )
            return json.dumps(tasks, ensure_ascii=False)

        @registry.register(description="查看单个任务详情", kind="read")
        def get_task_item(task_id: str) -> str:
            task = get_task(self.fact_db_path, task_id)
            return json.dumps(task or {}, ensure_ascii=False)

        @registry.register(description="开始一个任务", kind="write")
        def start_task_item(task_id: str) -> str:
            return json.dumps(start_task(self.fact_db_path, task_id), ensure_ascii=False)

        @registry.register(description="完成一个任务", kind="write")
        def complete_task_item(task_id: str) -> str:
            return json.dumps(complete_task(self.fact_db_path, task_id), ensure_ascii=False)

        @registry.register(description="取消一个任务", kind="write")
        def cancel_task_item(task_id: str) -> str:
            return json.dumps(cancel_task(self.fact_db_path, task_id), ensure_ascii=False)

        @registry.register(description="重新打开一个任务", kind="write")
        def reopen_task_item(task_id: str) -> str:
            return json.dumps(reopen_task(self.fact_db_path, task_id), ensure_ascii=False)

        @registry.register(description="给任务添加一条进展备注", kind="write")
        def note_task_item(task_id: str, note: str) -> str:
            return json.dumps(set_task_progress_note(self.fact_db_path, task_id, note=note), ensure_ascii=False)

        @registry.register(description="设置任务阻塞原因", kind="write")
        def block_task_item(task_id: str, blocked_reason: str) -> str:
            return json.dumps(
                set_task_blocked_reason(self.fact_db_path, task_id, blocked_reason=blocked_reason),
                ensure_ascii=False,
            )

        @registry.register(description="给任务添加依赖", kind="write")
        def add_task_dependency_item(task_id: str, depends_on_task_id: str) -> str:
            return json.dumps(
                add_task_dependency(self.fact_db_path, task_id, depends_on_task_id),
                ensure_ascii=False,
            )

        @registry.register(description="创建一个项目", kind="write")
        def create_project_item(
            name: str,
            description: str = "",
            priority: str = "P2",
            target_date: str = "",
            owner: str = "",
        ) -> str:
            project = create_project(
                self.fact_db_path,
                name=name,
                description=description,
                priority=priority,
                target_date=target_date or None,
                owner=owner,
            )
            return json.dumps(project, ensure_ascii=False)

        @registry.register(description="更新一个项目的 operating system 字段", kind="write")
        def update_project_item(
            project_id: str,
            next_action: str = "",
            blocked_reason: str = "",
            weekly_goal: str = "",
        ) -> str:
            project = update_project(
                self.fact_db_path,
                project_id,
                next_action=next_action if next_action != "" else None,
                blocked_reason=blocked_reason if blocked_reason != "" else None,
                weekly_goal=weekly_goal if weekly_goal != "" else None,
            )
            return json.dumps(project, ensure_ascii=False)

        @registry.register(description="查看项目列表", kind="read")
        def list_project_items(limit: int = 10) -> str:
            return json.dumps(list_projects(self.fact_db_path, limit=limit), ensure_ascii=False)

        @registry.register(description="查看一个项目的推进视图", kind="read")
        def review_project_item(project_id: str, limit: int = 5) -> str:
            return json.dumps(review_project_control(self.fact_db_path, project_id=project_id, limit=limit), ensure_ascii=False)

        @registry.register(description="生成 TaskForge 日报", kind="read")
        def review_task_items(limit: int = 5) -> str:
            review = review_tasks(self.fact_db_path, limit=limit, include_done=True)
            from services.app.task_review import render_task_review

            review["message"] = render_task_review(
                summary=review["summary"],
                focus_tasks=review["focus_tasks"],
                overdue_tasks=review["overdue_tasks"],
                recent_done=review.get("recent_done", []),
                daily_loop=review["daily_loop"],
                project_focus=review["project_focus"],
                inbox_summary=review["inbox_summary"],
                inbox_items=review.get("inbox_items", []),
            )
            return json.dumps(review, ensure_ascii=False)

        @registry.register(name="create_inbox_item", description="创建一个 Inbox 条目", kind="write")
        def create_inbox_item_tool(
            title: str,
            description: str = "",
            priority: str = "P2",
            project_hint: str = "",
        ) -> str:
            item = create_inbox_item(
                self.fact_db_path,
                title=title,
                description=description,
                priority=priority,
                source_type="taskforge_agent",
                source_ref=self.run_id,
                project_hint=project_hint,
            )
            return json.dumps(item, ensure_ascii=False)

        @registry.register(name="list_inbox_items", description="查看 Inbox 列表", kind="read")
        def list_inbox_items_tool(limit: int = 10, status: str = "") -> str:
            items = list_inbox_items(self.fact_db_path, limit=limit, status=status or None)
            return json.dumps(items, ensure_ascii=False)

        @registry.register(description="按 policy 预览一轮 Inbox 批量 triage", kind="read")
        def preview_inbox_batch_item(limit: int = 20, accept_threshold: int = 85) -> str:
            return json.dumps(
                run_inbox_batch(
                    self.fact_db_path,
                    limit=limit,
                    accept_threshold=accept_threshold,
                    apply_changes=False,
                ),
                ensure_ascii=False,
            )

        @registry.register(description="按 policy 执行一轮 Inbox 批量 triage", kind="write")
        def apply_inbox_batch_item(limit: int = 20, accept_threshold: int = 85) -> str:
            return json.dumps(
                run_inbox_batch(
                    self.fact_db_path,
                    limit=limit,
                    accept_threshold=accept_threshold,
                    apply_changes=True,
                ),
                ensure_ascii=False,
            )

        @registry.register(name="accept_inbox_item", description="接收一个 Inbox 条目为任务", kind="write")
        def accept_inbox_item_tool(inbox_id: str, project_id: str = "") -> str:
            return json.dumps(accept_inbox_item(self.fact_db_path, inbox_id, project_id=project_id), ensure_ascii=False)

        @registry.register(name="reject_inbox_item", description="拒绝一个 Inbox 条目", kind="write")
        def reject_inbox_item_tool(inbox_id: str) -> str:
            return json.dumps(reject_inbox_item(self.fact_db_path, inbox_id), ensure_ascii=False)

        @registry.register(description="生成 Today Plan", kind="read")
        def plan_today_item(limit: int = 5) -> str:
            return json.dumps(
                build_today_plan(
                    self.fact_db_path,
                    limit=limit,
                    human_notes_path=self.config.get("state", {}).get("human_notes", "~/.solo-infra/human/notes"),
                    write_artifact=False,
                ),
                ensure_ascii=False,
            )

        @registry.register(description="生成 reminder 和 escalation 摘要", kind="read")
        def review_task_reminders_item(limit: int = 10, due_soon_days: int = 3, stale_days: int = 5) -> str:
            return json.dumps(
                review_task_reminders(
                    self.fact_db_path,
                    limit=limit,
                    due_soon_days=due_soon_days,
                    stale_days=stale_days,
                    human_notes_path=self.config.get("state", {}).get("human_notes", "~/.solo-infra/human/notes"),
                    write_artifact=False,
                ),
                ensure_ascii=False,
            )

        @registry.register(description="运行 daily autopilot bundle", kind="read")
        def daily_autopilot_item(limit: int = 5, due_soon_days: int = 3, stale_days: int = 5) -> str:
            return json.dumps(
                run_daily_autopilot(
                    self.fact_db_path,
                    limit=limit,
                    due_soon_days=due_soon_days,
                    stale_days=stale_days,
                    human_notes_path=self.config.get("state", {}).get("human_notes", "~/.solo-infra/human/notes"),
                    write_artifact=False,
                ),
                ensure_ascii=False,
            )

        @registry.register(description="查看 autopilot 运行历史", kind="read")
        def review_autopilot_history_item(scope: str = "all", limit: int = 20) -> str:
            return json.dumps(
                review_autopilot_history(
                    self.fact_db_path,
                    scope=scope,
                    limit=limit,
                ),
                ensure_ascii=False,
            )

        @registry.register(description="查看 TaskForge 控制面历史", kind="read")
        def review_task_control_history_item(scope: str = "all", limit: int = 20) -> str:
            return json.dumps(
                review_task_control_history(
                    self.fact_db_path,
                    scope=scope,
                    limit=limit,
                ),
                ensure_ascii=False,
            )

        @registry.register(description="查看 TaskForge 控制面 action board", kind="read")
        def review_task_control_actions_item(limit: int = 5, since_days: int = 7) -> str:
            return json.dumps(
                review_task_control_actions(
                    self.fact_db_path,
                    limit=limit,
                    since_days=since_days,
                ),
                ensure_ascii=False,
            )

        @registry.register(description="查看 TaskForge 控制面 remediation preview", kind="read")
        def review_task_control_remediation_item(limit: int = 5, since_days: int = 7) -> str:
            return json.dumps(
                review_task_control_remediation(
                    self.fact_db_path,
                    limit=limit,
                    since_days=since_days,
                ),
                ensure_ascii=False,
            )

        @registry.register(description="查看任务记忆时间线", kind="read")
        def get_task_history_item(task_id: str, limit: int = 10) -> str:
            return json.dumps(list_task_events(self.fact_db_path, task_id, limit=limit), ensure_ascii=False)

        @registry.register(description="查看任务记忆摘要", kind="read")
        def review_task_memory_item(task_id: str, limit: int = 10) -> str:
            return json.dumps(review_task_memory(self.fact_db_path, task_id=task_id, limit=limit), ensure_ascii=False)

        @registry.register(description="查看任务执行简报", kind="read")
        def build_task_execution_brief_item(task_id: str, event_limit: int = 8) -> str:
            return json.dumps(
                build_task_execution_brief(
                    self.fact_db_path,
                    task_id=task_id,
                    event_limit=event_limit,
                ),
                ensure_ascii=False,
            )

        @registry.register(description="规划一个任务执行 cycle", kind="read")
        def plan_task_cycle_item(task_id: str) -> str:
            return json.dumps(plan_task_cycle(self.fact_db_path, task_id=task_id), ensure_ascii=False)

        @registry.register(description="执行一个受控任务 cycle", kind="write")
        def execute_task_cycle_item(task_id: str, note: str = "", complete_when_ready: bool = False) -> str:
            return json.dumps(
                execute_task_cycle(
                    self.fact_db_path,
                    task_id=task_id,
                    note=note,
                    complete_when_ready=complete_when_ready,
                ),
                ensure_ascii=False,
            )

        @registry.register(description="把一个任务委派成子任务", kind="write")
        def delegate_task_item(
            task_id: str,
            title: str,
            description: str = "",
            priority: str = "",
            due_date: str = "",
        ) -> str:
            return json.dumps(
                delegate_task(
                    self.fact_db_path,
                    task_id=task_id,
                    title=title,
                    description=description,
                    priority=priority,
                    due_date=due_date,
                ),
                ensure_ascii=False,
            )

        @registry.register(description="生成本周回顾", kind="read")
        def weekly_review_item() -> str:
            return json.dumps(
                generate_weekly_review(
                    self.fact_db_path,
                    human_notes_path=self.config.get("state", {}).get("human_notes", "~/.solo-infra/human/notes"),
                ),
                ensure_ascii=False,
            )

        @registry.register(description="运行 weekly autopilot bundle", kind="read")
        def weekly_autopilot_item(limit: int = 5, since_days: int = 7) -> str:
            return json.dumps(
                run_weekly_autopilot(
                    self.fact_db_path,
                    limit=limit,
                    since_days=since_days,
                    human_notes_path=self.config.get("state", {}).get("human_notes", "~/.solo-infra/human/notes"),
                    write_artifact=False,
                ),
                ensure_ascii=False,
            )

        @registry.register(description="查看 project control feedback", kind="read")
        def review_project_feedback_item(limit: int = 5, since_days: int = 7) -> str:
            return json.dumps(
                review_project_feedback(
                    self.fact_db_path,
                    since_days=since_days,
                    limit=limit,
                    apply_updates=False,
                ),
                ensure_ascii=False,
            )

        @registry.register(description="把 project control feedback 回写到项目操作系统", kind="write")
        def apply_project_feedback_item(limit: int = 5, since_days: int = 7) -> str:
            return json.dumps(
                review_project_feedback(
                    self.fact_db_path,
                    since_days=since_days,
                    limit=limit,
                    apply_updates=True,
                ),
                ensure_ascii=False,
            )

        @registry.register(description="生成 TaskForge dashboard", kind="read")
        def review_task_dashboard_item(limit: int = 5, since_days: int = 7) -> str:
            return json.dumps(
                build_task_dashboard(
                    self.fact_db_path,
                    limit=limit,
                    since_days=since_days,
                ),
                ensure_ascii=False,
            )

        @registry.register(description="记录本周 commitments", kind="write")
        def record_weekly_commitments_item(task_ids_json: str) -> str:
            task_ids = json.loads(task_ids_json) if task_ids_json else []
            return json.dumps(
                {
                    "record": record_weekly_commitments(
                        self.fact_db_path,
                        task_ids=task_ids,
                        source_run_id=self.run_id,
                    ),
                    "summary": summarize_weekly_commitments(self.fact_db_path),
                },
                ensure_ascii=False,
            )

        @registry.register(description="给项目生成 bootstrap 骨架", kind="write")
        def bootstrap_project_item(project_id: str, goal: str = "") -> str:
            return json.dumps(
                bootstrap_project(self.fact_db_path, project_id=project_id, goal=goal),
                ensure_ascii=False,
            )

        @registry.register(description="自然语言快速录入 task / inbox / project", kind="write")
        def capture_taskforge_input_item(text: str, default_kind: str = "task") -> str:
            return json.dumps(
                capture_taskforge_input(self.fact_db_path, text=text, default_kind=default_kind),
                ensure_ascii=False,
            )

        @registry.register(description="把 task review 结论投影进 inbox", kind="write")
        def ingest_review_to_inbox_item(limit: int = 5) -> str:
            return json.dumps(ingest_from_task_review(self.fact_db_path, limit=limit), ensure_ascii=False)

        @registry.register(description="把 governance 风险投影进 inbox", kind="write")
        def ingest_governance_to_inbox_item(limit: int = 5) -> str:
            return json.dumps(ingest_from_governance(self.fact_db_path, limit=limit), ensure_ascii=False)

        @registry.register(description="把 notes 文本投影进 inbox", kind="write")
        def ingest_notes_to_inbox_item(note_path: str, default_priority: str = "P2", limit: int = 20) -> str:
            return json.dumps(
                ingest_from_note_lines(self.fact_db_path, note_path, default_priority=default_priority, limit=limit),
                ensure_ascii=False,
            )

        @registry.register(description="生成 Inbox 综述", kind="read")
        def review_inbox_item(limit: int = 10) -> str:
            return json.dumps(review_inbox(self.fact_db_path, limit=limit), ensure_ascii=False)

        # --- P0-P3 扩展工具 ---

        @registry.register(description="按关键词搜索任务（支持标签过滤）", kind="read")
        def search_tasks_item(keyword: str, tag: str = "", limit: int = 20) -> str:
            tasks = list_tasks(
                self.fact_db_path,
                limit=limit,
                include_done=True,
                keyword=keyword or None,
                tag=tag or None,
            )
            return json.dumps(tasks, ensure_ascii=False)

        @registry.register(description="暂缓一个任务到指定日期", kind="write")
        def snooze_task_item(task_id: str, snooze_until: str) -> str:
            return json.dumps(
                snooze_task(self.fact_db_path, task_id, snooze_until=snooze_until),
                ensure_ascii=False,
            )

        @registry.register(description="更新任务标签（逗号分隔）", kind="write")
        def tag_task_item(task_id: str, tags: str) -> str:
            return json.dumps(
                update_task_tags(self.fact_db_path, task_id, tags=tags),
                ensure_ascii=False,
            )

        @registry.register(description="设置任务预估时间（分钟）", kind="write")
        def update_task_estimate_item(task_id: str, minutes: int) -> str:
            return json.dumps(
                update_task_estimated_minutes(self.fact_db_path, task_id, minutes=minutes),
                ensure_ascii=False,
            )

        return registry
