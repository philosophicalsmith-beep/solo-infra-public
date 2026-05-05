"""控制平面只读工具的稳定适配层。

本模块的目标很克制：
1. 把现有 trace / audit 能力包装成结构化读模型
2. 不复写业务逻辑，只做参数归一化和稳定返回
3. 让后续 MCP / Web / 其他驾驶舱都复用同一层数据入口

说明：
- legacy `daily_briefing_*` / `infostream_*` 兼容 helper 仅保留内部复用，不再作为默认 MCP surface 暴露
- 当前正式情报主线已转到 `world-intelligence-v1`
"""

from __future__ import annotations

import sqlite3
import inspect
import json
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, cast

from solo_agent.control_plane.catalog import (
    CONTROL_PLANE_TOOL_SPECS,
    CONTROL_PLANE_RECEIPT_LOOKUP_BY_REQUEST_ID_CONTRACT_NAME,
    OPERATOR_TODAY_BUNDLE_CONTRACT_NAME,
    PROFILE_TOOL_COVERAGE_DIFF_CONTRACT_NAME,
    CONTROL_PLANE_TOOL_HEALTH_MATRIX_CONTRACT_NAME,
    MARK_TEST_ARTIFACT_CONTRACT_NAME,
    CONTROL_PLANE_SHADOW_RUN_AUDIT_CONTRACT_NAME,
    PREVIEW_KNOWLEDGE_MERGE_ACTIONS_CONTRACT_NAME,
    EXECUTE_APPROVED_KNOWLEDGE_MERGE_ACTIONS_CONTRACT_NAME,
    INSPECT_KNOWLEDGE_MERGE_ACTION_RECEIPTS_CONTRACT_NAME,
    INSPECT_KNOWLEDGE_FEEDBACK_RECEIPTS_CONTRACT_NAME,
    KNOWLEDGE_OBJECT_LIST_CONTRACT_NAME,
    APPLY_KNOWLEDGE_GOVERNANCE_DECISIONS_CONTRACT_NAME,
    EXECUTE_APPROVED_KNOWLEDGE_GOVERNANCE_DECISIONS_CONTRACT_NAME,
    APPROVED_TASKFORGE_INBOX_BATCH_APPLY_EXECUTION_CONTRACT_NAME,
    APPROVED_PARENT_KB_RECONCILE_EXECUTION_CONTRACT_NAME,
    APPROVED_PARENT_SIDE_EFFECT_EXECUTION_CONTRACT_NAME,
    ACTUATION_STATUS_BUNDLE_CONTRACT_NAME,
    HOTLIST_RADAR_PACK_CONTRACT_NAME,
    HOTLIST_STATUS_BUNDLE_CONTRACT_NAME,
    PREVIEW_HOTLIST_INTAKE_CONTRACT_NAME,
    RECORD_HOTLIST_CANDIDATE_CONTRACT_NAME,
    EXECUTE_APPROVED_HOTLIST_INTAKE_CONTRACT_NAME,
    HOTLIST_INTAKE_RECEIPTS_CONTRACT_NAME,
    KNOWLEDGE_CONTEXT_PACK_CONTRACT_NAME,
    KNOWLEDGE_FEEDBACK_CONTRACT_NAME,
    KNOWLEDGE_VIEWS_BUNDLE_CONTRACT_NAME,
    KNOWLEDGE_OBJECT_DECISION_CARD_CONTRACT_NAME,
    KNOWLEDGE_LEARNING_PACK_CONTRACT_NAME,
    KNOWLEDGE_GOVERNANCE_ATTENTION_PACK_CONTRACT_NAME,
    WORLD_INTELLIGENCE_FRONTDOOR_BUNDLE_CONTRACT_NAME,
    WORLD_INTELLIGENCE_EVENT_DETAIL_CONTRACT_NAME,
    WORLD_INTELLIGENCE_ATTENTION_PACK_CONTRACT_NAME,
    WORLD_INTELLIGENCE_EVENT_DECISION_CARD_CONTRACT_NAME,
    WORLD_INTELLIGENCE_ATTENTION_POLICY_CONTRACT_NAME,
    WORLD_INTELLIGENCE_EVENT_ID_LIST_CONTRACT_NAME,
    WORLD_INTELLIGENCE_EVENT_TITLE_LIST_CONTRACT_NAME,
    WORLD_INTELLIGENCE_FEEDBACK_CONTRACT_NAME,
    WORLD_INTELLIGENCE_MARK_READ_CONTRACT_NAME,
    WORLD_INTELLIGENCE_BATCH_MARK_READ_CONTRACT_NAME,
    WORLD_INTELLIGENCE_UNIFIED_SEARCH_CONTRACT_NAME,
    WORLD_INTELLIGENCE_PERIOD_VIEWS_BUNDLE_CONTRACT_NAME,
    PREVIEW_WORLD_INTELLIGENCE_GOVERNANCE_ACTIONS_CONTRACT_NAME,
    EXECUTE_APPROVED_WORLD_INTELLIGENCE_GOVERNANCE_ACTIONS_CONTRACT_NAME,
    WORLD_INTELLIGENCE_GOVERNANCE_ACTION_RECEIPTS_CONTRACT_NAME,
    WORLD_INTELLIGENCE_MAINTENANCE_CANDIDATES_BUNDLE_CONTRACT_NAME,
    KNOWLEDGE_REVIEW_QUEUE_LIST_CONTRACT_NAME,
    KNOWLEDGE_MATERIAL_POOL_DEAD_LETTERS_CONTRACT_NAME,
    KNOWLEDGE_FRONTDOOR_BUNDLE_CONTRACT_NAME,
    KNOWLEDGE_GOVERNANCE_RECEIPTS_CONTRACT_NAME,
    KNOWLEDGE_MAINTENANCE_CANDIDATES_BUNDLE_CONTRACT_NAME,
    KNOWLEDGE_RETRIEVAL_HEALTH_CONTRACT_NAME,
    CKR_MERGE_HEALTH_CHECK_CONTRACT_NAME,
    COMMAND_CENTER_BUNDLE_CONTRACT_NAME,
    CONTENT_HEADLINE_CANDIDATES_CONTRACT_NAME,
    CONTENT_HEADLINE_DRAFT_CONTEXT_CONTRACT_NAME,
    CONTENT_HEADLINE_DRAFT_RECORD_CONTRACT_NAME,
    CONTENT_HEADLINE_PROJECT_CREATE_CONTRACT_NAME,
    ACTION_CATALOG_CONTRACT_NAME,
    AGENT_COCKPIT_ACTION_PLAN_PREVIEW_CONTRACT_NAME,
    AGENT_COCKPIT_OPERATOR_BRIEF_CONTRACT_NAME,
    AGENT_COCKPIT_PERMISSION_EXPLAIN_CONTRACT_NAME,
    CONTROL_PLANE_BATCH_GOVERNANCE_CONTRACT_NAME,
    CONTROL_PLANE_GUIDED_WORKFLOW_CONTRACT_NAME,
    CONTROL_PLANE_OPERATOR_ACTIONS_CONTRACT_NAME,
    CONTROL_PLANE_WRITE_REQUEST_CANCELLATION_CONTRACT_NAME,
    DAILY_BRIEFING_DRY_RUN_CONTRACT_NAME,
    EXECUTE_MONTHLY_TOPIC_LANDSCAPE_CONTRACT_NAME,
    EXECUTE_ACTUATION_ADAPTER_CONTRACT_NAME,
    EXECUTE_TOPIC_RESEARCH_CONTRACT_NAME,
    MONTHLY_TOPIC_LANDSCAPE_PREVIEW_CONTRACT_NAME,
    PARENT_APPROVAL_LEDGER_CONTRACT_NAME,
    PARENT_EXECUTION_RECEIPTS_CONTRACT_NAME,
    PARENT_KB_RECONCILE_APPROVAL_BUNDLE_CONTRACT_NAME,
    PARENT_SIDE_EFFECT_APPROVAL_BUNDLE_CONTRACT_NAME,
    PUBLISH_TOPIC_RESEARCH_REPORT_CONTRACT_NAME,
    TASKFORGE_INBOX_BATCH_APPLY_APPROVAL_BUNDLE_CONTRACT_NAME,
    TOPIC_RESEARCH_CLOSEOUT_BUNDLE_CONTRACT_NAME,
    TOPIC_RESEARCH_PREVIEW_CONTRACT_NAME,
    TOPIC_RESEARCH_EXECUTION_REQUEST_CONTRACT_NAME,
    UPSERT_TOPIC_WATCHLIST_CONTRACT_NAME,
    SESSION_START_BUNDLE_CONTRACT_NAME,
    SUBSYSTEM_INVENTORY_CONTRACT_NAME,
    SURVIVAL_PACK_STATUS_BUNDLE_CONTRACT_NAME,
    MAIL_TRIAGE_STATUS_BUNDLE_CONTRACT_NAME,
    CALENDAR_TIME_STATUS_BUNDLE_CONTRACT_NAME,
    LIFELOG_SKILL_STATUS_BUNDLE_CONTRACT_NAME,
    LIFELOG_REVIEW_HUB_BUNDLE_CONTRACT_NAME,
    NETWEAVE_OPERATOR_REVIEW_BUNDLE_CONTRACT_NAME,
    PREVIEW_WORLD_INTELLIGENCE_BATCH_ACTIONS_CONTRACT_NAME,
    PREVIEW_KNOWLEDGE_GOVERNANCE_DECISIONS_CONTRACT_NAME,
    EXECUTE_APPROVED_WORLD_INTELLIGENCE_BATCH_ACTIONS_CONTRACT_NAME,
    WORLD_INTELLIGENCE_BATCH_ACTION_RECEIPTS_CONTRACT_NAME,
    build_execution_contract_payload,
    build_action_catalog_payload,
    build_cockpit_human_guidance_summary_payload,
    build_shared_contract_payload,
    build_session_action_summary_payload,
    build_subsystem_inventory_payload,
    build_write_contract_payload,
    build_operator_surface_metadata,
    build_tool_catalog,
    build_write_contract_inventory_payload,
    resolve_effective_capability_profile,
)
from solo_agent.core.legacy_registry import LEGACY_DAILY_BRIEFING_DRY_RUN_TOOL
from solo_agent.control_plane.actuation_status_bundle import build_actuation_status_bundle
from solo_agent.control_plane.calendar_time_bundle import build_calendar_time_bundle
from solo_agent.control_plane.command_center_bundle import build_command_center_bundle
from solo_agent.control_plane.lifelog_review_hub_bundle import build_lifelog_review_hub_bundle
from solo_agent.control_plane.lifelog_skill_bundle import build_lifelog_skill_bundle
from solo_agent.control_plane.mail_triage_bundle import build_mail_triage_bundle
from solo_agent.control_plane.netweave_operator_review_bundle import build_netweave_operator_review_bundle
from solo_agent.control_plane.survival_pack_bundle import build_survival_pack_bundle
from solo_agent.core.fact_store import (
    get_control_plane_execution_lease_status,
    list_alerted_unsettled_articles,
    list_control_plane_write_audit_events,
    record_control_plane_write_audit_event,
    init_fact_tables,
)
from solo_agent.control_plane.execution import (
    cancel_parent_write_request,
    execute_actuation_adapter,
    execute_approved_parent_kb_reconcile,
    execute_approved_parent_side_effects,
    execute_approved_taskforge_inbox_batch_apply,
    execute_approved_world_intelligence_governance_actions as _execution_execute_governance,
    execute_daily_briefing_dry_run,
    preview_parent_kb_reconcile,
    preview_taskforge_inbox_batch_apply,
    preview_world_intelligence_governance_actions as _execution_preview_governance,
    request_parent_side_effect_approval,
)
from solo_agent.control_plane import _execution_adapters
from solo_agent.interfaces.cli_operations import build_resume_strategy
from services.heart.heartbeat import check_heartbeat
from services.heart.gate_contract import default_cadence_config
from services.app.knowledge_base_search import search_private_knowledge_base
from services.app.knowledge_frontdoor import (
    build_knowledge_frontdoor_bundle,
    build_knowledge_maintenance_candidates_bundle,
    build_knowledge_views_bundle,
    list_knowledge_review_queue,
)
from services.app.knowledge.knowledge_dead_letter_ops import (
    execute_approved_knowledge_dead_letter_actions,
    inspect_knowledge_dead_letter_action_receipts,
    preview_knowledge_dead_letter_actions,
)
from services.app.knowledge.material_pool_dead_letters import (
    build_knowledge_material_pool_dead_letters,
)
from services.app.knowledge.retrieval_health import (
    build_knowledge_retrieval_health,
)
from services.app.knowledge_consumption import (
    build_knowledge_context_pack,
    build_knowledge_governance_attention_pack,
    build_knowledge_learning_pack,
    build_knowledge_object_decision_card,
    build_knowledge_object_list,
    inspect_knowledge_feedback_receipts_contract,
    record_knowledge_feedback_contract,
)
from services.app.formal_knowledge_governance import (
    apply_decisions as apply_knowledge_governance_decisions,
    execute_approved_decisions as execute_approved_knowledge_governance_decisions,
    inspect_receipts as inspect_knowledge_governance_receipts,
    preview_decisions as preview_knowledge_governance_decisions,
)
from services.app.knowledge_merge_assistant import (
    execute_approved_knowledge_merge_actions,
    inspect_knowledge_merge_action_receipts,
    preview_knowledge_merge_actions,
    run_merge_health_check as run_ckr_merge_health_check,
)
from services.app.operator_kpi_summary import execute as execute_operator_kpi_summary
from services.app.project_review import execute as execute_taskforge_project_review
from services.app.project_review import list_project_controls
from services.app.topic_research import (
    build_topic_research_closeout_bundle,
    execute_monthly_topic_landscape,
    execute_topic_research,
    get_topic_research_run_detail,
    list_topic_research_findings,
    list_topic_research_kb_candidates,
    list_topic_research_runs,
    list_topic_watchlist,
    preview_monthly_topic_landscape,
    preview_topic_research,
    publish_topic_research_report,
    upsert_topic_watchlist,
)
from services.app.world_intelligence_batch_actions import (
    execute_approved_world_intelligence_batch_actions,
    inspect_world_intelligence_batch_action_receipts,
    list_world_intelligence_event_ids,
    list_world_intelligence_event_titles,
    preview_world_intelligence_batch_actions,
)
from services.app.world_intelligence_governance_actions import inspect_world_intelligence_governance_action_receipts
from services.app.world_intelligence_frontdoor import (
    build_world_intelligence_event_detail_from_db,
    build_world_intelligence_frontdoor_bundle_from_db,
    build_world_intelligence_maintenance_candidates_bundle,
)
from services.app.world_intelligence_bundle import (
    build_world_intelligence_attention_pack_from_db,
    build_world_intelligence_event_decision_card_from_db,
)
from services.app.world_intelligence_consumption import build_world_intelligence_attention_policy
from services.app.world_intelligence_feedback import (
    inspect_world_intelligence_feedback_receipts,
    preview_world_intelligence_feedback,
    record_world_intelligence_feedback,
)
from services.app.world_intelligence_mark_read import (
    record_world_intelligence_batch_mark_read,
    record_world_intelligence_mark_read,
)
from services.app.world_intelligence_obsidian import build_world_intelligence_period_views_bundle
from services.app.world_intelligence_unified_search import search_world_intelligence_unified
from services.app.world_intelligence_cn_hotlist import (
    execute_approved_hotlist_intake,
    inspect_hotlist_intake_receipts,
    preview_hotlist_intake,
    record_hotlist_candidate,
)
from services.app.world_intelligence_hotlist_projection import build_hotlist_status_bundle
from services.app.world_intelligence_hotlist_projection import build_hotlist_radar_pack
from services.app.content_workspace import (
    build_content_headline_candidates,
    build_content_headline_draft_context,
    create_content_headline_project,
    record_content_headline_draft,
)
from services.app.task_autopilot_history import execute as execute_taskforge_autopilot_history
from services.app.task_control_actions import execute as execute_taskforge_control_actions
from services.app.task_control_history import execute as execute_taskforge_control_history
from services.app.task_control_remediation import execute as execute_taskforge_control_remediation
from services.app.task_dashboard import execute as execute_taskforge_dashboard
from services.app.task_delegation import execute as execute_taskforge_task_execution_brief
from services.app.task_governance import build_governance_snapshot
from services.app.task_inbox import execute as execute_taskforge_inbox
from services.app.task_inbox_batch import execute as execute_taskforge_inbox_batch
from services.app.task_memory import execute as execute_taskforge_task_memory
from services.app.task_project_feedback import execute as execute_taskforge_project_feedback
from services.app.task_reminders import execute as execute_taskforge_reminders
from services.app.task_review import execute as execute_taskforge_daily_review
from services.app.task_scheduler import execute as execute_taskforge_today_plan
from services.app.youtube_intake_review import build_youtube_intake_review
from services.app.youtube_knowledge_intake import DEFAULT_STATE_DB_PATH as DEFAULT_YOUTUBE_STATE_DB_PATH
from services.app.weekly_stats import get_weekly_stats
from services.app.wealthpulse_review import execute as execute_wealthpulse_review
from solo_agent.recovery.engine import plan_resume_recovery
from solo_agent.tracing.tracer import (
    list_incomplete_runs,
    list_resume_recovery_candidates,
    list_resume_runs,
    list_runs,
)


def recent_traces(
    fact_db_path: str,
    *,
    limit: int = 10,
    trace_lister=None,
) -> dict:
    """返回最近 trace 的结构化读模型。"""
    normalized_limit = _normalize_limit(limit)
    loader = trace_lister or list_runs
    return {
        "status": "ok",
        "mode": "recent_runs",
        "limit": normalized_limit,
        "runs": loader(fact_db_path, limit=normalized_limit),
    }


def snapshot_backlog_articles(
    fact_db_path: str,
    *,
    since_hours: int = 48,
    limit: int = 10,
    backlog_handler=None,
) -> dict:
    """返回 snapshot backlog 的稳定读模型。"""
    normalized_since_hours = _normalize_positive_int(since_hours, default=48)
    normalized_limit = _normalize_limit(limit)
    handler = backlog_handler or list_alerted_unsettled_articles
    if backlog_handler is not None:
        return cast(
            dict,
            backlog_handler(
            fact_db_path,
            since_hours=normalized_since_hours,
            limit=normalized_limit,
            ),
        )
    articles = list(
        handler(
            fact_db_path,
            since_hours=normalized_since_hours,
            limit=normalized_limit,
        )
    )
    return {
        "status": "ok",
        "mode": "backlog_window",
        "since_hours": normalized_since_hours,
        "limit": normalized_limit,
        "count": len(articles),
        "articles": articles,
    }


def taskforge_dashboard_data(
    fact_db_path: str,
    *,
    limit: int = 5,
    since_days: int = 7,
    dashboard_handler=None,
) -> dict:
    """返回 TaskForge dashboard 的稳定读模型。"""
    normalized_limit = _normalize_limit(limit)
    normalized_since_days = _normalize_positive_int(since_days, default=7)
    handler = dashboard_handler or execute_taskforge_dashboard
    return _ensure_ok_status(
        handler(
            fact_db_path,
            limit=normalized_limit,
            since_days=normalized_since_days,
        )
    )


def taskforge_daily_review_data(
    fact_db_path: str,
    *,
    limit: int = 5,
    include_done: bool = False,
    due_soon_days: int = 3,
    review_handler=None,
) -> dict:
    """返回 TaskForge 日常 review 的稳定读模型。"""
    normalized_limit = _normalize_limit(limit)
    normalized_due_soon_days = _normalize_positive_int(due_soon_days, default=3)
    handler = review_handler or execute_taskforge_daily_review
    return _ensure_ok_status(
        handler(
            fact_db_path,
            limit=normalized_limit,
            include_done=bool(include_done),
            due_soon_days=normalized_due_soon_days,
        )
    )


def taskforge_project_controls_data(
    fact_db_path: str,
    *,
    limit: int = 5,
    controls_handler=None,
) -> dict:
    """返回 TaskForge 项目控制视图列表。"""
    normalized_limit = _normalize_limit(limit)
    handler = controls_handler or list_project_controls
    items = handler(
        fact_db_path,
        limit=normalized_limit,
    )
    return {
        "status": "ok",
        "items": list(items or []),
        "count": len(list(items or [])),
    }


def taskforge_control_history_data(
    fact_db_path: str,
    *,
    scope: str = "all",
    limit: int = 20,
    history_handler=None,
) -> dict:
    """返回 TaskForge 控制面历史的稳定读模型。"""
    normalized_limit = _normalize_limit(limit)
    normalized_scope = _normalize_scope(scope)
    handler = history_handler or execute_taskforge_control_history
    return _ensure_ok_status(
        handler(
            fact_db_path,
            scope=normalized_scope,
            limit=normalized_limit,
        )
    )


def taskforge_governance_snapshot_data(
    fact_db_path: str,
    *,
    since_days: int = 7,
    project_limit: int = 5,
    governance_handler=None,
) -> dict:
    """返回 TaskForge governance snapshot 的稳定读模型。"""
    normalized_since_days = _normalize_positive_int(since_days, default=7)
    normalized_project_limit = _normalize_limit(project_limit)
    handler = governance_handler or build_governance_snapshot
    return _ensure_ok_status(
        handler(
            fact_db_path,
            since_days=normalized_since_days,
            project_limit=normalized_project_limit,
        )
    )


def taskforge_autopilot_history_data(
    fact_db_path: str,
    *,
    scope: str = "all",
    limit: int = 20,
    history_handler=None,
) -> dict:
    """返回 TaskForge autopilot history 的稳定读模型。"""
    normalized_limit = _normalize_limit(limit)
    normalized_scope = _normalize_scope(scope)
    handler = history_handler or execute_taskforge_autopilot_history
    return _ensure_ok_status(
        handler(
            fact_db_path,
            scope=normalized_scope,
            limit=normalized_limit,
        )
    )


def taskforge_project_review_data(
    fact_db_path: str,
    *,
    project_id: str,
    limit: int = 5,
    review_handler=None,
) -> dict:
    """返回单个 TaskForge 项目的稳定读模型。"""
    normalized_project_id = _normalize_project_id(project_id)
    normalized_limit = _normalize_limit(limit)
    handler = review_handler or execute_taskforge_project_review
    return _ensure_ok_status(
        handler(
            fact_db_path,
            project_id=normalized_project_id,
            limit=normalized_limit,
        )
    )


def taskforge_today_plan_data(
    fact_db_path: str,
    *,
    limit: int = 5,
    max_commitments: int = 5,
    max_in_progress: int = 2,
    max_new_starts: int = 2,
    plan_handler=None,
) -> dict:
    """返回 TaskForge today plan 的稳定读模型。"""
    normalized_limit = _normalize_limit(limit)
    focus_budget = _build_focus_budget(
        max_commitments=max_commitments,
        max_in_progress=max_in_progress,
        max_new_starts=max_new_starts,
    )
    handler = plan_handler or execute_taskforge_today_plan
    return _ensure_ok_status(
        handler(
            fact_db_path,
            limit=normalized_limit,
            focus_budget=focus_budget,
            write_artifact=False,
            record_commitments=False,
        )
    )


def taskforge_reminders_data(
    fact_db_path: str,
    *,
    due_soon_days: int = 3,
    stale_days: int = 5,
    limit: int = 10,
    reminders_handler=None,
) -> dict:
    """返回 TaskForge reminders 的稳定读模型。"""
    normalized_due_soon_days = _normalize_positive_int(due_soon_days, default=3)
    normalized_stale_days = _normalize_positive_int(stale_days, default=5)
    normalized_limit = _normalize_limit(limit)
    handler = reminders_handler or execute_taskforge_reminders
    return _ensure_ok_status(
        handler(
            fact_db_path,
            due_soon_days=normalized_due_soon_days,
            stale_days=normalized_stale_days,
            limit=normalized_limit,
            write_artifact=False,
        )
    )


def taskforge_control_actions_data(
    fact_db_path: str,
    *,
    limit: int = 5,
    since_days: int = 7,
    actions_handler=None,
) -> dict:
    """返回 TaskForge 控制面 action board 的稳定读模型。"""
    normalized_limit = _normalize_limit(limit)
    normalized_since_days = _normalize_positive_int(since_days, default=7)
    handler = actions_handler or execute_taskforge_control_actions
    return _ensure_ok_status(
        handler(
            fact_db_path,
            limit=normalized_limit,
            since_days=normalized_since_days,
        )
    )


def taskforge_control_remediation_data(
    fact_db_path: str,
    *,
    limit: int = 5,
    since_days: int = 7,
    remediation_handler=None,
) -> dict:
    """返回 TaskForge remediation hooks 的稳定读模型。"""
    normalized_limit = _normalize_limit(limit)
    normalized_since_days = _normalize_positive_int(since_days, default=7)
    handler = remediation_handler or execute_taskforge_control_remediation
    return _ensure_ok_status(
        handler(
            fact_db_path,
            limit=normalized_limit,
            since_days=normalized_since_days,
        )
    )


def taskforge_project_feedback_preview_data(
    fact_db_path: str,
    *,
    since_days: int = 7,
    limit: int = 5,
    feedback_handler=None,
) -> dict:
    """返回 TaskForge project feedback preview 的稳定读模型。"""
    normalized_since_days = _normalize_positive_int(since_days, default=7)
    normalized_limit = _normalize_limit(limit)
    handler = feedback_handler or execute_taskforge_project_feedback
    return _ensure_ok_status(
        handler(
            fact_db_path,
            since_days=normalized_since_days,
            limit=normalized_limit,
            apply_updates=False,
        )
    )


def taskforge_inbox_batch_preview_data(
    fact_db_path: str,
    *,
    limit: int = 10,
    accept_threshold: int = 85,
    batch_handler=None,
) -> dict:
    """返回 TaskForge inbox batch preview 的稳定读模型。"""
    normalized_limit = _normalize_limit(limit)
    normalized_accept_threshold = _normalize_positive_int(accept_threshold, default=85)
    handler = batch_handler or execute_taskforge_inbox_batch
    return _ensure_ok_status(
        handler(
            fact_db_path,
            limit=normalized_limit,
            accept_threshold=normalized_accept_threshold,
            apply_changes=False,
        )
    )


def taskforge_inbox_data(
    fact_db_path: str,
    *,
    limit: int = 10,
    inbox_handler=None,
) -> dict:
    """返回 TaskForge inbox 的稳定读模型。"""
    normalized_limit = _normalize_limit(limit)
    handler = inbox_handler or execute_taskforge_inbox
    return _ensure_ok_status(
        handler(
            fact_db_path,
            limit=normalized_limit,
        )
    )


def taskforge_task_memory_data(
    fact_db_path: str,
    *,
    task_id: str,
    limit: int = 10,
    memory_handler=None,
) -> dict:
    """返回单个 TaskForge task memory 的稳定读模型。"""
    normalized_task_id = _normalize_task_id(task_id)
    normalized_limit = _normalize_limit(limit)
    handler = memory_handler or execute_taskforge_task_memory
    return _ensure_ok_status(
        handler(
            fact_db_path,
            task_id=normalized_task_id,
            limit=normalized_limit,
        )
    )


def taskforge_task_execution_brief_data(
    fact_db_path: str,
    *,
    task_id: str,
    event_limit: int = 8,
    child_limit: int = 8,
    brief_handler=None,
) -> dict:
    """返回单个 TaskForge execution brief 的稳定读模型。"""
    normalized_task_id = _normalize_task_id(task_id)
    normalized_event_limit = _normalize_positive_int(event_limit, default=8)
    normalized_child_limit = _normalize_positive_int(child_limit, default=8)
    handler = brief_handler or execute_taskforge_task_execution_brief
    return _ensure_ok_status(
        handler(
            fact_db_path,
            task_id=normalized_task_id,
            event_limit=normalized_event_limit,
            child_limit=normalized_child_limit,
        )
    )


def daily_briefing_health_data(
    fact_db_path: str,
    *,
    max_gap_hours: int = 28,
    health_handler=None,
) -> dict:
    """返回 legacy daily-briefing 健康检查的稳定读模型。"""
    normalized_max_gap_hours = _normalize_positive_int(max_gap_hours, default=28)
    if health_handler is None:
        return _ensure_ok_status(
            check_heartbeat(
                fact_db_path,
                cadence_config=default_cadence_config(max_gap_hours=normalized_max_gap_hours),
            )
        )
    return _ensure_ok_status(
        health_handler(
            fact_db_path,
            max_gap_hours=normalized_max_gap_hours,
        )
    )


def daily_briefing_dry_run_data(
    *,
    runtime_config: dict,
    prompt: str | None = None,
    serial_mode: bool = False,
    full_window: bool = False,
    max_batches: int = 2,
    max_cumulative_tokens: int | None = None,
    execution_handler=None,
) -> dict:
    """返回 legacy daily-briefing dry-run 的稳定执行 payload。"""
    normalized_prompt = str(prompt or "").strip() or None
    normalized_serial_mode = bool(serial_mode)
    normalized_full_window = bool(full_window)
    if normalized_full_window and not normalized_serial_mode:
        return _attach_execution_contract_metadata(
            {
                "status": "invalid_input",
                "reason": "full_window_requires_serial_mode",
            },
            runtime_config=runtime_config,
            tool_name=LEGACY_DAILY_BRIEFING_DRY_RUN_TOOL,
            contract_name=DAILY_BRIEFING_DRY_RUN_CONTRACT_NAME,
        )

    handler = execution_handler or execute_daily_briefing_dry_run
    return _attach_execution_contract_metadata(
        handler(
            runtime_config=runtime_config,
            prompt=normalized_prompt,
            serial_mode=normalized_serial_mode,
            full_window=normalized_full_window,
            max_batches=_normalize_positive_int(max_batches, default=2),
            max_cumulative_tokens=_normalize_optional_positive_int(max_cumulative_tokens),
        ),
        runtime_config=runtime_config,
        tool_name=LEGACY_DAILY_BRIEFING_DRY_RUN_TOOL,
        contract_name=DAILY_BRIEFING_DRY_RUN_CONTRACT_NAME,
    )


def execute_actuation_adapter_data(
    *,
    runtime_config: dict,
    adapter_name: str,
    operation: str,
    approval_token: dict | None,
    execution_handler=None,
) -> dict:
    """返回 actuation adapter PoC 执行的稳定 payload。"""
    if not str(adapter_name or "").strip():
        return _attach_execution_contract_metadata(
            {
                "status": "invalid_input",
                "reason": "adapter_name_required",
            },
            runtime_config=runtime_config,
            tool_name="execute_actuation_adapter",
            contract_name=EXECUTE_ACTUATION_ADAPTER_CONTRACT_NAME,
        )
    if not str(operation or "").strip():
        return _attach_execution_contract_metadata(
            {
                "status": "invalid_input",
                "reason": "operation_required",
            },
            runtime_config=runtime_config,
            tool_name="execute_actuation_adapter",
            contract_name=EXECUTE_ACTUATION_ADAPTER_CONTRACT_NAME,
        )
    handler = execution_handler or execute_actuation_adapter
    return _attach_execution_contract_metadata(
        cast(Any, handler)(
            runtime_config=runtime_config,
            adapter_name=str(adapter_name or "").strip(),
            operation=str(operation or "").strip(),
            approval_token=dict(approval_token or {}),
        ),
        runtime_config=runtime_config,
        tool_name="execute_actuation_adapter",
        contract_name=EXECUTE_ACTUATION_ADAPTER_CONTRACT_NAME,
    )


def request_parent_side_effect_approval_data(
    *,
    runtime_config: dict,
    parent_run_id: str,
    requested_side_effects: list[str] | str,
    principal_id: str = "",
    capability_profile: str = "",
    cockpit_name: str = "",
    session_id: str = "",
    approval_handler=None,
) -> dict:
    """返回 parent side-effect 审批 bundle 的稳定 payload。"""
    normalized_parent_run_id = str(parent_run_id or "").strip()
    if not normalized_parent_run_id:
        return _attach_shared_contract_metadata(
            {
                "status": "missing_input",
                "missing_input_failure": {"status": "missing_input", "reason": "parent_run_id_required"},
            },
            runtime_config=runtime_config,
            tool_name="request_parent_side_effect_approval",
            contract_name=PARENT_SIDE_EFFECT_APPROVAL_BUNDLE_CONTRACT_NAME,
            tool_access="approval_request",
        )
    handler = approval_handler or request_parent_side_effect_approval
    handler_kwargs = {
        "runtime_config": runtime_config,
        "parent_run_id": normalized_parent_run_id,
        "requested_side_effects": requested_side_effects,
    }
    handler_kwargs = _maybe_attach_session_kwargs(
        handler_kwargs,
        principal_id=principal_id,
        capability_profile=capability_profile,
        cockpit_name=cockpit_name,
        session_id=session_id,
    )
    return _attach_shared_contract_metadata(
        cast(Any, handler)(**handler_kwargs),
        runtime_config=runtime_config,
        tool_name="request_parent_side_effect_approval",
        contract_name=PARENT_SIDE_EFFECT_APPROVAL_BUNDLE_CONTRACT_NAME,
        tool_access="approval_request",
    )


def execute_approved_parent_side_effects_data(
    *,
    runtime_config: dict,
    parent_run_id: str,
    approval_verdict: dict | None,
    execution_lease: dict | None,
    principal_id: str = "",
    capability_profile: str = "",
    cockpit_name: str = "",
    session_id: str = "",
    execution_handler=None,
) -> dict:
    """返回 approval-gated parent side-effect 执行的稳定 payload。"""
    normalized_parent_run_id = str(parent_run_id or "").strip()
    if not normalized_parent_run_id:
        return _attach_execution_contract_metadata(
            {
                "status": "invalid_input",
                "reason": "parent_run_id_required",
            },
            runtime_config=runtime_config,
            tool_name="execute_approved_parent_side_effects",
            contract_name=APPROVED_PARENT_SIDE_EFFECT_EXECUTION_CONTRACT_NAME,
        )
    gate_block = _execute_approved_gate_block(
        approval_verdict=approval_verdict,
        execution_lease=execution_lease,
        tool_name="execute_approved_parent_side_effects",
        contract_name=APPROVED_PARENT_SIDE_EFFECT_EXECUTION_CONTRACT_NAME,
        runtime_config=runtime_config,
        request_id="",
        write_lane="parent_side_effects",
        parent_run_id=normalized_parent_run_id,
        required_operation="",
    )
    if gate_block is not None:
        return gate_block
    if not _approval_context_has_reviewer(approval_verdict):
        return _missing_reviewed_by_execution_payload(
            runtime_config=runtime_config,
            tool_name="execute_approved_parent_side_effects",
            contract_name=APPROVED_PARENT_SIDE_EFFECT_EXECUTION_CONTRACT_NAME,
        )
    handler = execution_handler or execute_approved_parent_side_effects
    handler_kwargs = {
        "runtime_config": runtime_config,
        "parent_run_id": normalized_parent_run_id,
        "approval_verdict": dict(approval_verdict or {}),
        "execution_lease": dict(execution_lease or {}),
    }
    handler_kwargs = _maybe_attach_session_kwargs(
        handler_kwargs,
        principal_id=principal_id,
        capability_profile=capability_profile,
        cockpit_name=cockpit_name,
        session_id=session_id,
    )
    return _attach_execution_contract_metadata(
        cast(Any, handler)(**handler_kwargs),
        runtime_config=runtime_config,
        tool_name="execute_approved_parent_side_effects",
        contract_name=APPROVED_PARENT_SIDE_EFFECT_EXECUTION_CONTRACT_NAME,
    )


def preview_parent_kb_reconcile_data(
    *,
    runtime_config: dict,
    parent_run_id: str,
    principal_id: str = "",
    capability_profile: str = "",
    cockpit_name: str = "",
    session_id: str = "",
    preview_handler=None,
) -> dict:
    """返回 parent KB reconcile preview 与审批 bundle。"""
    normalized_parent_run_id = str(parent_run_id or "").strip()
    if not normalized_parent_run_id:
        return _attach_shared_contract_metadata(
            {
                "status": "missing_input",
                "missing_input_failure": {"status": "missing_input", "reason": "parent_run_id_required"},
            },
            runtime_config=runtime_config,
            tool_name="preview_parent_kb_reconcile",
            contract_name=PARENT_KB_RECONCILE_APPROVAL_BUNDLE_CONTRACT_NAME,
            tool_access="approval_request",
        )
    handler = preview_handler or preview_parent_kb_reconcile
    handler_kwargs = {
        "runtime_config": runtime_config,
        "parent_run_id": normalized_parent_run_id,
    }
    handler_kwargs = _maybe_attach_session_kwargs(
        handler_kwargs,
        principal_id=principal_id,
        capability_profile=capability_profile,
        cockpit_name=cockpit_name,
        session_id=session_id,
    )
    return _attach_shared_contract_metadata(
        cast(Any, handler)(**handler_kwargs),
        runtime_config=runtime_config,
        tool_name="preview_parent_kb_reconcile",
        contract_name=PARENT_KB_RECONCILE_APPROVAL_BUNDLE_CONTRACT_NAME,
        tool_access="approval_request",
    )


def execute_approved_parent_kb_reconcile_data(
    *,
    runtime_config: dict,
    parent_run_id: str,
    approval_verdict: dict | None,
    execution_lease: dict | None,
    principal_id: str = "",
    capability_profile: str = "",
    cockpit_name: str = "",
    session_id: str = "",
    execution_handler=None,
) -> dict:
    """返回 approval-gated parent KB reconcile 执行 payload。"""
    normalized_parent_run_id = str(parent_run_id or "").strip()
    if not normalized_parent_run_id:
        return _attach_execution_contract_metadata(
            {
                "status": "invalid_input",
                "reason": "parent_run_id_required",
            },
            runtime_config=runtime_config,
            tool_name="execute_approved_parent_kb_reconcile",
            contract_name=APPROVED_PARENT_KB_RECONCILE_EXECUTION_CONTRACT_NAME,
        )
    gate_block = _execute_approved_gate_block(
        approval_verdict=approval_verdict,
        execution_lease=execution_lease,
        tool_name="execute_approved_parent_kb_reconcile",
        contract_name=APPROVED_PARENT_KB_RECONCILE_EXECUTION_CONTRACT_NAME,
        runtime_config=runtime_config,
        request_id="",
        write_lane="parent_kb_reconcile",
        parent_run_id=normalized_parent_run_id,
        required_operation="kb_reconcile",
    )
    if gate_block is not None:
        return gate_block
    if not _approval_context_has_reviewer(approval_verdict):
        return _missing_reviewed_by_execution_payload(
            runtime_config=runtime_config,
            tool_name="execute_approved_parent_kb_reconcile",
            contract_name=APPROVED_PARENT_KB_RECONCILE_EXECUTION_CONTRACT_NAME,
        )
    handler = execution_handler or execute_approved_parent_kb_reconcile
    handler_kwargs = {
        "runtime_config": runtime_config,
        "parent_run_id": normalized_parent_run_id,
        "approval_verdict": dict(approval_verdict or {}),
        "execution_lease": dict(execution_lease or {}),
    }
    handler_kwargs = _maybe_attach_session_kwargs(
        handler_kwargs,
        principal_id=principal_id,
        capability_profile=capability_profile,
        cockpit_name=cockpit_name,
        session_id=session_id,
    )
    return _attach_execution_contract_metadata(
        cast(Any, handler)(**handler_kwargs),
        runtime_config=runtime_config,
        tool_name="execute_approved_parent_kb_reconcile",
        contract_name=APPROVED_PARENT_KB_RECONCILE_EXECUTION_CONTRACT_NAME,
    )


def preview_taskforge_inbox_batch_apply_data(
    *,
    runtime_config: dict,
    limit: int = 20,
    accept_threshold: int = 85,
    principal_id: str = "",
    capability_profile: str = "",
    cockpit_name: str = "",
    session_id: str = "",
    preview_handler=None,
) -> dict:
    """Return the approval bundle for TaskForge inbox batch apply."""
    handler = preview_handler or preview_taskforge_inbox_batch_apply
    handler_kwargs = {
        "runtime_config": runtime_config,
        "limit": _normalize_limit(limit),
        "accept_threshold": max(int(accept_threshold or 85), 0),
    }
    handler_kwargs = _maybe_attach_session_kwargs(
        handler_kwargs,
        principal_id=principal_id,
        capability_profile=capability_profile,
        cockpit_name=cockpit_name,
        session_id=session_id,
    )
    return _attach_shared_contract_metadata(
        cast(Any, handler)(**handler_kwargs),
        runtime_config=runtime_config,
        tool_name="preview_taskforge_inbox_batch_apply",
        contract_name=TASKFORGE_INBOX_BATCH_APPLY_APPROVAL_BUNDLE_CONTRACT_NAME,
        tool_access="preview_only",
    )


def execute_approved_taskforge_inbox_batch_apply_data(
    *,
    runtime_config: dict,
    parent_run_id: str,
    approval_verdict: dict | None,
    execution_lease: dict | None,
    principal_id: str = "",
    capability_profile: str = "",
    cockpit_name: str = "",
    session_id: str = "",
    execution_handler=None,
) -> dict:
    """Return the execution payload for TaskForge inbox batch apply."""
    normalized_parent_run_id = str(parent_run_id or "").strip()
    if not normalized_parent_run_id:
        return _attach_execution_contract_metadata(
            {
                "status": "invalid_input",
                "reason": "parent_run_id_required",
            },
            runtime_config=runtime_config,
            tool_name="execute_approved_taskforge_inbox_batch_apply",
            contract_name=APPROVED_TASKFORGE_INBOX_BATCH_APPLY_EXECUTION_CONTRACT_NAME,
        )
    gate_block = _execute_approved_gate_block(
        approval_verdict=approval_verdict,
        execution_lease=execution_lease,
        tool_name="execute_approved_taskforge_inbox_batch_apply",
        contract_name=APPROVED_TASKFORGE_INBOX_BATCH_APPLY_EXECUTION_CONTRACT_NAME,
        runtime_config=runtime_config,
        request_id="",
        write_lane="taskforge_inbox_batch",
        parent_run_id=normalized_parent_run_id,
        required_operation="apply_inbox_batch",
    )
    if gate_block is not None:
        return gate_block
    if not _approval_context_has_reviewer(approval_verdict):
        return _missing_reviewed_by_execution_payload(
            runtime_config=runtime_config,
            tool_name="execute_approved_taskforge_inbox_batch_apply",
            contract_name=APPROVED_TASKFORGE_INBOX_BATCH_APPLY_EXECUTION_CONTRACT_NAME,
        )
    handler = execution_handler or execute_approved_taskforge_inbox_batch_apply
    handler_kwargs = {
        "runtime_config": runtime_config,
        "parent_run_id": normalized_parent_run_id,
        "approval_verdict": dict(approval_verdict or {}),
        "execution_lease": dict(execution_lease or {}),
    }
    handler_kwargs = _maybe_attach_session_kwargs(
        handler_kwargs,
        principal_id=principal_id,
        capability_profile=capability_profile,
        cockpit_name=cockpit_name,
        session_id=session_id,
    )
    return _attach_execution_contract_metadata(
        cast(Any, handler)(**handler_kwargs),
        runtime_config=runtime_config,
        tool_name="execute_approved_taskforge_inbox_batch_apply",
        contract_name=APPROVED_TASKFORGE_INBOX_BATCH_APPLY_EXECUTION_CONTRACT_NAME,
    )


def cancel_parent_write_request_data(
    *,
    runtime_config: dict,
    request_id: str,
    lane: str = "",
    reason: str = "",
    principal_id: str = "",
    capability_profile: str = "",
    cockpit_name: str = "",
    session_id: str = "",
    cancellation_handler=None,
) -> dict:
    """返回取消 pending bounded write request 的稳定 payload。"""
    normalized_request_id = str(request_id or "").strip()
    if not normalized_request_id:
        return _attach_execution_contract_metadata(
            {
                "status": "invalid_input",
                "reason": "request_id_required",
            },
            runtime_config=runtime_config,
            tool_name="cancel_parent_write_request",
            contract_name=CONTROL_PLANE_WRITE_REQUEST_CANCELLATION_CONTRACT_NAME,
        )
    handler = cancellation_handler or cancel_parent_write_request
    handler_kwargs = {
        "runtime_config": runtime_config,
        "request_id": normalized_request_id,
        "lane": str(lane or "").strip(),
        "reason": str(reason or "").strip(),
    }
    handler_kwargs = _maybe_attach_session_kwargs(
        handler_kwargs,
        principal_id=principal_id,
        capability_profile=capability_profile,
        cockpit_name=cockpit_name,
        session_id=session_id,
    )
    return _attach_execution_contract_metadata(
        cast(Any, handler)(**handler_kwargs),
        runtime_config=runtime_config,
        tool_name="cancel_parent_write_request",
        contract_name=CONTROL_PLANE_WRITE_REQUEST_CANCELLATION_CONTRACT_NAME,
    )


def inspect_parent_approval_ledger_data(
    *,
    runtime_config: dict,
    lane: str = "",
    parent_run_id: str = "",
    limit: int = 20,
    ledger_handler=None,
) -> dict:
    """返回 bounded write approval ledger 读模型。"""
    if ledger_handler is None:
        from solo_agent.control_plane.operator_workflow_owner import inspect_parent_approval_ledger as handler
    else:
        handler = ledger_handler
    return _attach_shared_contract_metadata(
        handler(
            runtime_config=runtime_config,
            lane=lane,
            parent_run_id=parent_run_id,
            limit=_normalize_limit(limit),
        ),
        runtime_config=runtime_config,
        tool_name="inspect_parent_approval_ledger",
        contract_name=PARENT_APPROVAL_LEDGER_CONTRACT_NAME,
        tool_access="read_only",
    )


def inspect_parent_execution_receipts_data(
    *,
    runtime_config: dict,
    lane: str = "",
    parent_run_id: str = "",
    limit: int = 20,
    receipts_handler=None,
) -> dict:
    """返回 bounded write execution receipt 读模型。"""
    if receipts_handler is None:
        from solo_agent.control_plane.operator_workflow_owner import inspect_parent_execution_receipts as handler
    else:
        handler = receipts_handler
    return _attach_shared_contract_metadata(
        handler(
            runtime_config=runtime_config,
            lane=lane,
            parent_run_id=parent_run_id,
            limit=_normalize_limit(limit),
        ),
        runtime_config=runtime_config,
        tool_name="inspect_parent_execution_receipts",
        contract_name=PARENT_EXECUTION_RECEIPTS_CONTRACT_NAME,
        tool_access="read_only",
    )


def preview_world_intelligence_governance_actions_data(
    *,
    runtime_config: dict | None = None,
    fact_db_path: str = "",
    actions: list[dict] | None = None,
    principal_id: str = "",
    capability_profile: str = "",
    cockpit_name: str = "",
    session_id: str = "",
    preview_handler=None,
) -> dict:
    """返回情报治理动作 preview 读模型（含 approval bundle）。"""
    handler = preview_handler or _execution_preview_governance
    resolved_fact_db_path = str(fact_db_path or "").strip() or _extract_fact_db_path(runtime_config)
    handler_kwargs = {
        "runtime_config": dict(runtime_config or {}),
        "fact_db_path": resolved_fact_db_path,
        "actions": [dict(item) for item in list(actions or [])],
    }
    handler_kwargs = _maybe_attach_session_kwargs(
        handler_kwargs,
        principal_id=principal_id,
        capability_profile=capability_profile,
        cockpit_name=cockpit_name,
        session_id=session_id,
    )
    return _attach_shared_contract_metadata(
        cast(Any, handler)(**handler_kwargs),
        runtime_config=dict(runtime_config or {}),
        tool_name="preview_world_intelligence_governance_actions",
        contract_name=PREVIEW_WORLD_INTELLIGENCE_GOVERNANCE_ACTIONS_CONTRACT_NAME,
        tool_access="approval_request",
    )


def execute_approved_world_intelligence_governance_actions_data(
    *,
    runtime_config: dict | None = None,
    fact_db_path: str = "",
    request_id: str,
    reviewed_by: str,
    reason: str,
    actions: list[dict] | None = None,
    approval_verdict: dict | None = None,
    execution_lease: dict | None = None,
    principal_id: str = "",
    capability_profile: str = "",
    cockpit_name: str = "",
    session_id: str = "",
    execution_handler=None,
) -> dict:
    """通过 control-plane bounded write lane 执行已审批的情报治理动作。"""
    if not str(reviewed_by or "").strip():
        return _missing_reviewed_by_execution_payload(
            runtime_config=dict(runtime_config or {}),
            tool_name="execute_approved_world_intelligence_governance_actions",
            contract_name=EXECUTE_APPROVED_WORLD_INTELLIGENCE_GOVERNANCE_ACTIONS_CONTRACT_NAME,
        )
    gate_block = _execute_approved_gate_block(
        approval_verdict=approval_verdict,
        execution_lease=execution_lease,
        tool_name="execute_approved_world_intelligence_governance_actions",
        contract_name=EXECUTE_APPROVED_WORLD_INTELLIGENCE_GOVERNANCE_ACTIONS_CONTRACT_NAME,
        runtime_config=dict(runtime_config or {}),
        request_id=str(request_id or "").strip(),
        fact_db_path=str(fact_db_path or "").strip(),
        write_lane="world_intelligence_governance",
        required_operation="apply_governance_actions",
    )
    if gate_block is not None:
        return gate_block
    handler = execution_handler or _execution_execute_governance
    resolved_fact_db_path = str(fact_db_path or "").strip() or _extract_fact_db_path(runtime_config)
    handler_kwargs = {
        "runtime_config": dict(runtime_config or {}),
        "fact_db_path": resolved_fact_db_path,
        "request_id": request_id,
        "reviewed_by": reviewed_by,
        "reason": reason,
        "actions": [dict(item) for item in list(actions or [])],
        "approval_verdict": dict(approval_verdict or {}),
        "execution_lease": dict(execution_lease or {}),
    }
    handler_kwargs = _maybe_attach_session_kwargs(
        handler_kwargs,
        principal_id=principal_id,
        capability_profile=capability_profile,
        cockpit_name=cockpit_name,
        session_id=session_id,
    )
    return _attach_execution_contract_metadata(
        cast(Any, handler)(**handler_kwargs),
        runtime_config=dict(runtime_config or {}),
        tool_name="execute_approved_world_intelligence_governance_actions",
        contract_name=EXECUTE_APPROVED_WORLD_INTELLIGENCE_GOVERNANCE_ACTIONS_CONTRACT_NAME,
    )


def inspect_world_intelligence_governance_action_receipts_data(
    *,
    runtime_config: dict | None = None,
    fact_db_path: str = "",
    request_id: str = "",
    limit: int = 10,
    receipts_handler=None,
) -> dict:
    """读取情报治理动作 receipts。"""
    handler = receipts_handler or inspect_world_intelligence_governance_action_receipts
    resolved_fact_db_path = str(fact_db_path or "").strip() or _extract_fact_db_path(runtime_config)
    return _attach_shared_contract_metadata(
        cast(Any, handler)(
            resolved_fact_db_path,
            request_id=request_id,
            limit=_normalize_limit(limit),
        ),
        runtime_config=dict(runtime_config or {}),
        tool_name="inspect_world_intelligence_governance_action_receipts",
        contract_name=WORLD_INTELLIGENCE_GOVERNANCE_ACTION_RECEIPTS_CONTRACT_NAME,
        tool_access="read_only",
    )


def preview_world_intelligence_batch_actions_data(
    *,
    runtime_config: dict | None = None,
    fact_db_path: str = "",
    actions: list[dict] | None = None,
    detail_mode: str = "compact",
    sample_limit: int = 10,
    principal_id: str = "",
    capability_profile: str = "",
    cockpit_name: str = "",
    session_id: str = "",
    preview_handler=None,
) -> dict:
    """返回情报层批量处置 preview 读模型。"""
    handler = preview_handler or preview_world_intelligence_batch_actions
    resolved_fact_db_path = str(fact_db_path or "").strip() or _extract_fact_db_path(runtime_config)
    return _attach_shared_contract_metadata(
        cast(Any, handler)(
            resolved_fact_db_path,
            actions=[dict(item) for item in list(actions or [])],
            actor=str(principal_id or cockpit_name or "").strip(),
            detail_mode=str(detail_mode or "compact").strip(),
            sample_limit=_normalize_positive_int(sample_limit, default=10),
        ),
        runtime_config=dict(runtime_config or {}),
        tool_name="preview_world_intelligence_batch_actions",
        contract_name=PREVIEW_WORLD_INTELLIGENCE_BATCH_ACTIONS_CONTRACT_NAME,
        tool_access="preview_only",
    )


def list_intelligence_event_ids_data(
    *,
    runtime_config: dict | None = None,
    fact_db_path: str = "",
    before: str = "",
    after: str = "",
    timezone: str = "Asia/Shanghai",
    state_filter: str = "unread",
    category_filter: str = "",
    source_filter: str = "",
    importance_filter: str = "",
    attention_tier_filter: str = "",
    limit: int = 100,
    offset: int = 0,
    list_handler=None,
) -> dict:
    """返回按结构化时间/状态筛选的轻量情报事件 ID 列表。"""
    handler = list_handler or list_world_intelligence_event_ids
    resolved_fact_db_path = str(fact_db_path or "").strip() or _extract_fact_db_path(runtime_config)
    return _attach_shared_contract_metadata(
        cast(Any, handler)(
            resolved_fact_db_path,
            before=str(before or "").strip(),
            after=str(after or "").strip(),
            timezone=str(timezone or "Asia/Shanghai").strip(),
            state_filter=str(state_filter or "unread").strip(),
            category_filter=str(category_filter or "").strip(),
            source_filter=str(source_filter or "").strip(),
            importance_filter=str(importance_filter or "").strip(),
            attention_tier_filter=str(attention_tier_filter or "").strip(),
            limit=_normalize_limit(limit),
            offset=max(int(offset or 0), 0),
        ),
        runtime_config=dict(runtime_config or {}),
        tool_name="list_intelligence_event_ids",
        contract_name=WORLD_INTELLIGENCE_EVENT_ID_LIST_CONTRACT_NAME,
        tool_access="read_only",
    )


def list_intelligence_event_titles_data(
    *,
    runtime_config: dict | None = None,
    fact_db_path: str = "",
    state_filter: str = "unread",
    sort_by: str = "sort_time",
    category_filter: str = "",
    source_filter: str = "",
    importance_filter: str = "",
    attention_tier_filter: str = "",
    limit: int = 100,
    offset: int = 0,
    list_handler=None,
) -> dict:
    """返回用于重复巡查的轻量情报事件标题列表。"""
    handler = list_handler or list_world_intelligence_event_titles
    resolved_fact_db_path = str(fact_db_path or "").strip() or _extract_fact_db_path(runtime_config)
    return _attach_shared_contract_metadata(
        cast(Any, handler)(
            resolved_fact_db_path,
            state_filter=str(state_filter or "unread").strip(),
            sort_by=str(sort_by or "sort_time").strip(),
            category_filter=str(category_filter or "").strip(),
            source_filter=str(source_filter or "").strip(),
            importance_filter=str(importance_filter or "").strip(),
            attention_tier_filter=str(attention_tier_filter or "").strip(),
            limit=_normalize_limit(limit),
            offset=max(int(offset or 0), 0),
        ),
        runtime_config=dict(runtime_config or {}),
        tool_name="list_intelligence_event_titles",
        contract_name=WORLD_INTELLIGENCE_EVENT_TITLE_LIST_CONTRACT_NAME,
        tool_access="read_only",
    )


def execute_approved_world_intelligence_batch_actions_data(
    *,
    runtime_config: dict | None = None,
    fact_db_path: str = "",
    request_id: str,
    reviewed_by: str,
    reason: str,
    actions: list[dict] | None = None,
    approval_verdict: dict | None = None,
    execution_lease: dict | None = None,
    principal_id: str = "",
    capability_profile: str = "",
    cockpit_name: str = "",
    session_id: str = "",
    execution_handler=None,
) -> dict:
    """返回情报层批量处置 execute payload。"""
    normalized_actions = [dict(item) for item in list(actions or [])]
    if not str(reviewed_by or "").strip():
        return _missing_reviewed_by_execution_payload(
            runtime_config=dict(runtime_config or {}),
            tool_name="execute_approved_world_intelligence_batch_actions",
            contract_name=EXECUTE_APPROVED_WORLD_INTELLIGENCE_BATCH_ACTIONS_CONTRACT_NAME,
        )
    if _world_intelligence_batch_actions_include_governance(normalized_actions):
        return _attach_execution_contract_metadata(
            {
                "status": "blocked",
                "mode": "execute",
                "reason": "governance_action_requires_governance_lane",
                "request_id": str(request_id or "").strip(),
                "reviewed_by": str(reviewed_by or "").strip(),
                "governance_action_types": _world_intelligence_batch_governance_action_types(normalized_actions),
                "suggested_tools": [
                    "preview_world_intelligence_governance_actions",
                    "execute_approved_world_intelligence_governance_actions",
                ],
                "items": [
                    {
                        "action_type": str(action.get("action_type") or "").strip(),
                        "status": "blocked",
                        "reason": "governance_action_requires_governance_lane",
                    }
                    for action in normalized_actions
                    if _world_intelligence_batch_actions_include_governance([action])
                ],
            },
            runtime_config=dict(runtime_config or {}),
            tool_name="execute_approved_world_intelligence_batch_actions",
            contract_name=EXECUTE_APPROVED_WORLD_INTELLIGENCE_BATCH_ACTIONS_CONTRACT_NAME,
        )
    handler = execution_handler or execute_approved_world_intelligence_batch_actions
    resolved_fact_db_path = str(fact_db_path or "").strip() or _extract_fact_db_path(runtime_config)
    return _attach_execution_contract_metadata(
        cast(Any, handler)(
            resolved_fact_db_path,
            request_id=str(request_id or "").strip(),
            reviewed_by=str(reviewed_by or "").strip(),
            reason=str(reason or "").strip(),
            actions=normalized_actions,
        ),
        runtime_config=dict(runtime_config or {}),
        tool_name="execute_approved_world_intelligence_batch_actions",
        contract_name=EXECUTE_APPROVED_WORLD_INTELLIGENCE_BATCH_ACTIONS_CONTRACT_NAME,
    )


def _world_intelligence_batch_actions_include_governance(actions: list[dict]) -> bool:
    return bool(_world_intelligence_batch_governance_action_types(actions))


def _world_intelligence_batch_governance_action_types(actions: list[dict]) -> list[str]:
    governance_action_types = {
        "merge",
        "relink_as_increment",
        "dismiss_duplicate_candidate",
        "resolve_duplicate_candidate",
        "reject_suggestion",
        "accept_suggestion",
    }
    return sorted(
        {
            str(action.get("action_type") or "").strip()
            for action in actions
            if str(action.get("action_type") or "").strip() in governance_action_types
        }
    )


def inspect_world_intelligence_batch_action_receipts_data(
    *,
    runtime_config: dict | None = None,
    fact_db_path: str = "",
    request_id: str = "",
    limit: int = 20,
    receipts_handler=None,
) -> dict:
    """返回情报层批量处置 receipt 读模型。"""
    handler = receipts_handler or inspect_world_intelligence_batch_action_receipts
    resolved_fact_db_path = str(fact_db_path or "").strip() or _extract_fact_db_path(runtime_config)
    return _attach_shared_contract_metadata(
        handler(
            resolved_fact_db_path,
            request_id=str(request_id or "").strip(),
            limit=_normalize_limit(limit),
        ),
        runtime_config=dict(runtime_config or {}),
        tool_name="inspect_world_intelligence_batch_action_receipts",
        contract_name=WORLD_INTELLIGENCE_BATCH_ACTION_RECEIPTS_CONTRACT_NAME,
        tool_access="read_only",
    )


def control_plane_operator_actions_data(
    *,
    runtime_config: dict,
    limit: int = 10,
    actions_handler=None,
) -> dict:
    """返回 operator bounded write action cockpit。"""
    if actions_handler is None:
        from solo_agent.control_plane.operator_workflow_owner import control_plane_operator_actions as handler
    else:
        handler = actions_handler
    return _attach_shared_contract_metadata(
        handler(
            runtime_config=runtime_config,
            limit=_normalize_limit(limit),
        ),
        runtime_config=runtime_config,
        tool_name="control_plane_operator_actions",
        contract_name=CONTROL_PLANE_OPERATOR_ACTIONS_CONTRACT_NAME,
        tool_access="read_only",
    )


def control_plane_guided_workflow_data(
    *,
    runtime_config: dict,
    limit: int = 10,
    workflow_handler=None,
) -> dict:
    """返回 operator guided workflow 读模型。"""
    if workflow_handler is None:
        from solo_agent.control_plane.operator_workflow_owner import control_plane_guided_workflow as handler
    else:
        handler = workflow_handler
    return _attach_shared_contract_metadata(
        handler(
            runtime_config=runtime_config,
            limit=_normalize_limit(limit),
        ),
        runtime_config=runtime_config,
        tool_name="control_plane_guided_workflow",
        contract_name=CONTROL_PLANE_GUIDED_WORKFLOW_CONTRACT_NAME,
        tool_access="read_only",
    )


def control_plane_batch_governance_data(
    *,
    runtime_config: dict,
    limit: int = 10,
    lease_warning_minutes: int = 30,
    governance_handler=None,
) -> dict:
    """返回按 lane 聚合的 operator batch governance 读模型。"""
    if governance_handler is None:
        from solo_agent.control_plane.operator_workflow_owner import control_plane_batch_governance as handler
    else:
        handler = governance_handler
    return _attach_shared_contract_metadata(
        handler(
            runtime_config=runtime_config,
            limit=_normalize_limit(limit),
            lease_warning_minutes=_normalize_positive_int(lease_warning_minutes, default=30),
        ),
        runtime_config=runtime_config,
        tool_name="control_plane_batch_governance",
        contract_name=CONTROL_PLANE_BATCH_GOVERNANCE_CONTRACT_NAME,
        tool_access="read_only",
    )


def control_plane_operator_gate_data(
    *,
    runtime_config: dict,
    profile: str = "metadata-only",
    max_gap_hours: int = 28,
    principal_id: str = "",
    capability_profile: str = "",
    cockpit_name: str = "",
    session_id: str = "",
    gate_handler=None,
) -> dict:
    """返回 control-plane operator gate 的稳定读模型。
    """
    normalized_profile = str(profile or "metadata-only").strip() or "metadata-only"
    normalized_max_gap_hours = _normalize_positive_int(max_gap_hours, default=28)
    if normalized_profile != "metadata-only":
        raise ValueError(f"未知的 control-plane gate profile: {normalized_profile}")

    if gate_handler is None:
        from solo_agent.control_plane.gate import run_local_operator_gate

        gate_handler = run_local_operator_gate
    handler_kwargs = {
        "runtime_config": runtime_config,
        "profile": normalized_profile,
        "max_gap_hours": normalized_max_gap_hours,
    }
    handler_kwargs = _maybe_attach_session_kwargs(
        handler_kwargs,
        principal_id=principal_id,
        capability_profile=capability_profile,
        cockpit_name=cockpit_name,
        session_id=session_id,
    )
    return _attach_operator_surface_metadata(
        gate_handler(**handler_kwargs),
        runtime_config=runtime_config,
        tool_name="control_plane_operator_gate",
        tool_access="read_only",
    )


def command_center_bundle_data(
    *,
    runtime_config: dict,
    artifact_root: str = "",
    principal_id: str = "",
    capability_profile: str = "",
    cockpit_name: str = "",
    session_id: str = "",
    limit: int = 5,
    max_gap_hours: int = 28,
    bundle_handler=None,
) -> dict:
    """返回 Wave 4 command center 的稳定读模型。"""
    handler = bundle_handler or build_command_center_bundle
    return _attach_shared_contract_metadata(
        handler(
            runtime_config=runtime_config,
            artifact_root=str(artifact_root or "").strip(),
            principal_id=str(principal_id or "").strip(),
            capability_profile=str(capability_profile or "").strip(),
            cockpit_name=str(cockpit_name or "").strip(),
            session_id=str(session_id or "").strip(),
            limit=_normalize_limit(limit),
            max_gap_hours=_normalize_positive_int(max_gap_hours, default=28),
        ),
        runtime_config=runtime_config,
        tool_name="command_center_bundle",
        contract_name=COMMAND_CENTER_BUNDLE_CONTRACT_NAME,
        tool_access="read_only",
    )


def subsystem_inventory_data(
    *,
    runtime_config: dict | None = None,
    inventory_builder=None,
) -> dict:
    """Return the read-only Agent cockpit subsystem inventory."""
    builder = inventory_builder or build_subsystem_inventory_payload
    return _attach_shared_contract_metadata(
        builder(),
        runtime_config=runtime_config,
        tool_name="subsystem_inventory",
        contract_name=SUBSYSTEM_INVENTORY_CONTRACT_NAME,
        tool_access="read_only",
    )


def action_catalog_data(
    *,
    runtime_config: dict | None = None,
    capability_profile: str = "",
    cockpit_name: str = "",
    principal_id: str = "",
    session_id: str = "",
    catalog_builder=None,
) -> dict:
    """Return the read-only Agent cockpit action catalog."""
    builder = catalog_builder or build_action_catalog_payload
    return _attach_shared_contract_metadata(
        builder(
            capability_profile=str(capability_profile or "").strip(),
            cockpit_name=str(cockpit_name or "").strip(),
            principal_id=str(principal_id or "").strip(),
            session_id=str(session_id or "").strip(),
        ),
        runtime_config=runtime_config,
        tool_name="action_catalog",
        contract_name=ACTION_CATALOG_CONTRACT_NAME,
        tool_access="read_only",
    )


def session_start_bundle_data(
    *,
    runtime_config: dict | None = None,
    artifact_root: str = "",
    principal_id: str = "",
    capability_profile: str = "",
    cockpit_name: str = "",
    session_id: str = "",
    limit: int = 5,
    max_gap_hours: int = 28,
    bundle_handler=None,
    inventory_builder=None,
    action_summary_builder=None,
) -> dict:
    """Return the L0 read-only session start bundle for Agent cockpit clients."""
    config = dict(runtime_config or {})
    identity_missing = not bool(str(principal_id or "").strip())
    inventory = (inventory_builder or build_subsystem_inventory_payload)()
    action_summary = (action_summary_builder or build_session_action_summary_payload)(
        capability_profile=str(capability_profile or "").strip(),
        cockpit_name=str(cockpit_name or "").strip(),
        principal_id=str(principal_id or "").strip(),
        session_id=str(session_id or "").strip(),
    )
    command_center = (bundle_handler or build_command_center_bundle)(
        runtime_config=config,
        artifact_root=str(artifact_root or "").strip(),
        principal_id=str(principal_id or "").strip(),
        capability_profile=str(capability_profile or "").strip(),
        cockpit_name=str(cockpit_name or "").strip(),
        session_id=str(session_id or "").strip(),
        limit=_normalize_limit(limit),
        max_gap_hours=_normalize_positive_int(max_gap_hours, default=28),
    )
    permission_summary = dict(action_summary.get("profile_permission_summary", {}) or {})
    permission_summary["identity_missing"] = identity_missing
    if identity_missing:
        permission_summary["identity_reason"] = "identity_missing"
    operator_gate = dict(command_center.get("operator_gate", {}) or {})
    payload = {
        "status": "ok",
        "contract_name": SESSION_START_BUNDLE_CONTRACT_NAME,
        "session_bootstrap": dict(command_center.get("session_bootstrap", {}) or {}),
        "session_context": {
            "principal_id": str(principal_id or "").strip(),
            "capability_profile": str(capability_profile or "").strip(),
            "cockpit_name": str(cockpit_name or "").strip(),
            "session_id": str(session_id or "").strip(),
            "identity_missing": identity_missing,
        },
        "subsystem_inventory": inventory,
        "action_catalog_summary": dict(action_summary.get("summary", {}) or {}),
        "profile_permission_summary": permission_summary,
        "operator_gate_summary": dict(operator_gate.get("summary", {}) or {}),
        "capability_gate_summary": list(action_summary.get("capability_gate_summary", []) or []),
        "gate_summary_by_state": dict(action_summary.get("gate_summary_by_state", {}) or {}),
        "blocked_write_capabilities": list(action_summary.get("blocked_write_capabilities", []) or []),
        "next_required_approvals": list(action_summary.get("next_required_approvals", []) or []),
        "identity_required_capabilities": list(action_summary.get("identity_required_capabilities", []) or []),
        "safe_preview_capabilities": list(action_summary.get("safe_preview_capabilities", []) or []),
        "next_safe_actions": list(action_summary.get("next_safe_actions", []) or []),
        "pending_approvals_entrypoints": _build_pending_approvals_entrypoints(command_center),
        "recent_receipts_entrypoints": _build_recent_receipts_entrypoints(),
        "recovery_candidates_entrypoints": _build_recovery_entrypoints(command_center),
        "cognition_status_sources": {
            "command_center_bundle": {
                "status": str(command_center.get("status", "") or "unknown"),
                "frontdoor": dict(command_center.get("frontdoor", {}) or {}),
                "hotlist_status_bundle": dict(command_center.get("hotlist_status_bundle", {}) or {}),
                "world_intelligence_frontdoor_bundle": dict(
                    command_center.get("world_intelligence_frontdoor_bundle", {}) or {}
                ),
                "knowledge_frontdoor_bundle": dict(command_center.get("knowledge_frontdoor_bundle", {}) or {}),
            }
        },
    }
    payload.update(
        build_cockpit_human_guidance_summary_payload(
            action_summary=action_summary,
            session_context=payload["session_context"],
            limit=_normalize_limit(limit),
        )
    )
    return _attach_shared_contract_metadata(
        payload,
        runtime_config=config,
        tool_name="session_start_bundle",
        contract_name=SESSION_START_BUNDLE_CONTRACT_NAME,
        tool_access="read_only",
    )


def agent_cockpit_operator_brief_data(
    *,
    runtime_config: dict | None = None,
    artifact_root: str = "",
    limit: int = 8,
    focus: str = "",
    principal_id: str = "",
    capability_profile: str = "",
    cockpit_name: str = "",
    session_id: str = "",
    session_bundle_builder=None,
) -> dict:
    """Return a human-facing, read-only cockpit brief for natural-language agents."""
    config = dict(runtime_config or {})
    normalized_limit = _normalize_limit(limit)
    normalized_focus = _normalize_cockpit_focus(focus)
    builder = session_bundle_builder or session_start_bundle_data
    session_bundle = builder(
        runtime_config=config,
        artifact_root=str(artifact_root or "").strip(),
        principal_id=str(principal_id or "").strip(),
        capability_profile=str(capability_profile or "").strip(),
        cockpit_name=str(cockpit_name or "").strip(),
        session_id=str(session_id or "").strip(),
        limit=normalized_limit,
    )
    gate_entries = _filter_gate_entries(
        list(session_bundle.get("capability_gate_summary", []) or []),
        focus=normalized_focus,
    )
    attention_sections = _build_operator_attention_sections(gate_entries=gate_entries, limit=normalized_limit)
    recommended_next_steps = _filter_safe_steps(
        list(session_bundle.get("next_safe_actions", []) or []),
        focus=normalized_focus,
        limit=normalized_limit,
    )
    if not recommended_next_steps:
        recommended_next_steps = _fallback_safe_steps(attention_sections=attention_sections, limit=normalized_limit)
    permission_summary = dict(session_bundle.get("profile_permission_summary", {}) or {})
    permission_summary["gate_summary_by_state"] = dict(session_bundle.get("gate_summary_by_state", {}) or {})
    payload = {
        "status": "ok",
        "contract_name": AGENT_COCKPIT_OPERATOR_BRIEF_CONTRACT_NAME,
        "generated_at": _now_iso(),
        "session_context": dict(session_bundle.get("session_context", {}) or {}),
        "headline": _build_operator_brief_headline(session_bundle=session_bundle),
        "system_posture": _build_operator_system_posture(session_bundle=session_bundle, gate_entries=gate_entries),
        "attention_sections": attention_sections,
        "recommended_next_steps": recommended_next_steps,
        "blocked_or_needs_confirmation": [
            _compact_human_gate_entry(item)
            for item in gate_entries
            if str(item.get("gate_state", "") or "") in {"requires_preview", "requires_approval", "identity_required", "input_required"}
            and _is_write_like_gate(item)
        ][:normalized_limit],
        "recent_receipts_and_recovery": {
            "recent_receipts_entrypoints": list(session_bundle.get("recent_receipts_entrypoints", []) or []),
            "recovery_candidates_entrypoints": list(session_bundle.get("recovery_candidates_entrypoints", []) or []),
            "pending_approvals_entrypoints": list(session_bundle.get("pending_approvals_entrypoints", []) or []),
        },
        "permission_summary": permission_summary,
        "safe_response_guidance": [
            "先说明可以直接读取或预览的事项，再询问用户是否要继续。",
            "不要把 proposed_write_steps 或 blocked capabilities 说成已经执行。",
            "写入、发布、upsert、record 必须先走 preview / confirmation / receipt。",
        ],
    }
    return _attach_shared_contract_metadata(
        payload,
        runtime_config=config,
        tool_name="agent_cockpit_operator_brief",
        contract_name=AGENT_COCKPIT_OPERATOR_BRIEF_CONTRACT_NAME,
        tool_access="read_only",
    )


def agent_cockpit_action_plan_preview_data(
    *,
    runtime_config: dict | None = None,
    user_intent: str,
    scope: str = "",
    max_steps: int = 8,
    principal_id: str = "",
    capability_profile: str = "",
    cockpit_name: str = "",
    session_id: str = "",
    action_catalog_builder=None,
) -> dict:
    """Return a deterministic, read-only action plan preview without executing writes."""
    config = dict(runtime_config or {})
    normalized_max_steps = _normalize_limit(max_steps)
    normalized_intent = str(user_intent or "").strip()
    interpreted_scope = _interpret_cockpit_scope(user_intent=normalized_intent, scope=scope)
    builder = action_catalog_builder or build_action_catalog_payload
    action_catalog = builder(
        capability_profile=str(capability_profile or "").strip(),
        cockpit_name=str(cockpit_name or "").strip(),
        principal_id=str(principal_id or "").strip(),
        session_id=str(session_id or "").strip(),
    )
    capabilities = _filter_gate_entries(
        list(action_catalog.get("capabilities", []) or []),
        focus=interpreted_scope["scope"],
        include_all_for_unknown=True,
    )
    proposed_read_steps = [
        _compact_plan_step(item, step_kind="read", required_confirmation=False)
        for item in capabilities
        if str(item.get("contract_type", "") or "") == "read"
        and str(item.get("risk_level", "") or "") == "L0"
        and not _is_direct_write_tool(str(item.get("tool_name", "") or ""))
    ][:normalized_max_steps]
    proposed_preview_steps = [
        _compact_plan_step(item, step_kind="preview", required_confirmation=False)
        for item in capabilities
        if str(item.get("contract_type", "") or "") in {"preview", "request_approval"}
        and str(item.get("risk_level", "") or "") == "L0"
        and not _is_direct_write_tool(str(item.get("tool_name", "") or ""))
    ][:normalized_max_steps]
    proposed_write_steps = [
        _compact_plan_step(item, step_kind="write_after_confirmation", required_confirmation=True)
        for item in capabilities
        if _is_write_like_gate(item) or _is_direct_write_tool(str(item.get("tool_name", "") or ""))
    ][:normalized_max_steps]
    proposed_receipt_steps = [
        _compact_plan_step(item, step_kind="receipt", required_confirmation=False)
        for item in capabilities
        if str(item.get("contract_type", "") or "") in {"receipt_read", "recovery_inspect"}
        or "receipt" in str(item.get("tool_name", "") or "")
    ][:normalized_max_steps]
    (
        proposed_read_steps,
        proposed_preview_steps,
        proposed_write_steps,
        proposed_receipt_steps,
    ) = _complete_scope_plan_steps(
        scope=str(interpreted_scope.get("scope") or ""),
        capabilities=capabilities,
        proposed_read_steps=proposed_read_steps,
        proposed_preview_steps=proposed_preview_steps,
        proposed_write_steps=proposed_write_steps,
        proposed_receipt_steps=proposed_receipt_steps,
        limit=normalized_max_steps,
    )
    (
        proposed_read_steps,
        proposed_preview_steps,
        proposed_write_steps,
        proposed_receipt_steps,
    ) = _apply_intent_specific_plan_hints(
        normalized_intent=normalized_intent,
        scope=str(interpreted_scope.get("scope") or ""),
        capabilities=capabilities,
        proposed_read_steps=proposed_read_steps,
        proposed_preview_steps=proposed_preview_steps,
        proposed_write_steps=proposed_write_steps,
        proposed_receipt_steps=proposed_receipt_steps,
        limit=normalized_max_steps,
    )
    required_confirmations = [
        {
            "tool_name": item["tool_name"],
            "risk_level": item["risk_level"],
            "gate_state": item["gate_state"],
            "required_inputs": list(item.get("required_inputs", []) or []),
            "receipt_tool": str(item.get("receipt_tool", "") or ""),
        }
        for item in proposed_write_steps
    ]
    stop_conditions = _build_action_plan_stop_conditions(
        interpreted_scope=interpreted_scope,
        proposed_preview_steps=proposed_preview_steps,
        proposed_write_steps=proposed_write_steps,
        proposed_receipt_steps=proposed_receipt_steps,
        session_context=dict(action_catalog.get("session_context", {}) or {}),
    )
    payload = {
        "status": "ok",
        "contract_name": AGENT_COCKPIT_ACTION_PLAN_PREVIEW_CONTRACT_NAME,
        "user_intent": normalized_intent,
        "interpreted_scope": interpreted_scope,
        "proposed_read_steps": proposed_read_steps,
        "proposed_preview_steps": proposed_preview_steps,
        "proposed_write_steps": proposed_write_steps,
        "proposed_receipt_steps": proposed_receipt_steps,
        "required_confirmations": required_confirmations,
        "risk_summary": _build_plan_risk_summary(
            proposed_read_steps,
            proposed_preview_steps,
            proposed_write_steps,
            proposed_receipt_steps,
        ),
        "stop_conditions": stop_conditions,
        "response_guidance": [
            "先读或 preview，再请用户确认是否执行写步骤。",
            "不要把 proposed_write_steps 当成已执行。",
            "不要把 confirmation-required write steps 放进 next_safe_actions 或 recommended_next_steps。",
            "当前 profile 不可见的工具只说明 profile 边界；Hermes 使用单一 solo-infra MCP 连接，不通过第二条 MCP 连接升权。",
            "每个写步骤都必须带 request_id、reason、reviewer 或 receipt 入口。",
        ],
    }
    governance_schema = _extract_governance_action_schema(action_catalog)
    if governance_schema and str(interpreted_scope.get("scope") or "") == "cognition.intelligence":
        payload["governance_action_schema"] = governance_schema
        payload["response_guidance"].extend(_governance_action_schema_guidance(governance_schema))
    return _attach_shared_contract_metadata(
        payload,
        runtime_config=config,
        tool_name="agent_cockpit_action_plan_preview",
        contract_name=AGENT_COCKPIT_ACTION_PLAN_PREVIEW_CONTRACT_NAME,
        tool_access="read_only",
    )


def agent_cockpit_permission_explain_data(
    *,
    runtime_config: dict | None = None,
    include_hidden: bool = False,
    focus: str = "",
    principal_id: str = "",
    capability_profile: str = "",
    cockpit_name: str = "",
    session_id: str = "",
    action_catalog_builder=None,
) -> dict:
    """Explain current cockpit permissions and gates in a human-consumable shape."""
    config = dict(runtime_config or {})
    normalized_focus = _normalize_cockpit_focus(focus)
    builder = action_catalog_builder or build_action_catalog_payload
    action_catalog = builder(
        capability_profile=str(capability_profile or "").strip(),
        cockpit_name=str(cockpit_name or "").strip(),
        principal_id=str(principal_id or "").strip(),
        session_id=str(session_id or "").strip(),
    )
    gate_entries = _filter_gate_entries(
        list(action_catalog.get("capability_gate_summary", []) or []),
        focus=normalized_focus,
    )
    hidden_items = [
        _compact_human_gate_entry(item)
        for item in gate_entries
        if str(item.get("gate_state", "") or "") in {"hidden_by_profile", "requires_workflow_profile", "unavailable"}
    ]
    identity_required = [
        _compact_human_gate_entry(item)
        for item in gate_entries
        if str(item.get("gate_state", "") or "") == "identity_required"
    ]
    dangerous = [
        _compact_human_gate_entry(item)
        for item in gate_entries
        if str(item.get("risk_level", "") or "") == "L2"
        or str(item.get("contract_type", "") or "") == "external_publish"
    ]
    payload = {
        "status": "ok",
        "contract_name": AGENT_COCKPIT_PERMISSION_EXPLAIN_CONTRACT_NAME,
        "session_context": dict(action_catalog.get("session_context", {}) or {}),
        "allowed_now": {
            "read": [
                _compact_human_gate_entry(item)
                for item in gate_entries
                if str(item.get("gate_state", "") or "") == "allowed"
                and str(item.get("contract_type", "") or "") == "read"
            ],
            "preview": [
                _compact_human_gate_entry(item)
                for item in gate_entries
                if str(item.get("gate_state", "") or "") in {"allowed", "input_required"}
                and str(item.get("contract_type", "") or "") == "preview"
            ],
        },
        "needs_input": [
            _compact_human_gate_entry(item)
            for item in gate_entries
            if str(item.get("gate_state", "") or "") in {"input_required", "identity_required"}
        ],
        "needs_confirmation": [
            _compact_human_gate_entry(item)
            for item in gate_entries
            if str(item.get("gate_state", "") or "") in {"requires_preview", "requires_approval"}
        ],
        "hidden_or_unavailable": {
            "count": len(hidden_items),
            "items": hidden_items if include_hidden else [],
        },
        "dangerous_or_forbidden": dangerous,
        "switching_profile_guidance": _build_switching_profile_guidance(
            capability_profile=str(action_catalog.get("capability_profile", "") or ""),
            hidden_items=hidden_items,
        ),
        "identity_guidance": {
            "identity_missing": not bool(str((action_catalog.get("session_context", {}) or {}).get("principal_id", "") or "")),
            "required_capabilities": identity_required,
            "reason": "identity_missing" if identity_required else "",
        },
        "response_guidance": [
            "此说明只解释可见能力和门禁；不会执行写操作。",
            "execute 类工具需要显式 preview、approval/verdict/lease 和 reviewer context。",
        ],
    }
    governance_schema = _extract_governance_action_schema(action_catalog)
    if governance_schema and normalized_focus in {"all", "cognition", "intelligence", "cognition.intelligence"}:
        payload["governance_action_schema"] = governance_schema
        payload["response_guidance"].extend(_governance_action_schema_guidance(governance_schema))
    return _attach_shared_contract_metadata(
        payload,
        runtime_config=config,
        tool_name="agent_cockpit_permission_explain",
        contract_name=AGENT_COCKPIT_PERMISSION_EXPLAIN_CONTRACT_NAME,
        tool_access="read_only",
    )


def hotlist_status_bundle_data(
    *,
    runtime_config: dict | None = None,
    fact_db_path: str = "",
    limit: int = 5,
    bundle_handler=None,
) -> dict:
    """返回热点层 frontdoor bundle。"""
    handler = bundle_handler or build_hotlist_status_bundle
    resolved_fact_db_path = str(fact_db_path or "").strip() or _extract_fact_db_path(runtime_config)
    return _attach_shared_contract_metadata(
        handler(
            resolved_fact_db_path,
            limit=_normalize_limit(limit),
        ),
        runtime_config=dict(runtime_config or {}),
        tool_name="hotlist_status_bundle",
        contract_name=HOTLIST_STATUS_BUNDLE_CONTRACT_NAME,
        tool_access="read_only",
    )


def hotlist_radar_pack_data(
    *,
    runtime_config: dict | None = None,
    fact_db_path: str = "",
    limit: int = 20,
    platform_filter: str = "",
    bundle_handler=None,
) -> dict:
    """返回 agent/skill 消费用热点雷达包。"""
    handler = bundle_handler or build_hotlist_radar_pack
    resolved_fact_db_path = str(fact_db_path or "").strip() or _extract_fact_db_path(runtime_config)
    return _attach_shared_contract_metadata(
        handler(
            resolved_fact_db_path,
            limit=_normalize_limit(limit),
            platform_filter=str(platform_filter or "").strip(),
        ),
        runtime_config=dict(runtime_config or {}),
        tool_name="hotlist_radar_pack",
        contract_name=HOTLIST_RADAR_PACK_CONTRACT_NAME,
        tool_access="read_only",
    )


def content_headline_candidates_data(
    *,
    runtime_config: dict | None = None,
    fact_db_path: str = "",
    limit: int = 5,
    focus_hint: str = "",
    candidates_handler=None,
) -> dict:
    """返回 Content Workspace V1 头条候选，只读。"""
    handler = candidates_handler or build_content_headline_candidates
    resolved_fact_db_path = str(fact_db_path or "").strip() or _extract_fact_db_path(runtime_config)
    payload = handler(
        resolved_fact_db_path,
        limit=max(1, min(6, int(limit or 5))),
        focus_hint=str(focus_hint or "").strip(),
    )
    return _attach_shared_contract_metadata(
        payload,
        runtime_config=dict(runtime_config or {}),
        tool_name="content_headline_candidates",
        contract_name=CONTENT_HEADLINE_CANDIDATES_CONTRACT_NAME,
        tool_access="read_only",
    )


def content_headline_project_create_data(
    *,
    runtime_config: dict | None = None,
    fact_db_path: str = "",
    request_id: str,
    candidate: dict,
    created_by: str = "",
    reason: str = "",
    principal_id: str = "",
    cockpit_name: str = "",
    create_handler=None,
) -> dict:
    """创建 Content Workspace V1 头条项目，L1 本地写入。"""
    resolved_actor, actor_source = _resolve_operator_identity_with_source(
        explicit_operator=created_by,
        principal_id=principal_id,
        cockpit_name=cockpit_name,
    )
    missing_reason = _resolve_write_input_missing_reason(
        actor=resolved_actor,
        request_id=request_id,
        reason=reason,
    )
    if missing_reason:
        return _attach_write_contract_metadata(
            {"status": "invalid_input", "reason": missing_reason, "actor": resolved_actor, "actor_source": actor_source},
            runtime_config=dict(runtime_config or {}),
            tool_name="content_headline_project_create",
            contract_name=CONTENT_HEADLINE_PROJECT_CREATE_CONTRACT_NAME,
            tool_access="append_only_write",
        )
    handler = create_handler or create_content_headline_project
    resolved_fact_db_path = str(fact_db_path or "").strip() or _extract_fact_db_path(runtime_config)
    payload = handler(
        resolved_fact_db_path,
        request_id=str(request_id or "").strip(),
        candidate=dict(candidate or {}),
        created_by=resolved_actor,
        reason=str(reason or "").strip(),
    )
    payload = {**dict(payload or {}), "actor_source": actor_source}
    return _attach_write_contract_metadata(
        payload,
        runtime_config=dict(runtime_config or {}),
        tool_name="content_headline_project_create",
        contract_name=CONTENT_HEADLINE_PROJECT_CREATE_CONTRACT_NAME,
        tool_access="append_only_write",
    )


def content_headline_draft_context_data(
    *,
    runtime_config: dict | None = None,
    fact_db_path: str = "",
    project_id: str,
    context_handler=None,
) -> dict:
    """按 project_id 返回 Content Workspace V1 唯一写作上下文。"""
    handler = context_handler or build_content_headline_draft_context
    resolved_fact_db_path = str(fact_db_path or "").strip() or _extract_fact_db_path(runtime_config)
    payload = handler(resolved_fact_db_path, project_id=str(project_id or "").strip())
    return _attach_shared_contract_metadata(
        payload,
        runtime_config=dict(runtime_config or {}),
        tool_name="content_headline_draft_context",
        contract_name=CONTENT_HEADLINE_DRAFT_CONTEXT_CONTRACT_NAME,
        tool_access="read_only",
    )


def content_headline_draft_record_data(
    *,
    runtime_config: dict | None = None,
    fact_db_path: str = "",
    request_id: str,
    project_id: str,
    title: str,
    body: str,
    self_review: dict,
    revision_notes: str = "",
    created_by: str = "",
    reason: str = "",
    quality_override_reason: str = "",
    principal_id: str = "",
    cockpit_name: str = "",
    record_handler=None,
) -> dict:
    """保存 Content Workspace V1 母稿版本，L1 本地写入。"""
    resolved_actor, actor_source = _resolve_operator_identity_with_source(
        explicit_operator=created_by,
        principal_id=principal_id,
        cockpit_name=cockpit_name,
    )
    missing_reason = _resolve_write_input_missing_reason(
        actor=resolved_actor,
        request_id=request_id,
        reason=reason,
    )
    if missing_reason:
        return _attach_write_contract_metadata(
            {"status": "invalid_input", "reason": missing_reason, "actor": resolved_actor, "actor_source": actor_source},
            runtime_config=dict(runtime_config or {}),
            tool_name="content_headline_draft_record",
            contract_name=CONTENT_HEADLINE_DRAFT_RECORD_CONTRACT_NAME,
            tool_access="append_only_write",
        )
    handler = record_handler or record_content_headline_draft
    resolved_fact_db_path = str(fact_db_path or "").strip() or _extract_fact_db_path(runtime_config)
    handler_kwargs = {
        "request_id": str(request_id or "").strip(),
        "project_id": str(project_id or "").strip(),
        "title": str(title or "").strip(),
        "body": str(body or "").strip(),
        "self_review": dict(self_review or {}),
        "revision_notes": str(revision_notes or "").strip(),
        "created_by": resolved_actor,
        "reason": str(reason or "").strip(),
    }
    if _callable_accepts_keyword(handler, "quality_override_reason"):
        handler_kwargs["quality_override_reason"] = str(quality_override_reason or "").strip()
    payload = handler(resolved_fact_db_path, **handler_kwargs)
    payload = {**dict(payload or {}), "actor_source": actor_source}
    return _attach_write_contract_metadata(
        payload,
        runtime_config=dict(runtime_config or {}),
        tool_name="content_headline_draft_record",
        contract_name=CONTENT_HEADLINE_DRAFT_RECORD_CONTRACT_NAME,
        tool_access="append_only_write",
    )


def preview_hotlist_intake_data(
    *,
    runtime_config: dict | None = None,
    fact_db_path: str = "",
    items: list[dict] | None,
    preview_handler=None,
) -> dict:
    """Preview one or more hotlist intake items."""
    normalized_items = [dict(item) for item in list(items or []) if isinstance(item, dict)]
    if not normalized_items:
        return _attach_shared_contract_metadata(
            {"status": "invalid_input", "reason": "items_required"},
            runtime_config=runtime_config,
            tool_name="preview_hotlist_intake",
            contract_name=PREVIEW_HOTLIST_INTAKE_CONTRACT_NAME,
            tool_access="preview_only",
        )
    handler = preview_handler or preview_hotlist_intake
    resolved_fact_db_path = str(fact_db_path or "").strip() or _extract_fact_db_path(runtime_config)
    payload = handler(resolved_fact_db_path, items=normalized_items)
    return _attach_shared_contract_metadata(
        payload,
        runtime_config=runtime_config,
        tool_name="preview_hotlist_intake",
        contract_name=PREVIEW_HOTLIST_INTAKE_CONTRACT_NAME,
        tool_access="preview_only",
    )


def record_hotlist_candidate_data(
    *,
    runtime_config: dict | None = None,
    fact_db_path: str = "",
    request_id: str,
    actor: str = "",
    reason: str,
    item: dict | None,
    principal_id: str = "",
    cockpit_name: str = "",
    record_handler=None,
) -> dict:
    """Record a low-risk quarantined hotlist candidate receipt."""
    resolved_actor, actor_source = _resolve_operator_identity_with_source(
        explicit_operator=actor,
        principal_id=principal_id,
        cockpit_name=cockpit_name,
    )
    missing_reason = _resolve_write_input_missing_reason(
        actor=resolved_actor,
        request_id=request_id,
        reason=reason,
    )
    if missing_reason:
        return _attach_write_contract_metadata(
            {"status": "invalid_input", "reason": missing_reason, "actor": resolved_actor, "actor_source": actor_source},
            runtime_config=dict(runtime_config or {}),
            tool_name="record_hotlist_candidate",
            contract_name=RECORD_HOTLIST_CANDIDATE_CONTRACT_NAME,
            tool_access="append_only_write",
        )
    handler = record_handler or record_hotlist_candidate
    resolved_fact_db_path = str(fact_db_path or "").strip() or _extract_fact_db_path(runtime_config)
    payload = handler(
        resolved_fact_db_path,
        request_id=str(request_id or "").strip(),
        actor=resolved_actor,
        reason=str(reason or "").strip(),
        item=dict(item or {}),
    )
    payload = {**dict(payload or {}), "actor_source": actor_source}
    return _attach_write_contract_metadata(
        payload,
        runtime_config=dict(runtime_config or {}),
        tool_name="record_hotlist_candidate",
        contract_name=RECORD_HOTLIST_CANDIDATE_CONTRACT_NAME,
        tool_access="append_only_write",
    )


def execute_approved_hotlist_intake_data(
    *,
    runtime_config: dict | None = None,
    fact_db_path: str = "",
    request_id: str,
    reviewed_by: str,
    reason: str,
    items: list[dict] | None,
    approval_verdict: dict | None = None,
    execution_lease: dict | None = None,
    principal_id: str = "",
    cockpit_name: str = "",
    execution_handler=None,
) -> dict:
    """Execute approved hotlist intake items."""
    if not str(reviewed_by or "").strip():
        return _missing_reviewed_by_execution_payload(
            runtime_config=runtime_config,
            tool_name="execute_approved_hotlist_intake",
            contract_name=EXECUTE_APPROVED_HOTLIST_INTAKE_CONTRACT_NAME,
        )
    gate_block = _execute_approved_gate_block(
        approval_verdict=approval_verdict,
        execution_lease=execution_lease,
        tool_name="execute_approved_hotlist_intake",
        contract_name=EXECUTE_APPROVED_HOTLIST_INTAKE_CONTRACT_NAME,
        runtime_config=runtime_config,
        request_id=str(request_id or "").strip(),
        fact_db_path=str(fact_db_path or "").strip(),
        write_lane="hotlist_intake",
    )
    if gate_block is not None:
        return gate_block
    handler = execution_handler or execute_approved_hotlist_intake
    resolved_fact_db_path = str(fact_db_path or "").strip() or _extract_fact_db_path(runtime_config)
    payload = handler(
        resolved_fact_db_path,
        request_id=str(request_id or "").strip(),
        reviewed_by=str(reviewed_by or "").strip(),
        reason=str(reason or "").strip(),
        items=[dict(item) for item in list(items or []) if isinstance(item, dict)],
    )
    return _attach_execution_contract_metadata(
        payload,
        runtime_config=runtime_config,
        tool_name="execute_approved_hotlist_intake",
        contract_name=EXECUTE_APPROVED_HOTLIST_INTAKE_CONTRACT_NAME,
    )


def inspect_hotlist_intake_receipts_data(
    *,
    runtime_config: dict | None = None,
    fact_db_path: str = "",
    request_id: str = "",
    limit: int = 20,
    receipts_handler=None,
) -> dict:
    """Read hotlist intake receipts."""
    handler = receipts_handler or inspect_hotlist_intake_receipts
    resolved_fact_db_path = str(fact_db_path or "").strip() or _extract_fact_db_path(runtime_config)
    payload = handler(
        resolved_fact_db_path,
        request_id=str(request_id or "").strip(),
        limit=_normalize_limit(limit),
    )
    return _attach_shared_contract_metadata(
        payload,
        runtime_config=runtime_config,
        tool_name="inspect_hotlist_intake_receipts",
        contract_name=HOTLIST_INTAKE_RECEIPTS_CONTRACT_NAME,
        tool_access="read_only",
    )


def world_intelligence_frontdoor_bundle_data(
    *,
    runtime_config: dict | None = None,
    fact_db_path: str = "",
    limit: int = 5,
    metadata_level: str = "full",
    zombie_filter: str = "exclude",
    bundle_handler=None,
) -> dict:
    """返回情报层 frontdoor bundle。"""
    handler = bundle_handler or build_world_intelligence_frontdoor_bundle_from_db
    resolved_fact_db_path = str(fact_db_path or "").strip() or _extract_fact_db_path(runtime_config)
    return _attach_shared_contract_metadata(
        handler(
            resolved_fact_db_path,
            limit=_normalize_limit(limit),
            zombie_filter=str(zombie_filter or "exclude").strip(),
        ),
        runtime_config=dict(runtime_config or {}),
        tool_name="world_intelligence_frontdoor_bundle",
        contract_name=WORLD_INTELLIGENCE_FRONTDOOR_BUNDLE_CONTRACT_NAME,
        tool_access="read_only",
        metadata_level=metadata_level,
    )


def world_intelligence_event_detail_data(
    *,
    runtime_config: dict | None = None,
    fact_db_path: str = "",
    event_id: str,
    fields: list[str] | str | None = None,
    metadata_level: str = "full",
    detail_handler=None,
) -> dict:
    """返回情报事件详情页同源只读 payload。"""
    normalized_event_id = str(event_id or "").strip()
    if not normalized_event_id:
        return _attach_shared_contract_metadata(
            {"status": "missing_input", "reason": "event_id_required", "event_id": "", "event": {}, "ai_suggestions_state": "empty"},
            runtime_config=dict(runtime_config or {}),
            tool_name="world_intelligence_event_detail",
            contract_name=WORLD_INTELLIGENCE_EVENT_DETAIL_CONTRACT_NAME,
            tool_access="read_only",
            metadata_level=metadata_level,
        )
    handler = detail_handler or build_world_intelligence_event_detail_from_db
    resolved_fact_db_path = str(fact_db_path or "").strip() or _extract_fact_db_path(runtime_config)
    event = handler(resolved_fact_db_path, event_id=normalized_event_id)
    if event is None:
        payload = {"status": "not_found", "event_id": normalized_event_id, "event": {}, "ai_suggestions_state": "empty"}
    else:
        payload = {
            "status": "ok",
            "event_id": normalized_event_id,
            "event": _project_event_fields(dict(event), fields),
            "ai_suggestions_state": str(event.get("ai_suggestions_state") or ("present" if event.get("governance_suggestions") else "empty")),
        }
    return _attach_shared_contract_metadata(
        payload,
        runtime_config=dict(runtime_config or {}),
        tool_name="world_intelligence_event_detail",
        contract_name=WORLD_INTELLIGENCE_EVENT_DETAIL_CONTRACT_NAME,
        tool_access="read_only",
        metadata_level=metadata_level,
    )


def world_intelligence_attention_pack_data(
    *,
    runtime_config: dict | None = None,
    fact_db_path: str = "",
    since_hours: int = 24,
    priority_limit: int = 5,
    watch_limit: int = 10,
    followup_limit: int = 5,
    weak_signal_limit: int = 5,
    detail_level: str = "full",
    metadata_level: str = "full",
    pack_handler=None,
) -> dict:
    """返回 agent/skill 可消费的情报注意力材料包。"""
    handler = pack_handler or build_world_intelligence_attention_pack_from_db
    resolved_fact_db_path = str(fact_db_path or "").strip() or _extract_fact_db_path(runtime_config)
    payload = handler(
        resolved_fact_db_path,
        since_hours=_normalize_positive_int(since_hours, default=24),
        priority_limit=_normalize_positive_int(priority_limit, default=5),
        watch_limit=_normalize_positive_int(watch_limit, default=10),
        followup_limit=_normalize_positive_int(followup_limit, default=5),
        weak_signal_limit=_normalize_positive_int(weak_signal_limit, default=5),
        detail_level=str(detail_level or "full"),
    )
    return _attach_shared_contract_metadata(
        payload,
        runtime_config=dict(runtime_config or {}),
        tool_name="world_intelligence_attention_pack",
        contract_name=WORLD_INTELLIGENCE_ATTENTION_PACK_CONTRACT_NAME,
        tool_access="read_only",
        metadata_level=metadata_level,
    )


def world_intelligence_event_decision_card_data(
    *,
    runtime_config: dict | None = None,
    fact_db_path: str = "",
    event_id: str,
    card_handler=None,
) -> dict:
    """返回单事件决策卡。"""
    handler = card_handler or build_world_intelligence_event_decision_card_from_db
    resolved_fact_db_path = str(fact_db_path or "").strip() or _extract_fact_db_path(runtime_config)
    payload = handler(resolved_fact_db_path, event_id=str(event_id or "").strip())
    return _attach_shared_contract_metadata(
        payload,
        runtime_config=dict(runtime_config or {}),
        tool_name="world_intelligence_event_decision_card",
        contract_name=WORLD_INTELLIGENCE_EVENT_DECISION_CARD_CONTRACT_NAME,
        tool_access="read_only",
    )


def world_intelligence_attention_policy_data(
    *,
    runtime_config: dict | None = None,
    priority_limit: int = 5,
    watch_limit: int = 10,
    followup_limit: int = 5,
    weak_signal_limit: int = 5,
) -> dict:
    """返回 attention tier 预算与解释规则。"""
    payload = build_world_intelligence_attention_policy(
        priority_limit=_normalize_positive_int(priority_limit, default=5),
        watch_limit=_normalize_positive_int(watch_limit, default=10),
        followup_limit=_normalize_positive_int(followup_limit, default=5),
        weak_signal_limit=_normalize_positive_int(weak_signal_limit, default=5),
    )
    payload = {"status": "ok", **payload}
    return _attach_shared_contract_metadata(
        payload,
        runtime_config=dict(runtime_config or {}),
        tool_name="world_intelligence_attention_policy",
        contract_name=WORLD_INTELLIGENCE_ATTENTION_POLICY_CONTRACT_NAME,
        tool_access="read_only",
    )


def preview_world_intelligence_feedback_data(
    *,
    runtime_config: dict | None = None,
    fact_db_path: str = "",
    event_id: str,
    feedback_type: str,
    reason: str,
    request_id: str = "",
    principal_id: str = "",
    cockpit_name: str = "",
    preview_handler=None,
) -> dict:
    """返回情报轻反馈 preview，不写库。"""
    handler = preview_handler or preview_world_intelligence_feedback
    resolved_fact_db_path = str(fact_db_path or "").strip() or _extract_fact_db_path(runtime_config)
    payload = handler(
        resolved_fact_db_path,
        event_id=event_id,
        feedback_type=feedback_type,
        reason=reason,
        request_id=request_id,
        actor=_resolve_operator_identity(explicit_operator="", principal_id=principal_id, cockpit_name=cockpit_name),
    )
    return _attach_shared_contract_metadata(
        payload,
        runtime_config=dict(runtime_config or {}),
        tool_name="preview_world_intelligence_feedback",
        contract_name=WORLD_INTELLIGENCE_FEEDBACK_CONTRACT_NAME,
        tool_access="preview_only",
    )


def record_world_intelligence_feedback_data(
    *,
    runtime_config: dict | None = None,
    fact_db_path: str = "",
    event_id: str,
    feedback_type: str,
    reason: str,
    request_id: str,
    principal_id: str = "",
    cockpit_name: str = "",
    record_handler=None,
) -> dict:
    """记录 append-only 情报轻反馈 receipt。"""
    actor, actor_source = _resolve_operator_identity_with_source(
        explicit_operator="",
        principal_id=principal_id,
        cockpit_name=cockpit_name,
    )
    missing_reason = _resolve_write_input_missing_reason(
        actor=actor,
        request_id=request_id,
        reason=reason,
    )
    if missing_reason:
        return _attach_shared_contract_metadata(
            {"status": "invalid_input", "reason": missing_reason, "actor": actor, "actor_source": actor_source},
            runtime_config=dict(runtime_config or {}),
            tool_name="record_world_intelligence_feedback",
            contract_name=WORLD_INTELLIGENCE_FEEDBACK_CONTRACT_NAME,
            tool_access="append_only_write",
        )
    handler = record_handler or record_world_intelligence_feedback
    resolved_fact_db_path = str(fact_db_path or "").strip() or _extract_fact_db_path(runtime_config)
    payload = handler(
        resolved_fact_db_path,
        event_id=event_id,
        feedback_type=feedback_type,
        reason=reason,
        request_id=request_id,
        actor=actor,
    )
    payload = {**dict(payload or {}), "actor_source": actor_source}
    return _attach_shared_contract_metadata(
        payload,
        runtime_config=dict(runtime_config or {}),
        tool_name="record_world_intelligence_feedback",
        contract_name=WORLD_INTELLIGENCE_FEEDBACK_CONTRACT_NAME,
        tool_access="append_only_write",
    )


def inspect_world_intelligence_feedback_receipts_data(
    *,
    runtime_config: dict | None = None,
    fact_db_path: str = "",
    request_id: str = "",
    event_id: str = "",
    limit: int = 20,
    receipts_handler=None,
) -> dict:
    """读取情报轻反馈 receipts。"""
    handler = receipts_handler or inspect_world_intelligence_feedback_receipts
    resolved_fact_db_path = str(fact_db_path or "").strip() or _extract_fact_db_path(runtime_config)
    payload = handler(
        resolved_fact_db_path,
        request_id=str(request_id or "").strip(),
        event_id=str(event_id or "").strip(),
        limit=_normalize_limit(limit),
    )
    return _attach_shared_contract_metadata(
        payload,
        runtime_config=dict(runtime_config or {}),
        tool_name="inspect_world_intelligence_feedback_receipts",
        contract_name=WORLD_INTELLIGENCE_FEEDBACK_CONTRACT_NAME,
        tool_access="read_only",
    )


def world_intelligence_mark_read_data(
    *,
    runtime_config: dict | None = None,
    fact_db_path: str = "",
    event_id: str,
    reason: str,
    request_id: str,
    principal_id: str = "",
    cockpit_name: str = "",
    mark_read_handler=None,
) -> dict:
    """标记单个情报事件已读，并记录 write receipt。"""
    actor, actor_source = _resolve_operator_identity_with_source(
        explicit_operator="",
        principal_id=principal_id,
        cockpit_name=cockpit_name,
    )
    missing_reason = _resolve_write_input_missing_reason(
        actor=actor,
        request_id=request_id,
        reason=reason,
    )
    if missing_reason:
        return _attach_shared_contract_metadata(
            {"status": "invalid_input", "reason": missing_reason, "actor": actor, "actor_source": actor_source},
            runtime_config=dict(runtime_config or {}),
            tool_name="world_intelligence_mark_read",
            contract_name=WORLD_INTELLIGENCE_MARK_READ_CONTRACT_NAME,
            tool_access="state_write",
        )
    handler = mark_read_handler or record_world_intelligence_mark_read
    resolved_fact_db_path = str(fact_db_path or "").strip() or _extract_fact_db_path(runtime_config)
    payload = handler(
        resolved_fact_db_path,
        event_id=event_id,
        reason=reason,
        request_id=request_id,
        actor=actor,
    )
    payload = {**dict(payload or {}), "actor_source": actor_source}
    return _attach_shared_contract_metadata(
        payload,
        runtime_config=dict(runtime_config or {}),
        tool_name="world_intelligence_mark_read",
        contract_name=WORLD_INTELLIGENCE_MARK_READ_CONTRACT_NAME,
        tool_access="state_write",
    )


def world_intelligence_batch_mark_read_data(
    *,
    runtime_config: dict | None = None,
    fact_db_path: str = "",
    event_ids: list[str] | None,
    reason: str,
    request_id: str,
    actor: str = "",
    principal_id: str = "",
    cockpit_name: str = "",
    mark_read_handler=None,
) -> dict:
    """Mark multiple intelligence events as read with a low-risk receipt."""
    resolved_actor, actor_source = _resolve_operator_identity_with_source(
        explicit_operator=actor,
        principal_id=principal_id,
        cockpit_name=cockpit_name,
    )
    missing_reason = _resolve_write_input_missing_reason(
        actor=resolved_actor,
        request_id=request_id,
        reason=reason,
    )
    if missing_reason:
        return _attach_write_contract_metadata(
            {"status": "invalid_input", "reason": missing_reason, "actor": resolved_actor, "actor_source": actor_source},
            runtime_config=dict(runtime_config or {}),
            tool_name="world_intelligence_batch_mark_read",
            contract_name=WORLD_INTELLIGENCE_BATCH_MARK_READ_CONTRACT_NAME,
            tool_access="state_write",
        )
    handler = mark_read_handler or record_world_intelligence_batch_mark_read
    resolved_fact_db_path = str(fact_db_path or "").strip() or _extract_fact_db_path(runtime_config)
    payload = handler(
        resolved_fact_db_path,
        event_ids=[str(item or "").strip() for item in list(event_ids or [])],
        reason=str(reason or "").strip(),
        request_id=str(request_id or "").strip(),
        actor=resolved_actor,
    )
    payload = {**dict(payload or {}), "actor_source": actor_source}
    return _attach_write_contract_metadata(
        payload,
        runtime_config=dict(runtime_config or {}),
        tool_name="world_intelligence_batch_mark_read",
        contract_name=WORLD_INTELLIGENCE_BATCH_MARK_READ_CONTRACT_NAME,
        tool_access="state_write",
    )


def world_intelligence_unified_search_data(
    *,
    runtime_config: dict | None = None,
    fact_db_path: str = "",
    query: str,
    limit: int = 20,
    search_handler=None,
) -> dict:
    """返回事件 + 知识对象 + 文档统一搜索。"""
    normalized_query = str(query or "").strip()
    if not normalized_query:
        return _attach_shared_contract_metadata(
            {"status": "missing_input", "reason": "query_required", "query": "", "events": [], "knowledge_objects": [], "documents": []},
            runtime_config=dict(runtime_config or {}),
            tool_name="world_intelligence_unified_search",
            contract_name=WORLD_INTELLIGENCE_UNIFIED_SEARCH_CONTRACT_NAME,
            tool_access="read_only",
        )
    handler = search_handler or search_world_intelligence_unified
    resolved_fact_db_path = str(fact_db_path or "").strip() or _extract_fact_db_path(runtime_config)
    return _attach_shared_contract_metadata(
        handler(
            fact_db_path=resolved_fact_db_path,
            runtime_config=dict(runtime_config or {}),
            query=normalized_query,
            limit=_normalize_limit(limit),
        ),
        runtime_config=dict(runtime_config or {}),
        tool_name="world_intelligence_unified_search",
        contract_name=WORLD_INTELLIGENCE_UNIFIED_SEARCH_CONTRACT_NAME,
        tool_access="read_only",
    )


def world_intelligence_period_views_bundle_data(
    *,
    runtime_config: dict | None = None,
    fact_db_path: str = "",
    period: str = "daily",
    date_key: str = "",
    year: int | None = None,
    week: int | None = None,
    month: int | None = None,
    limit: int = 20,
    views_handler=None,
) -> dict:
    """返回情报层日/周/月结构化只读 views。"""
    handler = views_handler or build_world_intelligence_period_views_bundle
    resolved_fact_db_path = str(fact_db_path or "").strip() or _extract_fact_db_path(runtime_config)
    return _attach_shared_contract_metadata(
        handler(
            resolved_fact_db_path,
            period=str(period or "daily"),
            date_key=str(date_key or ""),
            year=year,
            week=week,
            month=month,
            limit=_normalize_limit(limit),
        ),
        runtime_config=dict(runtime_config or {}),
        tool_name="world_intelligence_period_views_bundle",
        contract_name=WORLD_INTELLIGENCE_PERIOD_VIEWS_BUNDLE_CONTRACT_NAME,
        tool_access="read_only",
    )


def knowledge_review_queue_list_data(
    *,
    runtime_config: dict | None = None,
    limit: int = 20,
    offset: int = 0,
    topic_filter: str = "",
    object_type_filter: str = "",
    governance_status_filter: str = "under_review",
    queue_handler=None,
) -> dict:
    """返回可分页、可筛选的知识 review queue 列表。"""
    handler = queue_handler or list_knowledge_review_queue
    return _attach_shared_contract_metadata(
        handler(
            runtime_config=dict(runtime_config or {}),
            limit=min(max(int(limit or 20), 1), 100),
            offset=max(int(offset or 0), 0),
            topic_filter=str(topic_filter or ""),
            object_type_filter=str(object_type_filter or ""),
            governance_status_filter=str(governance_status_filter or "under_review"),
        ),
        runtime_config=dict(runtime_config or {}),
        tool_name="knowledge_review_queue_list",
        contract_name=KNOWLEDGE_REVIEW_QUEUE_LIST_CONTRACT_NAME,
        tool_access="read_only",
    )


def knowledge_material_pool_dead_letters_data(
    *,
    runtime_config: dict | None = None,
    limit: int = 50,
    offset: int = 0,
    lane_filter: str = "routine",
    failure_stage_filter: str = "",
    dead_letters_handler=None,
) -> dict:
    """返回 knowledge inbox material pool 死信明细。"""
    handler = dead_letters_handler or build_knowledge_material_pool_dead_letters
    return _attach_shared_contract_metadata(
        handler(
            runtime_config=dict(runtime_config or {}),
            limit=min(max(int(limit or 50), 1), 200),
            offset=max(int(offset or 0), 0),
            lane_filter=str(lane_filter or "routine"),
            failure_stage_filter=str(failure_stage_filter or ""),
        ),
        runtime_config=dict(runtime_config or {}),
        tool_name="knowledge_material_pool_dead_letters",
        contract_name=KNOWLEDGE_MATERIAL_POOL_DEAD_LETTERS_CONTRACT_NAME,
        tool_access="read_only",
    )


def knowledge_frontdoor_bundle_data(
    *,
    runtime_config: dict | None = None,
    limit: int = 5,
    metadata_level: str = "full",
    bundle_handler=None,
) -> dict:
    """返回知识层 frontdoor bundle。"""
    handler = bundle_handler or build_knowledge_frontdoor_bundle
    return _attach_shared_contract_metadata(
        handler(
            runtime_config=dict(runtime_config or {}),
            limit=_normalize_limit(limit),
        ),
        runtime_config=dict(runtime_config or {}),
        tool_name="knowledge_frontdoor_bundle",
        contract_name=KNOWLEDGE_FRONTDOOR_BUNDLE_CONTRACT_NAME,
        tool_access="read_only",
        metadata_level=metadata_level,
    )


def knowledge_views_bundle_data(
    *,
    runtime_config: dict | None = None,
    view_id: str = "",
    limit: int = 20,
    views_handler=None,
) -> dict:
    """返回知识产品/wiki registered views 读面。"""
    handler = views_handler or build_knowledge_views_bundle
    return _attach_shared_contract_metadata(
        handler(
            runtime_config=dict(runtime_config or {}),
            view_id=str(view_id or "").strip(),
            limit=_normalize_limit(limit),
        ),
        runtime_config=dict(runtime_config or {}),
        tool_name="knowledge_views_bundle",
        contract_name=KNOWLEDGE_VIEWS_BUNDLE_CONTRACT_NAME,
        tool_access="read_only",
    )


def knowledge_retrieval_health_data(
    *,
    runtime_config: dict | None = None,
    health_handler=None,
) -> dict:
    """返回检索系统只读健康摘要，包含 FTS smoke test 诊断。"""
    handler = health_handler or build_knowledge_retrieval_health
    return _attach_shared_contract_metadata(
        handler(
            runtime_config=dict(runtime_config or {}),
        ),
        runtime_config=dict(runtime_config or {}),
        tool_name="knowledge_retrieval_health",
        contract_name=KNOWLEDGE_RETRIEVAL_HEALTH_CONTRACT_NAME,
        tool_access="read_only",
    )


def world_intelligence_maintenance_candidates_bundle_data(
    *,
    runtime_config: dict | None = None,
    fact_db_path: str = "",
    limit: int = 5,
    metadata_level: str = "full",
    zombie_filter: str = "include",
    bundle_handler=None,
) -> dict:
    """返回情报层生产维护候选 bundle。"""
    handler = bundle_handler or build_world_intelligence_maintenance_candidates_bundle
    resolved_fact_db_path = str(fact_db_path or "").strip() or _extract_fact_db_path(runtime_config)
    return _attach_shared_contract_metadata(
        handler(
            resolved_fact_db_path,
            limit=_normalize_limit(limit),
            zombie_filter=str(zombie_filter or "include").strip(),
        ),
        runtime_config=dict(runtime_config or {}),
        tool_name="world_intelligence_maintenance_candidates_bundle",
        contract_name=WORLD_INTELLIGENCE_MAINTENANCE_CANDIDATES_BUNDLE_CONTRACT_NAME,
        tool_access="read_only",
        metadata_level=metadata_level,
    )


def knowledge_maintenance_candidates_bundle_data(
    *,
    runtime_config: dict | None = None,
    limit: int = 5,
    bundle_handler=None,
) -> dict:
    """返回知识层生产维护候选 bundle。"""
    handler = bundle_handler or build_knowledge_maintenance_candidates_bundle
    return _attach_shared_contract_metadata(
        handler(
            runtime_config=dict(runtime_config or {}),
            limit=_normalize_limit(limit),
        ),
        runtime_config=dict(runtime_config or {}),
        tool_name="knowledge_maintenance_candidates_bundle",
        contract_name=KNOWLEDGE_MAINTENANCE_CANDIDATES_BUNDLE_CONTRACT_NAME,
        tool_access="read_only",
    )


def knowledge_context_pack_data(
    *,
    runtime_config: dict | None = None,
    query: str = "",
    topic: str = "",
    use_case: str = "",
    limit: int = 8,
    authority_floor: str = "",
    include_raw: bool = False,
    freshness_window: str = "",
    pack_handler=None,
) -> dict:
    """返回 agent/skill 可消费的知识上下文材料包。"""
    handler = pack_handler or build_knowledge_context_pack
    return _attach_shared_contract_metadata(
        handler(
            runtime_config=dict(runtime_config or {}),
            query=str(query or "").strip(),
            topic=str(topic or "").strip(),
            use_case=str(use_case or "").strip(),
            limit=_normalize_limit(limit),
            authority_floor=str(authority_floor or "").strip(),
            include_raw=bool(include_raw),
            freshness_window=str(freshness_window or "").strip(),
        ),
        runtime_config=dict(runtime_config or {}),
        tool_name="knowledge_context_pack",
        contract_name=KNOWLEDGE_CONTEXT_PACK_CONTRACT_NAME,
        tool_access="read_only",
    )


def knowledge_object_decision_card_data(
    *,
    runtime_config: dict | None = None,
    knowledge_id: str,
    card_handler=None,
) -> dict:
    """返回单个 CKR object 的 preview-only 决策卡。"""
    handler = card_handler or build_knowledge_object_decision_card
    return _attach_shared_contract_metadata(
        handler(
            runtime_config=dict(runtime_config or {}),
            knowledge_id=str(knowledge_id or "").strip(),
        ),
        runtime_config=dict(runtime_config or {}),
        tool_name="knowledge_object_decision_card",
        contract_name=KNOWLEDGE_OBJECT_DECISION_CARD_CONTRACT_NAME,
        tool_access="read_only",
    )


def knowledge_learning_pack_data(
    *,
    runtime_config: dict | None = None,
    topic: str,
    limit: int = 12,
    min_authority: str = "",
    learning_handler=None,
) -> dict:
    """返回 Obsidian/人类学习面可消费的 topic 学习材料包。"""
    handler = learning_handler or build_knowledge_learning_pack
    return _attach_shared_contract_metadata(
        handler(
            runtime_config=dict(runtime_config or {}),
            topic=str(topic or "").strip(),
            limit=_normalize_limit(limit),
            min_authority=str(min_authority or "").strip(),
        ),
        runtime_config=dict(runtime_config or {}),
        tool_name="knowledge_learning_pack",
        contract_name=KNOWLEDGE_LEARNING_PACK_CONTRACT_NAME,
        tool_access="read_only",
    )


def knowledge_governance_attention_pack_data(
    *,
    runtime_config: dict | None = None,
    limit: int = 8,
    attention_handler=None,
) -> dict:
    """返回知识治理注意力队列，read-only。"""
    handler = attention_handler or build_knowledge_governance_attention_pack
    return _attach_shared_contract_metadata(
        handler(
            runtime_config=dict(runtime_config or {}),
            limit=_normalize_limit(limit),
        ),
        runtime_config=dict(runtime_config or {}),
        tool_name="knowledge_governance_attention_pack",
        contract_name=KNOWLEDGE_GOVERNANCE_ATTENTION_PACK_CONTRACT_NAME,
        tool_access="read_only",
    )


def record_knowledge_feedback_data(
    *,
    runtime_config: dict | None = None,
    knowledge_id: str,
    feedback_type: str,
    feedback_text: str = "",
    reason: str = "",
    request_id: str = "",
    actor: str = "",
    principal_id: str = "",
    cockpit_name: str = "",
    record_handler=None,
) -> dict:
    """记录 append-only CKR feedback receipt。"""
    resolved_actor, actor_source = _resolve_operator_identity_with_source(
        explicit_operator=actor,
        principal_id=principal_id,
        cockpit_name=cockpit_name,
    )
    missing_reason = _resolve_write_input_missing_reason(
        actor=resolved_actor,
        request_id=request_id,
        reason=reason,
    )
    if missing_reason:
        return _attach_write_contract_metadata(
            {"status": "invalid_input", "reason": missing_reason, "actor": resolved_actor, "actor_source": actor_source},
            runtime_config=dict(runtime_config or {}),
            tool_name="record_knowledge_feedback",
            contract_name=KNOWLEDGE_FEEDBACK_CONTRACT_NAME,
            tool_access="append_only_write",
        )
    handler = record_handler or record_knowledge_feedback_contract
    payload = handler(
        runtime_config=dict(runtime_config or {}),
        knowledge_id=str(knowledge_id or "").strip(),
        feedback_type=str(feedback_type or "").strip(),
        feedback_text=str(feedback_text or "").strip(),
        reason=str(reason or "").strip(),
        request_id=str(request_id or "").strip(),
        actor=resolved_actor,
    )
    payload = {**dict(payload or {}), "actor_source": actor_source}
    return _attach_write_contract_metadata(
        payload,
        runtime_config=dict(runtime_config or {}),
        tool_name="record_knowledge_feedback",
        contract_name=KNOWLEDGE_FEEDBACK_CONTRACT_NAME,
        tool_access="append_only_write",
    )


def inspect_knowledge_feedback_receipts_data(
    *,
    runtime_config: dict | None = None,
    request_id: str = "",
    knowledge_id: str = "",
    limit: int = 20,
    inspect_handler=None,
) -> dict:
    """按 request_id 或 knowledge_id 读取 CKR feedback receipt 列表。"""
    handler = inspect_handler or inspect_knowledge_feedback_receipts_contract
    payload = handler(
        runtime_config=dict(runtime_config or {}),
        request_id=str(request_id or "").strip(),
        knowledge_id=str(knowledge_id or "").strip(),
        limit=max(int(limit or 20), 1),
    )
    return _attach_shared_contract_metadata(
        payload,
        runtime_config=dict(runtime_config or {}),
        tool_name="inspect_knowledge_feedback_receipts",
        contract_name=INSPECT_KNOWLEDGE_FEEDBACK_RECEIPTS_CONTRACT_NAME,
        tool_access="read_only",
    )


def list_knowledge_objects_data(
    *,
    runtime_config: dict | None = None,
    topic_filter: str = "",
    object_type_filter: str = "",
    governance_status_filter: str = "",
    authority_filter: str = "",
    updated_before: str = "",
    updated_after: str = "",
    timezone: str = "Asia/Shanghai",
    limit: int = 100,
    offset: int = 0,
    list_handler=None,
) -> dict:
    """轻量分页浏览知识对象列表。"""
    handler = list_handler or build_knowledge_object_list
    payload = handler(
        runtime_config=dict(runtime_config or {}),
        topic_filter=str(topic_filter or "").strip(),
        object_type_filter=str(object_type_filter or "").strip(),
        governance_status_filter=str(governance_status_filter or "").strip(),
        authority_filter=str(authority_filter or "").strip(),
        updated_before=str(updated_before or "").strip(),
        updated_after=str(updated_after or "").strip(),
        timezone=str(timezone or "Asia/Shanghai").strip(),
        limit=max(int(limit or 100), 1),
        offset=max(int(offset or 0), 0),
    )
    return _attach_shared_contract_metadata(
        payload,
        runtime_config=dict(runtime_config or {}),
        tool_name="list_knowledge_objects",
        contract_name=KNOWLEDGE_OBJECT_LIST_CONTRACT_NAME,
        tool_access="read_only",
    )


def survival_pack_status_bundle_data(
    *,
    runtime_config: dict,
    repo_root: str = "",
    bundle_handler=None,
) -> dict:
    """返回 Wave 5A survival pack 的稳定读模型。"""
    handler = bundle_handler or build_survival_pack_bundle
    return _attach_shared_contract_metadata(
        handler(
            runtime_config=runtime_config,
            repo_root=str(repo_root or "").strip(),
        ),
        runtime_config=runtime_config,
        tool_name="survival_pack_status_bundle",
        contract_name=SURVIVAL_PACK_STATUS_BUNDLE_CONTRACT_NAME,
        tool_access="read_only",
    )


def actuation_status_bundle_data(
    *,
    runtime_config: dict,
    limit: int = 5,
    bundle_handler=None,
) -> dict:
    """返回 Wave 6 actuation readiness 的稳定读模型。"""
    handler = bundle_handler or build_actuation_status_bundle
    return _attach_shared_contract_metadata(
        handler(
            runtime_config=runtime_config,
            limit=_normalize_limit(limit),
        ),
        runtime_config=runtime_config,
        tool_name="actuation_status_bundle",
        contract_name=ACTUATION_STATUS_BUNDLE_CONTRACT_NAME,
        tool_access="read_only",
    )


def mail_triage_status_bundle_data(
    *,
    runtime_config: dict,
    source: str = "fixture",
    fixture_dir: str = "",
    limit: int = 20,
    unread_only: bool = True,
    bundle_handler=None,
) -> dict:
    """返回 Wave 5B mail triage 的稳定 preview 读模型。"""
    handler = bundle_handler or build_mail_triage_bundle
    return _attach_shared_contract_metadata(
        handler(
            runtime_config=runtime_config,
            source=str(source or "").strip() or "fixture",
            fixture_dir=str(fixture_dir or "").strip(),
            limit=_normalize_limit(limit),
            unread_only=bool(unread_only),
        ),
        runtime_config=runtime_config,
        tool_name="mail_triage_status_bundle",
        contract_name=MAIL_TRIAGE_STATUS_BUNDLE_CONTRACT_NAME,
        tool_access="preview_only",
    )


def calendar_time_status_bundle_data(
    *,
    runtime_config: dict,
    target_date: str = "",
    bundle_handler=None,
) -> dict:
    """返回 Wave 5C calendar/free-busy/time-blocking 的稳定读模型。"""
    handler = bundle_handler or build_calendar_time_bundle
    return _attach_shared_contract_metadata(
        handler(
            runtime_config=runtime_config,
            target_date=str(target_date or "").strip(),
        ),
        runtime_config=runtime_config,
        tool_name="calendar_time_status_bundle",
        contract_name=CALENDAR_TIME_STATUS_BUNDLE_CONTRACT_NAME,
        tool_access="read_only",
    )


def lifelog_skill_status_bundle_data(
    *,
    runtime_config: dict,
    target_date: str = "",
    bundle_handler=None,
) -> dict:
    """返回 Wave 5D skill_log / blocker 的稳定读模型。"""
    handler = bundle_handler or build_lifelog_skill_bundle
    return _attach_shared_contract_metadata(
        handler(
            runtime_config=runtime_config,
            target_date=str(target_date or "").strip(),
        ),
        runtime_config=runtime_config,
        tool_name="lifelog_skill_status_bundle",
        contract_name=LIFELOG_SKILL_STATUS_BUNDLE_CONTRACT_NAME,
        tool_access="read_only",
    )


def lifelog_review_hub_bundle_data(
    *,
    runtime_config: dict,
    bundle_handler=None,
) -> dict:
    """返回 Wave 7 LifeLog review hub 的稳定读模型。"""
    handler = bundle_handler or build_lifelog_review_hub_bundle
    return _attach_shared_contract_metadata(
        handler(
            runtime_config=runtime_config,
        ),
        runtime_config=runtime_config,
        tool_name="lifelog_review_hub_bundle",
        contract_name=LIFELOG_REVIEW_HUB_BUNDLE_CONTRACT_NAME,
        tool_access="read_only",
    )


def netweave_operator_review_bundle_data(
    *,
    runtime_config: dict,
    session_id: str = "",
    limit: int = 10,
    due_within_days: int = 7,
    bundle_handler=None,
) -> dict:
    """返回 Wave 7 NetWeave operator review 的稳定读模型。"""
    handler = bundle_handler or build_netweave_operator_review_bundle
    return _attach_shared_contract_metadata(
        handler(
            runtime_config=runtime_config,
            session_id=str(session_id or "").strip(),
            limit=_normalize_limit(limit),
            due_within_days=_normalize_positive_int(due_within_days, default=7),
        ),
        runtime_config=runtime_config,
        tool_name="netweave_operator_review_bundle",
        contract_name=NETWEAVE_OPERATOR_REVIEW_BUNDLE_CONTRACT_NAME,
        tool_access="read_only",
    )


def infostream_weekly_stats_data(
    fact_db_path: str,
    *,
    days: int = 7,
    stats_handler=None,
) -> dict:
    """返回 legacy InfoStream 周统计的稳定读模型。"""
    normalized_days = _normalize_positive_int(days, default=7)
    handler = stats_handler or get_weekly_stats
    return _ensure_ok_status(
        handler(
            fact_db_path,
            days=normalized_days,
        )
    )


def youtube_intake_review_data(
    *,
    runtime_config: dict | None = None,
    limit: int = 5,
    review_handler=None,
) -> dict:
    """返回 YouTube intake review 的稳定读模型。"""
    handler = review_handler or build_youtube_intake_review
    return _ensure_ok_status(
        handler(
            _resolve_youtube_state_db_path(runtime_config),
            limit=_normalize_limit(limit),
        )
    )


def youtube_receipts_data(
    *,
    runtime_config: dict | None = None,
    run_id: str = "",
    limit: int = 20,
    receipts_handler=None,
) -> dict:
    """返回 YouTube staging receipts 的稳定读模型。"""
    handler = receipts_handler or _load_youtube_receipts_handler()
    normalized_run_id = str(run_id or "").strip() or None
    return _ensure_ok_status(
        handler(
            _resolve_youtube_receipts_path(runtime_config),
            run_id=normalized_run_id,
            limit=_normalize_limit(limit),
        )
    )


def wealthpulse_review_data(
    fact_db_path: str,
    *,
    since_days: int = 30,
    account: str = "",
    review_handler=None,
) -> dict:
    """返回 WealthPulse review 的稳定读模型。"""
    normalized_since_days = _normalize_positive_int(since_days, default=30)
    normalized_account = str(account or "").strip()
    handler = review_handler or execute_wealthpulse_review
    return _ensure_ok_status(
        handler(
            fact_db_path,
            since_days=normalized_since_days,
            account=normalized_account,
            write_artifact=False,
        )
    )


def operator_kpi_cockpit_data(
    fact_db_path: str,
    *,
    since_days: int = 7,
    limit: int = 5,
    account: str = "",
    max_gap_hours: int = 28,
    summary_handler=None,
) -> dict:
    """Return unified operator KPI cockpit payload."""
    handler = summary_handler or execute_operator_kpi_summary
    return _ensure_ok_status(
        handler(
            fact_db_path,
            since_days=_normalize_positive_int(since_days, default=7),
            limit=_normalize_limit(limit),
            account=str(account or "").strip(),
            max_gap_hours=_normalize_positive_int(max_gap_hours, default=28),
        )
    )


def private_knowledge_base_search_data(
    *,
    query: str,
    top_k: int = 5,
    filters: dict | None = None,
    runtime_config: dict | None = None,
    kb_search_handler=None,
) -> dict:
    """返回私有知识库搜索的稳定读模型。"""
    normalized_query = _normalize_query(query)
    effective_runtime_config = dict(runtime_config or {})
    embedding_config = dict(effective_runtime_config.get("embedding", {}) or {})
    knowledge_base_config = dict(effective_runtime_config.get("knowledge_base", {}) or {})
    effective_filters = dict(filters) if filters is not None else dict(knowledge_base_config.get("filters", {}) or {}) or None
    handler = kb_search_handler or search_private_knowledge_base
    return _ensure_ok_status(
        handler(
            normalized_query,
            db_path=str(knowledge_base_config.get("db_path", "~/.solo-infra/knowledge_base.db") or "~/.solo-infra/knowledge_base.db"),
            vector_store_path=str(
                knowledge_base_config.get("vector_store_path", "~/.solo-infra/knowledge/vectors")
                or "~/.solo-infra/knowledge/vectors"
            ),
            embedding_api_key=str(embedding_config.get("api_key", "") or ""),
            embedding_model=str(embedding_config.get("model", "Pro/BAAI/bge-m3") or "Pro/BAAI/bge-m3"),
            embedding_base_url=str(
                embedding_config.get("base_url", "https://api.siliconflow.cn/v1")
                or "https://api.siliconflow.cn/v1"
            ),
            top_k=_normalize_top_k(top_k),
            filters=effective_filters,
        )
    )


def ckr_merge_health_check_data(
    *,
    runtime_config: dict | None,
    limit: int = 8,
    lookback_days: int = 10,
    execution_handler=None,
) -> dict:
    """Run CKR merge health check and return AI-assisted duplicate candidates."""
    handler = execution_handler or run_ckr_merge_health_check
    payload = handler(
        _extract_knowledge_db_path(runtime_config),
        limit=_normalize_limit(limit),
        lookback_days=_normalize_positive_int(lookback_days, default=10),
    )
    return _attach_execution_contract_metadata(
        payload,
        runtime_config=runtime_config,
        tool_name="ckr_merge_health_check",
        contract_name=CKR_MERGE_HEALTH_CHECK_CONTRACT_NAME,
    )


def apply_knowledge_governance_decisions_data(
    *,
    runtime_config: dict | None,
    decisions: list[dict] | None,
    reviewed_by: str = "",
    principal_id: str = "",
    cockpit_name: str = "",
    execution_handler=None,
) -> dict:
    """Apply one or more CKR review decisions."""
    normalized_decisions = [dict(item) for item in list(decisions or []) if isinstance(item, dict)]
    if not normalized_decisions:
        return _attach_execution_contract_metadata(
            {"status": "invalid_input", "reason": "decisions_required"},
            runtime_config=runtime_config,
            tool_name="apply_knowledge_governance_decisions",
            contract_name=APPLY_KNOWLEDGE_GOVERNANCE_DECISIONS_CONTRACT_NAME,
        )
    handler = execution_handler or apply_knowledge_governance_decisions
    payload = handler(
        _extract_knowledge_db_path(runtime_config),
        decisions=normalized_decisions,
        reviewed_by=_resolve_operator_identity(
            explicit_operator=reviewed_by,
            principal_id=principal_id,
            cockpit_name=cockpit_name,
        ),
    )
    return _attach_execution_contract_metadata(
        payload,
        runtime_config=runtime_config,
        tool_name="apply_knowledge_governance_decisions",
        contract_name=APPLY_KNOWLEDGE_GOVERNANCE_DECISIONS_CONTRACT_NAME,
    )


def preview_knowledge_governance_decisions_data(
    *,
    runtime_config: dict | None,
    decisions: list[dict] | None,
    preview_handler=None,
) -> dict:
    """Preview one or more knowledge governance decisions."""
    normalized_decisions = [dict(item) for item in list(decisions or []) if isinstance(item, dict)]
    if not normalized_decisions:
        return _attach_shared_contract_metadata(
            {"status": "invalid_input", "reason": "decisions_required"},
            runtime_config=runtime_config,
            tool_name="preview_knowledge_governance_decisions",
            contract_name=PREVIEW_KNOWLEDGE_GOVERNANCE_DECISIONS_CONTRACT_NAME,
            tool_access="preview_only",
        )
    handler = preview_handler or preview_knowledge_governance_decisions
    payload = handler(
        _extract_knowledge_db_path(runtime_config),
        decisions=normalized_decisions,
    )
    return _attach_shared_contract_metadata(
        payload,
        runtime_config=runtime_config,
        tool_name="preview_knowledge_governance_decisions",
        contract_name=PREVIEW_KNOWLEDGE_GOVERNANCE_DECISIONS_CONTRACT_NAME,
        tool_access="preview_only",
    )


def execute_approved_knowledge_governance_decisions_data(
    *,
    runtime_config: dict | None,
    request_id: str,
    reviewed_by: str,
    reason: str,
    decisions: list[dict] | None,
    approval_verdict: dict | None = None,
    execution_lease: dict | None = None,
    principal_id: str = "",
    cockpit_name: str = "",
    execution_handler=None,
) -> dict:
    """Execute approved knowledge governance decisions."""
    gate_block = _execute_approved_gate_block(
        approval_verdict=approval_verdict,
        execution_lease=execution_lease,
        tool_name="execute_approved_knowledge_governance_decisions",
        contract_name=EXECUTE_APPROVED_KNOWLEDGE_GOVERNANCE_DECISIONS_CONTRACT_NAME,
        runtime_config=runtime_config,
        request_id=str(request_id or "").strip(),
        write_lane="knowledge_governance",
    )
    if gate_block is not None:
        return gate_block
    handler = execution_handler or execute_approved_knowledge_governance_decisions
    payload = handler(
        _extract_knowledge_db_path(runtime_config),
        request_id=str(request_id or "").strip(),
        reviewed_by=_resolve_operator_identity(
            explicit_operator=reviewed_by,
            principal_id=principal_id,
            cockpit_name=cockpit_name,
        ),
        reason=str(reason or "").strip(),
        decisions=[dict(item) for item in list(decisions or []) if isinstance(item, dict)],
    )
    return _attach_execution_contract_metadata(
        payload,
        runtime_config=runtime_config,
        tool_name="execute_approved_knowledge_governance_decisions",
        contract_name=EXECUTE_APPROVED_KNOWLEDGE_GOVERNANCE_DECISIONS_CONTRACT_NAME,
    )


def inspect_knowledge_governance_receipts_data(
    *,
    runtime_config: dict | None,
    request_id: str = "",
    limit: int = 20,
    receipts_handler=None,
) -> dict:
    """Read knowledge governance receipts."""
    handler = receipts_handler or inspect_knowledge_governance_receipts
    payload = handler(
        _extract_knowledge_db_path(runtime_config),
        request_id=str(request_id or "").strip(),
        limit=_normalize_limit(limit),
    )
    return _attach_shared_contract_metadata(
        payload,
        runtime_config=runtime_config,
        tool_name="inspect_knowledge_governance_receipts",
        contract_name=KNOWLEDGE_GOVERNANCE_RECEIPTS_CONTRACT_NAME,
        tool_access="read_only",
    )


def preview_knowledge_merge_actions_data(
    *,
    runtime_config: dict | None,
    actions: list[dict] | None,
    preview_handler=None,
) -> dict:
    """Preview one or more CKR merge actions."""
    normalized_actions = [dict(item) for item in list(actions or []) if isinstance(item, dict)]
    if not normalized_actions:
        return _attach_shared_contract_metadata(
            {"status": "invalid_input", "reason": "actions_required"},
            runtime_config=runtime_config,
            tool_name="preview_knowledge_merge_actions",
            contract_name=PREVIEW_KNOWLEDGE_MERGE_ACTIONS_CONTRACT_NAME,
            tool_access="preview_only",
        )
    handler = preview_handler or preview_knowledge_merge_actions
    payload = handler(
        _extract_knowledge_db_path(runtime_config),
        actions=normalized_actions,
    )
    return _attach_shared_contract_metadata(
        payload,
        runtime_config=runtime_config,
        tool_name="preview_knowledge_merge_actions",
        contract_name=PREVIEW_KNOWLEDGE_MERGE_ACTIONS_CONTRACT_NAME,
        tool_access="preview_only",
    )


def execute_approved_knowledge_merge_actions_data(
    *,
    runtime_config: dict | None,
    request_id: str,
    reviewed_by: str,
    reason: str,
    actions: list[dict] | None,
    approval_verdict: dict | None = None,
    execution_lease: dict | None = None,
    principal_id: str = "",
    cockpit_name: str = "",
    execution_handler=None,
) -> dict:
    """Execute approved CKR merge actions."""
    gate_block = _execute_approved_gate_block(
        approval_verdict=approval_verdict,
        execution_lease=execution_lease,
        tool_name="execute_approved_knowledge_merge_actions",
        contract_name=EXECUTE_APPROVED_KNOWLEDGE_MERGE_ACTIONS_CONTRACT_NAME,
        runtime_config=runtime_config,
        request_id=str(request_id or "").strip(),
        write_lane="knowledge_merge",
    )
    if gate_block is not None:
        return gate_block
    handler = execution_handler or execute_approved_knowledge_merge_actions
    payload = handler(
        _extract_knowledge_db_path(runtime_config),
        request_id=str(request_id or "").strip(),
        reviewed_by=_resolve_operator_identity(
            explicit_operator=reviewed_by,
            principal_id=principal_id,
            cockpit_name=cockpit_name,
        ),
        reason=str(reason or "").strip(),
        actions=[dict(item) for item in list(actions or []) if isinstance(item, dict)],
    )
    return _attach_execution_contract_metadata(
        payload,
        runtime_config=runtime_config,
        tool_name="execute_approved_knowledge_merge_actions",
        contract_name=EXECUTE_APPROVED_KNOWLEDGE_MERGE_ACTIONS_CONTRACT_NAME,
    )


def inspect_knowledge_merge_action_receipts_data(
    *,
    runtime_config: dict | None,
    request_id: str = "",
    limit: int = 20,
    receipts_handler=None,
) -> dict:
    """Read CKR merge action receipts."""
    handler = receipts_handler or inspect_knowledge_merge_action_receipts
    payload = handler(
        _extract_knowledge_db_path(runtime_config),
        request_id=str(request_id or "").strip(),
        limit=_normalize_limit(limit),
    )
    return _attach_shared_contract_metadata(
        payload,
        runtime_config=runtime_config,
        tool_name="inspect_knowledge_merge_action_receipts",
        contract_name=INSPECT_KNOWLEDGE_MERGE_ACTION_RECEIPTS_CONTRACT_NAME,
        tool_access="read_only",
    )


def topic_research_history_data(
    fact_db_path: str,
    *,
    limit: int = 10,
    run_type: str = "",
    locale: str = "",
    history_handler=None,
) -> dict:
    """返回 topic research 历史读模型。"""
    handler = history_handler or list_topic_research_runs
    items = list(
        handler(
            fact_db_path,
            limit=_normalize_limit(limit),
            run_type=str(run_type or "").strip(),
            locale=str(locale or "").strip(),
        )
        or []
    )
    return {"status": "ok", "count": len(items), "items": items}


def topic_research_closeout_bundle_data(
    fact_db_path: str,
    *,
    run_id: str = "",
    watchlist_set: str = "default",
    min_task_score: int = 80,
    preview_limit: int = 5,
    history_limit: int = 5,
    closeout_handler=None,
) -> dict:
    """返回 topic research 的 Wave 3 closeout 聚合面。"""
    handler = closeout_handler or build_topic_research_closeout_bundle
    return _attach_shared_contract_metadata(
        cast(Any, handler)(
            fact_db_path,
            run_id=str(run_id or "").strip(),
            watchlist_set=str(watchlist_set or "default").strip() or "default",
            min_task_score=_normalize_positive_int(min_task_score, default=80),
            preview_limit=_normalize_positive_int(preview_limit, default=5),
            history_limit=_normalize_positive_int(history_limit, default=5),
        ),
        runtime_config={"state": {"fact_db": fact_db_path}},
        tool_name="topic_research_closeout_bundle",
        contract_name=TOPIC_RESEARCH_CLOSEOUT_BUNDLE_CONTRACT_NAME,
        tool_access="read_only",
    )


def topic_research_run_detail_data(
    fact_db_path: str,
    *,
    run_id: str,
    detail_handler=None,
    findings_handler=None,
    kb_candidates_handler=None,
) -> dict:
    """返回单次 topic research run 的详情。"""
    normalized_run_id = str(run_id or "").strip()
    handler = detail_handler or get_topic_research_run_detail
    detail = handler(fact_db_path, normalized_run_id)
    if not detail:
        return {"status": "not_found", "run": None}
    findings_loader = findings_handler or list_topic_research_findings
    kb_candidates_loader = kb_candidates_handler or list_topic_research_kb_candidates
    run_payload = dict(detail)
    run_payload["findings"] = [
        _normalize_topic_research_finding_item(item)
        for item in _normalize_topic_research_items(
            findings_loader(
                fact_db_path,
                run_id=normalized_run_id,
                limit=100,
            )
        )
    ]
    run_payload["kb_candidates"] = list(kb_candidates_loader(fact_db_path, run_id=normalized_run_id, limit=100) or [])
    return {"status": "ok", "run": run_payload}


def topic_research_findings_data(
    fact_db_path: str,
    *,
    run_id: str = "",
    topic: str = "",
    locale: str = "",
    limit: int = 20,
    findings_handler=None,
) -> dict:
    """返回 topic research findings 读模型。"""
    handler = findings_handler or list_topic_research_findings
    items = [
        _normalize_topic_research_finding_item(item)
        for item in _normalize_topic_research_items(
            handler(
                fact_db_path,
                run_id=str(run_id or "").strip(),
                topic=str(topic or "").strip(),
                locale=str(locale or "").strip(),
                limit=_normalize_limit(limit),
            )
        )
    ]
    return {"status": "ok", "count": len(items), "items": items}


def _normalize_topic_research_items(payload: Any) -> list[dict]:
    if isinstance(payload, dict):
        return list(payload.get("items") or [])
    return list(payload or [])


def _normalize_topic_research_finding_item(item: dict) -> dict:
    payload = dict(item or {})
    promotion_status = str(payload.get("promotion_status", "") or "unreviewed").strip() or "unreviewed"
    payload["source_type"] = str(payload.get("source_type", "") or "research_finding")
    payload["authority_level"] = str(payload.get("authority_level", "") or "raw")
    payload["promotion_status"] = promotion_status
    return payload


def topic_watchlist_registry_data(
    fact_db_path: str,
    *,
    watchlist_set: str = "default",
    enabled_only: bool = True,
    limit: int = 20,
    watchlist_handler=None,
) -> dict:
    """返回 topic watchlist registry 读模型。"""
    normalized_watchlist_set = str(watchlist_set or "default").strip() or "default"
    handler = watchlist_handler or list_topic_watchlist
    items = list(
        handler(
            fact_db_path,
            watchlist_set=normalized_watchlist_set,
            enabled_only=bool(enabled_only),
            limit=_normalize_limit(limit),
        )
        or []
    )
    return {
        "status": "ok",
        "watchlist_set": normalized_watchlist_set,
        "count": len(items),
        "items": items,
    }


def upsert_topic_watchlist_data(
    *,
    runtime_config: dict,
    topic: str,
    watchlist_set: str = "default",
    locales: list[str] | None = None,
    notes: str = "",
    enabled: bool = True,
    metadata: dict | None = None,
    reason: str = "",
    request_id: str = "",
    principal_id: str = "",
    cockpit_name: str = "",
    execution_handler=None,
) -> dict:
    """新增或更新一条 topic watchlist 条目。"""
    normalized_topic = str(topic or "").strip()
    normalized_watchlist_set = str(watchlist_set or "default").strip() or "default"
    if not normalized_topic:
        return _attach_execution_contract_metadata(
            {"status": "invalid_input", "reason": "topic_required"},
            runtime_config=runtime_config,
            tool_name="upsert_topic_watchlist",
            contract_name=UPSERT_TOPIC_WATCHLIST_CONTRACT_NAME,
        )
    actor, actor_source = _resolve_operator_identity_with_source(
        explicit_operator="",
        principal_id=principal_id,
        cockpit_name=cockpit_name,
    )
    missing_reason = _resolve_write_input_missing_reason(
        actor=actor,
        request_id=request_id,
        reason=reason,
    )
    if missing_reason:
        return _attach_execution_contract_metadata(
            {"status": "invalid_input", "reason": missing_reason},
            runtime_config=runtime_config,
            tool_name="upsert_topic_watchlist",
            contract_name=UPSERT_TOPIC_WATCHLIST_CONTRACT_NAME,
        )
    handler = execution_handler or upsert_topic_watchlist
    item = handler(
        _extract_fact_db_path(runtime_config),
        watchlist_set=normalized_watchlist_set,
        topic=normalized_topic,
        locales=_normalize_topic_watchlist_locales(locales),
        notes=str(notes or ""),
        enabled=bool(enabled),
        metadata=dict(metadata or {}),
    )
    return _attach_execution_contract_metadata(
        {
            "status": "ok",
            "watchlist_set": normalized_watchlist_set,
            "item": item,
            "actor_source": actor_source,
            "request_id": str(request_id or "").strip(),
        },
        runtime_config=runtime_config,
        tool_name="upsert_topic_watchlist",
        contract_name=UPSERT_TOPIC_WATCHLIST_CONTRACT_NAME,
    )


def topic_research_kb_candidates_data(
    fact_db_path: str,
    *,
    run_id: str = "",
    status: str = "",
    limit: int = 20,
    candidates_handler=None,
) -> dict:
    """返回 topic research KB candidates 读模型。"""
    handler = candidates_handler or list_topic_research_kb_candidates
    items = list(
        handler(
            fact_db_path,
            run_id=str(run_id or "").strip(),
            status=str(status or "").strip(),
            limit=_normalize_limit(limit),
        )
        or []
    )
    return {"status": "ok", "count": len(items), "items": items}


def monthly_topic_landscape_status_data(
    fact_db_path: str,
    *,
    limit: int = 10,
    history_handler=None,
) -> dict:
    """返回月度 topic landscape 历史状态。"""
    handler = history_handler or list_topic_research_runs
    items = list(handler(fact_db_path, limit=_normalize_limit(limit), run_type="monthly_topic_landscape", locale="") or [])
    return {"status": "ok", "count": len(items), "items": items}


def preview_topic_research_data(
    *,
    runtime_config: dict,
    topic: str,
    locale: str = "dual",
    window_days: int = 30,
    depth: str = "standard",
    delivery_mode: str = "kb_only",
    preview_handler=None,
) -> dict:
    """返回 topic research preview 执行 payload。"""
    handler = preview_handler or preview_topic_research
    normalized_topic = str(topic or "").strip()
    if not normalized_topic:
        return _attach_execution_contract_metadata(
            {
                "status": "invalid_input",
                "reason": "topic_required",
                "mode": "preview",
                "findings": [],
                "kb_candidates": [],
                "persistence": {
                    "write_count": 0,
                    "db_write_count": 0,
                    "artifact_write_count": 0,
                    "publish_side_effect_count": 0,
                },
                "db_write_count": 0,
            },
            runtime_config=runtime_config,
            tool_name="preview_topic_research",
            contract_name=TOPIC_RESEARCH_PREVIEW_CONTRACT_NAME,
        )
    return _attach_execution_contract_metadata(
        handler(
            runtime_config=runtime_config,
            topic=normalized_topic,
            locale=str(locale or "dual").strip() or "dual",
            window_days=_normalize_positive_int(window_days, default=30),
            depth=str(depth or "standard").strip() or "standard",
            delivery_mode=str(delivery_mode or "kb_only").strip() or "kb_only",
        ),
        runtime_config=runtime_config,
        tool_name="preview_topic_research",
        contract_name=TOPIC_RESEARCH_PREVIEW_CONTRACT_NAME,
    )


def preview_topic_research_execution_request_data(
    *,
    runtime_config: dict,
    topic: str,
    preview_payload: dict | None = None,
    watchlist_set: str = "default",
    locale: str = "dual",
    window_days: int = 30,
    depth: str = "standard",
    delivery_mode: str = "kb_only",
) -> dict:
    """Build execute_topic_research arguments from a preview without executing or writing."""
    normalized_topic = str(topic or "").strip()
    if not normalized_topic:
        return _attach_shared_contract_metadata(
            {
                "status": "invalid_input",
                "reason": "topic_required",
                "mode": "preview",
                "topic": "",
                "execution_request": {},
                "expected_writes": [],
                "risk_summary": {"risk_level": "L0", "writes": False},
                "operator_confirmation_required": True,
                "db_write_count": 0,
                "persistence": {"write_count": 0, "db_write_count": 0, "receipt_count": 0},
            },
            runtime_config=runtime_config,
            tool_name="preview_topic_research_execution_request",
            contract_name=TOPIC_RESEARCH_EXECUTION_REQUEST_CONTRACT_NAME,
            tool_access="preview_only",
        )
    normalized_locale = str(locale or "dual").strip() or "dual"
    normalized_depth = str(depth or "standard").strip() or "standard"
    normalized_delivery_mode = str(delivery_mode or "kb_only").strip() or "kb_only"
    normalized_watchlist_set = str(watchlist_set or "default").strip() or "default"
    request_id = f"topic-research-execute-{datetime.now().strftime('%Y%m%d-%H%M%S')}"
    preview = dict(preview_payload or {})
    finding_count = len(list(preview.get("findings") or []))
    kb_candidate_count = len(list(preview.get("kb_candidates") or []))
    payload = {
        "status": "ok",
        "mode": "preview",
        "topic": normalized_topic,
        "execution_request": {
            "tool_name": "execute_topic_research",
            "request_id": request_id,
            "reason": f"用户确认基于 preview 执行 topic research: {normalized_topic}",
            "topic": normalized_topic,
            "watchlist_set": normalized_watchlist_set,
            "locale": normalized_locale,
            "window_days": _normalize_positive_int(window_days, default=30),
            "depth": normalized_depth,
            "delivery_mode": normalized_delivery_mode,
        },
        "retrieval_options": {
            "watchlist_set": normalized_watchlist_set,
            "locale": normalized_locale,
            "window_days": _normalize_positive_int(window_days, default=30),
            "depth": normalized_depth,
        },
        "preview_summary": {
            "finding_count": finding_count,
            "kb_candidate_count": kb_candidate_count,
            "preview_status": str(preview.get("status") or ""),
        },
        "expected_writes": [
            "topic_research_history",
            "topic_research_findings",
            "topic_research_kb_candidates",
            "durable_retrieval_artifact",
        ],
        "risk_summary": {
            "risk_level": "L1_after_confirmation",
            "writes": False,
            "this_tool_writes": False,
            "execute_tool_writes": True,
        },
        "operator_confirmation_required": True,
        "db_write_count": 0,
        "persistence": {"write_count": 0, "db_write_count": 0, "receipt_count": 0},
    }
    return _attach_shared_contract_metadata(
        payload,
        runtime_config=runtime_config,
        tool_name="preview_topic_research_execution_request",
        contract_name=TOPIC_RESEARCH_EXECUTION_REQUEST_CONTRACT_NAME,
        tool_access="preview_only",
    )


def execute_topic_research_data(
    *,
    runtime_config: dict,
    topic: str,
    locale: str = "dual",
    window_days: int = 30,
    depth: str = "standard",
    delivery_mode: str = "kb_only",
    reason: str = "",
    request_id: str = "",
    principal_id: str = "",
    cockpit_name: str = "",
    execution_handler=None,
) -> dict:
    """返回 topic research execute payload。"""
    actor, actor_source = _resolve_operator_identity_with_source(
        explicit_operator="",
        principal_id=principal_id,
        cockpit_name=cockpit_name,
    )
    missing_reason = _resolve_write_input_missing_reason(
        actor=actor,
        request_id=request_id,
        reason=reason,
    )
    if missing_reason:
        return _attach_execution_contract_metadata(
            {"status": "invalid_input", "reason": missing_reason},
            runtime_config=runtime_config,
            tool_name="execute_topic_research",
            contract_name=EXECUTE_TOPIC_RESEARCH_CONTRACT_NAME,
        )
    handler = execution_handler or execute_topic_research
    payload = handler(
        runtime_config=runtime_config,
        topic=_normalize_query(topic),
        locale=str(locale or "dual").strip() or "dual",
        window_days=_normalize_positive_int(window_days, default=30),
        depth=str(depth or "standard").strip() or "standard",
        delivery_mode=str(delivery_mode or "kb_only").strip() or "kb_only",
    )
    return _attach_execution_contract_metadata(
        {
            **dict(payload or {}),
            "actor_source": actor_source,
            "request_id": str(request_id or "").strip(),
        },
        runtime_config=runtime_config,
        tool_name="execute_topic_research",
        contract_name=EXECUTE_TOPIC_RESEARCH_CONTRACT_NAME,
    )


def preview_monthly_topic_landscape_data(
    *,
    runtime_config: dict,
    watchlist_set: str = "default",
    locale: str = "dual",
    window_days: int = 30,
    depth: str = "standard",
    preview_handler=None,
) -> dict:
    """返回 monthly topic landscape preview payload。"""
    handler = preview_handler or preview_monthly_topic_landscape
    return _attach_execution_contract_metadata(
        handler(
            runtime_config=runtime_config,
            watchlist_set=str(watchlist_set or "default").strip() or "default",
            locale=str(locale or "dual").strip() or "dual",
            window_days=_normalize_positive_int(window_days, default=30),
            depth=str(depth or "standard").strip() or "standard",
        ),
        runtime_config=runtime_config,
        tool_name="preview_monthly_topic_landscape",
        contract_name=MONTHLY_TOPIC_LANDSCAPE_PREVIEW_CONTRACT_NAME,
    )


def execute_monthly_topic_landscape_data(
    *,
    runtime_config: dict,
    watchlist_set: str = "default",
    locale: str = "dual",
    window_days: int = 30,
    depth: str = "standard",
    reason: str = "",
    request_id: str = "",
    principal_id: str = "",
    cockpit_name: str = "",
    execution_handler=None,
) -> dict:
    """返回 monthly topic landscape execute payload。"""
    actor, actor_source = _resolve_operator_identity_with_source(
        explicit_operator="",
        principal_id=principal_id,
        cockpit_name=cockpit_name,
    )
    missing_reason = _resolve_write_input_missing_reason(
        actor=actor,
        request_id=request_id,
        reason=reason,
    )
    if missing_reason:
        return _attach_execution_contract_metadata(
            {"status": "invalid_input", "reason": missing_reason},
            runtime_config=runtime_config,
            tool_name="execute_monthly_topic_landscape",
            contract_name=EXECUTE_MONTHLY_TOPIC_LANDSCAPE_CONTRACT_NAME,
        )
    handler = execution_handler or execute_monthly_topic_landscape
    payload = handler(
        runtime_config=runtime_config,
        watchlist_set=str(watchlist_set or "default").strip() or "default",
        locale=str(locale or "dual").strip() or "dual",
        window_days=_normalize_positive_int(window_days, default=30),
        depth=str(depth or "standard").strip() or "standard",
    )
    return _attach_execution_contract_metadata(
        {
            **dict(payload or {}),
            "actor_source": actor_source,
            "request_id": str(request_id or "").strip(),
        },
        runtime_config=runtime_config,
        tool_name="execute_monthly_topic_landscape",
        contract_name=EXECUTE_MONTHLY_TOPIC_LANDSCAPE_CONTRACT_NAME,
    )


def publish_topic_research_report_data(
    *,
    runtime_config: dict,
    run_id: str,
    request_id: str = "",
    reason: str = "",
    reviewed_by: str = "",
    principal_id: str = "",
    cockpit_name: str = "",
    publish_handler=None,
    detail_handler=None,
    findings_handler=None,
) -> dict:
    """返回 topic research report publish payload。"""
    normalized_run_id = str(run_id or "").strip()
    if not normalized_run_id:
        return _attach_execution_contract_metadata(
            {"status": "invalid_input", "reason": "run_id_required"},
            runtime_config=runtime_config,
            tool_name="publish_topic_research_report",
            contract_name=PUBLISH_TOPIC_RESEARCH_REPORT_CONTRACT_NAME,
        )
    actor, actor_source = _resolve_operator_identity_with_source(
        explicit_operator="",
        principal_id=principal_id,
        cockpit_name=cockpit_name,
    )
    missing_reason = _resolve_write_input_missing_reason(
        actor=actor,
        request_id=request_id,
        reason=reason,
    )
    if missing_reason:
        return _attach_execution_contract_metadata(
            {"status": "invalid_input", "reason": missing_reason, "run_id": normalized_run_id},
            runtime_config=runtime_config,
            tool_name="publish_topic_research_report",
            contract_name=PUBLISH_TOPIC_RESEARCH_REPORT_CONTRACT_NAME,
        )
    if not str(reviewed_by or "").strip():
        return _missing_reviewed_by_execution_payload(
            runtime_config=runtime_config,
            tool_name="publish_topic_research_report",
            contract_name=PUBLISH_TOPIC_RESEARCH_REPORT_CONTRACT_NAME,
        )
    detail_loader = detail_handler or get_topic_research_run_detail
    run_detail = detail_loader(_extract_fact_db_path(runtime_config), normalized_run_id)
    if not run_detail:
        return _attach_execution_contract_metadata(
            {"status": "not_found", "reason": "run_not_found", "run_id": normalized_run_id},
            runtime_config=runtime_config,
            tool_name="publish_topic_research_report",
            contract_name=PUBLISH_TOPIC_RESEARCH_REPORT_CONTRACT_NAME,
        )
    findings_loader = findings_handler or list_topic_research_findings
    detail_payload = dict(run_detail)
    detail_payload["findings"] = list(findings_loader(_extract_fact_db_path(runtime_config), run_id=normalized_run_id, limit=100) or [])
    handler = publish_handler or publish_topic_research_report
    telegram_config = dict((runtime_config or {}).get("telegram", {}) or {})
    payload = handler(
        bot_token=str(telegram_config.get("bot_token", "") or ""),
        chat_id=str(telegram_config.get("chat_id", "") or ""),
        run_detail=detail_payload,
    )
    return _attach_execution_contract_metadata(
        {
            **dict(payload or {}),
            "actor_source": actor_source,
            "request_id": str(request_id or "").strip(),
            "reviewed_by": str(reviewed_by or "").strip(),
        },
        runtime_config=runtime_config,
        tool_name="publish_topic_research_report",
        contract_name=PUBLISH_TOPIC_RESEARCH_REPORT_CONTRACT_NAME,
    )


def _normalize_topic_watchlist_locales(locales: list[str] | None) -> list[str]:
    normalized: list[str] = []
    for locale in list(locales or []):
        value = str(locale or "").strip().lower()
        if value in {"cn", "en", "dual"} and value not in normalized:
            normalized.append(value)
    if "dual" in normalized:
        return ["dual"]
    return normalized or ["dual"]


def incomplete_trace_runs(
    fact_db_path: str,
    *,
    run_id: str | None = None,
    limit: int = 10,
    audit_handler=None,
) -> dict:
    """返回 incomplete trace audit 的稳定读模型。"""
    if audit_handler is not None:
        return _run_audit_handler(
            fact_db_path,
            run_id=run_id,
            limit=limit,
            audit_handler=audit_handler,
        )

    normalized_limit = _normalize_limit(limit)
    normalized_run_id = _normalize_run_id(run_id)
    if normalized_run_id:
        rows = list_incomplete_runs(fact_db_path, run_id=normalized_run_id, limit=1)
        resume_runs = list_resume_runs(fact_db_path, source_run_id=normalized_run_id, limit=normalized_limit)
        try:
            recovery_candidates = list_resume_recovery_candidates(fact_db_path, run_id=normalized_run_id, limit=1)
        except Exception:
            recovery_candidates = []
        candidate = dict(recovery_candidates[0]) if recovery_candidates else None
        run = _enrich_incomplete_trace_run(rows[0], resume_policy_candidate=candidate) if rows else None
        return {
            "status": "ok",
            "mode": "single_run",
            "run_id": normalized_run_id,
            "run": run,
            "resume_run_count": len(resume_runs),
            "resume_runs": resume_runs,
        }

    runs = list_incomplete_runs(fact_db_path, limit=normalized_limit)
    try:
        recovery_candidates = list_resume_recovery_candidates(fact_db_path, limit=normalized_limit)
    except Exception:
        recovery_candidates = []
    candidates_by_run_id = {
        str(candidate.get("run_id", "") or ""): dict(candidate)
        for candidate in recovery_candidates
        if str(candidate.get("run_id", "") or "").strip()
    }
    enriched_runs = []
    for run in runs:
        resume_runs = list_resume_runs(
            fact_db_path,
            source_run_id=str(run.get("run_id", "") or ""),
            limit=normalized_limit,
        )
        enriched_run = _enrich_incomplete_trace_run(
            run,
            resume_policy_candidate=candidates_by_run_id.get(str(run.get("run_id", "") or "")),
        )
        enriched_runs.append(
            {
                **enriched_run,
                "resume_run_count": len(resume_runs),
                "latest_resume_run_id": str(resume_runs[0].get("run_id", "") or "") if resume_runs else "",
            }
        )
    return {
        "status": "ok",
        "mode": "recent_runs",
        "limit": normalized_limit,
        "restart_ready_count": sum(1 for run in enriched_runs if run.get("restart_ready")),
        "restart_preflight_ready_count": sum(1 for run in enriched_runs if run.get("restart_preflight_ready")),
        "restart_preflight_blocked_count": sum(1 for run in enriched_runs if not run.get("restart_preflight_ready")),
        "preferred_restart_count": sum(1 for run in enriched_runs if run.get("preferred_resume_mode") == "restart_from_entrypoint"),
        "preferred_continuation_count": sum(1 for run in enriched_runs if run.get("preferred_resume_mode") == "continue_from_transcript"),
        "resume_strategy_blocked_count": sum(1 for run in enriched_runs if run.get("resume_strategy_status") == "blocked"),
        "operator_restart_ready_count": sum(1 for run in enriched_runs if run.get("operator_resume_mode") == "restart_from_entrypoint"),
        "operator_restart_fallback_count": sum(1 for run in enriched_runs if run.get("operator_resume_is_fallback")),
        "operator_resume_blocked_count": sum(1 for run in enriched_runs if run.get("operator_resume_status") == "blocked"),
        "continuation_ready_count": sum(1 for run in enriched_runs if run.get("continuation_ready")),
        "snapshot_ready_count": sum(1 for run in enriched_runs if run.get("snapshot_ready")),
        "snapshot_blocked_count": sum(1 for run in enriched_runs if run.get("pending_snapshot_required_tools")),
        "snapshot_incomplete_count": sum(1 for run in enriched_runs if run.get("incomplete_snapshot_tools")),
        "replay_safe_pending_run_count": sum(
            1 for run in enriched_runs if (run.get("continuation_preview") or {}).get("replay_safe_tool_call_count", 0) > 0
        ),
        "snapshot_required_run_count": sum(
            1 for run in enriched_runs if (run.get("continuation_preview") or {}).get("snapshot_required_tool_count", 0) > 0
        ),
        "missing_snapshot_run_count": sum(
            1 for run in enriched_runs if (run.get("continuation_preview") or {}).get("missing_snapshot_tool_count", 0) > 0
        ),
        "runs": enriched_runs,
    }


def resume_recovery_engine_data(
    fact_db_path: str,
    *,
    limit: int = 10,
    engine_builder=None,
) -> dict:
    """Build the deterministic resume recovery plan for the operator."""
    normalized_limit = _normalize_limit(limit)
    normalized_path = str(Path(str(fact_db_path or "").strip()).expanduser())
    if not normalized_path:
        return {
            "status": "unavailable",
            "reason": "fact_db_not_configured",
            "limit": normalized_limit,
            "summary": _empty_resume_engine_summary(),
            "items": [],
            "wake_requests": [],
        }

    builder = engine_builder or plan_resume_recovery
    try:
        return builder(normalized_path, limit=normalized_limit)
    except sqlite3.OperationalError as exc:
        if "no such table: traces" not in str(exc):
            raise
        return {
            "status": "unavailable",
            "reason": "trace_schema_not_ready",
            "limit": normalized_limit,
            "summary": _empty_resume_engine_summary(),
            "items": [],
            "wake_requests": [],
        }


def resume_recovery_queue_data(
    fact_db_path: str,
    *,
    limit: int = 10,
    engine_payload: dict | None = None,
) -> dict:
    """Return one operator-facing queue for recoverable runtime resume items."""
    normalized_limit = _normalize_limit(limit)
    engine_payload = engine_payload or resume_recovery_engine_data(fact_db_path, limit=normalized_limit)
    if engine_payload.get("status") != "ok":
        return {
            "status": engine_payload.get("status", "unavailable"),
            "reason": engine_payload.get("reason", ""),
            "limit": normalized_limit,
            "summary": _empty_resume_queue_summary(),
            "items": [],
        }

    plan_items = list(engine_payload.get("items", []) or [])
    items = []
    for entry in plan_items:
        lane = str(entry.get("lane", "") or "")
        items.append(
            {
                "run_id": str(entry.get("run_id", "") or ""),
                "lane": lane,
                "skill": str(entry.get("skill", "") or ""),
                "stop_reason": str(entry.get("stop_reason", "") or ""),
                "current_phase": str(entry.get("current_phase", "") or ""),
                "operator_resume_status": str(entry.get("operator_resume_status", "") or ""),
                "operator_resume_mode": str(entry.get("operator_resume_mode", "") or ""),
                "operator_resume_reason": str(entry.get("operator_resume_reason", "") or ""),
                "resume_policy_decision": str(entry.get("resume_policy_decision", "") or ""),
                "resume_policy_reason_codes": list(entry.get("resume_policy_reason_codes", []) or []),
                "operator_resume_command_preview": str(entry.get("operator_resume_command_preview", "") or ""),
            }
        )

    plan_summary = engine_payload.get("summary", {}) or {}
    summary = {
        "item_count": plan_summary.get("candidate_count", len(items)),
        "continue_ready_count": plan_summary.get("continue_ready_count", 0),
        "restart_ready_count": plan_summary.get("restart_ready_count", 0),
        "restart_fallback_count": plan_summary.get("restart_fallback_count", 0),
        "cooldown_count": plan_summary.get("cooldown_count", 0),
        "manual_review_count": plan_summary.get("manual_review_count", 0),
        "blocked_count": plan_summary.get("blocked_count", 0),
    }
    return {
        "status": "ok",
        "limit": normalized_limit,
        "summary": summary,
        "items": items,
    }


def incomplete_trace_summary(
    fact_db_path: str,
    *,
    limit: int = 10,
    audit_handler=None,
) -> dict:
    """返回 incomplete trace 的简明 operator 摘要。"""
    result = incomplete_trace_runs(
        fact_db_path,
        run_id=None,
        limit=limit,
        audit_handler=audit_handler,
    )
    runs = list(result.get("runs", []))
    return {
        "status": result.get("status", "ok"),
        "mode": "summary",
        "limit": int(result.get("limit", _normalize_limit(limit)) or _normalize_limit(limit)),
        "run_count": len(runs),
        "restart_ready_count": int(result.get("restart_ready_count", 0) or 0),
        "operator_restart_ready_count": int(result.get("operator_restart_ready_count", 0) or 0),
        "operator_resume_blocked_count": int(result.get("operator_resume_blocked_count", 0) or 0),
        "continuation_ready_count": int(result.get("continuation_ready_count", 0) or 0),
        "snapshot_ready_count": int(result.get("snapshot_ready_count", 0) or 0),
        "snapshot_blocked_count": int(result.get("snapshot_blocked_count", 0) or 0),
        "replay_safe_pending_run_count": int(result.get("replay_safe_pending_run_count", 0) or 0),
        "snapshot_required_run_count": int(result.get("snapshot_required_run_count", 0) or 0),
        "missing_snapshot_run_count": int(result.get("missing_snapshot_run_count", 0) or 0),
        "runs": [
            {
                "run_id": str(run.get("run_id", "") or ""),
                "stop_reason": str(run.get("stop_reason", "") or ""),
                "preferred_resume_mode": str(run.get("preferred_resume_mode", "") or ""),
                "operator_resume_mode": str(run.get("operator_resume_mode", "") or ""),
                "operator_resume_status": str(run.get("operator_resume_status", "") or ""),
                "operator_resume_scope": str(run.get("operator_resume_scope", "") or ""),
                "operator_resume_command_preview": str(run.get("operator_resume_command_preview", "") or ""),
                "snapshot_ready": bool(run.get("snapshot_ready", False)),
                "resume_run_count": int(run.get("resume_run_count", 0) or 0),
                "safe_operator_action": str(((run.get("continuation_preview") or {}).get("safe_operator_action", "") or "")),
                "safe_resume_scope": str(((run.get("continuation_preview") or {}).get("safe_resume_scope", "") or "")),
                "replay_safe_tool_names": [
                    str(tool_name or "").strip()
                    for tool_name in list(((run.get("continuation_preview") or {}).get("replay_safe_tool_names") or []))
                    if str(tool_name or "").strip()
                ],
                "snapshot_required_tool_names": [
                    str(tool_name or "").strip()
                    for tool_name in list(((run.get("continuation_preview") or {}).get("snapshot_required_tool_names") or []))
                    if str(tool_name or "").strip()
                ],
                "missing_snapshot_tool_names": [
                    str(tool_name or "").strip()
                    for tool_name in list(((run.get("continuation_preview") or {}).get("missing_snapshot_tool_names") or []))
                    if str(tool_name or "").strip()
                ],
            }
            for run in runs
        ],
    }


def _run_audit_handler(
    fact_db_path: str,
    *,
    run_id: str | None = None,
    limit: int = 10,
    audit_handler,
) -> dict:
    """统一 run 级审计工具的参数归一化。"""
    normalized_limit = _normalize_limit(limit)
    normalized_run_id = _normalize_run_id(run_id)
    return audit_handler(
        fact_db_path,
        run_id=normalized_run_id,
        limit=normalized_limit,
    )


def _run_or_build_audit_payload(
    fact_db_path: str,
    *,
    run_id: str | None = None,
    limit: int = 10,
    tool_name: str,
    audit_handler=None,
    single_run_loader,
    recent_runs_lister,
) -> dict:
    """统一 run-audit 家族的共享 payload 构造。"""
    if audit_handler is not None:
        return _attach_shadow_run_audit_metadata(
            _run_audit_handler(
                fact_db_path,
                run_id=run_id,
                limit=limit,
                audit_handler=audit_handler,
            ),
            tool_name=tool_name,
        )

    normalized_limit = _normalize_limit(limit)
    normalized_run_id = _normalize_run_id(run_id)
    if normalized_run_id:
        run = single_run_loader(fact_db_path, normalized_run_id)
        return _attach_shadow_run_audit_metadata({
            "status": "ok",
            "mode": "single_run",
            "run_id": normalized_run_id,
            "run": run,
        }, tool_name=tool_name)

    runs = recent_runs_lister(fact_db_path, limit=normalized_limit)
    return _attach_shadow_run_audit_metadata({
        "status": "ok",
        "mode": "recent_runs",
        "limit": normalized_limit,
        "runs": runs,
    }, tool_name=tool_name)


def _attach_shadow_run_audit_metadata(payload: dict, *, tool_name: str) -> dict:
    return _attach_shared_contract_metadata(
        payload,
        runtime_config=None,
        tool_name=tool_name,
        contract_name=CONTROL_PLANE_SHADOW_RUN_AUDIT_CONTRACT_NAME,
        tool_access="read_only",
    )


def _normalize_run_id(run_id: str | None) -> str | None:
    """把空白 run_id 收敛为 None，避免下游出现多套判定。"""
    return str(run_id or "").strip() or None


def _now_iso() -> str:
    return datetime.now().astimezone().replace(microsecond=0).isoformat()


def _normalize_cockpit_focus(focus: str | None) -> str:
    return str(focus or "all").strip().lower() or "all"


def _filter_gate_entries(
    entries: list[dict],
    *,
    focus: str,
    include_all_for_unknown: bool = False,
) -> list[dict]:
    normalized_focus = _normalize_cockpit_focus(focus)
    if normalized_focus in {"", "all"} or include_all_for_unknown and normalized_focus == "unknown":
        return [dict(item) for item in entries]
    scope_tokens = _scope_match_tokens(normalized_focus)
    return [
        dict(item)
        for item in entries
        if _gate_entry_matches_scope(item, scope_tokens=scope_tokens)
    ]


def _scope_match_tokens(scope: str) -> set[str]:
    normalized = _normalize_cockpit_focus(scope)
    aliases = {
        "cognition": {"cognition"},
        "hotlist": {"cognition.hotlist", "hotlist"},
        "cognition.hotlist": {"cognition.hotlist", "hotlist"},
        "intelligence": {"cognition.intelligence", "intelligence", "world_intelligence"},
        "cognition.intelligence": {"cognition.intelligence", "intelligence", "world_intelligence"},
        "knowledge": {"cognition.knowledge", "knowledge"},
        "cognition.knowledge": {"cognition.knowledge", "knowledge"},
        "system.status": {"system.status", "control_plane", "operator_kpi", "command_center", "status"},
        "status": {"system.status", "control_plane", "operator_kpi", "command_center", "status"},
        "health": {"system.status", "control_plane", "operator_kpi", "command_center", "status"},
        "task": {"taskforge", "task"},
        "taskforge": {"taskforge", "task"},
        "recovery": {"recovery", "receipt", "inspect"},
        "receipt": {"recovery", "receipt", "inspect"},
        "topic_research": {"topic_research", "research", "publish"},
    }
    return aliases.get(normalized, {normalized})


def _gate_entry_matches_scope(item: dict, *, scope_tokens: set[str]) -> bool:
    haystack = " ".join(
        str(value or "").lower()
        for value in (
            item.get("subsystem_id"),
            item.get("tool_name"),
            item.get("contract_type"),
            item.get("domain"),
        )
    )
    return any(token and token in haystack for token in scope_tokens)


def _build_operator_attention_sections(*, gate_entries: list[dict], limit: int) -> dict:
    normalized_limit = _normalize_limit(limit)
    safe_reads = [
        _compact_human_gate_entry(item)
        for item in gate_entries
        if str(item.get("gate_state", "") or "") == "allowed"
        and str(item.get("contract_type", "") or "") == "read"
        and not _is_direct_write_tool(str(item.get("tool_name", "") or ""))
    ]
    safe_previews = [
        _compact_human_gate_entry(item)
        for item in gate_entries
        if str(item.get("contract_type", "") or "") == "preview"
        and str(item.get("gate_state", "") or "") in {"allowed", "input_required"}
        and not _is_direct_write_tool(str(item.get("tool_name", "") or ""))
    ]
    needs_confirmation = [
        _compact_human_gate_entry(item)
        for item in gate_entries
        if str(item.get("gate_state", "") or "") in {"requires_preview", "requires_approval"}
    ]
    needs_identity_or_input = _prioritize_attention_tools(
        [
            _compact_human_gate_entry(item)
            for item in gate_entries
            if str(item.get("gate_state", "") or "") in {"identity_required", "input_required"}
        ],
        priority_tool_names=("world_intelligence_batch_mark_read",),
    )
    recovery_and_receipts = [
        _compact_human_gate_entry(item)
        for item in gate_entries
        if str(item.get("contract_type", "") or "") in {"receipt_read", "recovery_inspect"}
        or "receipt" in str(item.get("tool_name", "") or "")
        or "recovery" in str(item.get("tool_name", "") or "")
    ]
    return {
        "safe_reads": safe_reads[:normalized_limit],
        "safe_previews": safe_previews[:normalized_limit],
        "needs_confirmation": needs_confirmation[:normalized_limit],
        "needs_identity_or_input": needs_identity_or_input[:normalized_limit],
        "recovery_and_receipts": recovery_and_receipts[:normalized_limit],
    }


def _prioritize_attention_tools(entries: list[dict], *, priority_tool_names: tuple[str, ...]) -> list[dict]:
    priority = {tool_name: index for index, tool_name in enumerate(priority_tool_names)}
    indexed_entries = list(enumerate(entries))
    ordered = sorted(
        indexed_entries,
        key=lambda item: (
            priority.get(str(item[1].get("tool_name", "") or ""), len(priority)),
            item[0],
        ),
    )
    return [item for _, item in ordered]


def _filter_safe_steps(steps: list[dict], *, focus: str, limit: int) -> list[dict]:
    normalized_focus = _normalize_cockpit_focus(focus)
    scope_tokens = _scope_match_tokens(normalized_focus)
    filtered = [
        _compact_safe_step(item)
        for item in list(steps or [])
        if not _is_direct_write_tool(str(item.get("tool_name", "") or ""))
        and (normalized_focus == "all" or _gate_entry_matches_scope(item, scope_tokens=scope_tokens))
    ]
    return filtered[: _normalize_limit(limit)]


def _compact_safe_step(item: dict) -> dict:
    return {
        "tool_name": str(item.get("tool_name", "") or ""),
        "subsystem_id": str(item.get("subsystem_id", "") or ""),
        "action_kind": str(item.get("action_kind", "") or "read"),
        "risk_level": str(item.get("risk_level", "") or "L0"),
        "reason": str(item.get("reason", "") or "safe L0 cockpit step"),
    }


def _fallback_safe_steps(*, attention_sections: dict, limit: int) -> list[dict]:
    candidates = list(attention_sections.get("safe_reads", []) or []) + list(attention_sections.get("safe_previews", []) or [])
    return [
        {
            "tool_name": str(item.get("tool_name", "") or ""),
            "subsystem_id": str(item.get("subsystem_id", "") or ""),
            "action_kind": "preview" if str(item.get("contract_type", "") or "") == "preview" else "read",
            "risk_level": str(item.get("risk_level", "") or "L0"),
            "reason": "safe fallback from attention section",
        }
        for item in candidates
        if not _is_direct_write_tool(str(item.get("tool_name", "") or ""))
    ][: _normalize_limit(limit)]


def _build_operator_brief_headline(*, session_bundle: dict) -> str:
    permission_summary = dict(session_bundle.get("profile_permission_summary", {}) or {})
    gate_summary = dict(session_bundle.get("gate_summary_by_state", {}) or {})
    if permission_summary.get("identity_missing") is True:
        return "当前可以安全读取与预览；写操作需要先提供身份、请求和确认"
    if int(gate_summary.get("requires_approval", 0) or 0) or int(gate_summary.get("requires_preview", 0) or 0):
        return "当前可以安全读取与预览；部分操作需要确认后才能执行"
    return "当前驾驶舱以只读和预览为主，写操作不会自动执行"


def _build_operator_system_posture(*, session_bundle: dict, gate_entries: list[dict]) -> dict:
    blocked_count = len(
        [
            item
            for item in gate_entries
            if _is_write_like_gate(item)
            and str(item.get("gate_state", "") or "") in {"requires_preview", "requires_approval", "identity_required", "input_required"}
        ]
    )
    identity_count = len([item for item in gate_entries if str(item.get("gate_state", "") or "") == "identity_required"])
    subsystem_summary = dict((session_bundle.get("subsystem_inventory", {}) or {}).get("summary", {}) or {})
    degraded_count = int(subsystem_summary.get("degraded_count", 0) or 0)
    status = "needs_attention" if blocked_count or identity_count else "ok"
    if degraded_count and status == "ok":
        status = "degraded"
    return {
        "status": status,
        "blocked_write_count": blocked_count,
        "identity_required_count": identity_count,
        "degraded_subsystem_count": degraded_count,
    }


def _interpret_cockpit_scope(*, user_intent: str, scope: str) -> dict:
    explicit_scope = _normalize_cockpit_focus(scope)
    if explicit_scope != "all":
        return {"scope": _canonical_cockpit_scope(explicit_scope), "source": "explicit_scope", "ambiguous": False}
    normalized_intent = str(user_intent or "").strip().lower()
    if not normalized_intent:
        return {"scope": "all", "source": "empty_intent", "ambiguous": True}
    keyword_map = (
        ("cognition.hotlist", ("热点", "hotlist")),
        (
            "cognition.intelligence",
            (
                "情报",
                "事件",
                "已读",
                "未读",
                "批量标",
                "标已读",
                "昨天以前",
                "before",
                "mark read",
                "read",
                "intelligence",
                "event",
            ),
        ),
        ("cognition.knowledge", ("知识", "knowledge", "ckr", "wiki")),
        ("cognition.creation", ("创作", "写作", "头条", "母稿", "content", "writing", "draft")),
        ("system.status", ("系统状态", "状态", "健康", "驾驶舱", "cockpit", "status", "health")),
        ("taskforge", ("任务", "task", "inbox")),
        ("recovery", ("恢复", "receipt", "失败", "刚才", "recovery")),
        ("topic_research", ("发布", "研究报告", "research report", "topic research", "publish")),
    )
    for mapped_scope, keywords in keyword_map:
        if any(keyword in normalized_intent for keyword in keywords):
            return {"scope": mapped_scope, "source": "intent_keyword", "ambiguous": False}
    return {"scope": "all", "source": "unmatched_intent", "ambiguous": True}


def _canonical_cockpit_scope(scope: str) -> str:
    aliases = {
        "hotlist": "cognition.hotlist",
        "intelligence": "cognition.intelligence",
        "knowledge": "cognition.knowledge",
        "creation": "cognition.creation",
        "content": "cognition.creation",
        "writing": "cognition.creation",
        "status": "system.status",
        "health": "system.status",
        "system": "system.status",
        "task": "taskforge",
        "tasks": "taskforge",
        "receipt": "recovery",
    }
    return aliases.get(_normalize_cockpit_focus(scope), _normalize_cockpit_focus(scope))


def _extract_governance_action_schema(action_catalog: dict) -> dict:
    for capability in list(action_catalog.get("capabilities", []) or []):
        if str(capability.get("tool_name", "") or "") != "preview_world_intelligence_governance_actions":
            continue
        schema = capability.get("action_schema")
        if isinstance(schema, dict):
            return dict(schema)
    return {}


def _governance_action_schema_guidance(schema: dict) -> list[str]:
    allowed = ", ".join(str(item) for item in list(schema.get("allowed_action_types", []) or []))
    invalid_aliases = ", ".join(str(alias) for alias in dict(schema.get("invalid_aliases", {}) or {}).keys())
    return [
        "preview_world_intelligence_governance_actions 是 L2 governance preview-only/no-write entrypoint；只提交 actions 列表做预览。",
        f"合法 action_type: {allowed}.",
        f"非法别名: {invalid_aliases}; relink/follow_event/merge_into 不可作为 action_type。",
        "将新闻挂接为主线增量时使用 relink_as_increment，并提供 source_event_id、target_event_id、expected_event_version/expected_source_version、expected_target_version、reason、operator_note。",
        "execute_approved_world_intelligence_governance_actions 仍需要显式审批，不放入 next_safe_actions。",
    ]


def _compact_human_gate_entry(item: dict) -> dict:
    entry = {
        "tool_name": str(item.get("tool_name", "") or ""),
        "subsystem_id": str(item.get("subsystem_id", "") or ""),
        "contract_type": str(item.get("contract_type", "") or ""),
        "risk_level": str(item.get("risk_level", "") or ""),
        "gate_state": str(item.get("gate_state", "") or ""),
        "gate_reason": str(item.get("gate_reason", "") or ""),
        "required_inputs": list(item.get("required_inputs", []) or []),
        "required_identity_fields": list(item.get("required_identity_fields", []) or []),
        "next_allowed_step": str(item.get("next_allowed_step", "") or ""),
        "approval_tool": str(item.get("approval_tool", "") or ""),
        "execute_tool": str(item.get("execute_tool", "") or ""),
        "receipt_tool": str(item.get("receipt_tool", "") or ""),
        "recovery_tool": str(item.get("recovery_tool", "") or ""),
    }
    if isinstance(item.get("action_schema"), dict):
        entry["action_schema"] = dict(item["action_schema"])
    for field in (
        "description",
        "input_examples",
        "optional_inputs",
        "action_types",
        "l1_action_types",
        "per_action_type_inputs",
        "common_fields",
        "field_projection_hints",
        "operator_hints",
    ):
        if field in item:
            value = item[field]
            if isinstance(value, dict):
                entry[field] = dict(value)
            elif isinstance(value, list):
                entry[field] = list(value)
            else:
                entry[field] = value
    return entry


def _compact_plan_step(item: dict, *, step_kind: str, required_confirmation: bool) -> dict:
    entry = _compact_human_gate_entry(item)
    entry["step_kind"] = step_kind
    entry["required_confirmation"] = required_confirmation
    gate_state = str(entry.get("gate_state", "") or "")
    entry["safe_to_run"] = (
        step_kind in {"read", "receipt"}
        and gate_state in {"allowed", "inspect_only"}
        and not _is_direct_write_tool(str(entry.get("tool_name", "") or ""))
    )
    entry["read_only"] = step_kind in {"read", "receipt"}
    entry["preview_only"] = step_kind == "preview"
    entry["needs_confirmation"] = required_confirmation or gate_state in {"requires_preview", "requires_approval"}
    entry["requires_workflow_profile"] = gate_state == "requires_workflow_profile"
    entry["blocked_by_missing_input"] = gate_state in {"input_required", "identity_required"}
    return entry


def _complete_scope_plan_steps(
    *,
    scope: str,
    capabilities: list[dict],
    proposed_read_steps: list[dict],
    proposed_preview_steps: list[dict],
    proposed_write_steps: list[dict],
    proposed_receipt_steps: list[dict],
    limit: int,
) -> tuple[list[dict], list[dict], list[dict], list[dict]]:
    capability_by_tool = {str(item.get("tool_name", "") or ""): item for item in capabilities}
    plan = _canonical_scope_plan(scope)
    if not plan:
        return proposed_read_steps, proposed_preview_steps, proposed_write_steps, proposed_receipt_steps
    return (
        _prioritize_named_plan_steps(
            proposed_read_steps,
            required_tool_names=plan["read"],
            capability_by_tool=capability_by_tool,
            step_kind="read",
            required_confirmation=False,
            limit=limit,
        ),
        _prioritize_named_plan_steps(
            proposed_preview_steps,
            required_tool_names=plan["preview"],
            capability_by_tool=capability_by_tool,
            step_kind="preview",
            required_confirmation=False,
            limit=limit,
        ),
        _prioritize_named_plan_steps(
            proposed_write_steps,
            required_tool_names=plan["write"],
            capability_by_tool=capability_by_tool,
            step_kind="write_after_confirmation",
            required_confirmation=True,
            limit=limit,
        ),
        _prioritize_named_plan_steps(
            proposed_receipt_steps,
            required_tool_names=plan["receipt"],
            capability_by_tool=capability_by_tool,
            step_kind="receipt",
            required_confirmation=False,
            limit=limit,
        ),
    )


def _canonical_scope_plan(scope: str) -> dict[str, tuple[str, ...]]:
    return {
        "cognition.hotlist": {
            "read": ("hotlist_status_bundle", "hotlist_radar_pack"),
            "preview": ("preview_hotlist_intake",),
            "write": ("record_hotlist_candidate", "execute_approved_hotlist_intake"),
            "receipt": ("inspect_hotlist_intake_receipts",),
        },
        "cognition.intelligence": {
            "read": (
                "world_intelligence_frontdoor_bundle",
                "world_intelligence_attention_pack",
                "world_intelligence_event_decision_card",
            ),
            "preview": (
                "preview_world_intelligence_governance_actions",
                "preview_world_intelligence_batch_actions",
                "preview_world_intelligence_feedback",
            ),
            "write": (
                "record_world_intelligence_feedback",
                "world_intelligence_mark_read",
                "world_intelligence_batch_mark_read",
                "execute_approved_world_intelligence_governance_actions",
                "execute_approved_world_intelligence_batch_actions",
            ),
            "receipt": (
                "inspect_world_intelligence_feedback_receipts",
                "inspect_world_intelligence_governance_action_receipts",
                "inspect_world_intelligence_batch_action_receipts",
            ),
        },
        "cognition.knowledge": {
            "read": (
                "knowledge_review_queue_list",
                "knowledge_frontdoor_bundle",
                "knowledge_governance_attention_pack",
                "knowledge_context_pack",
                "knowledge_learning_pack",
            ),
            "preview": ("knowledge_object_decision_card", "preview_knowledge_governance_decisions"),
            "write": ("record_knowledge_feedback", "execute_approved_knowledge_governance_decisions"),
            "receipt": ("inspect_knowledge_governance_receipts",),
        },
        "cognition.creation": {
            "read": ("content_headline_candidates", "content_headline_draft_context"),
            "preview": (),
            "write": ("content_headline_project_create", "content_headline_draft_record"),
            "receipt": (),
        },
        "system.status": {
            "read": (
                "operator_kpi_cockpit",
                "command_center_bundle",
                "control_plane_operator_gate",
                "session_start_bundle",
                "agent_cockpit_operator_brief",
                "list_control_plane_tools",
            ),
            "preview": (),
            "write": (),
            "receipt": ("inspect_control_plane_recent_receipts",),
        },
    }.get(str(scope or "").strip(), {})


def _prioritize_named_plan_steps(
    current_steps: list[dict],
    *,
    required_tool_names: tuple[str, ...],
    capability_by_tool: dict[str, dict],
    step_kind: str,
    required_confirmation: bool,
    limit: int,
) -> list[dict]:
    if not required_tool_names:
        return []
    current_by_tool = {str(item.get("tool_name", "") or ""): item for item in current_steps}
    ordered: list[dict] = []
    for tool_name in required_tool_names:
        if tool_name in current_by_tool:
            ordered.append(current_by_tool[tool_name])
        elif tool_name in capability_by_tool:
            ordered.append(
                _compact_plan_step(
                    capability_by_tool[tool_name],
                    step_kind=step_kind,
                    required_confirmation=required_confirmation,
                )
            )
    required_set = set(required_tool_names)
    ordered.extend([item for item in current_steps if str(item.get("tool_name", "") or "") not in required_set])
    return ordered[: _normalize_limit(limit)]


def _apply_intent_specific_plan_hints(
    *,
    normalized_intent: str,
    scope: str,
    capabilities: list[dict],
    proposed_read_steps: list[dict],
    proposed_preview_steps: list[dict],
    proposed_write_steps: list[dict],
    proposed_receipt_steps: list[dict],
    limit: int,
) -> tuple[list[dict], list[dict], list[dict], list[dict]]:
    if scope != "cognition.intelligence":
        return proposed_read_steps, proposed_preview_steps, proposed_write_steps, proposed_receipt_steps
    capability_by_tool = {str(item.get("tool_name", "") or ""): item for item in capabilities}
    read_payload = _list_event_ids_suggested_payload(normalized_intent)
    is_batch_read_state_write = _is_batch_mark_read_intent(normalized_intent) or _is_batch_mark_unread_intent(normalized_intent)
    if _is_event_id_list_filter_intent(normalized_intent) or is_batch_read_state_write:
        proposed_read_steps = _ensure_plan_step(
            proposed_read_steps,
            capability_by_tool=capability_by_tool,
            tool_name="list_intelligence_event_ids",
            step_kind="read",
            required_confirmation=False,
            suggested_payload=read_payload,
            note="按时间或读状态筛选情报 event_ids；本步骤只读。",
            limit=limit,
        )
    if is_batch_read_state_write:
        preview_payload = _batch_read_state_preview_suggested_payload(normalized_intent)
        write_payload = {
            "request_id": "<required unique request_id>",
            "reviewed_by": "<session actor or reviewer>",
            "reason": "<why this batch read-state change is intended>",
            "actions": "<reuse preview_world_intelligence_batch_actions.actions>",
        }
        proposed_preview_steps = _ensure_plan_step(
            proposed_preview_steps,
            capability_by_tool=capability_by_tool,
            tool_name="preview_world_intelligence_batch_actions",
            step_kind="preview",
            required_confirmation=False,
            suggested_payload=preview_payload,
            note="预演 L1 read-state 批量读状态变更；detail_mode=compact 不展开大量事件。",
            limit=limit,
        )
        proposed_write_steps = _ensure_plan_step(
            proposed_write_steps,
            capability_by_tool=capability_by_tool,
            tool_name="execute_approved_world_intelligence_batch_actions",
            step_kind="write_after_confirmation",
            required_confirmation=True,
            suggested_payload=write_payload,
            note="用户确认后执行；不需要 L2 approval_verdict/execution_lease，治理动作仍走 L2 governance。",
            limit=limit,
        )
    if _is_event_detail_projection_intent(normalized_intent):
        proposed_read_steps = _ensure_plan_step(
            proposed_read_steps,
            capability_by_tool=capability_by_tool,
            tool_name="world_intelligence_event_detail",
            step_kind="read",
            required_confirmation=False,
            suggested_payload={
                "event_id": "<required>",
                "fields": ["title_cn", "governance_state", "merged_into_event_id", "event_version"],
                "metadata_level": "none",
            },
            note="用 fields 做只读投影，避免返回完整事件详情。",
            limit=limit,
        )
    return proposed_read_steps, proposed_preview_steps, proposed_write_steps, proposed_receipt_steps


def _ensure_plan_step(
    current_steps: list[dict],
    *,
    capability_by_tool: dict[str, dict],
    tool_name: str,
    step_kind: str,
    required_confirmation: bool,
    suggested_payload: dict,
    note: str,
    limit: int,
) -> list[dict]:
    current_by_tool = {str(item.get("tool_name", "") or ""): dict(item) for item in current_steps}
    if tool_name in current_by_tool:
        step = current_by_tool[tool_name]
    elif tool_name in capability_by_tool:
        step = _compact_plan_step(
            capability_by_tool[tool_name],
            step_kind=step_kind,
            required_confirmation=required_confirmation,
        )
    else:
        return current_steps[: _normalize_limit(limit)]
    step["suggested_payload"] = dict(suggested_payload)
    step["operator_note"] = note
    ordered = [step]
    ordered.extend([item for item in current_steps if str(item.get("tool_name", "") or "") != tool_name])
    return ordered[: _normalize_limit(limit)]


def _is_batch_mark_read_intent(normalized_intent: str) -> bool:
    intent = str(normalized_intent or "").lower()
    return any(
        keyword in intent
        for keyword in (
            "批量标已读",
            "批量标记已读",
            "标已读",
            "标记已读",
            "设为已读",
            "置为已读",
            "都标已读",
            "全部标已读",
            "清理未读",
            "清空未读",
            "mark read",
            "mark as read",
            "cleanup unread",
        )
    )


def _is_batch_mark_unread_intent(normalized_intent: str) -> bool:
    intent = str(normalized_intent or "").lower()
    return any(
        keyword in intent
        for keyword in (
            "标未读",
            "标记未读",
            "设为未读",
            "置为未读",
            "mark unread",
            "mark as unread",
        )
    )


def _is_event_id_list_filter_intent(normalized_intent: str) -> bool:
    intent = str(normalized_intent or "").lower()
    has_read_state_or_time_filter = any(
        keyword in intent
        for keyword in (
            "未读",
            "已读",
            "昨天以前",
            "before",
            "read intelligence events",
            "unread",
            "read list",
        )
    )
    has_view_semantics = any(
        keyword in intent
        for keyword in (
            "查看",
            "看看",
            "列出",
            "列表",
            "筛选",
            "find",
            "list",
            "show",
            "view",
            "read intelligence events",
        )
    )
    return has_read_state_or_time_filter and has_view_semantics


def _is_event_detail_projection_intent(normalized_intent: str) -> bool:
    intent = str(normalized_intent or "").lower()
    return (
        "事件详情" in intent
        or "event detail" in intent
        or "只要标题" in intent
        or "合并状态" in intent
        or "fields" in intent
    )


def _list_event_ids_suggested_payload(normalized_intent: str) -> dict:
    intent = str(normalized_intent or "").lower()
    state_filter = "unread"
    if _is_batch_mark_unread_intent(intent) or (
        "已读" in intent and "未读" not in intent and not _is_batch_mark_read_intent(intent)
    ):
        state_filter = "read"
    payload = {
        "timezone": "Asia/Shanghai",
        "state_filter": state_filter,
        "limit": 500,
    }
    if _intent_mentions_before(normalized_intent):
        payload["before"] = "<按用户意图填写，例如昨天 00:00 或昨天 23:59:59>"
    return payload


def _batch_read_state_preview_suggested_payload(normalized_intent: str) -> dict:
    is_mark_unread = _is_batch_mark_unread_intent(normalized_intent)
    action = {
        "action_type": "mark_unread_by_event_ids" if is_mark_unread else "mark_read_by_event_ids",
        "timezone": "Asia/Shanghai",
        "state_filter": "read" if is_mark_unread else "unread",
        "limit": 500,
    }
    if _intent_mentions_before(normalized_intent):
        action["before"] = "<按用户意图填写，例如昨天 00:00 或昨天 23:59:59>"
    else:
        action["event_ids"] = ["<from list_intelligence_event_ids.event_ids>"]
    return {
        "actions": [action],
        "detail_mode": "compact",
    }


def _intent_mentions_before(normalized_intent: str) -> bool:
    intent = str(normalized_intent or "").lower()
    return any(keyword in intent for keyword in ("昨天以前", "以前", "before", "早于", "之前"))


def _is_direct_write_tool(tool_name: str) -> bool:
    return str(tool_name or "").strip().startswith(("execute", "publish", "upsert", "record"))


def _is_write_like_gate(item: dict) -> bool:
    contract_type = str(item.get("contract_type", "") or "")
    tool_name = str(item.get("tool_name", "") or "")
    if contract_type in {
        "append_only_write",
        "approved_execute",
        "controlled_write_like",
        "external_publish",
        "recovery_governance",
    }:
        return True
    if _is_direct_write_tool(tool_name):
        return True
    return str(item.get("risk_level", "") or "") in {"L1", "L2", "inherits_lane_risk"} and contract_type not in {
        "read",
        "preview",
        "receipt_read",
        "recovery_inspect",
    }


def _build_action_plan_stop_conditions(
    *,
    interpreted_scope: dict,
    proposed_preview_steps: list[dict],
    proposed_write_steps: list[dict],
    proposed_receipt_steps: list[dict],
    session_context: dict,
) -> list[str]:
    conditions: list[str] = []
    all_steps = proposed_preview_steps + proposed_write_steps + proposed_receipt_steps
    input_blocking_steps = proposed_preview_steps + proposed_write_steps
    if interpreted_scope.get("ambiguous") is True:
        conditions.append("ambiguous_scope")
    if proposed_write_steps and not bool(str(session_context.get("principal_id", "") or "")):
        conditions.append("identity_missing")
    if any(item.get("required_inputs") for item in proposed_write_steps):
        conditions.append("required_input_missing")
    if any(item.get("requires_workflow_profile") is True for item in all_steps):
        conditions.append("requires_workflow_profile")
    if any(item.get("blocked_by_missing_input") is True for item in input_blocking_steps):
        conditions.append("blocked_by_missing_input")
    if proposed_write_steps:
        conditions.append("approval_required")
    return conditions


def _build_plan_risk_summary(*step_groups: list[dict]) -> dict:
    counts = {"L0": 0, "L1": 0, "L2": 0, "unknown": 0}
    for group in step_groups:
        for item in group:
            risk = str(item.get("risk_level", "") or "unknown")
            counts[risk if risk in counts else "unknown"] += 1
    return counts


def _build_switching_profile_guidance(*, capability_profile: str, hidden_items: list[dict]) -> dict:
    workflow_count = len(
        [item for item in hidden_items if str(item.get("gate_state", "") or "") == "requires_workflow_profile"]
    )
    return {
        "current_profile": str(capability_profile or ""),
        "workflow_profile_available": workflow_count > 0,
        "recommended_profile": "workflow_operator" if workflow_count else "",
        "reason": "some workflow actions are hidden by current profile" if workflow_count else "",
    }


def _normalize_limit(limit: int) -> int:
    """统一控制平面读工具的分页上限。"""
    return max(1, int(limit or 10))


def _normalize_positive_int(value: int, *, default: int) -> int:
    """统一非 run 级窗口参数的下界。"""
    return max(1, int(value or default))


def _normalize_metadata_level(metadata_level: str | None) -> str:
    normalized = str(metadata_level or "full").strip().lower()
    if normalized in {"none", "off", "omit", "false", "0"}:
        return "none"
    if normalized in {"compact", "summary", "ref"}:
        return "compact"
    return "full"


def _normalize_field_names(fields: list[str] | str | None) -> list[str]:
    if fields is None:
        return []
    if isinstance(fields, str):
        raw_items = fields.replace(",", " ").split()
    else:
        raw_items = list(fields or [])
    normalized: list[str] = []
    for item in raw_items:
        field = str(item or "").strip()
        if field and field not in normalized:
            normalized.append(field)
    return normalized


def _project_event_fields(event: dict[str, Any], fields: list[str] | str | None) -> dict[str, Any]:
    requested_fields = _normalize_field_names(fields)
    if not requested_fields:
        return dict(event)
    return {field: event.get(field) for field in requested_fields if field in event}


def _normalize_optional_positive_int(value: int | None) -> int | None:
    """统一可选正整数参数；空值保持 None。"""
    if value is None:
        return None
    normalized = int(value or 0)
    return normalized if normalized > 0 else None


def _normalize_export_output_path(output_path: str | None, *, export_root: str | None) -> str | None:
    """把导出路径限制在控制平面自己的 artifacts 目录下。"""
    normalized_output_path = str(output_path or "").strip()
    if not normalized_output_path:
        return None
    if not export_root:
        return str(Path(normalized_output_path).expanduser().resolve())

    export_root_path = Path(export_root).expanduser().resolve()
    candidate_path = Path(normalized_output_path).expanduser()
    if candidate_path.is_absolute():
        resolved_output_path = candidate_path.resolve()
    else:
        if any(part == ".." for part in candidate_path.parts):
            raise ValueError("output_path 不允许包含父目录跳转")
        resolved_output_path = (export_root_path / candidate_path).resolve()
    resolved_output_path.relative_to(export_root_path)
    return str(resolved_output_path)


def _normalize_scope(scope: str | None) -> str:
    """统一控制面 scope 参数的空白与大小写。"""
    return str(scope or "all").strip().lower() or "all"


def _normalize_project_id(project_id: str | None) -> str:
    """统一单项目视图的 project_id 参数。"""
    normalized_project_id = str(project_id or "").strip()
    if not normalized_project_id:
        raise ValueError("project_id 不能为空")
    return normalized_project_id


def _normalize_task_id(task_id: str | None) -> str:
    """统一 task memory 视图的 task_id 参数。"""
    normalized_task_id = str(task_id or "").strip()
    if not normalized_task_id:
        raise ValueError("task_id 不能为空")
    return normalized_task_id


def _normalize_query(query: str | None) -> str:
    """统一知识库搜索 query 参数。"""
    normalized_query = str(query or "").strip()
    if not normalized_query:
        raise ValueError("query 不能为空")
    return normalized_query


def _resolve_youtube_state_db_path(runtime_config: dict | None) -> str:
    config = dict(runtime_config or {})
    youtube_config = dict(config.get("youtube", {}) or {})
    explicit = str(youtube_config.get("state_db_path", "") or "").strip()
    if explicit:
        return str(Path(explicit).expanduser())
    return str(Path(DEFAULT_YOUTUBE_STATE_DB_PATH).expanduser())


def _resolve_youtube_receipts_path(runtime_config: dict | None) -> str:
    config = dict(runtime_config or {})
    knowledge_base_config = dict(config.get("knowledge_base", {}) or {})
    explicit = str(knowledge_base_config.get("youtube_staging_receipts_path", "") or "").strip()
    if explicit:
        return str(Path(explicit).expanduser())

    youtube_config = dict(config.get("youtube", {}) or {})
    staging_dir = str(youtube_config.get("staging_dir", "") or "").strip()
    if staging_dir:
        return str(Path(staging_dir).expanduser() / "receipts")

    return str(Path("~/.solo-infra/knowledge/staging/youtube-knowledge-intake/receipts").expanduser())


def _load_youtube_receipts_handler():
    from knowledge_base.youtube_receipts import list_youtube_receipts

    return list_youtube_receipts


def _normalize_top_k(top_k: int) -> int:
    """统一知识库 top_k 输入。"""
    return max(1, int(top_k or 5))


def _build_focus_budget(*, max_commitments: int, max_in_progress: int, max_new_starts: int) -> dict:
    """统一 today plan 的 focus budget 输入。"""
    return {
        "max_commitments": _normalize_positive_int(max_commitments, default=5),
        "max_in_progress": _normalize_positive_int(max_in_progress, default=2),
        "max_new_starts": _normalize_positive_int(max_new_starts, default=2),
    }


def _ensure_ok_status(payload: dict) -> dict:
    """补齐 read-only service payload 的缺省 status。"""
    normalized_payload = dict(payload or {})
    normalized_payload.setdefault("status", "ok")
    return normalized_payload


def _enrich_incomplete_trace_run(run: dict, *, resume_policy_candidate: dict | None = None) -> dict:
    trace_row = {
        **dict(run or {}),
        "resume_policy_candidate": dict(resume_policy_candidate or {}) or None,
    }
    if resume_policy_candidate is not None:
        trace_row["resume_policy_now"] = datetime.now().astimezone().replace(microsecond=0)
    resume_strategy = build_resume_strategy(trace_row, inspect_execution_args=_execution_adapters.inspect_execution_args)
    return {
        **trace_row,
        "resume_strategy_status": resume_strategy["resume_strategy_status"],
        "preferred_resume_mode": resume_strategy["preferred_resume_mode"],
        "available_resume_modes": resume_strategy["available_resume_modes"],
        "restart_plan": resume_strategy["restart_plan"],
        "restart_preflight_ready": resume_strategy["restart_preflight_ready"],
        "restart_validation_blockers": resume_strategy["restart_validation_blockers"],
        "restart_validation_errors": resume_strategy["restart_validation_errors"],
        "restart_command_preview": resume_strategy["restart_command_preview"],
        "continuation_plan": resume_strategy["continuation_plan"],
        "continuation_blockers": resume_strategy["continuation_blockers"],
        "resume_policy_status": resume_strategy.get("resume_policy_status", "unavailable"),
        "resume_policy_decision": resume_strategy.get("resume_policy_decision", "resume_now"),
        "resume_policy_reason_codes": resume_strategy.get("resume_policy_reason_codes", []),
        "resume_policy_retry_count": resume_strategy.get("resume_policy_retry_count", 0),
        "resume_policy_age_minutes": resume_strategy.get("resume_policy_age_minutes", 0),
        "resume_policy_cooldown_remaining_minutes": resume_strategy.get("resume_policy_cooldown_remaining_minutes", 0),
        "operator_resume_status": resume_strategy["operator_resume_status"],
        "operator_resume_mode": resume_strategy["operator_resume_mode"],
        "operator_resume_reason": resume_strategy["operator_resume_reason"],
        "operator_resume_scope": resume_strategy["operator_resume_scope"],
        "operator_resume_is_fallback": resume_strategy["operator_resume_is_fallback"],
        "operator_resume_blockers": resume_strategy["operator_resume_blockers"],
        "operator_resume_command_preview": resume_strategy["operator_resume_command_preview"],
        "continuation_preview": _build_continuation_preview(run, resume_strategy),
    }


def _derive_resume_recovery_lane(run: dict) -> str:
    policy_decision = str(run.get("resume_policy_decision", "") or "resume_now")
    if policy_decision == "cooldown":
        return "cooldown"
    if policy_decision == "manual_review":
        return "manual_review"

    if str(run.get("operator_resume_status", "") or "") != "ready":
        return "blocked"
    if bool(run.get("operator_resume_is_fallback", False)):
        return "restart_fallback"

    mode = str(run.get("operator_resume_mode", "") or "")
    if mode == "continue_from_transcript":
        return "continue_from_transcript"
    if mode == "restart_from_entrypoint":
        return "restart_from_entrypoint"
    return "blocked"


def _empty_resume_engine_summary() -> dict:
    return {
        "candidate_count": 0,
        "dispatchable_count": 0,
        "continue_ready_count": 0,
        "restart_ready_count": 0,
        "restart_fallback_count": 0,
        "cooldown_count": 0,
        "manual_review_count": 0,
        "blocked_count": 0,
        "wake_request_count": 0,
    }


def _empty_resume_queue_summary() -> dict:
    return {
        "item_count": 0,
        "continue_ready_count": 0,
        "restart_ready_count": 0,
        "restart_fallback_count": 0,
        "cooldown_count": 0,
        "manual_review_count": 0,
        "blocked_count": 0,
    }


def _build_continuation_preview(run: dict, resume_strategy: dict) -> dict:
    continuation_plan = dict(resume_strategy.get("continuation_plan") or {})
    pending_tool_call_ids = [
        str(tool_call_id or "").strip()
        for tool_call_id in list(continuation_plan.get("pending_tool_call_ids") or [])
        if str(tool_call_id or "").strip()
    ]
    pending_tool_contracts = dict(continuation_plan.get("pending_tool_contracts") or {})

    replay_safe_tool_names: list[str] = []
    replay_safe_tool_call_count = 0
    for tool_call_id in pending_tool_call_ids:
        contract = dict(pending_tool_contracts.get(tool_call_id) or {})
        if str(contract.get("continuation_mode", "") or "").strip() != "replay_safe":
            continue
        replay_safe_tool_call_count += 1
        tool_name = str(contract.get("tool_name", "") or "").strip()
        if tool_name and tool_name not in replay_safe_tool_names:
            replay_safe_tool_names.append(tool_name)

    snapshot_required_tool_names = _normalize_tool_name_list(
        continuation_plan.get("pending_snapshot_required_tools") or run.get("pending_snapshot_required_tools")
    )
    missing_snapshot_tool_names = _normalize_tool_name_list(
        continuation_plan.get("missing_snapshot_tools") or run.get("missing_snapshot_tools")
    )
    incomplete_snapshot_tool_names = _normalize_tool_name_list(
        continuation_plan.get("incomplete_snapshot_tools") or run.get("incomplete_snapshot_tools")
    )

    return {
        "pending_tool_call_count": len(pending_tool_call_ids),
        "replay_safe_tool_call_count": replay_safe_tool_call_count,
        "replay_safe_tool_names": replay_safe_tool_names,
        "snapshot_required_tool_count": len(snapshot_required_tool_names),
        "snapshot_required_tool_names": snapshot_required_tool_names,
        "missing_snapshot_tool_count": len(missing_snapshot_tool_names),
        "missing_snapshot_tool_names": missing_snapshot_tool_names,
        "incomplete_snapshot_tool_count": len(incomplete_snapshot_tool_names),
        "incomplete_snapshot_tool_names": incomplete_snapshot_tool_names,
        "message_history_ready": bool(run.get("transcript_recorded", bool(run.get("transcript")))),
        "tool_state_snapshot_ready": bool(run.get("snapshot_ready", False)),
        "safe_operator_action": str(resume_strategy.get("operator_resume_mode", "") or "blocked"),
        "safe_resume_scope": str(resume_strategy.get("operator_resume_scope", "") or ""),
    }


def _normalize_tool_name_list(tool_names) -> list[str]:
    normalized: list[str] = []
    for tool_name in list(tool_names or []):
        value = str(tool_name or "").strip()
        if value and value not in normalized:
            normalized.append(value)
    return normalized


def _maybe_attach_session_kwargs(
    handler_kwargs: dict,
    *,
    principal_id: str = "",
    capability_profile: str = "",
    cockpit_name: str = "",
    session_id: str = "",
) -> dict:
    normalized = dict(handler_kwargs)
    if str(principal_id or "").strip():
        normalized["principal_id"] = str(principal_id or "").strip()
    if str(capability_profile or "").strip():
        normalized["capability_profile"] = str(capability_profile or "").strip()
    if str(cockpit_name or "").strip():
        normalized["cockpit_name"] = str(cockpit_name or "").strip()
    if str(session_id or "").strip():
        normalized["session_id"] = str(session_id or "").strip()
    return normalized


def _build_pending_approvals_entrypoints(command_center: dict) -> list[dict]:
    operator_actions = dict(command_center.get("operator_actions", {}) or {})
    batch_governance = dict(command_center.get("batch_governance", {}) or {})
    return [
        {
            "tool_name": "control_plane_operator_actions",
            "status": str(operator_actions.get("status", "") or "unknown"),
            "summary": dict(operator_actions.get("summary", {}) or {}),
        },
        {
            "tool_name": "control_plane_batch_governance",
            "status": str(batch_governance.get("status", "") or "unknown"),
            "summary": dict(batch_governance.get("summary", {}) or {}),
        },
        {
            "tool_name": "inspect_parent_approval_ledger",
            "status": "available",
            "required_inputs": ["lane", "parent_run_id", "limit"],
        },
    ]


def _build_recent_receipts_entrypoints() -> list[dict]:
    return [
        {"tool_name": "inspect_parent_execution_receipts", "receipt_scope": "spine_parent_writes"},
        {"tool_name": "inspect_hotlist_intake_receipts", "receipt_scope": "cognition_hotlist"},
        {
            "tool_name": "inspect_world_intelligence_feedback_receipts",
            "receipt_scope": "cognition_intelligence_feedback",
        },
        {
            "tool_name": "inspect_world_intelligence_governance_action_receipts",
            "receipt_scope": "cognition_intelligence_governance",
        },
        {"tool_name": "inspect_knowledge_governance_receipts", "receipt_scope": "cognition_knowledge_governance"},
    ]


def _build_recovery_entrypoints(command_center: dict) -> list[dict]:
    recovery_engine = dict(command_center.get("resume_recovery_engine", {}) or {})
    return [
        {
            "tool_name": "control_plane_operator_actions",
            "status": str((command_center.get("operator_actions", {}) or {}).get("status", "") or "unknown"),
            "purpose": "inspect_pending_approvals_active_leases_and_recovery_queue",
        },
        {
            "tool_name": "cancel_parent_write_request",
            "status": "context_required",
            "required_inputs": ["request_id", "lane", "reason"],
        },
        {
            "tool_name": "command_center_bundle",
            "status": str(recovery_engine.get("status", "") or "unknown"),
            "summary": dict(recovery_engine.get("summary", {}) or {}),
        },
    ]


def _attach_operator_surface_metadata(
    payload: dict,
    *,
    runtime_config: dict | None,
    tool_name: str,
    tool_access: str,
) -> dict:
    normalized_payload = _ensure_ok_status(payload)
    fact_db_path = _extract_fact_db_path(runtime_config)
    operator_surface = build_operator_surface_metadata(
        fact_db_path=fact_db_path if fact_db_path else None,
    )
    operator_surface["tool_name"] = tool_name
    operator_surface["tool_access"] = tool_access
    normalized_payload["operator_surface"] = operator_surface
    return normalized_payload


def _attach_shared_contract_metadata(
    payload: dict,
    *,
    runtime_config: dict | None,
    tool_name: str,
    contract_name: str,
    tool_access: str,
    metadata_level: str = "full",
) -> dict:
    normalized_payload = _ensure_ok_status(payload)
    normalized_metadata_level = _normalize_metadata_level(metadata_level)
    if normalized_metadata_level == "none":
        return normalized_payload
    if normalized_metadata_level == "compact":
        contract = build_shared_contract_payload(contract_name)
        normalized_payload["shared_contract"] = {
            "contract_name": contract_name,
            "required_fields": list(contract.get("required_fields") or []),
        }
        normalized_payload["operator_surface"] = {
            "tool_name": tool_name,
            "tool_access": tool_access,
            "contract_name": contract_name,
        }
        return normalized_payload
    normalized_payload["shared_contract"] = build_shared_contract_payload(contract_name)
    normalized_payload = _attach_operator_surface_metadata(
        normalized_payload,
        runtime_config=runtime_config,
        tool_name=tool_name,
        tool_access=tool_access,
    )
    normalized_payload["operator_surface"]["contract_name"] = contract_name
    return normalized_payload


def _attach_write_contract_metadata(
    payload: dict,
    *,
    runtime_config: dict | None,
    tool_name: str,
    contract_name: str,
    tool_access: str,
) -> dict:
    normalized_payload = _ensure_ok_status(payload)
    normalized_payload["write_contract"] = build_write_contract_payload(contract_name)
    normalized_payload = _attach_operator_surface_metadata(
        normalized_payload,
        runtime_config=runtime_config,
        tool_name=tool_name,
        tool_access=tool_access,
    )
    normalized_payload["operator_surface"]["contract_name"] = contract_name
    return normalized_payload


def _attach_execution_contract_metadata(
    payload: dict,
    *,
    runtime_config: dict | None,
    tool_name: str,
    contract_name: str,
) -> dict:
    normalized_payload = dict(payload)
    try:
        execution_contract = build_execution_contract_payload(contract_name)
    except KeyError:
        execution_contract = _build_internal_execution_contract_payload(contract_name)
    normalized_payload["execution_contract"] = execution_contract
    normalized_payload = _attach_operator_surface_metadata(
        normalized_payload,
        runtime_config=runtime_config,
        tool_name=tool_name,
        tool_access=str(execution_contract.get("operator_tool_access", "controlled_dry_run") or "controlled_dry_run"),
    )
    normalized_payload["operator_surface"]["contract_name"] = contract_name
    return normalized_payload


def _build_internal_execution_contract_payload(contract_name: str) -> dict:
    if contract_name == DAILY_BRIEFING_DRY_RUN_CONTRACT_NAME:
        return {
            "contract_name": DAILY_BRIEFING_DRY_RUN_CONTRACT_NAME,
            "execution_mode": "dry_run",
            "operator_tool_access": "controlled_dry_run",
            "approved_scope": "daily_briefing_dry_run_only",
            "required_inputs": ["prompt", "serial_mode", "full_window", "max_batches", "max_cumulative_tokens"],
            "input_examples": [
                {
                    "prompt": "继续跑一次 dry-run",
                    "serial_mode": True,
                    "full_window": True,
                    "max_batches": 5,
                    "max_cumulative_tokens": 1200,
                }
            ],
            "summary_fields": ["status", "run_id", "trace_status", "stop_reason", "result_summary", "final_text"],
            "failure_surface": {
                "invalid_full_window": {
                    "status": "invalid_input",
                    "reason": "full_window_requires_serial_mode",
                }
            },
            "shared_consumers": ["control_plane", "smoke_client", "internal_compatibility"],
        }
    raise KeyError(f"unknown internal execution contract: {contract_name}")


def _extract_fact_db_path(runtime_config: dict | None) -> str:
    return str((((runtime_config or {}).get("state") or {}).get("fact_db", "") or "")).strip()


def _extract_knowledge_db_path(runtime_config: dict | None) -> str:
    knowledge_base_config = dict((runtime_config or {}).get("knowledge_base", {}) or {})
    return str(knowledge_base_config.get("db_path", "~/.solo-infra/knowledge_base.db") or "~/.solo-infra/knowledge_base.db").strip()


def _resolve_knowledge_db_path(runtime_config: dict | None) -> str:
    return str(Path(_extract_knowledge_db_path(runtime_config)).expanduser())


def _resolve_operator_identity(*, explicit_operator: str, principal_id: str, cockpit_name: str) -> str:
    normalized_explicit = str(explicit_operator or "").strip()
    if normalized_explicit:
        return normalized_explicit
    normalized_principal = str(principal_id or "").strip()
    normalized_cockpit = str(cockpit_name or "").strip()
    if normalized_cockpit and normalized_principal:
        return f"{normalized_cockpit}:{normalized_principal}"
    return normalized_principal or normalized_cockpit or "operator"


def _resolve_operator_identity_strict(*, explicit_operator: str, principal_id: str, cockpit_name: str) -> str:
    normalized_explicit = str(explicit_operator or "").strip()
    if normalized_explicit:
        return normalized_explicit
    normalized_principal = str(principal_id or "").strip()
    normalized_cockpit = str(cockpit_name or "").strip()
    if normalized_cockpit and normalized_principal:
        return f"{normalized_cockpit}:{normalized_principal}"
    return normalized_principal or normalized_cockpit


def _resolve_operator_identity_with_source(*, explicit_operator: str, principal_id: str, cockpit_name: str) -> tuple[str, str]:
    normalized_explicit = str(explicit_operator or "").strip()
    if normalized_explicit:
        return normalized_explicit, "explicit"
    normalized_principal = str(principal_id or "").strip()
    normalized_cockpit = str(cockpit_name or "").strip()
    if normalized_principal and normalized_cockpit:
        return f"{normalized_cockpit}:{normalized_principal}", "session"
    if normalized_principal:
        return normalized_principal, "session"
    if normalized_cockpit:
        return normalized_cockpit, "session"
    return "", ""


def _resolve_write_input_missing_reason(*, actor: str, request_id: str, reason: str) -> str:
    if not str(actor or "").strip():
        return "actor_required"
    if not str(request_id or "").strip():
        return "request_id_required"
    if not str(reason or "").strip():
        return "reason_required"
    return ""


def _callable_accepts_keyword(handler: Any, keyword: str) -> bool:
    try:
        parameters = inspect.signature(handler).parameters
    except (TypeError, ValueError):
        return True
    return keyword in parameters or any(parameter.kind == inspect.Parameter.VAR_KEYWORD for parameter in parameters.values())


def _missing_reviewed_by_execution_payload(*, runtime_config: dict | None, tool_name: str, contract_name: str) -> dict:
    return _attach_execution_contract_metadata(
        {"status": "invalid_input", "reason": "reviewed_by_required"},
        runtime_config=runtime_config,
        tool_name=tool_name,
        contract_name=contract_name,
    )


def _execute_approved_gate_block(
    *,
    approval_verdict: dict | None,
    execution_lease: dict | None,
    tool_name: str,
    contract_name: str,
    runtime_config: dict | None,
    request_id: str = "",
    fact_db_path: str = "",
    write_lane: str = "",
    parent_run_id: str = "",
    required_operation: str = "",
) -> dict | None:
    verdict = dict(approval_verdict or {}) if isinstance(approval_verdict, dict) else {}
    lease = dict(execution_lease or {}) if isinstance(execution_lease, dict) else {}
    normalized_request_id = str(request_id or "").strip()
    if not verdict:
        return _blocked_execution_gate_payload(
            runtime_config=runtime_config,
            tool_name=tool_name,
            contract_name=contract_name,
            reason="approval_verdict_required",
            approval_verdict=verdict,
            execution_lease=lease,
        )
    if str(verdict.get("verdict", "") or "").strip() != "approved":
        return _blocked_execution_gate_payload(
            runtime_config=runtime_config,
            tool_name=tool_name,
            contract_name=contract_name,
            reason="approval_verdict_not_approved",
            approval_verdict=verdict,
            execution_lease=lease,
        )
    if normalized_request_id:
        verdict_request_id = str(verdict.get("request_id", "") or "").strip()
        if verdict_request_id and verdict_request_id != normalized_request_id:
            return _blocked_execution_gate_payload(
                runtime_config=runtime_config,
                tool_name=tool_name,
                contract_name=contract_name,
                reason="request_id_mismatch",
                approval_verdict=verdict,
                execution_lease=lease,
            )
    if required_operation:
        approved_operations = set(_collect_approved_operations(verdict, lease))
        if approved_operations and required_operation not in approved_operations:
            return _blocked_execution_gate_payload(
                runtime_config=runtime_config,
                tool_name=tool_name,
                contract_name=contract_name,
                reason="approved_operations_required",
                approval_verdict=verdict,
                execution_lease=lease,
            )
    if not lease:
        return _blocked_execution_gate_payload(
            runtime_config=runtime_config,
            tool_name=tool_name,
            contract_name=contract_name,
            reason="execution_lease_required",
            approval_verdict=verdict,
            execution_lease=lease,
        )
    if normalized_request_id:
        lease_request_id = str(lease.get("request_id", "") or "").strip()
        if lease_request_id and lease_request_id != normalized_request_id:
            return _blocked_execution_gate_payload(
                runtime_config=runtime_config,
                tool_name=tool_name,
                contract_name=contract_name,
                reason="request_id_mismatch",
                approval_verdict=verdict,
                execution_lease=lease,
            )
    local_lease_reason = _validate_execution_lease_payload(lease)
    if local_lease_reason and local_lease_reason != "execution_lease_not_verifiable":
        return _blocked_execution_gate_payload(
            runtime_config=runtime_config,
            tool_name=tool_name,
            contract_name=contract_name,
            reason=local_lease_reason,
            approval_verdict=verdict,
            execution_lease=lease,
        )
    lease, ledger_reason = _resolve_authoritative_execution_lease(
        lease,
        runtime_config=runtime_config,
        fact_db_path=fact_db_path,
        request_id=normalized_request_id,
        write_lane=write_lane,
        parent_run_id=parent_run_id,
    )
    if ledger_reason:
        return _blocked_execution_gate_payload(
            runtime_config=runtime_config,
            tool_name=tool_name,
            contract_name=contract_name,
            reason=ledger_reason,
            approval_verdict=verdict,
            execution_lease=lease,
        )
    lease_reason = _validate_execution_lease_payload(lease)
    if lease_reason:
        return _blocked_execution_gate_payload(
            runtime_config=runtime_config,
            tool_name=tool_name,
            contract_name=contract_name,
            reason=lease_reason,
            approval_verdict=verdict,
            execution_lease=lease,
        )
    return None


def _collect_approved_operations(approval_verdict: dict, execution_lease: dict) -> list[str]:
    operations: list[str] = []
    for payload in (approval_verdict, execution_lease):
        for field in ("approved_operations", "approved_items", "approved_side_effects", "approved_actions"):
            operations.extend(str(item or "").strip() for item in list(payload.get(field, []) or []))
    return [item for item in operations if item]


def _resolve_authoritative_execution_lease(
    execution_lease: dict,
    *,
    runtime_config: dict | None,
    fact_db_path: str = "",
    request_id: str = "",
    write_lane: str = "",
    parent_run_id: str = "",
) -> tuple[dict, str]:
    lease = dict(execution_lease or {})
    normalized_fact_db_path = str(fact_db_path or "").strip() or _extract_fact_db_path(runtime_config)
    normalized_lease_id = str(lease.get("lease_id", "") or "").strip()
    normalized_request_id = str(request_id or lease.get("request_id", "") or "").strip()
    normalized_parent_run_id = str(parent_run_id or lease.get("parent_run_id", "") or "").strip()
    if normalized_fact_db_path and not Path(normalized_fact_db_path).expanduser().exists():
        return lease, "execution_lease_not_verifiable"
    if not normalized_fact_db_path:
        return lease, ""
    if not any((normalized_lease_id, normalized_request_id, normalized_parent_run_id)):
        return lease, "execution_lease_not_verifiable"
    try:
        ledger_status = get_control_plane_execution_lease_status(
            normalized_fact_db_path,
            lease_id=normalized_lease_id,
            request_id=normalized_request_id,
            parent_run_id=normalized_parent_run_id,
            lane=str(write_lane or "").strip(),
        )
    except (OSError, sqlite3.Error):
        return lease, "execution_lease_not_verifiable"
    if ledger_status is None:
        if normalized_lease_id:
            return lease, "execution_lease_not_verifiable"
        return lease, ""
    ledger_request_id = str(ledger_status.get("request_id", "") or "").strip()
    if normalized_request_id and ledger_request_id and ledger_request_id != normalized_request_id:
        merged_lease = {**lease, "ledger_request_id": ledger_request_id}
        return merged_lease, "request_id_mismatch"
    ledger_lease_id = str(ledger_status.get("lease_id", "") or "").strip()
    if normalized_lease_id and ledger_lease_id and ledger_lease_id != normalized_lease_id:
        merged_lease = {**lease, "ledger_lease_id": ledger_lease_id}
        return merged_lease, "execution_lease_not_verifiable"
    merged_lease = {
        **lease,
        "lease_id": ledger_lease_id or normalized_lease_id,
        "request_id": ledger_request_id or normalized_request_id,
        "parent_run_id": str(ledger_status.get("parent_run_id", "") or normalized_parent_run_id),
        "lease_status": str(ledger_status.get("stored_lease_status", "") or ledger_status.get("lease_status", "") or ""),
        "stored_lease_status": str(ledger_status.get("stored_lease_status", "") or ""),
        "effective_lease_status": str(ledger_status.get("effective_lease_status", "") or ""),
        "is_actionable": bool(ledger_status.get("is_actionable") is True),
        "reason": str(ledger_status.get("reason", "") or ""),
        "issued_at": str(ledger_status.get("issued_at", "") or lease.get("issued_at", "") or ""),
        "expires_at": str(ledger_status.get("expires_at", "") or lease.get("expires_at", "") or ""),
        "ledger_source": "control_plane_write_audit_events",
    }
    effective_status = str(merged_lease.get("effective_lease_status", "") or "").strip()
    if effective_status and effective_status != "active":
        return merged_lease, _execution_lease_block_reason(effective_status, str(merged_lease.get("reason", "") or ""))
    if effective_status != "active" or merged_lease.get("is_actionable") is not True:
        return merged_lease, "execution_lease_not_verifiable"
    return merged_lease, ""


def _validate_execution_lease_payload(execution_lease: dict) -> str:
    lease_status = str(execution_lease.get("lease_status", "") or "").strip()
    if lease_status != "active":
        return _execution_lease_block_reason(lease_status, "")
    effective_status = str(execution_lease.get("effective_lease_status", "") or "").strip()
    if effective_status and effective_status != "active":
        return _execution_lease_block_reason(effective_status, str(execution_lease.get("reason", "") or ""))
    expiry_state = _execution_lease_expiry_state(execution_lease)
    if expiry_state:
        return expiry_state
    return ""


def _execution_lease_expiry_state(execution_lease: dict) -> str:
    expires_at = str(execution_lease.get("expires_at", "") or "").strip()
    if expires_at:
        expires_at_dt = _parse_execution_lease_timestamp(expires_at)
        if expires_at_dt is None:
            return "execution_lease_not_verifiable"
        return "execution_lease_expired" if expires_at_dt <= datetime.now().astimezone() else ""
    issued_at_dt = _parse_execution_lease_timestamp(
        str(
            execution_lease.get("issued_at", "")
            or execution_lease.get("created_at", "")
            or execution_lease.get("latest_event_at", "")
            or ""
        )
    )
    ttl_seconds = _extract_execution_lease_ttl_seconds(execution_lease)
    if issued_at_dt is None or ttl_seconds <= 0:
        return "execution_lease_not_verifiable"
    return (
        "execution_lease_expired"
        if issued_at_dt + timedelta(seconds=ttl_seconds) <= datetime.now().astimezone()
        else ""
    )


def _execution_lease_block_reason(status: str, reason: str) -> str:
    normalized = str(status or "").strip()
    if str(reason or "").strip() == "lease_expired":
        return "execution_lease_expired"
    if str(reason or "").strip() == "lease_not_verifiable" or normalized == "not_verifiable":
        return "execution_lease_not_verifiable"
    return {
        "": "execution_lease_not_active",
        "not_issued": "execution_lease_not_issued",
        "inactive": "execution_lease_not_active",
        "expired": "execution_lease_expired",
        "consumed": "execution_lease_consumed",
        "revoked": "execution_lease_revoked",
    }.get(normalized, "execution_lease_not_active")


def _parse_execution_lease_timestamp(value: str) -> datetime | None:
    normalized = str(value or "").strip()
    if not normalized:
        return None
    try:
        parsed = datetime.fromisoformat(normalized.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.astimezone()
    return parsed


def _extract_execution_lease_ttl_seconds(execution_lease: dict) -> int:
    extensions = dict(execution_lease.get("extensions", {}) or {}) if isinstance(execution_lease.get("extensions"), dict) else {}
    for field_name in ("ttl_seconds", "lease_ttl_seconds"):
        try:
            value = int(execution_lease.get(field_name, 0) or extensions.get(field_name, 0) or 0)
        except (TypeError, ValueError):
            value = 0
        if value > 0:
            return value
    for field_name in ("ttl_minutes", "lease_ttl_minutes", "ttl"):
        try:
            value = int(execution_lease.get(field_name, 0) or extensions.get(field_name, 0) or 0)
        except (TypeError, ValueError):
            value = 0
        if value > 0:
            return value * 60
    return 0


def _blocked_execution_gate_payload(
    *,
    runtime_config: dict | None,
    tool_name: str,
    contract_name: str,
    reason: str,
    approval_verdict: dict,
    execution_lease: dict,
) -> dict:
    return _attach_execution_contract_metadata(
        {
            "status": "blocked",
            "reason": reason,
            "approval_gate": {
                "status": "blocked",
                "reason": reason,
                "required": ["approval_verdict", "execution_lease"],
            },
            "approval_verdict": dict(approval_verdict or {}),
            "execution_lease": dict(execution_lease or {}),
        },
        runtime_config=runtime_config,
        tool_name=tool_name,
        contract_name=contract_name,
    )


def _approval_context_has_reviewer(approval_verdict: dict | None) -> bool:
    verdict = dict(approval_verdict or {})
    if any(str(verdict.get(field, "") or "").strip() for field in ("reviewed_by", "reviewer", "approved_by")):
        return True
    operator_context = dict(verdict.get("operator_context", {}) or {})
    return any(str(operator_context.get(field, "") or "").strip() for field in ("reviewed_by", "reviewer", "approved_by"))


# ── Knowledge Dead Letter Batch Lane ────────────────────────────────────────


def preview_knowledge_dead_letter_actions_data(
    *,
    runtime_config: dict | None = None,
    actions: list[dict] | None = None,
    principal_id: str = "",
    cockpit_name: str = "",
    preview_handler=None,
) -> dict:
    """预览知识死信批量操作（retry/dismiss），不写库。"""
    resolved_actor, actor_source = _resolve_operator_identity_with_source(
        explicit_operator="",
        principal_id=principal_id,
        cockpit_name=cockpit_name,
    )
    handler = preview_handler or preview_knowledge_dead_letter_actions
    payload = handler(
        db_path=_resolve_knowledge_db_path(dict(runtime_config or {})),
        actions=list(actions or []),
        actor=resolved_actor,
        reason="operator dead letter review",
    )
    payload["actor_source"] = actor_source
    return _attach_shared_contract_metadata(
        payload,
        runtime_config=dict(runtime_config or {}),
        tool_name="preview_knowledge_dead_letter_actions",
        contract_name="preview_knowledge_dead_letter_actions_v1",
        tool_access="preview_only",
    )


def execute_approved_knowledge_dead_letter_actions_data(
    *,
    runtime_config: dict | None = None,
    request_id: str = "",
    reviewed_by: str = "",
    reason: str = "",
    actions: list[dict] | None = None,
    approval_verdict: dict | None = None,
    execution_lease: dict | None = None,
    principal_id: str = "",
    cockpit_name: str = "",
    execution_handler=None,
) -> dict:
    """执行知识死信批量操作并写入 receipt。"""
    normalized_request_id = str(request_id or "").strip()
    normalized_reviewed_by = str(reviewed_by or "").strip()
    normalized_reason = str(reason or "").strip()
    if not normalized_request_id:
        return _attach_execution_contract_metadata(
            {"status": "invalid_input", "reason": "request_id_required"},
            runtime_config=dict(runtime_config or {}),
            tool_name="execute_approved_knowledge_dead_letter_actions",
            contract_name="execute_approved_knowledge_dead_letter_actions_v1",
        )
    if not normalized_reviewed_by:
        return _attach_execution_contract_metadata(
            {"status": "invalid_input", "reason": "reviewed_by_required"},
            runtime_config=dict(runtime_config or {}),
            tool_name="execute_approved_knowledge_dead_letter_actions",
            contract_name="execute_approved_knowledge_dead_letter_actions_v1",
        )
    if not normalized_reason:
        return _attach_execution_contract_metadata(
            {"status": "invalid_input", "reason": "reason_required"},
            runtime_config=dict(runtime_config or {}),
            tool_name="execute_approved_knowledge_dead_letter_actions",
            contract_name="execute_approved_knowledge_dead_letter_actions_v1",
        )
    gate_block = _execute_approved_gate_block(
        approval_verdict=approval_verdict,
        execution_lease=execution_lease,
        tool_name="execute_approved_knowledge_dead_letter_actions",
        contract_name="execute_approved_knowledge_dead_letter_actions_v1",
        runtime_config=dict(runtime_config or {}),
        request_id=normalized_request_id,
        write_lane="knowledge_dead_letter",
    )
    if gate_block is not None:
        return gate_block
    handler = execution_handler or execute_approved_knowledge_dead_letter_actions
    payload = handler(
        db_path=_resolve_knowledge_db_path(dict(runtime_config or {})),
        request_id=normalized_request_id,
        reviewed_by=normalized_reviewed_by,
        reason=normalized_reason,
        actions=list(actions or []),
    )
    return _attach_execution_contract_metadata(
        payload,
        runtime_config=dict(runtime_config or {}),
        tool_name="execute_approved_knowledge_dead_letter_actions",
        contract_name="execute_approved_knowledge_dead_letter_actions_v1",
    )


def inspect_knowledge_dead_letter_action_receipts_data(
    *,
    runtime_config: dict | None = None,
    request_id: str = "",
    limit: int = 20,
    inspect_handler=None,
) -> dict:
    """读取知识死信批量操作 receipt。"""
    handler = inspect_handler or inspect_knowledge_dead_letter_action_receipts
    payload = handler(
        db_path=_resolve_knowledge_db_path(dict(runtime_config or {})),
        request_id=str(request_id or "").strip(),
        limit=max(int(limit or 20), 1),
    )
    return _attach_shared_contract_metadata(
        payload,
        runtime_config=dict(runtime_config or {}),
        tool_name="inspect_knowledge_dead_letter_action_receipts",
        contract_name="inspect_knowledge_dead_letter_action_receipts_v1",
        tool_access="read_only",
    )


# ── Unified Receipt Search ──────────────────────────────────────────────────


def inspect_control_plane_recent_receipts_data(
    *,
    runtime_config: dict | None = None,
    fact_db_path: str = "",
    request_id: str = "",
    lane: str = "",
    query: str = "",
    limit: int = 20,
) -> dict:
    """汇总查询所有 receipt lane 的最近行，只读不写。"""
    resolved_fact_db = str(fact_db_path or "").strip() or _extract_fact_db_path(runtime_config)
    normalized_limit = max(int(limit or 20), 1)
    normalized_request_id = str(request_id or "").strip()
    normalized_lane = str(lane or "").strip()
    normalized_query = str(query or "").strip()

    lane_sources = {
        "world_intelligence_feedback": ("world_intel_feedback_receipts", "world_intel_feedback", "fact"),
        "world_intelligence_batch_actions": ("world_intel_batch_action_receipts", "world_intel_batch", "fact"),
        "world_intelligence_governance_actions": ("world_intel_governance_action_receipts", "world_intel_governance", "fact"),
        "knowledge_feedback": ("knowledge_feedback", "kb_feedback", "knowledge"),
        "knowledge_governance": ("knowledge_governance_receipts", "kb_governance", "knowledge"),
        "knowledge_merge": ("knowledge_governance_receipts", "kb_merge", "knowledge"),
        "knowledge_dead_letter": ("knowledge_dead_letter_action_receipts", "kb_dead_letter", "knowledge"),
        "hotlist_intake": ("world_intel_hotlist_intake_receipts", "hotlist_intake", "fact"),
        "parent_execution_receipts": ("parent_execution_receipts", "parent_execution", "fact"),
    }

    all_items: list[dict] = []
    import sqlite3 as _sqlite3
    from pathlib import Path as _Path

    for lane_key, (table_name, tool_name, db_type) in lane_sources.items():
        if normalized_lane and normalized_lane != lane_key:
            continue
        try:
            if db_type == "knowledge":
                kb_db_path = _resolve_knowledge_db_path(dict(runtime_config or {}))
                if not _Path(kb_db_path).exists():
                    continue
                conn = _sqlite3.connect(kb_db_path)
            else:
                if not _Path(resolved_fact_db).exists():
                    continue
                conn = _sqlite3.connect(resolved_fact_db)
            conn.row_factory = _sqlite3.Row
            try:
                if normalized_request_id:
                    rows = conn.execute(
                        f"SELECT * FROM {table_name} WHERE request_id = ? ORDER BY created_at DESC LIMIT ?",
                        (normalized_request_id, normalized_limit),
                    ).fetchall()
                else:
                    rows = conn.execute(
                        f"SELECT * FROM {table_name} ORDER BY created_at DESC LIMIT ?",
                        (normalized_limit,),
                    ).fetchall()
            except _sqlite3.OperationalError:
                conn.close()
                continue
            conn.close()
            for row in rows:
                row_dict = dict(row)
                summary = str(row_dict.get("status") or row_dict.get("reason") or "")[:100]
                if normalized_query and normalized_query.lower() not in str(row_dict).lower():
                    continue
                all_items.append({
                    "lane": lane_key,
                    "tool_name": tool_name,
                    "request_id": str(row_dict.get("request_id") or row_dict.get("source_run_id") or ""),
                    "created_at": str(row_dict.get("created_at") or row_dict.get("executed_at") or ""),
                    "status": str(row_dict.get("status") or "unknown"),
                    "summary": summary,
                })
        except Exception:
            continue

    all_items.sort(key=lambda x: x.get("created_at", ""), reverse=True)
    all_items = all_items[:normalized_limit]
    return _attach_shared_contract_metadata(
        {"status": "ok", "count": len(all_items), "items": all_items},
        runtime_config=dict(runtime_config or {}),
        tool_name="inspect_control_plane_recent_receipts",
        contract_name="inspect_control_plane_recent_receipts_v1",
        tool_access="read_only",
    )


def control_plane_receipt_lookup_by_request_id_data(
    *,
    runtime_config: dict | None = None,
    fact_db_path: str = "",
    request_id: str = "",
    limit: int = 20,
) -> dict:
    """Look up receipts across known lanes by request_id without returning large payloads."""
    normalized_request_id = str(request_id or "").strip()
    if not normalized_request_id:
        return _attach_shared_contract_metadata(
            {
                "status": "invalid_input",
                "reason": "request_id_required",
                "request_id": "",
                "match_count": 0,
                "matches": [],
            },
            runtime_config=dict(runtime_config or {}),
            tool_name="control_plane_receipt_lookup_by_request_id",
            contract_name=CONTROL_PLANE_RECEIPT_LOOKUP_BY_REQUEST_ID_CONTRACT_NAME,
            tool_access="read_only",
        )
    matches, degraded_sources = _collect_receipt_matches(
        runtime_config=dict(runtime_config or {}),
        fact_db_path=str(fact_db_path or "").strip(),
        request_id=normalized_request_id,
        limit=max(int(limit or 20), 1),
    )
    status = "ok" if matches else "not_found"
    payload = {
        "status": status,
        "request_id": normalized_request_id,
        "match_count": len(matches),
        "matches": matches,
        "detail_available": bool(matches),
        "degraded_sources": degraded_sources,
    }
    return _attach_shared_contract_metadata(
        payload,
        runtime_config=dict(runtime_config or {}),
        tool_name="control_plane_receipt_lookup_by_request_id",
        contract_name=CONTROL_PLANE_RECEIPT_LOOKUP_BY_REQUEST_ID_CONTRACT_NAME,
        tool_access="read_only",
    )


def operator_today_bundle_data(
    *,
    runtime_config: dict | None = None,
    fact_db_path: str = "",
    limit: int = 5,
    capability_profile: str = "hermes_operator",
    cockpit_name: str = "hermes_operator",
    principal_id: str = "",
    session_id: str = "",
) -> dict:
    """Build a compact read-only daily operator bundle for Hermes."""
    normalized_limit = min(max(int(limit or 5), 1), 10)
    config = dict(runtime_config or {})
    resolved_fact_db = str(fact_db_path or "").strip() or _extract_fact_db_path(config)
    sections: dict[str, dict] = {}
    degraded_sources: list[dict] = []

    def collect_section(name: str, loader) -> None:
        try:
            section = loader()
            sections[name] = _compact_today_section(section, limit=normalized_limit)
        except (OSError, sqlite3.Error, ValueError, RuntimeError, TypeError) as exc:
            degraded_sources.append({"section": name, "reason": _classify_bundle_exception(exc)})
            sections[name] = {"status": "degraded", "reason": _classify_bundle_exception(exc)}

    collect_section("hotlist_status", lambda: hotlist_status_bundle_data(runtime_config=config, fact_db_path=resolved_fact_db, limit=normalized_limit))
    collect_section("hotlist_radar", lambda: hotlist_radar_pack_data(runtime_config=config, fact_db_path=resolved_fact_db, limit=normalized_limit))
    collect_section("world_intelligence_attention", lambda: world_intelligence_attention_pack_data(runtime_config=config, fact_db_path=resolved_fact_db, priority_limit=normalized_limit, watch_limit=normalized_limit, followup_limit=normalized_limit, weak_signal_limit=normalized_limit, metadata_level="none"))
    collect_section("knowledge_frontdoor", lambda: knowledge_frontdoor_bundle_data(runtime_config=config, limit=normalized_limit, metadata_level="none"))
    collect_section("knowledge_governance", lambda: knowledge_governance_attention_pack_data(runtime_config=config, limit=normalized_limit))
    collect_section("content_workspace", lambda: content_headline_candidates_data(runtime_config=config, fact_db_path=resolved_fact_db, limit=normalized_limit))
    collect_section("taskforge_dashboard", lambda: taskforge_dashboard_data(resolved_fact_db))
    collect_section("taskforge_inbox", lambda: taskforge_inbox_data(resolved_fact_db, limit=normalized_limit))
    collect_section("approval_ledger", lambda: control_plane_operator_actions_data(runtime_config=config, limit=normalized_limit))
    collect_section("batch_governance", lambda: control_plane_batch_governance_data(runtime_config=config, limit=normalized_limit))
    collect_section("topic_research", lambda: topic_research_history_data(fact_db_path=resolved_fact_db, limit=normalized_limit))
    collect_section("recent_receipts", lambda: inspect_control_plane_recent_receipts_data(runtime_config=config, fact_db_path=resolved_fact_db, limit=normalized_limit * 2))

    action_catalog = build_action_catalog_payload(
        capability_profile=capability_profile,
        cockpit_name=cockpit_name,
        principal_id=principal_id,
        session_id=session_id,
    )
    recommended_next_reads = [
        item
        for item in list(action_catalog.get("next_safe_actions", []) or [])
        if not str(item.get("tool_name", "") or "").startswith(("execute_", "execute_approved_", "publish_", "record_", "upsert_"))
    ][:normalized_limit]
    recommended_next_confirmations = [
        _compact_confirmation_item(item)
        for item in list(action_catalog.get("blocked_write_capabilities", []) or [])
        if str(item.get("risk_level", "") or "") == "L1"
        and not str(item.get("tool_name", "") or "").startswith(("execute_approved_", "publish_"))
    ][:normalized_limit]
    blocked_attention_items = _build_today_blocked_attention_items(sections=sections, limit=normalized_limit)
    status = "partial" if degraded_sources else "ok"
    payload = {
        "status": status,
        "generated_at": datetime.now().astimezone().isoformat(),
        "limit": normalized_limit,
        "summary": {
            "section_count": len(sections),
            "degraded_count": len(degraded_sources),
            "recommended_next_read_count": len(recommended_next_reads),
            "recommended_next_confirmation_count": len(recommended_next_confirmations),
            "l2_execute_recommended": False,
        },
        "sections": sections,
        "recommended_next_reads": recommended_next_reads,
        "recommended_next_confirmations": recommended_next_confirmations,
        "blocked_attention_items": blocked_attention_items,
        "degraded_sources": degraded_sources,
        "receipt_count_delta": 0,
    }
    return _attach_shared_contract_metadata(
        payload,
        runtime_config=config,
        tool_name="operator_today_bundle",
        contract_name=OPERATOR_TODAY_BUNDLE_CONTRACT_NAME,
        tool_access="read_only",
    )


def profile_tool_coverage_diff_data(
    *,
    runtime_config: dict | None = None,
    profile: str = "hermes_operator",
    include_backend: bool = True,
) -> dict:
    """Explain why a scoped profile does not expose every backend tool."""
    normalized_profile = str(profile or "hermes_operator").strip() or "hermes_operator"
    resolved_profile = resolve_effective_capability_profile(capability_profile=normalized_profile)
    visible_catalog = build_tool_catalog(capability_profile=resolved_profile)
    visible_tool_names = {str(item.get("name", "") or "") for item in list(visible_catalog.get("tools", []) or [])}
    backend_specs = list(CONTROL_PLANE_TOOL_SPECS)
    backend_tool_names = {str(item.get("name", "") or "") for item in backend_specs}
    subsystem_by_tool = _subsystem_by_tool_name()
    hidden_tools = []
    risky_if_exposed = []
    for spec in backend_specs:
        tool_name = str(spec.get("name", "") or "").strip()
        if not tool_name or tool_name in visible_tool_names:
            continue
        hidden = _build_hidden_tool_explanation(spec, subsystem_by_tool=subsystem_by_tool)
        hidden_tools.append(hidden)
        if hidden["reason"] == "unsafe_for_profile" or str(hidden.get("risk_level", "") or "") == "L2":
            risky_if_exposed.append(
                {
                    "tool_name": tool_name,
                    "subsystem": hidden["subsystem"],
                    "risk_level": hidden.get("risk_level", ""),
                    "reason": "L2 or approval-gated capability should stay scoped unless a dedicated profile is reviewed",
                }
            )
    visible_by_subsystem = _group_tool_names_by_subsystem(visible_tool_names, subsystem_by_tool=subsystem_by_tool)
    hidden_by_subsystem = _group_tool_names_by_subsystem(
        {str(item.get("tool_name", "") or "") for item in hidden_tools},
        subsystem_by_tool=subsystem_by_tool,
    )
    payload = {
        "status": "ok",
        "profile": resolved_profile,
        "visible_tool_count": len(visible_tool_names),
        "backend_tool_count": len(backend_tool_names) if include_backend else 0,
        "hidden_tool_count": len(hidden_tools),
        "visible_tools_by_subsystem": visible_by_subsystem,
        "hidden_tools_by_subsystem": hidden_by_subsystem,
        "hidden_tools": hidden_tools,
        "risky_if_exposed": risky_if_exposed,
        "guidance": "Hidden tools are scoped intentionally; do not expose L2 execute tools to Hermes without separate profile review.",
    }
    return _attach_shared_contract_metadata(
        payload,
        runtime_config=dict(runtime_config or {}),
        tool_name="profile_tool_coverage_diff",
        contract_name=PROFILE_TOOL_COVERAGE_DIFF_CONTRACT_NAME,
        tool_access="read_only",
    )


def control_plane_tool_health_matrix_data(
    *,
    runtime_config: dict | None = None,
    fact_db_path: str = "",
    capability_profile: str = "hermes_operator",
    subsystem: str = "",
    limit: int = 100,
) -> dict:
    """Return contract and boundary health for visible tools in a profile."""
    normalized_limit = min(max(int(limit or 100), 1), 300)
    resolved_profile = resolve_effective_capability_profile(capability_profile=capability_profile or "hermes_operator")
    catalog_payload = build_tool_catalog(capability_profile=resolved_profile)
    action_catalog = build_action_catalog_payload(capability_profile=resolved_profile)
    capabilities_by_tool = {
        str(item.get("tool_name", "") or ""): dict(item)
        for item in list(action_catalog.get("capabilities", []) or [])
    }
    latest_by_tool = _latest_receipt_summary_by_tool(
        runtime_config=dict(runtime_config or {}),
        fact_db_path=str(fact_db_path or "").strip(),
    )
    items = []
    normalized_subsystem = str(subsystem or "").strip()
    for tool in list(catalog_payload.get("tools", []) or []):
        tool_name = str(tool.get("name", "") or "").strip()
        capability = capabilities_by_tool.get(tool_name, {})
        subsystem_id = str(capability.get("subsystem_id", "") or _infer_health_subsystem(tool))
        if normalized_subsystem and normalized_subsystem not in {subsystem_id, str(tool.get("category", "") or "")}:
            continue
        contract_name = str(tool.get("contract") or tool.get("write_contract") or tool.get("execution_contract") or "")
        risk_level = str(tool.get("risk_level") or capability.get("risk_level") or "L0")
        approval_required = bool(capability.get("requires_approval") is True)
        tool_access = str((tool.get("operator_surface") or {}).get("tool_access") or tool.get("tool_access") or "read_only")
        metadata_warnings = _tool_metadata_warnings(tool)
        boundary_warnings = _tool_boundary_warnings(
            tool_name=tool_name,
            risk_level=risk_level,
            approval_required=approval_required,
            tool_access=tool_access,
            approval_mode=str(capability.get("approval_mode", "") or ""),
        )
        latest_receipt = latest_by_tool.get(tool_name, {})
        items.append(
            {
                "tool_name": tool_name,
                "subsystem": subsystem_id,
                "visible_to_current_profile": True,
                "contract_name": contract_name,
                "risk_level": risk_level,
                "tool_access": tool_access,
                "approval_required": approval_required,
                "approval_mode": _resolve_health_approval_mode(capability),
                "required_inputs_summary": list(capability.get("required_inputs", []) or []),
                "last_receipt_at": str(latest_receipt.get("created_at", "") or ""),
                "last_error_at": str(latest_receipt.get("last_error_at", "") or ""),
                "last_tested_batch": "",
                "validation_status": "metadata_warning" if metadata_warnings else "ok",
                "metadata_warnings": metadata_warnings,
                "boundary_warnings": boundary_warnings,
                "suggested_test_kind": _suggested_test_kind(
                    tool_name=tool_name,
                    risk_level=risk_level,
                    tool_access=tool_access,
                    approval_required=approval_required,
                ),
            }
        )
        if len(items) >= normalized_limit:
            break
    payload = {
        "status": "ok",
        "profile": resolved_profile,
        "limit": normalized_limit,
        "subsystem_filter": normalized_subsystem,
        "count": len(items),
        "items": items,
        "metadata_warning_count": sum(1 for item in items if item["metadata_warnings"]),
        "boundary_warning_count": sum(1 for item in items if item["boundary_warnings"]),
    }
    return _attach_shared_contract_metadata(
        payload,
        runtime_config=dict(runtime_config or {}),
        tool_name="control_plane_tool_health_matrix",
        contract_name=CONTROL_PLANE_TOOL_HEALTH_MATRIX_CONTRACT_NAME,
        tool_access="read_only",
    )


def mark_test_artifact_data(
    *,
    runtime_config: dict | None = None,
    fact_db_path: str = "",
    request_id: str = "",
    actor: str = "",
    reason: str = "",
    target_type: str = "",
    target_id: str = "",
    selector: dict | None = None,
    marker: str = "test_artifact",
    principal_id: str = "",
    cockpit_name: str = "",
) -> dict:
    """Append an audit marker for known test artifacts without mutating the original object."""
    config = dict(runtime_config or {})
    resolved_actor, actor_source = _resolve_operator_identity_with_source(
        explicit_operator=actor,
        principal_id=principal_id,
        cockpit_name=cockpit_name,
    )
    normalized_request_id = str(request_id or "").strip()
    normalized_reason = str(reason or "").strip()
    normalized_target_type = str(target_type or "").strip()
    normalized_target_id = str(target_id or "").strip()
    normalized_selector = dict(selector or {})
    normalized_marker = str(marker or "").strip()
    validation_error = _validate_test_artifact_marker_inputs(
        request_id=normalized_request_id,
        actor=resolved_actor,
        reason=normalized_reason,
        target_type=normalized_target_type,
        target_id=normalized_target_id,
        selector=normalized_selector,
        marker=normalized_marker,
    )
    if validation_error:
        return _attach_write_contract_metadata(
            {
                "status": "invalid_input",
                "reason": validation_error,
                "request_id": normalized_request_id,
                "actor": resolved_actor,
                "actor_source": actor_source,
                "receipt": {},
            },
            runtime_config=config,
            tool_name="mark_test_artifact",
            contract_name=MARK_TEST_ARTIFACT_CONTRACT_NAME,
            tool_access="append_only_write",
        )
    resolved_fact_db = str(fact_db_path or "").strip() or _extract_fact_db_path(config)
    if not resolved_fact_db:
        return _attach_write_contract_metadata(
            {
                "status": "invalid_input",
                "reason": "fact_db_required",
                "request_id": normalized_request_id,
                "actor": resolved_actor,
                "actor_source": actor_source,
                "receipt": {},
            },
            runtime_config=config,
            tool_name="mark_test_artifact",
            contract_name=MARK_TEST_ARTIFACT_CONTRACT_NAME,
            tool_access="append_only_write",
        )
    target_match = _find_test_artifact_target(
        runtime_config=config,
        fact_db_path=resolved_fact_db,
        target_type=normalized_target_type,
        target_id=normalized_target_id,
        selector=normalized_selector,
    )
    if target_match is None:
        return _attach_write_contract_metadata(
            {
                "status": "not_found",
                "reason": "target_not_found",
                "request_id": normalized_request_id,
                "target_type": normalized_target_type,
                "target_id": normalized_target_id,
                "selector": normalized_selector,
                "actor": resolved_actor,
                "actor_source": actor_source,
                "receipt": {},
            },
            runtime_config=config,
            tool_name="mark_test_artifact",
            contract_name=MARK_TEST_ARTIFACT_CONTRACT_NAME,
            tool_access="append_only_write",
        )
    existing_marker = _find_existing_test_artifact_marker(resolved_fact_db, normalized_request_id)
    intended_payload = {
        "contract_name": MARK_TEST_ARTIFACT_CONTRACT_NAME,
        "request_id": normalized_request_id,
        "actor": resolved_actor,
        "reason": normalized_reason,
        "target_type": normalized_target_type,
        "target_id": normalized_target_id,
        "selector": normalized_selector,
        "marker": normalized_marker,
        "target": target_match,
        "non_goals": ["delete_data", "rollback_state", "mutate_business_object", "hide_audit_log"],
    }
    if existing_marker is not None:
        existing_payload = dict(existing_marker.get("payload", {}) or {})
        conflict_fields = _test_marker_conflict_fields(existing_payload, intended_payload)
        if conflict_fields:
            return _attach_write_contract_metadata(
                {
                    "status": "conflict",
                    "reason": "request_id_conflict",
                    "request_id": normalized_request_id,
                    "conflict_fields": conflict_fields,
                    "existing_marker_id": str(existing_marker.get("event_id", "") or ""),
                    "receipt": {},
                },
                runtime_config=config,
                tool_name="mark_test_artifact",
                contract_name=MARK_TEST_ARTIFACT_CONTRACT_NAME,
                tool_access="append_only_write",
            )
        receipt = _test_artifact_marker_receipt(existing_marker)
        return _attach_write_contract_metadata(
            {
                "status": "ok",
                "mode": "append_only_marker",
                "request_id": normalized_request_id,
                "marker_id": receipt["receipt_id"],
                "receipt_id": receipt["receipt_id"],
                "idempotent_replay": True,
                "actor": resolved_actor,
                "actor_source": actor_source,
                "target": target_match,
                "receipt": receipt,
            },
            runtime_config=config,
            tool_name="mark_test_artifact",
            contract_name=MARK_TEST_ARTIFACT_CONTRACT_NAME,
            tool_access="append_only_write",
        )
    init_fact_tables(resolved_fact_db)
    marker_id = f"test_artifact_marker:{normalized_request_id}"
    payload = {**intended_payload, "event_id": marker_id, "created_at": datetime.now().astimezone().isoformat()}
    record_control_plane_write_audit_event(
        resolved_fact_db,
        lane="audit.test_artifact",
        parent_run_id=str(target_match.get("target_id", "") or normalized_target_id),
        event_type="test_artifact_marker",
        request_id=normalized_request_id,
        record_status="ok",
        payload=payload,
    )
    stored_marker = _find_existing_test_artifact_marker(resolved_fact_db, normalized_request_id) or {
        "event_id": marker_id,
        "request_id": normalized_request_id,
        "record_status": "ok",
        "created_at": payload["created_at"],
        "payload": payload,
    }
    receipt = _test_artifact_marker_receipt(stored_marker)
    return _attach_write_contract_metadata(
        {
            "status": "ok",
            "mode": "append_only_marker",
            "request_id": normalized_request_id,
            "marker_id": receipt["receipt_id"],
            "receipt_id": receipt["receipt_id"],
            "idempotent_replay": False,
            "actor": resolved_actor,
            "actor_source": actor_source,
            "target": target_match,
            "receipt": receipt,
        },
        runtime_config=config,
        tool_name="mark_test_artifact",
        contract_name=MARK_TEST_ARTIFACT_CONTRACT_NAME,
        tool_access="append_only_write",
    )


_TEST_ARTIFACT_TARGET_TYPES = {
    "hotlist_candidate",
    "hotlist_intake_receipt",
    "world_intelligence_receipt",
    "knowledge_receipt",
    "content_workspace_receipt",
    "topic_research_run",
    "approval_ledger_entry",
}
_TEST_ARTIFACT_MARKERS = {"test_artifact", "ignored_test_data", "superseded_test_run"}


def _collect_receipt_matches(
    *,
    runtime_config: dict,
    fact_db_path: str,
    request_id: str,
    limit: int,
) -> tuple[list[dict], list[dict]]:
    resolved_fact_db = str(fact_db_path or "").strip() or _extract_fact_db_path(runtime_config)
    sources = _receipt_lane_sources(runtime_config=runtime_config, fact_db_path=resolved_fact_db)
    matches: list[dict] = []
    degraded_sources: list[dict] = []
    for source in sources:
        try:
            source_matches = _query_receipt_source_by_request_id(source, request_id=request_id, limit=limit)
        except (OSError, sqlite3.Error) as exc:
            degraded_sources.append({"lane": source["lane"], "reason": _classify_bundle_exception(exc)})
            continue
        matches.extend(source_matches)
    matches.sort(key=lambda item: str(item.get("created_at", "") or ""), reverse=True)
    return matches[:limit], degraded_sources


def _receipt_lane_sources(*, runtime_config: dict, fact_db_path: str) -> list[dict]:
    knowledge_db_path = _resolve_knowledge_db_path(runtime_config)
    return [
        {"lane": "hotlist_intake", "db_path": fact_db_path, "table": "world_intel_hotlist_intake_receipts", "detail_tool": "inspect_hotlist_intake_receipts", "payload_contract_exclude": {RECORD_HOTLIST_CANDIDATE_CONTRACT_NAME}},
        {"lane": "hotlist_candidate", "db_path": fact_db_path, "table": "world_intel_hotlist_intake_receipts", "detail_tool": "inspect_hotlist_intake_receipts", "payload_contract": RECORD_HOTLIST_CANDIDATE_CONTRACT_NAME},
        {"lane": "world_intelligence_feedback", "db_path": fact_db_path, "table": "world_intel_feedback_receipts", "detail_tool": "inspect_world_intelligence_feedback_receipts"},
        {"lane": "world_intelligence_batch_action", "db_path": fact_db_path, "table": "world_intel_batch_action_receipts", "detail_tool": "inspect_world_intelligence_batch_action_receipts", "payload_contract_exclude": {WORLD_INTELLIGENCE_MARK_READ_CONTRACT_NAME, WORLD_INTELLIGENCE_BATCH_MARK_READ_CONTRACT_NAME}},
        {"lane": "world_intelligence_mark_read", "db_path": fact_db_path, "table": "world_intel_batch_action_receipts", "detail_tool": "inspect_world_intelligence_batch_action_receipts", "payload_contract": WORLD_INTELLIGENCE_MARK_READ_CONTRACT_NAME},
        {"lane": "world_intelligence_batch_mark_read", "db_path": fact_db_path, "table": "world_intel_batch_action_receipts", "detail_tool": "inspect_world_intelligence_batch_action_receipts", "payload_contract": WORLD_INTELLIGENCE_BATCH_MARK_READ_CONTRACT_NAME},
        {"lane": "world_intelligence_governance_action", "db_path": fact_db_path, "table": "world_intel_governance_action_receipts", "detail_tool": "inspect_world_intelligence_governance_action_receipts"},
        {"lane": "knowledge_feedback", "db_path": knowledge_db_path, "table": "knowledge_feedback", "detail_tool": "inspect_knowledge_feedback_receipts", "request_columns": ["source_run_id"], "receipt_columns": ["id"]},
        {"lane": "knowledge_governance", "db_path": knowledge_db_path, "table": "knowledge_governance_receipts", "detail_tool": "inspect_knowledge_governance_receipts"},
        {"lane": "knowledge_merge", "db_path": knowledge_db_path, "table": "knowledge_governance_receipts", "detail_tool": "inspect_knowledge_merge_action_receipts", "payload_contract": EXECUTE_APPROVED_KNOWLEDGE_MERGE_ACTIONS_CONTRACT_NAME},
        {"lane": "knowledge_dead_letter", "db_path": knowledge_db_path, "table": "knowledge_dead_letter_action_receipts", "detail_tool": "inspect_knowledge_dead_letter_action_receipts"},
        {"lane": "parent_execution", "db_path": fact_db_path, "table": "control_plane_write_audit_events", "detail_tool": "inspect_parent_execution_receipts", "event_type": "execution_receipt"},
        {"lane": "approval_ledger", "db_path": fact_db_path, "table": "control_plane_write_audit_events", "detail_tool": "inspect_parent_approval_ledger", "event_type_exclude": {"execution_receipt", "test_artifact_marker"}},
        {"lane": "test_artifact_marker", "db_path": fact_db_path, "table": "control_plane_write_audit_events", "detail_tool": "control_plane_receipt_lookup_by_request_id", "event_type": "test_artifact_marker"},
        {"lane": "content_project_receipt", "db_path": fact_db_path, "table": "content_headline_projects", "detail_tool": "content_headline_candidates", "request_columns": ["request_id"], "receipt_columns": ["project_id"]},
        {"lane": "content_draft_receipt", "db_path": fact_db_path, "table": "content_headline_drafts", "detail_tool": "content_headline_draft_context", "request_columns": ["request_id"], "receipt_columns": ["draft_id"]},
        {"lane": "topic_research_run", "db_path": fact_db_path, "table": "research_runs", "detail_tool": "topic_research_run_detail", "request_columns": ["run_id", "parent_run_id"], "receipt_columns": ["run_id"]},
    ]


def _query_receipt_source_by_request_id(source: dict, *, request_id: str, limit: int) -> list[dict]:
    db_path = str(source.get("db_path", "") or "").strip()
    if not db_path or not Path(db_path).expanduser().exists():
        return []
    table = str(source.get("table", "") or "").strip()
    with sqlite3.connect(str(Path(db_path).expanduser())) as conn:
        conn.row_factory = sqlite3.Row
        columns = _sqlite_table_columns(conn, table)
        if not columns:
            return []
        request_columns = [col for col in list(source.get("request_columns", []) or ["request_id"]) if col in columns]
        if not request_columns:
            return []
        where = " OR ".join([f"{column} = ?" for column in request_columns])
        order_column = _first_available_column(columns, ["created_at", "executed_at", "updated_at"])
        order_clause = f"ORDER BY {order_column} DESC" if order_column else ""
        rows = conn.execute(
            f"SELECT * FROM {table} WHERE {where} {order_clause} LIMIT ?",
            (*([request_id] * len(request_columns)), max(int(limit or 20), 1)),
        ).fetchall()
    results = []
    for row in rows:
        row_dict = dict(row)
        if not _receipt_row_matches_source(row_dict, source):
            continue
        results.append(_receipt_match_from_row(row_dict, source))
    return results


def _receipt_row_matches_source(row: dict, source: dict) -> bool:
    payload = _loads_json_dict(str(row.get("payload_json", "") or "{}"))
    payload_contract = str(payload.get("contract_name", "") or row.get("contract_name", "") or "").strip()
    required_contract = str(source.get("payload_contract", "") or "").strip()
    if required_contract and payload_contract != required_contract:
        return False
    excluded_contracts = {str(item or "").strip() for item in set(source.get("payload_contract_exclude", set()) or set())}
    if payload_contract and payload_contract in excluded_contracts:
        return False
    event_type = str(source.get("event_type", "") or "").strip()
    if event_type and str(row.get("event_type", "") or "") != event_type:
        return False
    excluded_event_types = {str(item or "").strip() for item in set(source.get("event_type_exclude", set()) or set())}
    if excluded_event_types and str(row.get("event_type", "") or "") in excluded_event_types:
        return False
    return True


def _receipt_match_from_row(row: dict, source: dict) -> dict:
    payload = _loads_json_dict(str(row.get("payload_json", "") or "{}"))
    receipt_id = _first_row_value(row, list(source.get("receipt_columns", []) or []) + ["receipt_id", "event_id", "run_id", "project_id", "draft_id", "id"])
    request_id = _first_row_value(row, ["request_id", "source_run_id", "run_id", "parent_run_id"])
    status = str(row.get("status") or row.get("record_status") or payload.get("status") or "unknown")
    created_at = str(row.get("created_at") or row.get("executed_at") or row.get("updated_at") or payload.get("created_at") or "")
    summary = _compact_receipt_summary(row=row, payload=payload)
    return {
        "lane": str(source.get("lane", "") or ""),
        "receipt_id": receipt_id,
        "request_id": request_id,
        "status": status,
        "applied": status in {"ok", "applied", "partial"},
        "blocked": status in {"blocked", "failed", "error", "conflict"},
        "idempotent_replay": bool(payload.get("idempotent_replay") is True),
        "created_at": created_at,
        "summary": summary,
        "detail_available": True,
        "detail_tool": str(source.get("detail_tool", "") or ""),
    }


def _compact_receipt_summary(*, row: dict, payload: dict) -> str:
    candidates = [
        payload.get("summary"),
        payload.get("reason"),
        payload.get("mode"),
        payload.get("action_type"),
        payload.get("contract_name"),
        row.get("reason"),
        row.get("event_type"),
        row.get("status"),
        row.get("record_status"),
    ]
    for value in candidates:
        normalized = str(value or "").strip()
        if normalized:
            return normalized[:160]
    return "receipt"


def _latest_receipt_summary_by_tool(*, runtime_config: dict, fact_db_path: str) -> dict[str, dict]:
    latest: dict[str, dict] = {}
    for source in _receipt_lane_sources(runtime_config=runtime_config, fact_db_path=fact_db_path or _extract_fact_db_path(runtime_config)):
        db_path = str(source.get("db_path", "") or "").strip()
        table = str(source.get("table", "") or "").strip()
        if not db_path or not Path(db_path).expanduser().exists():
            continue
        try:
            with sqlite3.connect(str(Path(db_path).expanduser())) as conn:
                conn.row_factory = sqlite3.Row
                columns = _sqlite_table_columns(conn, table)
                if not columns:
                    continue
                order_column = _first_available_column(columns, ["created_at", "executed_at", "updated_at"])
                if not order_column:
                    continue
                rows = conn.execute(f"SELECT * FROM {table} ORDER BY {order_column} DESC LIMIT 20").fetchall()
        except sqlite3.Error:
            continue
        for row in rows:
            row_dict = dict(row)
            if not _receipt_row_matches_source(row_dict, source):
                continue
            tool_name = str(source.get("detail_tool", "") or "")
            match = _receipt_match_from_row(row_dict, source)
            latest.setdefault(tool_name, match)
            if str(match.get("status", "") or "") in {"failed", "error", "blocked"}:
                latest[tool_name]["last_error_at"] = str(match.get("created_at", "") or "")
            break
    return latest


def _sqlite_table_columns(conn: sqlite3.Connection, table: str) -> set[str]:
    if not table:
        return set()
    rows = conn.execute(f"PRAGMA table_info({table})").fetchall()
    return {str(row[1] or "") for row in rows}


def _first_available_column(columns: set[str], candidates: list[str]) -> str:
    for candidate in candidates:
        if candidate in columns:
            return candidate
    return ""


def _first_row_value(row: dict, candidates: list[str]) -> str:
    for candidate in candidates:
        value = str(row.get(candidate, "") or "").strip()
        if value:
            return value
    return ""


def _loads_json_dict(raw: str) -> dict:
    try:
        value = json.loads(str(raw or "{}"))
    except json.JSONDecodeError:
        return {}
    return dict(value) if isinstance(value, dict) else {}


def _compact_today_section(section: dict, *, limit: int) -> dict:
    payload = dict(section or {})
    compact = {
        "status": str(payload.get("status", "") or "ok"),
        "summary": dict(payload.get("summary", {}) or {}),
    }
    for key in (
        "freshness",
        "freshness_state",
        "priority",
        "watch",
        "followup",
        "blocked",
        "active_projects",
        "recent_drafts",
        "pending_approvals",
        "active_leases",
        "expired_or_stale_leases",
        "items",
        "runs",
    ):
        if key in payload:
            value = payload.get(key)
            compact[key] = value[:limit] if isinstance(value, list) else value
    for key in ("radar", "top_items", "priority_events", "governance_candidates", "review_backlog", "inbox"):
        if key in payload:
            value = payload.get(key)
            compact[key] = value[:limit] if isinstance(value, list) else value
    if "count" in payload:
        compact["count"] = payload.get("count")
    return compact


def _compact_confirmation_item(item: dict) -> dict:
    return {
        "tool_name": str(item.get("tool_name", "") or ""),
        "subsystem_id": str(item.get("subsystem_id", "") or ""),
        "risk_level": str(item.get("risk_level", "") or ""),
        "gate_state": str(item.get("gate_state", "") or ""),
        "next_allowed_step": str(item.get("next_allowed_step", "") or ""),
    }


def _build_today_blocked_attention_items(*, sections: dict[str, dict], limit: int) -> list[dict]:
    items: list[dict] = []
    for section_name, section in sections.items():
        if str(section.get("status", "") or "") in {"degraded", "blocked", "failed", "error"}:
            items.append({"section": section_name, "status": section.get("status"), "reason": section.get("reason", "")})
        for key in ("blocked", "expired_or_stale_leases"):
            value = section.get(key)
            if isinstance(value, list):
                for entry in value[:limit]:
                    items.append({"section": section_name, "kind": key, "item": entry})
    return items[:limit]


def _classify_bundle_exception(exc: Exception) -> str:
    if isinstance(exc, sqlite3.OperationalError):
        return "source_unavailable"
    if isinstance(exc, OSError):
        return "source_unavailable"
    if isinstance(exc, ValueError):
        return "invalid_source_payload"
    return "subsystem_degraded"


def _subsystem_by_tool_name() -> dict[str, str]:
    index: dict[str, str] = {}
    inventory = build_subsystem_inventory_payload()
    for subsystem in list(inventory.get("subsystems", []) or []):
        subsystem_id = str(subsystem.get("subsystem_id", "") or "")
        for field in ("status_entry_tools", "capability_entry_tools", "available_status_entry_tools", "available_capability_entry_tools"):
            for tool_name in list(subsystem.get(field, []) or []):
                normalized = str(tool_name or "").strip()
                if normalized and subsystem_id:
                    index.setdefault(normalized, subsystem_id)
    return index


def _group_tool_names_by_subsystem(tool_names: set[str], *, subsystem_by_tool: dict[str, str]) -> dict[str, list[str]]:
    grouped: dict[str, list[str]] = {}
    for tool_name in sorted(tool_names):
        subsystem = subsystem_by_tool.get(tool_name, "control_plane")
        grouped.setdefault(subsystem, []).append(tool_name)
    return grouped


def _build_hidden_tool_explanation(spec: dict, *, subsystem_by_tool: dict[str, str]) -> dict:
    tool_name = str(spec.get("name", "") or "")
    risk_level = str(spec.get("risk_level") or _health_spec_risk_level(spec) or "L0")
    tool_access = str(spec.get("tool_access") or "")
    if str(spec.get("execution_contract", "") or "") and (risk_level == "L2" or tool_name.startswith("execute_approved_") or tool_name.startswith("publish_")):
        reason = "unsafe_for_profile"
        suggested_action = "keep_hidden"
    elif tool_name.startswith("taskforge_") and tool_name not in {"taskforge_dashboard", "taskforge_project_review", "taskforge_inbox"}:
        reason = "profile_scoped_out"
        suggested_action = "create_new_profile" if risk_level != "L0" else "needs_review"
    elif str(spec.get("description", "") or "").lower().find("deprecated") >= 0:
        reason = "deprecated"
        suggested_action = "keep_hidden"
    elif tool_access == "preview_only" or risk_level == "L0":
        reason = "profile_scoped_out"
        suggested_action = "expose_read_only"
    else:
        reason = "profile_scoped_out"
        suggested_action = "needs_review"
    return {
        "tool_name": tool_name,
        "subsystem": subsystem_by_tool.get(tool_name, str(spec.get("category", "") or "control_plane")),
        "risk_level": risk_level,
        "reason": reason,
        "required_profile": "diagnostic_operator",
        "operator_profiles": [],
        "suggested_action": suggested_action,
    }


def _health_spec_risk_level(spec: dict) -> str:
    if str(spec.get("tool_access", "") or "") == "preview_only" or str(spec.get("name", "") or "").startswith("preview_"):
        return "L0"
    contract = str(spec.get("write_contract") or spec.get("execution_contract") or "")
    if contract in build_write_contract_inventory_payload():
        return str(build_write_contract_inventory_payload()[contract].get("risk_level", "") or "L1")
    if str(spec.get("name", "") or "").startswith(("execute_approved_", "publish_")):
        return "L2"
    return str(spec.get("risk_level") or "L0")


def _infer_health_subsystem(tool: dict) -> str:
    category = str(tool.get("category", "") or "")
    if category == "world_intelligence":
        return "cognition.intelligence"
    if category == "knowledge":
        return "cognition.knowledge"
    if category == "content_workspace":
        return "cognition.creation"
    if category == "taskforge":
        return "taskforge"
    return "control_plane"


def _tool_metadata_warnings(tool: dict) -> list[str]:
    warnings: list[str] = []
    if not any(tool.get(field) for field in ("contract", "write_contract", "execution_contract")):
        warnings.append("contract_metadata_missing")
    if not str(tool.get("risk_level") or tool.get("risk") or "").strip():
        warnings.append("risk_level_missing")
    return warnings


def _tool_boundary_warnings(
    *,
    tool_name: str,
    risk_level: str,
    approval_required: bool,
    tool_access: str,
    approval_mode: str = "",
) -> list[str]:
    warnings: list[str] = []
    if (
        tool_name.startswith("execute_approved_")
        and not approval_required
        and str(approval_mode or "").strip() != "explicit_confirmation"
    ):
        warnings.append("execute_approved_without_approval_required")
    if risk_level == "L2" and not approval_required:
        warnings.append("l2_without_approval_required")
    if tool_access == "append_only_write" and risk_level == "L0":
        warnings.append("write_tool_marked_l0")
    return warnings


def _resolve_health_approval_mode(capability: dict) -> str:
    if capability.get("requires_approval") is True:
        return "explicit_approval"
    if str(capability.get("approval_mode", "") or "") == "explicit_confirmation":
        return "explicit_confirmation"
    if str(capability.get("contract_type", "") or "") == "append_only_write":
        return "explicit_confirmation"
    if str(capability.get("contract_type", "") or "") == "preview":
        return "none_preview_only"
    return "none"


def _suggested_test_kind(*, tool_name: str, risk_level: str, tool_access: str, approval_required: bool) -> str:
    if approval_required or tool_name.startswith("execute_approved_"):
        return "approval_gate"
    if tool_access == "preview_only":
        return "preview_no_write"
    if risk_level == "L1" or tool_access in {"append_only_write", "state_write"}:
        return "idempotency"
    if "receipt" in tool_name or tool_name.startswith("inspect_"):
        return "invalid_input"
    return "read_smoke"


def _validate_test_artifact_marker_inputs(
    *,
    request_id: str,
    actor: str,
    reason: str,
    target_type: str,
    target_id: str,
    selector: dict,
    marker: str,
) -> str:
    if not request_id:
        return "request_id_required"
    if not actor:
        return "actor_required"
    if not reason:
        return "reason_required"
    if target_type not in _TEST_ARTIFACT_TARGET_TYPES:
        return "target_type_not_allowed"
    if not target_id and not selector:
        return "target_required"
    if marker not in _TEST_ARTIFACT_MARKERS:
        return "marker_not_allowed"
    return ""


def _find_test_artifact_target(
    *,
    runtime_config: dict,
    fact_db_path: str,
    target_type: str,
    target_id: str,
    selector: dict,
) -> dict | None:
    lookup = str(target_id or selector.get("target_id") or selector.get("receipt_id") or selector.get("request_id") or selector.get("run_id") or selector.get("source_item_id") or "").strip()
    if target_type in {"knowledge_receipt"}:
        db_path = _resolve_knowledge_db_path(runtime_config)
    else:
        db_path = fact_db_path
    if not lookup or not db_path or not Path(db_path).expanduser().exists():
        return None
    source_groups = {
        "hotlist_candidate": ["hotlist_candidate"],
        "hotlist_intake_receipt": ["hotlist_intake"],
        "world_intelligence_receipt": ["world_intelligence_feedback", "world_intelligence_batch_action", "world_intelligence_mark_read", "world_intelligence_batch_mark_read", "world_intelligence_governance_action"],
        "knowledge_receipt": ["knowledge_feedback", "knowledge_governance", "knowledge_merge", "knowledge_dead_letter"],
        "content_workspace_receipt": ["content_project_receipt", "content_draft_receipt"],
        "topic_research_run": ["topic_research_run"],
        "approval_ledger_entry": ["approval_ledger", "parent_execution", "test_artifact_marker"],
    }
    for source in _receipt_lane_sources(runtime_config=runtime_config, fact_db_path=fact_db_path):
        if str(source.get("lane", "") or "") not in set(source_groups.get(target_type, [])):
            continue
        match = _find_target_in_source(source, lookup=lookup, selector=selector)
        if match is not None:
            return {"target_type": target_type, "target_id": lookup, **match}
    return None


def _find_target_in_source(source: dict, *, lookup: str, selector: dict) -> dict | None:
    db_path = str(source.get("db_path", "") or "").strip()
    table = str(source.get("table", "") or "").strip()
    if not db_path or not Path(db_path).expanduser().exists():
        return None
    with sqlite3.connect(str(Path(db_path).expanduser())) as conn:
        conn.row_factory = sqlite3.Row
        columns = _sqlite_table_columns(conn, table)
        if not columns:
            return None
        candidate_columns = [
            column
            for column in (
                "request_id",
                "receipt_id",
                "event_id",
                "run_id",
                "parent_run_id",
                "source_run_id",
                "project_id",
                "draft_id",
                "id",
                "lease_id",
                "execution_id",
            )
            if column in columns
        ]
        rows = []
        if candidate_columns:
            where = " OR ".join([f"{column} = ?" for column in candidate_columns])
            rows = conn.execute(f"SELECT * FROM {table} WHERE {where} LIMIT 20", tuple([lookup] * len(candidate_columns))).fetchall()
        if not rows and "payload_json" in columns:
            rows = conn.execute(f"SELECT * FROM {table} WHERE payload_json LIKE ? LIMIT 20", (f"%{lookup}%",)).fetchall()
    for row in rows:
        row_dict = dict(row)
        if _receipt_row_matches_source(row_dict, source) and _selector_matches_row(row_dict, selector):
            receipt = _receipt_match_from_row(row_dict, source)
            return {
                "lane": receipt["lane"],
                "receipt_id": receipt["receipt_id"],
                "request_id": receipt["request_id"],
                "detail_tool": receipt["detail_tool"],
            }
    return None


def _selector_matches_row(row: dict, selector: dict) -> bool:
    if not selector:
        return True
    payload = _loads_json_dict(str(row.get("payload_json", "") or "{}"))
    for key, value in selector.items():
        normalized_value = str(value or "").strip()
        if not normalized_value:
            continue
        row_value = str(row.get(str(key), "") or "").strip()
        payload_value = str(payload.get(str(key), "") or "").strip()
        if row_value != normalized_value and payload_value != normalized_value and normalized_value not in json.dumps(payload, ensure_ascii=False):
            return False
    return True


def _find_existing_test_artifact_marker(fact_db_path: str, request_id: str) -> dict | None:
    try:
        events = list_control_plane_write_audit_events(
            fact_db_path,
            lane="audit.test_artifact",
            limit=1000,
            event_types=["test_artifact_marker"],
        )
    except (OSError, sqlite3.Error):
        return None
    for event in events:
        if str(event.get("request_id", "") or "") == request_id:
            return event
    return None


def _test_marker_conflict_fields(existing_payload: dict, intended_payload: dict) -> list[str]:
    fields = []
    for field_name in ("target_type", "target_id", "selector", "marker", "reason", "actor"):
        if existing_payload.get(field_name) != intended_payload.get(field_name):
            fields.append(field_name)
    return fields


def _test_artifact_marker_receipt(event: dict) -> dict:
    payload = dict(event.get("payload", {}) or {})
    return {
        "receipt_id": str(event.get("event_id", "") or payload.get("event_id", "") or ""),
        "request_id": str(event.get("request_id", "") or payload.get("request_id", "") or ""),
        "action": "mark_test_artifact",
        "marker": str(payload.get("marker", "") or ""),
        "target_type": str(payload.get("target_type", "") or ""),
        "target_id": str(payload.get("target_id", "") or ""),
        "actor": str(payload.get("actor", "") or ""),
        "reason": str(payload.get("reason", "") or ""),
        "created_at": str(event.get("created_at", "") or payload.get("created_at", "") or ""),
        "append_only": True,
    }
