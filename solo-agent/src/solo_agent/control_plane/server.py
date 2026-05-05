"""最小只读 MCP 控制平面 server。

当前阶段以低风险只读工具为主，并额外开放极小范围的 bounded workflow：
1. recent_traces
2. incomplete_trace_audit
3. incomplete_trace_summary
4. snapshot_backlog
5. taskforge_dashboard
6. taskforge_daily_review
7. taskforge_project_controls
8. taskforge_control_history
9. taskforge_governance_snapshot
10. taskforge_autopilot_history
11. taskforge_project_review
12. taskforge_today_plan
13. taskforge_reminders
14. taskforge_control_actions
15. taskforge_control_remediation
16. taskforge_project_feedback_preview
17. taskforge_inbox_batch_preview
18. taskforge_inbox
19. taskforge_task_memory
20. taskforge_task_execution_brief
21. request_parent_side_effect_approval
22. execute_approved_parent_side_effects
23. control_plane_operator_gate
24. operator_kpi_cockpit
25. wealthpulse_review
26. private_knowledge_base_search
27. youtube_intake_review
28. youtube_receipts
29. list_control_plane_tools
30. control_plane_about
31. world_intelligence_entity_search

这样可以先把 Solo-Infra 的 trace / runtime / cluster-shadow 可观察面稳定暴露出来，
并只额外开放 approval-gated 的 bounded parent side-effect 写通道。
同时开放 world intelligence 的实体搜索与 approval-gated 治理通道。
"""

from __future__ import annotations

import argparse
from pathlib import Path
import sys

from starlette.requests import Request
from starlette.responses import JSONResponse

from solo_agent.control_plane.catalog import (
    CONTROL_PLANE_SERVER_NAME,
    CONTROL_PLANE_OPERATOR_GATE_CONTRACT_NAME,
    INCOMPLETE_TRACE_AUDIT_CONTRACT_NAME,
    MONTHLY_TOPIC_LANDSCAPE_STATUS_CONTRACT_NAME,
    OPERATOR_KPI_COCKPIT_CONTRACT_NAME,
    PRIVATE_KNOWLEDGE_BASE_SEARCH_CONTRACT_NAME,
    SNAPSHOT_BACKLOG_CONTRACT_NAME,
    TASKFORGE_AUTOPILOT_HISTORY_CONTRACT_NAME,
    TASKFORGE_CONTROL_ACTIONS_CONTRACT_NAME,
    TASKFORGE_CONTROL_HISTORY_CONTRACT_NAME,
    TASKFORGE_CONTROL_REMEDIATION_CONTRACT_NAME,
    TASKFORGE_DASHBOARD_CONTRACT_NAME,
    TASKFORGE_DAILY_REVIEW_CONTRACT_NAME,
    TASKFORGE_GOVERNANCE_SNAPSHOT_CONTRACT_NAME,
    TASKFORGE_INBOX_CONTRACT_NAME,
    TASKFORGE_INBOX_BATCH_PREVIEW_CONTRACT_NAME,
    TASKFORGE_PROJECT_CONTROLS_CONTRACT_NAME,
    TASKFORGE_PROJECT_FEEDBACK_PREVIEW_CONTRACT_NAME,
    TASKFORGE_PROJECT_REVIEW_CONTRACT_NAME,
    TASKFORGE_TASK_EXECUTION_BRIEF_CONTRACT_NAME,
    TASKFORGE_TASK_MEMORY_CONTRACT_NAME,
    TASKFORGE_TODAY_PLAN_CONTRACT_NAME,
    TASKFORGE_REMINDERS_CONTRACT_NAME,
    WEALTHPULSE_REVIEW_CONTRACT_NAME,
    YOUTUBE_INTAKE_REVIEW_CONTRACT_NAME,
    YOUTUBE_RECEIPTS_CONTRACT_NAME,
    ACTUATION_STATUS_BUNDLE_CONTRACT_NAME,
    ACTION_CATALOG_CONTRACT_NAME,
    AGENT_COCKPIT_ACTION_PLAN_PREVIEW_CONTRACT_NAME,
    AGENT_COCKPIT_OPERATOR_BRIEF_CONTRACT_NAME,
    AGENT_COCKPIT_PERMISSION_EXPLAIN_CONTRACT_NAME,
    COMMAND_CENTER_BUNDLE_CONTRACT_NAME,
    CONTENT_HEADLINE_CANDIDATES_CONTRACT_NAME,
    CONTENT_HEADLINE_DRAFT_CONTEXT_CONTRACT_NAME,
    CONTENT_HEADLINE_DRAFT_RECORD_CONTRACT_NAME,
    CONTENT_HEADLINE_PROJECT_CREATE_CONTRACT_NAME,
    RECORD_HOTLIST_CANDIDATE_CONTRACT_NAME,
    HOTLIST_RADAR_PACK_CONTRACT_NAME,
    HOTLIST_STATUS_BUNDLE_CONTRACT_NAME,
    KNOWLEDGE_CONTEXT_PACK_CONTRACT_NAME,
    PREVIEW_HOTLIST_INTAKE_CONTRACT_NAME,
    EXECUTE_APPROVED_HOTLIST_INTAKE_CONTRACT_NAME,
    HOTLIST_INTAKE_RECEIPTS_CONTRACT_NAME,
    KNOWLEDGE_VIEWS_BUNDLE_CONTRACT_NAME,
    KNOWLEDGE_OBJECT_DECISION_CARD_CONTRACT_NAME,
    KNOWLEDGE_LEARNING_PACK_CONTRACT_NAME,
    KNOWLEDGE_GOVERNANCE_ATTENTION_PACK_CONTRACT_NAME,
    KNOWLEDGE_RETRIEVAL_HEALTH_CONTRACT_NAME,
    WORLD_INTELLIGENCE_FRONTDOOR_BUNDLE_CONTRACT_NAME,
    WORLD_INTELLIGENCE_ATTENTION_PACK_CONTRACT_NAME,
    WORLD_INTELLIGENCE_PERIOD_VIEWS_BUNDLE_CONTRACT_NAME,
    WORLD_INTELLIGENCE_MAINTENANCE_CANDIDATES_BUNDLE_CONTRACT_NAME,
    KNOWLEDGE_REVIEW_QUEUE_LIST_CONTRACT_NAME,
    KNOWLEDGE_MATERIAL_POOL_DEAD_LETTERS_CONTRACT_NAME,
    KNOWLEDGE_FRONTDOOR_BUNDLE_CONTRACT_NAME,
    KNOWLEDGE_MAINTENANCE_CANDIDATES_BUNDLE_CONTRACT_NAME,
    SURVIVAL_PACK_STATUS_BUNDLE_CONTRACT_NAME,
    MAIL_TRIAGE_STATUS_BUNDLE_CONTRACT_NAME,
    CALENDAR_TIME_STATUS_BUNDLE_CONTRACT_NAME,
    LIFELOG_SKILL_STATUS_BUNDLE_CONTRACT_NAME,
    LIFELOG_REVIEW_HUB_BUNDLE_CONTRACT_NAME,
    NETWEAVE_OPERATOR_REVIEW_BUNDLE_CONTRACT_NAME,
    WORLD_INTELLIGENCE_ENTITY_SEARCH_CONTRACT_NAME,
    PREVIEW_WORLD_INTELLIGENCE_GOVERNANCE_ACTIONS_CONTRACT_NAME,
    EXECUTE_APPROVED_WORLD_INTELLIGENCE_GOVERNANCE_ACTIONS_CONTRACT_NAME,
    WORLD_INTELLIGENCE_GOVERNANCE_ACTION_RECEIPTS_CONTRACT_NAME,
    PREVIEW_WORLD_INTELLIGENCE_BATCH_ACTIONS_CONTRACT_NAME,
    EXECUTE_APPROVED_WORLD_INTELLIGENCE_BATCH_ACTIONS_CONTRACT_NAME,
    WORLD_INTELLIGENCE_BATCH_ACTION_RECEIPTS_CONTRACT_NAME,
    TOPIC_RESEARCH_CLOSEOUT_BUNDLE_CONTRACT_NAME,
    TOPIC_RESEARCH_FINDINGS_CONTRACT_NAME,
    TOPIC_RESEARCH_HISTORY_CONTRACT_NAME,
    TOPIC_RESEARCH_KB_CANDIDATES_CONTRACT_NAME,
    TOPIC_RESEARCH_RUN_DETAIL_CONTRACT_NAME,
    TOPIC_WATCHLIST_REGISTRY_CONTRACT_NAME,
    SESSION_START_BUNDLE_CONTRACT_NAME,
    SUBSYSTEM_INVENTORY_CONTRACT_NAME,
    build_about_payload,
    build_execution_contract_payload,
    build_operator_surface_metadata,
    build_shared_contract_payload,
    build_tool_catalog,
    build_write_contract_payload,
    resolve_effective_capability_profile,
)
from solo_agent.control_plane.session_scope import add_session_scope_arguments, resolve_session_scope_args
from solo_agent.control_plane.read_models import (
    cancel_parent_write_request_data,
    action_catalog_data,
    agent_cockpit_action_plan_preview_data,
    agent_cockpit_operator_brief_data,
    agent_cockpit_permission_explain_data,
    command_center_bundle_data,
    content_headline_candidates_data,
    content_headline_project_create_data,
    content_headline_draft_context_data,
    content_headline_draft_record_data,
    control_plane_batch_governance_data,
    control_plane_guided_workflow_data,
    control_plane_operator_actions_data,
    control_plane_operator_gate_data,
    execute_monthly_topic_landscape_data,
    execute_topic_research_data,
    execute_approved_taskforge_inbox_batch_apply_data,
    execute_approved_parent_kb_reconcile_data,
    execute_approved_parent_side_effects_data,
    execute_approved_world_intelligence_governance_actions_data,
    execute_approved_world_intelligence_batch_actions_data,
    execute_approved_knowledge_governance_decisions_data,
    execute_approved_hotlist_intake_data,
    record_hotlist_candidate_data,
    actuation_status_bundle_data,
    execute_actuation_adapter_data,
    hotlist_status_bundle_data,
    hotlist_radar_pack_data,
    inspect_hotlist_intake_receipts_data,
    inspect_parent_approval_ledger_data,
    inspect_parent_execution_receipts_data,
    inspect_knowledge_governance_receipts_data,
    inspect_knowledge_merge_action_receipts_data,
    inspect_world_intelligence_governance_action_receipts_data,
    inspect_world_intelligence_batch_action_receipts_data,
    incomplete_trace_runs,
    incomplete_trace_summary,
    calendar_time_status_bundle_data,
    lifelog_skill_status_bundle_data,
    lifelog_review_hub_bundle_data,
    monthly_topic_landscape_status_data,
    mail_triage_status_bundle_data,
    netweave_operator_review_bundle_data,
    knowledge_maintenance_candidates_bundle_data,
    knowledge_context_pack_data,
    knowledge_object_decision_card_data,
    knowledge_learning_pack_data,
    knowledge_governance_attention_pack_data,
    knowledge_retrieval_health_data,
    record_knowledge_feedback_data,
    inspect_knowledge_feedback_receipts_data,
    list_knowledge_objects_data,
    preview_knowledge_dead_letter_actions_data,
    execute_approved_knowledge_dead_letter_actions_data,
    inspect_knowledge_dead_letter_action_receipts_data,
    inspect_control_plane_recent_receipts_data,
    control_plane_receipt_lookup_by_request_id_data,
    operator_today_bundle_data,
    profile_tool_coverage_diff_data,
    control_plane_tool_health_matrix_data,
    mark_test_artifact_data,
    knowledge_views_bundle_data,
    knowledge_review_queue_list_data,
    knowledge_material_pool_dead_letters_data,
    knowledge_frontdoor_bundle_data,
    operator_kpi_cockpit_data,
    preview_knowledge_merge_actions_data,
    execute_approved_knowledge_merge_actions_data,
    preview_knowledge_governance_decisions_data,
    preview_hotlist_intake_data,
    preview_parent_kb_reconcile_data,
    preview_monthly_topic_landscape_data,
    preview_taskforge_inbox_batch_apply_data,
    preview_world_intelligence_governance_actions_data,
    preview_world_intelligence_batch_actions_data,
    list_intelligence_event_ids_data,
    list_intelligence_event_titles_data,
    preview_world_intelligence_feedback_data,
    preview_topic_research_data,
    preview_topic_research_execution_request_data,
    publish_topic_research_report_data,
    recent_traces,
    snapshot_backlog_articles,
    session_start_bundle_data,
    subsystem_inventory_data,
    survival_pack_status_bundle_data,
    taskforge_control_history_data,
    taskforge_daily_review_data,
    taskforge_dashboard_data,
    taskforge_governance_snapshot_data,
    taskforge_autopilot_history_data,
    taskforge_control_actions_data,
    taskforge_control_remediation_data,
    taskforge_inbox_batch_preview_data,
    taskforge_inbox_data,
    taskforge_project_feedback_preview_data,
    taskforge_project_review_data,
    taskforge_project_controls_data,
    taskforge_reminders_data,
    taskforge_task_execution_brief_data,
    taskforge_task_memory_data,
    taskforge_today_plan_data,
    topic_research_closeout_bundle_data,
    topic_research_findings_data,
    topic_research_history_data,
    topic_research_kb_candidates_data,
    topic_research_run_detail_data,
    topic_watchlist_registry_data,
    ckr_merge_health_check_data,
    upsert_topic_watchlist_data,
    wealthpulse_review_data,
    world_intelligence_maintenance_candidates_bundle_data,
    world_intelligence_attention_pack_data,
    world_intelligence_attention_policy_data,
    world_intelligence_event_decision_card_data,
    world_intelligence_event_detail_data,
    world_intelligence_frontdoor_bundle_data,
    world_intelligence_mark_read_data,
    world_intelligence_batch_mark_read_data,
    world_intelligence_period_views_bundle_data,
    record_world_intelligence_feedback_data,
    inspect_world_intelligence_feedback_receipts_data,
    world_intelligence_unified_search_data,
    youtube_intake_review_data,
    youtube_receipts_data,
    private_knowledge_base_search_data,
    request_parent_side_effect_approval_data,
)
from solo_agent.core.config import load_runtime_config
from solo_agent.tracing.tracer import init_trace_db

SSE_DEFAULT_PRINCIPAL_ID = "web-operator"
SSE_DEFAULT_CAPABILITY_PROFILE = "primary_operator"
SSE_DEFAULT_COCKPIT_NAME = "web_operator"
SSE_DEFAULT_SESSION_ID = f"{SSE_DEFAULT_COCKPIT_NAME}:{SSE_DEFAULT_PRINCIPAL_ID}"


def create_control_plane_server(
    *,
    fact_db_path: str,
    fastmcp_cls=None,
    trace_lister=None,
    snapshot_backlog_handler=None,
    audit_handler=None,
    taskforge_dashboard_handler=None,
    taskforge_daily_review_handler=None,
    taskforge_project_controls_handler=None,
    taskforge_control_history_handler=None,
    taskforge_governance_snapshot_handler=None,
    taskforge_autopilot_history_handler=None,
    taskforge_project_review_handler=None,
    taskforge_today_plan_handler=None,
    taskforge_reminders_handler=None,
    taskforge_control_actions_handler=None,
    taskforge_control_remediation_handler=None,
    taskforge_project_feedback_preview_handler=None,
    taskforge_inbox_batch_preview_handler=None,
    taskforge_inbox_handler=None,
    taskforge_task_memory_handler=None,
    taskforge_task_execution_brief_handler=None,
    command_center_bundle_handler=None,
    hotlist_status_bundle_handler=None,
    hotlist_radar_pack_handler=None,
    content_headline_candidates_handler=None,
    content_headline_project_create_handler=None,
    content_headline_draft_context_handler=None,
    content_headline_draft_record_handler=None,
    preview_hotlist_intake_handler=None,
    record_hotlist_candidate_handler=None,
    execute_approved_hotlist_intake_handler=None,
    inspect_hotlist_intake_receipts_handler=None,
    world_intelligence_frontdoor_bundle_handler=None,
    world_intelligence_event_detail_handler=None,
    world_intelligence_attention_pack_handler=None,
    world_intelligence_event_decision_card_handler=None,
    list_intelligence_event_ids_handler=None,
    list_intelligence_event_titles_handler=None,
    world_intelligence_unified_search_handler=None,
    world_intelligence_period_views_bundle_handler=None,
    world_intelligence_maintenance_candidates_bundle_handler=None,
    knowledge_review_queue_list_handler=None,
    knowledge_material_pool_dead_letters_handler=None,
    knowledge_frontdoor_bundle_handler=None,
    knowledge_views_bundle_handler=None,
    knowledge_maintenance_candidates_bundle_handler=None,
    knowledge_context_pack_handler=None,
    knowledge_object_decision_card_handler=None,
    knowledge_learning_pack_handler=None,
    knowledge_governance_attention_pack_handler=None,
    knowledge_retrieval_health_handler=None,
    record_knowledge_feedback_handler=None,
    inspect_knowledge_feedback_receipts_handler=None,
    list_knowledge_objects_handler=None,
    preview_knowledge_dead_letter_actions_handler=None,
    execute_approved_knowledge_dead_letter_actions_handler=None,
    inspect_knowledge_dead_letter_action_receipts_handler=None,
    inspect_control_plane_recent_receipts_handler=None,
    actuation_status_bundle_handler=None,
    survival_pack_bundle_handler=None,
    mail_triage_bundle_handler=None,
    calendar_time_bundle_handler=None,
    lifelog_skill_bundle_handler=None,
    lifelog_review_hub_bundle_handler=None,
    netweave_operator_review_bundle_handler=None,
    world_intelligence_entity_search_handler=None,
    preview_world_intelligence_governance_actions_handler=None,
    execute_approved_world_intelligence_governance_actions_handler=None,
    inspect_world_intelligence_governance_action_receipts_handler=None,
    preview_world_intelligence_batch_actions_handler=None,
    execute_approved_world_intelligence_batch_actions_handler=None,
    inspect_world_intelligence_batch_action_receipts_handler=None,
    preview_world_intelligence_feedback_handler=None,
    record_world_intelligence_feedback_handler=None,
    world_intelligence_mark_read_handler=None,
    world_intelligence_batch_mark_read_handler=None,
    inspect_world_intelligence_feedback_receipts_handler=None,
    topic_research_history_handler=None,
    topic_research_closeout_bundle_handler=None,
    topic_research_run_detail_handler=None,
    topic_research_findings_handler=None,
    topic_watchlist_registry_handler=None,
    upsert_topic_watchlist_handler=None,
    topic_research_kb_candidates_handler=None,
    monthly_topic_landscape_status_handler=None,
    actuation_execution_handler=None,
    preview_topic_research_handler=None,
    preview_topic_research_execution_request_handler=None,
    execute_topic_research_handler=None,
    preview_monthly_topic_landscape_handler=None,
    execute_monthly_topic_landscape_handler=None,
    publish_topic_research_report_handler=None,
    request_parent_side_effect_approval_handler=None,
    execute_approved_parent_side_effects_handler=None,
    preview_parent_kb_reconcile_handler=None,
    execute_approved_parent_kb_reconcile_handler=None,
    preview_taskforge_inbox_batch_apply_handler=None,
    execute_approved_taskforge_inbox_batch_apply_handler=None,
    inspect_parent_approval_ledger_handler=None,
    inspect_parent_execution_receipts_handler=None,
    control_plane_batch_governance_handler=None,
    control_plane_operator_actions_handler=None,
    control_plane_guided_workflow_handler=None,
    control_plane_operator_gate_handler=None,
    operator_kpi_summary_handler=None,
    youtube_intake_review_handler=None,
    youtube_receipts_handler=None,
    wealthpulse_review_handler=None,
    private_knowledge_base_search_handler=None,
    ckr_merge_health_check_handler=None,
    apply_knowledge_governance_decisions_handler=None,
    preview_knowledge_governance_decisions_handler=None,
    execute_approved_knowledge_governance_decisions_handler=None,
    inspect_knowledge_governance_receipts_handler=None,
    preview_knowledge_merge_actions_handler=None,
    execute_approved_knowledge_merge_actions_handler=None,
    inspect_knowledge_merge_action_receipts_handler=None,
    control_plane_artifact_root: str | None = None,
    runtime_config: dict | None = None,
    principal_id: str = "",
    capability_profile: str = "",
    cockpit_name: str = "",
    session_id: str = "",
    server_host: str | None = None,
    server_port: int | None = None,
):
    """构造最小只读控制平面 server。"""
    server_class = fastmcp_cls or _load_fastmcp_class()
    artifact_root = control_plane_artifact_root or _default_control_plane_artifact_root(fact_db_path)
    effective_runtime_config = runtime_config or load_runtime_config()
    capability_profile = resolve_effective_capability_profile(
        capability_profile=capability_profile,
        cockpit_name=cockpit_name,
    )
    server_init_kwargs = {}
    if server_host is not None:
        server_init_kwargs["host"] = str(server_host)
    if server_port is not None:
        server_init_kwargs["port"] = int(server_port)
    server = server_class(
        CONTROL_PLANE_SERVER_NAME,
        instructions=(
            "Solo-Infra 最小控制平面。"
            "当前以只读审计/观察工具、情报层 frontdoor 与知识层治理面为主；"
            "写能力仅通过 approval-gated 的 bounded workflow 暴露，"
            "例如 parent side effects 与明确审批的批量处置。"
            "operator 主消费面优先通过 control_plane_about、list_control_plane_tools、control_plane_operator_gate 暴露。"
            "不提供任意 shell、任意 SQL 或无审批的真实写操作。"
        ),
        **server_init_kwargs,
    )
    if hasattr(server, "custom_route"):
        @server.custom_route("/healthz", methods=["GET"], include_in_schema=False)
        async def _healthz(_request: Request):
            return JSONResponse(
                {
                    "status": "ok",
                    "service": "world-intelligence-control-plane",
                    "fact_db_path": fact_db_path,
                }
            )

    server.tool(
        name="recent_traces",
        description="返回最近 runtime traces 的结构化摘要。",
    )(_build_recent_traces_tool(fact_db_path=fact_db_path, trace_lister=trace_lister))
    server.tool(
        name="snapshot_backlog",
        description="返回最近预警但尚未结算的 backlog 文章摘要。",
    )(
        _build_snapshot_backlog_tool(
            fact_db_path=fact_db_path,
            backlog_handler=snapshot_backlog_handler,
        )
    )
    server.tool(
        name="incomplete_trace_audit",
        description="返回 incomplete traces 的恢复审计视图。",
    )(
        _build_incomplete_trace_audit_tool(
            fact_db_path=fact_db_path,
            audit_handler=audit_handler,
        )
    )
    server.tool(
        name="incomplete_trace_summary",
        description="返回 incomplete traces 的 operator 简明摘要。",
    )(
        _build_incomplete_trace_summary_tool(
            fact_db_path=fact_db_path,
            audit_handler=audit_handler,
        )
    )
    server.tool(
        name="taskforge_dashboard",
        description="返回 TaskForge 控制面 dashboard 的结构化只读摘要。",
    )(
        _build_taskforge_dashboard_tool(
            fact_db_path=fact_db_path,
            dashboard_handler=taskforge_dashboard_handler,
        )
    )
    server.tool(
        name="taskforge_daily_review",
        description="返回 TaskForge 日常 review 的结构化只读摘要。",
    )(
        _build_taskforge_daily_review_tool(
            fact_db_path=fact_db_path,
            review_handler=taskforge_daily_review_handler,
        )
    )
    server.tool(
        name="taskforge_project_controls",
        description="返回 TaskForge 项目控制视图列表。",
    )(
        _build_taskforge_project_controls_tool(
            fact_db_path=fact_db_path,
            controls_handler=taskforge_project_controls_handler,
        )
    )
    server.tool(
        name="taskforge_control_history",
        description="返回 TaskForge 控制面历史摘要。",
    )(
        _build_taskforge_control_history_tool(
            fact_db_path=fact_db_path,
            history_handler=taskforge_control_history_handler,
        )
    )
    server.tool(
        name="taskforge_governance_snapshot",
        description="返回 TaskForge governance scorecard 与项目风险快照。",
    )(
        _build_taskforge_governance_snapshot_tool(
            fact_db_path=fact_db_path,
            governance_handler=taskforge_governance_snapshot_handler,
        )
    )
    server.tool(
        name="taskforge_autopilot_history",
        description="返回 TaskForge daily/weekly autopilot 运行历史摘要。",
    )(
        _build_taskforge_autopilot_history_tool(
            fact_db_path=fact_db_path,
            history_handler=taskforge_autopilot_history_handler,
        )
    )
    server.tool(
        name="taskforge_project_review",
        description="返回单个 TaskForge 项目的控制视图与诊断摘要。",
    )(
        _build_taskforge_project_review_tool(
            fact_db_path=fact_db_path,
            review_handler=taskforge_project_review_handler,
        )
    )
    server.tool(
        name="taskforge_today_plan",
        description="返回 TaskForge today plan 的结构化只读视图。",
    )(
        _build_taskforge_today_plan_tool(
            fact_db_path=fact_db_path,
            plan_handler=taskforge_today_plan_handler,
        )
    )
    server.tool(
        name="taskforge_reminders",
        description="返回 TaskForge reminders 与 escalation 摘要。",
    )(
        _build_taskforge_reminders_tool(
            fact_db_path=fact_db_path,
            reminders_handler=taskforge_reminders_handler,
        )
    )
    server.tool(
        name="taskforge_control_actions",
        description="返回 TaskForge 控制面 action board 的结构化只读摘要。",
    )(
        _build_taskforge_control_actions_tool(
            fact_db_path=fact_db_path,
            actions_handler=taskforge_control_actions_handler,
        )
    )
    server.tool(
        name="taskforge_control_remediation",
        description="返回 TaskForge remediation hooks 的结构化只读摘要。",
    )(
        _build_taskforge_control_remediation_tool(
            fact_db_path=fact_db_path,
            remediation_handler=taskforge_control_remediation_handler,
        )
    )
    server.tool(
        name="taskforge_project_feedback_preview",
        description="返回 TaskForge project feedback preview 的结构化只读摘要。",
    )(
        _build_taskforge_project_feedback_preview_tool(
            fact_db_path=fact_db_path,
            feedback_handler=taskforge_project_feedback_preview_handler,
        )
    )
    server.tool(
        name="taskforge_inbox_batch_preview",
        description="返回 TaskForge inbox batch preview 的结构化只读摘要。",
    )(
        _build_taskforge_inbox_batch_preview_tool(
            fact_db_path=fact_db_path,
            batch_handler=taskforge_inbox_batch_preview_handler,
        )
    )
    server.tool(
        name="taskforge_inbox",
        description="返回 TaskForge inbox 的结构化只读摘要。",
    )(
        _build_taskforge_inbox_tool(
            fact_db_path=fact_db_path,
            inbox_handler=taskforge_inbox_handler,
        )
    )
    server.tool(
        name="taskforge_task_memory",
        description="返回单个 TaskForge 任务的记忆摘要。",
    )(
        _build_taskforge_task_memory_tool(
            fact_db_path=fact_db_path,
            memory_handler=taskforge_task_memory_handler,
        )
    )
    server.tool(
        name="taskforge_task_execution_brief",
        description="返回单个 TaskForge 任务的执行简报。",
    )(
        _build_taskforge_task_execution_brief_tool(
            fact_db_path=fact_db_path,
            brief_handler=taskforge_task_execution_brief_handler,
        )
    )
    server.tool(
        name="topic_research_history",
        description="返回 topic research 历史运行摘要。",
    )(
        _build_topic_research_history_tool(
            fact_db_path=fact_db_path,
            history_handler=topic_research_history_handler,
        )
    )
    server.tool(
        name="topic_research_closeout_bundle",
        description="返回 Wave 3 Second Brain closeout 聚合面。",
    )(
        _build_topic_research_closeout_bundle_tool(
            fact_db_path=fact_db_path,
            closeout_handler=topic_research_closeout_bundle_handler,
        )
    )
    server.tool(
        name="topic_research_run_detail",
        description="返回单次 topic research run 的详情。",
    )(
        _build_topic_research_run_detail_tool(
            fact_db_path=fact_db_path,
            detail_handler=topic_research_run_detail_handler,
        )
    )
    server.tool(
        name="topic_research_findings",
        description="返回 topic research findings 列表。",
    )(
        _build_topic_research_findings_tool(
            fact_db_path=fact_db_path,
            findings_handler=topic_research_findings_handler,
        )
    )
    server.tool(
        name="topic_watchlist_registry",
        description="返回 topic research watchlist registry。",
    )(
        _build_topic_watchlist_registry_tool(
            fact_db_path=fact_db_path,
            watchlist_handler=topic_watchlist_registry_handler,
        )
    )
    server.tool(
        name="upsert_topic_watchlist",
        description="新增或更新 topic research watchlist 条目。",
    )(
        _build_upsert_topic_watchlist_tool(
            runtime_config=effective_runtime_config,
            principal_id=principal_id,
            cockpit_name=cockpit_name,
            execution_handler=upsert_topic_watchlist_handler,
        )
    )
    server.tool(
        name="topic_research_kb_candidates",
        description="返回 topic research KB candidates。",
    )(
        _build_topic_research_kb_candidates_tool(
            fact_db_path=fact_db_path,
            candidates_handler=topic_research_kb_candidates_handler,
        )
    )
    server.tool(
        name="monthly_topic_landscape_status",
        description="返回月度 topic landscape 历史状态。",
    )(
        _build_monthly_topic_landscape_status_tool(
            fact_db_path=fact_db_path,
            history_handler=monthly_topic_landscape_status_handler,
        )
    )
    server.tool(
        name="execute_actuation_adapter",
        description="在本地 allowlist 边界内执行一条 approval-gated actuation adapter PoC。",
    )(
        _build_execute_actuation_adapter_tool(
            runtime_config=effective_runtime_config,
            execution_handler=actuation_execution_handler,
        )
    )
    server.tool(
        name="preview_topic_research",
        description="受控预演一次 topic research。",
    )(
        _build_preview_topic_research_tool(
            runtime_config=effective_runtime_config,
            execution_handler=preview_topic_research_handler,
        )
    )
    server.tool(
        name="preview_topic_research_execution_request",
        description="从 topic research preview 生成 execute_topic_research 参数草案；不执行、不写 history。",
    )(
        _build_preview_topic_research_execution_request_tool(
            runtime_config=effective_runtime_config,
            preview_handler=preview_topic_research_execution_request_handler,
        )
    )
    server.tool(
        name="execute_topic_research",
        description="执行一次 topic research 并落库。",
    )(
        _build_execute_topic_research_tool(
            runtime_config=effective_runtime_config,
            principal_id=principal_id,
            cockpit_name=cockpit_name,
            execution_handler=execute_topic_research_handler,
        )
    )
    server.tool(
        name="preview_monthly_topic_landscape",
        description="受控预演一次 monthly topic landscape。",
    )(
        _build_preview_monthly_topic_landscape_tool(
            runtime_config=effective_runtime_config,
            execution_handler=preview_monthly_topic_landscape_handler,
        )
    )
    server.tool(
        name="execute_monthly_topic_landscape",
        description="执行一次 monthly topic landscape 并落库。",
    )(
        _build_execute_monthly_topic_landscape_tool(
            runtime_config=effective_runtime_config,
            principal_id=principal_id,
            cockpit_name=cockpit_name,
            execution_handler=execute_monthly_topic_landscape_handler,
        )
    )
    server.tool(
        name="publish_topic_research_report",
        description="把已落库的 topic research report 发送到 Telegram。",
    )(
        _build_publish_topic_research_report_tool(
            runtime_config=effective_runtime_config,
            principal_id=principal_id,
            cockpit_name=cockpit_name,
            execution_handler=publish_topic_research_report_handler,
        )
    )
    server.tool(
        name="request_parent_side_effect_approval",
        description="基于既有 parent run 构造 parent side effects 的审批 bundle。",
    )(
        _build_request_parent_side_effect_approval_tool(
            runtime_config=effective_runtime_config,
            principal_id=principal_id,
            capability_profile=capability_profile,
            cockpit_name=cockpit_name,
            session_id=session_id,
            approval_handler=request_parent_side_effect_approval_handler,
        )
    )
    server.tool(
        name="execute_approved_parent_side_effects",
        description="对既有 parent run 执行显式批准过的 bounded parent side effects。",
    )(
        _build_execute_approved_parent_side_effects_tool(
            runtime_config=effective_runtime_config,
            principal_id=principal_id,
            capability_profile=capability_profile,
            cockpit_name=cockpit_name,
            session_id=session_id,
            execution_handler=execute_approved_parent_side_effects_handler,
        )
    )
    server.tool(
        name="preview_parent_kb_reconcile",
        description="基于既有 parent run 构造 parent KB reconcile preview 与审批 bundle。",
    )(
        _build_preview_parent_kb_reconcile_tool(
            runtime_config=effective_runtime_config,
            principal_id=principal_id,
            capability_profile=capability_profile,
            cockpit_name=cockpit_name,
            session_id=session_id,
            preview_handler=preview_parent_kb_reconcile_handler,
        )
    )
    server.tool(
        name="execute_approved_parent_kb_reconcile",
        description="对既有 parent run 执行显式批准过的 KB reconcile。",
    )(
        _build_execute_approved_parent_kb_reconcile_tool(
            runtime_config=effective_runtime_config,
            principal_id=principal_id,
            capability_profile=capability_profile,
            cockpit_name=cockpit_name,
            session_id=session_id,
            execution_handler=execute_approved_parent_kb_reconcile_handler,
        )
    )
    server.tool(
        name="preview_taskforge_inbox_batch_apply",
        description="基于 TaskForge inbox batch preview 构造 approval bundle。",
    )(
        _build_preview_taskforge_inbox_batch_apply_tool(
            runtime_config=effective_runtime_config,
            principal_id=principal_id,
            capability_profile=capability_profile,
            cockpit_name=cockpit_name,
            session_id=session_id,
            preview_handler=preview_taskforge_inbox_batch_apply_handler,
        )
    )
    server.tool(
        name="execute_approved_taskforge_inbox_batch_apply",
        description="执行显式批准过的 TaskForge inbox batch apply。",
    )(
        _build_execute_approved_taskforge_inbox_batch_apply_tool(
            runtime_config=effective_runtime_config,
            principal_id=principal_id,
            capability_profile=capability_profile,
            cockpit_name=cockpit_name,
            session_id=session_id,
            execution_handler=execute_approved_taskforge_inbox_batch_apply_handler,
        )
    )
    server.tool(
        name="inspect_parent_approval_ledger",
        description="读取 bounded write approval ledger 审计记录。",
    )(
        _build_inspect_parent_approval_ledger_tool(
            runtime_config=effective_runtime_config,
            ledger_handler=inspect_parent_approval_ledger_handler,
        )
    )
    server.tool(
        name="inspect_parent_execution_receipts",
        description="读取 bounded write execution receipts 审计记录。",
    )(
        _build_inspect_parent_execution_receipts_tool(
            runtime_config=effective_runtime_config,
            receipts_handler=inspect_parent_execution_receipts_handler,
        )
    )
    server.tool(
        name="cancel_parent_write_request",
        description="取消尚未完成的 bounded write request，并显式回收 active lease。",
    )(
        _build_cancel_parent_write_request_tool(
            runtime_config=effective_runtime_config,
            principal_id=principal_id,
            capability_profile=capability_profile,
            cockpit_name=cockpit_name,
            session_id=session_id,
        )
    )
    server.tool(
        name="control_plane_batch_governance",
        description="按 lane 聚合 bounded write queue、即将过期 lease 与推荐焦点。",
    )(
        _build_control_plane_batch_governance_tool(
            runtime_config=effective_runtime_config,
            governance_handler=control_plane_batch_governance_handler,
        )
    )
    server.tool(
        name="control_plane_operator_actions",
        description="汇总当前 approval/lease/KB reconcile 队列与推荐动作。",
    )(
        _build_control_plane_operator_actions_tool(
            runtime_config=effective_runtime_config,
            actions_handler=control_plane_operator_actions_handler,
        )
    )
    server.tool(
        name="control_plane_guided_workflow",
        description="返回 bounded write operator 的 guided workflow。",
    )(
        _build_control_plane_guided_workflow_tool(
            runtime_config=effective_runtime_config,
            workflow_handler=control_plane_guided_workflow_handler,
        )
    )
    server.tool(
        name="control_plane_operator_gate",
        description="联动主线三层 frontdoor 健康信号与 control-plane smoke，返回 operator 级 gate 摘要。",
    )(
        _build_control_plane_operator_gate_tool(
            fact_db_path=fact_db_path,
            runtime_config=effective_runtime_config,
            principal_id=principal_id,
            capability_profile=capability_profile,
            cockpit_name=cockpit_name,
            session_id=session_id,
            gate_handler=control_plane_operator_gate_handler,
        )
    )
    server.tool(
        name="operator_kpi_cockpit",
        description="汇总 health / quality / cost / backlog / retry pressure 的统一 operator cockpit。",
    )(
        _build_operator_kpi_cockpit_tool(
            fact_db_path=fact_db_path,
            summary_handler=operator_kpi_summary_handler,
        )
    )
    server.tool(
        name="youtube_intake_review",
        description="返回 YouTube intake 最近运行与视频结果摘要。",
    )(
        _build_youtube_intake_review_tool(
            fact_db_path=fact_db_path,
            runtime_config=effective_runtime_config,
            review_handler=youtube_intake_review_handler,
        )
    )
    server.tool(
        name="youtube_receipts",
        description="返回 YouTube staging import receipts 摘要。",
    )(
        _build_youtube_receipts_tool(
            fact_db_path=fact_db_path,
            runtime_config=effective_runtime_config,
            receipts_handler=youtube_receipts_handler,
        )
    )
    server.tool(
        name="wealthpulse_review",
        description="返回 WealthPulse 近期组合与决策回顾摘要。",
    )(
        _build_wealthpulse_review_tool(
            fact_db_path=fact_db_path,
            review_handler=wealthpulse_review_handler,
        )
    )
    server.tool(
        name="private_knowledge_base_search",
        description="执行私有知识库的只读语义搜索。",
    )(
        _build_private_knowledge_base_search_tool(
            fact_db_path=fact_db_path,
            runtime_config=effective_runtime_config,
            kb_search_handler=private_knowledge_base_search_handler,
        )
    )
    server.tool(
        name="ckr_merge_health_check",
        description="运行 CKR 合并健康检查并返回 AI 辅助候选。",
    )(
        _build_ckr_merge_health_check_tool(
            runtime_config=effective_runtime_config,
            merge_health_handler=ckr_merge_health_check_handler,
        )
    )
    server.tool(
        name="preview_knowledge_governance_decisions",
        description="预演知识层治理决策，不写库。",
    )(
        _build_preview_knowledge_governance_decisions_tool(
            runtime_config=effective_runtime_config,
            preview_handler=preview_knowledge_governance_decisions_handler,
        )
    )
    server.tool(
        name="execute_approved_knowledge_governance_decisions",
        description="执行显式批准过的知识层治理决策，并生成 receipt。",
    )(
        _build_execute_approved_knowledge_governance_decisions_tool(
            runtime_config=effective_runtime_config,
            principal_id=principal_id,
            cockpit_name=cockpit_name,
            execution_handler=execute_approved_knowledge_governance_decisions_handler,
        )
    )
    server.tool(
        name="inspect_knowledge_governance_receipts",
        description="读取知识层治理 receipt 与逐项结果。",
    )(
        _build_inspect_knowledge_governance_receipts_tool(
            runtime_config=effective_runtime_config,
            receipts_handler=inspect_knowledge_governance_receipts_handler,
        )
    )
    server.tool(
        name="preview_knowledge_merge_actions",
        description="预演 CKR 合并操作，验证 source/target 合法性，不写库。",
    )(
        _build_preview_knowledge_merge_actions_tool(
            runtime_config=effective_runtime_config,
            preview_handler=preview_knowledge_merge_actions_handler,
        )
    )
    server.tool(
        name="execute_approved_knowledge_merge_actions",
        description="执行显式批准过的 CKR 合并操作，幂等，写入 receipt。",
    )(
        _build_execute_approved_knowledge_merge_actions_tool(
            runtime_config=effective_runtime_config,
            principal_id=principal_id,
            cockpit_name=cockpit_name,
            execution_handler=execute_approved_knowledge_merge_actions_handler,
        )
    )
    server.tool(
        name="inspect_knowledge_merge_action_receipts",
        description="读取 CKR 合并 receipt 与逐项结果。",
    )(
        _build_inspect_knowledge_merge_action_receipts_tool(
            runtime_config=effective_runtime_config,
            receipts_handler=inspect_knowledge_merge_action_receipts_handler,
        )
    )
    server.tool(
        name="list_control_plane_tools",
        description="返回控制平面工具目录与分类元数据。",
    )(
        _build_list_control_plane_tools_tool(
            capability_profile=capability_profile,
            cockpit_name=cockpit_name,
            principal_id=principal_id,
            session_id=session_id,
        )
    )
    server.tool(
        name="control_plane_about",
        description="返回控制平面的基础状态与配置摘要。",
    )(
        _build_control_plane_about_tool(
            fact_db_path=fact_db_path,
            artifact_root=artifact_root,
            capability_profile=capability_profile,
            cockpit_name=cockpit_name,
            principal_id=principal_id,
            session_id=session_id,
        )
    )
    server.tool(
        name="subsystem_inventory",
        description="返回 Agent 驾驶舱已注册 subsystem inventory 与入口发现状态。",
    )(
        _build_subsystem_inventory_tool(
            fact_db_path=fact_db_path,
            runtime_config=effective_runtime_config,
        )
    )
    server.tool(
        name="action_catalog",
        description="返回 Agent 驾驶舱 action catalog、profile 权限与 next safe actions。",
    )(
        _build_action_catalog_tool(
            fact_db_path=fact_db_path,
            runtime_config=effective_runtime_config,
            capability_profile=capability_profile,
            cockpit_name=cockpit_name,
            principal_id=principal_id,
            session_id=session_id,
        )
    )
    server.tool(
        name="session_start_bundle",
        description="返回 Agent 驾驶舱 session start bundle。",
    )(
        _build_session_start_bundle_tool(
            fact_db_path=fact_db_path,
            artifact_root=artifact_root,
            runtime_config=effective_runtime_config,
            principal_id=principal_id,
            capability_profile=capability_profile,
            cockpit_name=cockpit_name,
            session_id=session_id,
            bundle_handler=command_center_bundle_handler,
        )
    )
    server.tool(
        name="agent_cockpit_operator_brief",
        description="返回面向人类操作的 Agent 驾驶舱摘要材料包。",
    )(
        _build_agent_cockpit_operator_brief_tool(
            fact_db_path=fact_db_path,
            artifact_root=artifact_root,
            runtime_config=effective_runtime_config,
            principal_id=principal_id,
            capability_profile=capability_profile,
            cockpit_name=cockpit_name,
            session_id=session_id,
            bundle_handler=command_center_bundle_handler,
        )
    )
    server.tool(
        name="agent_cockpit_action_plan_preview",
        description="根据用户意图生成只读行动计划 preview，不执行写操作。",
    )(
        _build_agent_cockpit_action_plan_preview_tool(
            fact_db_path=fact_db_path,
            runtime_config=effective_runtime_config,
            principal_id=principal_id,
            capability_profile=capability_profile,
            cockpit_name=cockpit_name,
            session_id=session_id,
        )
    )
    server.tool(
        name="agent_cockpit_permission_explain",
        description="解释当前 profile/session 的能力、缺口和确认边界。",
    )(
        _build_agent_cockpit_permission_explain_tool(
            fact_db_path=fact_db_path,
            runtime_config=effective_runtime_config,
            principal_id=principal_id,
            capability_profile=capability_profile,
            cockpit_name=cockpit_name,
            session_id=session_id,
        )
    )
    server.tool(
        name="command_center_bundle",
        description="返回 Wave 4 Command Center 前台聚合面。",
    )(
        _build_command_center_bundle_tool(
            fact_db_path=fact_db_path,
            artifact_root=artifact_root,
            runtime_config=effective_runtime_config,
            principal_id=principal_id,
            capability_profile=capability_profile,
            cockpit_name=cockpit_name,
            session_id=session_id,
            bundle_handler=command_center_bundle_handler,
        )
    )
    server.tool(
        name="hotlist_status_bundle",
        description="返回热点层 freshness / 来源站点 / 最近样本摘要。",
    )(
        _build_hotlist_status_bundle_tool(
            fact_db_path=fact_db_path,
            runtime_config=effective_runtime_config,
            bundle_handler=hotlist_status_bundle_handler,
        )
    )
    server.tool(
        name="hotlist_radar_pack",
        description="返回 agent/skill 可消费的即时热点雷达；只读，不生成正文或沉淀判断。",
    )(
        _build_hotlist_radar_pack_tool(
            fact_db_path=fact_db_path,
            runtime_config=effective_runtime_config,
            bundle_handler=hotlist_radar_pack_handler,
        )
    )
    server.tool(
        name="content_headline_candidates",
        description="返回 示例账号头条候选，聚合热点、情报、知识、OpenChronicle 和内容历史。",
    )(
        _build_content_headline_candidates_tool(
            fact_db_path=fact_db_path,
            runtime_config=effective_runtime_config,
            candidates_handler=content_headline_candidates_handler,
        )
    )
    server.tool(
        name="content_headline_project_create",
        description="把确认后的头条候选固化为本地 Content Workspace 项目。",
    )(
        _build_content_headline_project_create_tool(
            fact_db_path=fact_db_path,
            runtime_config=effective_runtime_config,
            principal_id=principal_id,
            cockpit_name=cockpit_name,
            create_handler=content_headline_project_create_handler,
        )
    )
    server.tool(
        name="content_headline_draft_context",
        description="按 project_id 返回唯一写作上下文；不直接生成正文。",
    )(
        _build_content_headline_draft_context_tool(
            fact_db_path=fact_db_path,
            runtime_config=effective_runtime_config,
            context_handler=content_headline_draft_context_handler,
        )
    )
    server.tool(
        name="content_headline_draft_record",
        description="保存头条母稿版本、自审和 revision notes，并推进项目到 drafted。",
    )(
        _build_content_headline_draft_record_tool(
            fact_db_path=fact_db_path,
            runtime_config=effective_runtime_config,
            principal_id=principal_id,
            cockpit_name=cockpit_name,
            record_handler=content_headline_draft_record_handler,
        )
    )
    server.tool(
        name="preview_hotlist_intake",
        description="预演一组热点条目 intake，校验去重与可写入性，不写库。",
    )(
        _build_preview_hotlist_intake_tool(
            fact_db_path=fact_db_path,
            runtime_config=effective_runtime_config,
            preview_handler=preview_hotlist_intake_handler,
        )
    )
    server.tool(
        name="record_hotlist_candidate",
        description="将单条热点保存为 pending_review/quarantine 候选，只写 append-only receipt。",
    )(
        _build_record_hotlist_candidate_tool(
            fact_db_path=fact_db_path,
            runtime_config=effective_runtime_config,
            principal_id=principal_id,
            cockpit_name=cockpit_name,
            record_handler=record_hotlist_candidate_handler,
        )
    )
    server.tool(
        name="execute_approved_hotlist_intake",
        description="执行显式批准过的 hotlist intake，并记录 saved/duplicate/failed receipt。",
    )(
        _build_execute_approved_hotlist_intake_tool(
            fact_db_path=fact_db_path,
            runtime_config=effective_runtime_config,
            principal_id=principal_id,
            cockpit_name=cockpit_name,
            execution_handler=execute_approved_hotlist_intake_handler,
        )
    )
    server.tool(
        name="inspect_hotlist_intake_receipts",
        description="读取 hotlist intake receipt 与逐项结果。",
    )(
        _build_inspect_hotlist_intake_receipts_tool(
            fact_db_path=fact_db_path,
            runtime_config=effective_runtime_config,
            receipts_handler=inspect_hotlist_intake_receipts_handler,
        )
    )
    server.tool(
        name="world_intelligence_frontdoor_bundle",
        description="返回情报层 raw/events/stable/provisional/merged 与 merge 健康摘要。",
    )(
        _build_world_intelligence_frontdoor_bundle_tool(
            fact_db_path=fact_db_path,
            runtime_config=effective_runtime_config,
            bundle_handler=world_intelligence_frontdoor_bundle_handler,
        )
    )
    server.tool(
        name="world_intelligence_event_detail",
        description=(
            "按 event_id 返回情报事件详情；支持 fields 按需投影。常用 fields: title_cn, summary_cn, "
            "main_category, importance_judgement, frontdoor_state/read_state, governance_state, "
            "merged_into_event_id, event_version, duplicate_candidates, governance_suggestions, sources, "
            "recent_updates(timeline/updates)。未知 fields 会被忽略，只返回存在字段。"
        ),
    )(
        _build_world_intelligence_event_detail_tool(
            fact_db_path=fact_db_path,
            runtime_config=effective_runtime_config,
            detail_handler=world_intelligence_event_detail_handler,
        )
    )
    server.tool(
        name="world_intelligence_attention_pack",
        description="返回 agent/skill 可消费的情报注意力材料包，不生成简报正文。",
    )(
        _build_world_intelligence_attention_pack_tool(
            fact_db_path=fact_db_path,
            runtime_config=effective_runtime_config,
            pack_handler=world_intelligence_attention_pack_handler,
        )
    )
    server.tool(
        name="world_intelligence_event_decision_card",
        description="按 event_id 返回单事件决策卡，包含 why/trust/actions。",
    )(
        _build_world_intelligence_event_decision_card_tool(
            fact_db_path=fact_db_path,
            runtime_config=effective_runtime_config,
            card_handler=world_intelligence_event_decision_card_handler,
        )
    )
    server.tool(
        name="world_intelligence_attention_policy",
        description="返回 priority/watch/followup/weak signal 的预算与解释规则。",
    )(
        _build_world_intelligence_attention_policy_tool(
            runtime_config=effective_runtime_config,
        )
    )
    server.tool(
        name="list_intelligence_event_ids",
        description=(
            "批量操作前的情报事件 ID 筛选器；支持 before/after/timezone(默认 Asia/Shanghai)、"
            "state_filter=unread/read/all、category_filter、source_filter、importance_filter、"
            "attention_tier_filter、offset，limit 最大 500。"
        ),
    )(
        _build_list_intelligence_event_ids_tool(
            fact_db_path=fact_db_path,
            runtime_config=effective_runtime_config,
            list_handler=list_intelligence_event_ids_handler,
        )
    )
    server.tool(
        name="list_intelligence_event_titles",
        description="分页列出轻量情报事件标题，用于重复事件漏检巡查。",
    )(
        _build_list_intelligence_event_titles_tool(
            fact_db_path=fact_db_path,
            runtime_config=effective_runtime_config,
            list_handler=list_intelligence_event_titles_handler,
        )
    )
    server.tool(
        name="world_intelligence_unified_search",
        description="执行事件、知识对象与文档统一只读搜索。",
    )(
        _build_world_intelligence_unified_search_tool(
            fact_db_path=fact_db_path,
            runtime_config=effective_runtime_config,
            search_handler=world_intelligence_unified_search_handler,
        )
    )
    server.tool(
        name="world_intelligence_period_views_bundle",
        description="返回情报层日/周/月结构化只读 views，不生成 daily brief 正文。",
    )(
        _build_world_intelligence_period_views_bundle_tool(
            fact_db_path=fact_db_path,
            runtime_config=effective_runtime_config,
            views_handler=world_intelligence_period_views_bundle_handler,
        )
    )
    server.tool(
        name="preview_world_intelligence_feedback",
        description="预览轻反馈 receipt，不写库、不改排序。",
    )(
        _build_preview_world_intelligence_feedback_tool(
            fact_db_path=fact_db_path,
            runtime_config=effective_runtime_config,
            principal_id=principal_id,
            cockpit_name=cockpit_name,
            preview_handler=preview_world_intelligence_feedback_handler,
        )
    )
    server.tool(
        name="record_world_intelligence_feedback",
        description="记录 append-only 情报轻反馈 receipt，不触发知识层或创作系统。",
    )(
        _build_record_world_intelligence_feedback_tool(
            fact_db_path=fact_db_path,
            runtime_config=effective_runtime_config,
            principal_id=principal_id,
            cockpit_name=cockpit_name,
            record_handler=record_world_intelligence_feedback_handler,
        )
    )
    server.tool(
        name="world_intelligence_mark_read",
        description="标记单个情报事件已读，更新 frontdoor 读状态并记录 receipt。",
    )(
        _build_world_intelligence_mark_read_tool(
            fact_db_path=fact_db_path,
            runtime_config=effective_runtime_config,
            principal_id=principal_id,
            cockpit_name=cockpit_name,
            mark_read_handler=world_intelligence_mark_read_handler,
        )
    )
    server.tool(
        name="world_intelligence_batch_mark_read",
        description="批量标记最多 20 个情报事件已读，幂等记录 receipt；不做治理/merge/relink。",
    )(
        _build_world_intelligence_batch_mark_read_tool(
            fact_db_path=fact_db_path,
            runtime_config=effective_runtime_config,
            principal_id=principal_id,
            cockpit_name=cockpit_name,
            mark_read_handler=world_intelligence_batch_mark_read_handler,
        )
    )
    server.tool(
        name="inspect_world_intelligence_feedback_receipts",
        description="读取情报轻反馈 receipt。",
    )(
        _build_inspect_world_intelligence_feedback_receipts_tool(
            fact_db_path=fact_db_path,
            runtime_config=effective_runtime_config,
            receipts_handler=inspect_world_intelligence_feedback_receipts_handler,
        )
    )
    server.tool(
        name="world_intelligence_maintenance_candidates_bundle",
        description="返回情报层重复候选、低信号未读、持续关注与 worker backlog 维护候选。",
    )(
        _build_world_intelligence_maintenance_candidates_bundle_tool(
            fact_db_path=fact_db_path,
            runtime_config=effective_runtime_config,
            bundle_handler=world_intelligence_maintenance_candidates_bundle_handler,
        )
    )
    server.tool(
        name="knowledge_review_queue_list",
        description="返回可分页、可筛选的 knowledge review queue 全量列表，支持 by topic/object_type/governance_status 筛选。",
    )(
        _build_knowledge_review_queue_list_tool(
            fact_db_path=fact_db_path,
            runtime_config=effective_runtime_config,
            queue_handler=knowledge_review_queue_list_handler,
        )
    )
    server.tool(
        name="knowledge_material_pool_dead_letters",
        description="列出 knowledge inbox material pool 死信明细，支持按 lane 和 failure stage 筛选，默认查看 routine lane。",
    )(
        _build_knowledge_material_pool_dead_letters_tool(
            fact_db_path=fact_db_path,
            runtime_config=effective_runtime_config,
            dead_letters_handler=knowledge_material_pool_dead_letters_handler,
        )
    )
    server.tool(
        name="knowledge_frontdoor_bundle",
        description="返回知识层 pipeline / governance / search 状态摘要。",
    )(
        _build_knowledge_frontdoor_bundle_tool(
            fact_db_path=fact_db_path,
            runtime_config=effective_runtime_config,
            bundle_handler=knowledge_frontdoor_bundle_handler,
        )
    )
    server.tool(
        name="knowledge_views_bundle",
        description="列出 registered knowledge views，或按 view_id 读取单个知识产品/wiki view 摘要。",
    )(
        _build_knowledge_views_bundle_tool(
            fact_db_path=fact_db_path,
            runtime_config=effective_runtime_config,
            views_handler=knowledge_views_bundle_handler,
        )
    )
    server.tool(
        name="knowledge_maintenance_candidates_bundle",
        description="返回知识层候选 KO、治理建议、index/wiki/search 健康与 backlog 维护候选。",
    )(
        _build_knowledge_maintenance_candidates_bundle_tool(
            fact_db_path=fact_db_path,
            runtime_config=effective_runtime_config,
            bundle_handler=knowledge_maintenance_candidates_bundle_handler,
        )
    )
    server.tool(
        name="knowledge_context_pack",
        description="返回写作/研究/复盘 skill 可消费的 CKR 知识上下文材料包，不生成正文。",
    )(
        _build_knowledge_context_pack_tool(
            fact_db_path=fact_db_path,
            runtime_config=effective_runtime_config,
            pack_handler=knowledge_context_pack_handler,
        )
    )
    server.tool(
        name="knowledge_object_decision_card",
        description="按 knowledge_id 返回 CKR 对象可信度、可用性和下一步 preview 建议。",
    )(
        _build_knowledge_object_decision_card_tool(
            fact_db_path=fact_db_path,
            runtime_config=effective_runtime_config,
            card_handler=knowledge_object_decision_card_handler,
        )
    )
    server.tool(
        name="knowledge_learning_pack",
        description="按 topic 返回面向 Obsidian/人类学习的结构化学习材料包。",
    )(
        _build_knowledge_learning_pack_tool(
            fact_db_path=fact_db_path,
            runtime_config=effective_runtime_config,
            learning_handler=knowledge_learning_pack_handler,
        )
    )
    server.tool(
        name="knowledge_governance_attention_pack",
        description="返回知识层 read-only 治理注意力队列，不绕过 preview/execute/receipt。",
    )(
        _build_knowledge_governance_attention_pack_tool(
            fact_db_path=fact_db_path,
            runtime_config=effective_runtime_config,
            attention_handler=knowledge_governance_attention_pack_handler,
        )
    )
    server.tool(
        name="knowledge_retrieval_health",
        description="只读检索健康摘要：运行 FTS smoke test，返回 FTS/LIKE/vector 状态和诊断。",
    )(
        _build_knowledge_retrieval_health_tool(
            fact_db_path=fact_db_path,
            runtime_config=effective_runtime_config,
            health_handler=knowledge_retrieval_health_handler,
        )
    )
    server.tool(
        name="record_knowledge_feedback",
        description="记录 append-only CKR 反馈 receipt，不改排序、不自动治理。",
    )(
        _build_record_knowledge_feedback_tool(
            fact_db_path=fact_db_path,
            runtime_config=effective_runtime_config,
            principal_id=principal_id,
            cockpit_name=cockpit_name,
            record_handler=record_knowledge_feedback_handler,
        )
    )
    server.tool(
        name="inspect_knowledge_feedback_receipts",
        description="读取 CKR feedback 收据，支持按 request_id 或 knowledge_id 筛选。",
    )(
        _build_inspect_knowledge_feedback_receipts_tool(
            fact_db_path=fact_db_path,
            runtime_config=effective_runtime_config,
            inspect_handler=inspect_knowledge_feedback_receipts_handler,
        )
    )
    server.tool(
        name="list_knowledge_objects",
        description="轻量分页浏览知识对象，支持 topic/object_type/governance/authority 筛选，不返回 canonical_text/source_refs 等重字段。",
    )(
        _build_list_knowledge_objects_tool(
            fact_db_path=fact_db_path,
            runtime_config=effective_runtime_config,
            list_handler=list_knowledge_objects_handler,
        )
    )
    server.tool(
        name="preview_knowledge_dead_letter_actions",
        description="预演知识死信批量操作（retry/dismiss），不写库。",
    )(
        _build_preview_knowledge_dead_letter_actions_tool(
            fact_db_path=fact_db_path,
            runtime_config=effective_runtime_config,
            principal_id=principal_id,
            cockpit_name=cockpit_name,
            preview_handler=preview_knowledge_dead_letter_actions_handler,
        )
    )
    server.tool(
        name="execute_approved_knowledge_dead_letter_actions",
        description="执行知识死信批量操作并写入 receipt。",
    )(
        _build_execute_approved_knowledge_dead_letter_actions_tool(
            fact_db_path=fact_db_path,
            runtime_config=effective_runtime_config,
            principal_id=principal_id,
            cockpit_name=cockpit_name,
            execution_handler=execute_approved_knowledge_dead_letter_actions_handler,
        )
    )
    server.tool(
        name="inspect_knowledge_dead_letter_action_receipts",
        description="读取知识死信批量操作 receipt。",
    )(
        _build_inspect_knowledge_dead_letter_action_receipts_tool(
            fact_db_path=fact_db_path,
            runtime_config=effective_runtime_config,
            inspect_handler=inspect_knowledge_dead_letter_action_receipts_handler,
        )
    )
    server.tool(
        name="inspect_control_plane_recent_receipts",
        description="汇总查询所有 receipt lane 的最近 receipt 行，只读不写。",
    )(
        _build_inspect_control_plane_recent_receipts_tool(
            fact_db_path=fact_db_path,
            runtime_config=effective_runtime_config,
        )
    )
    server.tool(
        name="control_plane_receipt_lookup_by_request_id",
        description="按 request_id 跨 receipt lane 查询审计收据；只读不写。",
    )(
        _build_control_plane_receipt_lookup_by_request_id_tool(
            fact_db_path=fact_db_path,
            runtime_config=effective_runtime_config,
        )
    )
    server.tool(
        name="operator_today_bundle",
        description="返回 Hermes 日常第一屏聚合摘要；子系统异常时 partial degraded。",
    )(
        _build_operator_today_bundle_tool(
            fact_db_path=fact_db_path,
            runtime_config=effective_runtime_config,
            principal_id=principal_id,
            capability_profile=capability_profile,
            cockpit_name=cockpit_name,
            session_id=session_id,
        )
    )
    server.tool(
        name="profile_tool_coverage_diff",
        description="解释当前 profile 可见工具与后端全量工具的覆盖差异。",
    )(
        _build_profile_tool_coverage_diff_tool(
            runtime_config=effective_runtime_config,
            capability_profile=capability_profile,
        )
    )
    server.tool(
        name="control_plane_tool_health_matrix",
        description="查看工具合同健康、风险边界、最近 receipt 和建议测试类型。",
    )(
        _build_control_plane_tool_health_matrix_tool(
            fact_db_path=fact_db_path,
            runtime_config=effective_runtime_config,
            capability_profile=capability_profile,
        )
    )
    server.tool(
        name="mark_test_artifact",
        description="append-only 标记测试产物，不删除、不回滚、不修改业务对象。",
    )(
        _build_mark_test_artifact_tool(
            fact_db_path=fact_db_path,
            runtime_config=effective_runtime_config,
            principal_id=principal_id,
            cockpit_name=cockpit_name,
        )
    )
    server.tool(
        name="actuation_status_bundle",
        description="返回 Wave 6 actuation readiness / receipt / recovery 摘要。",
    )(
        _build_actuation_status_bundle_tool(
            fact_db_path=fact_db_path,
            runtime_config=effective_runtime_config,
            bundle_handler=actuation_status_bundle_handler,
        )
    )
    server.tool(
        name="survival_pack_status_bundle",
        description="返回 Wave 5A 生存包 / 异地逃生舱状态摘要。",
    )(
        _build_survival_pack_status_bundle_tool(
            fact_db_path=fact_db_path,
            runtime_config=effective_runtime_config,
            repo_root=str(Path.cwd()),
            bundle_handler=survival_pack_bundle_handler,
        )
    )
    server.tool(
        name="mail_triage_status_bundle",
        description="返回 Wave 5B 邮件分诊 preview 摘要。",
    )(
        _build_mail_triage_status_bundle_tool(
            fact_db_path=fact_db_path,
            runtime_config=effective_runtime_config,
            bundle_handler=mail_triage_bundle_handler,
        )
    )
    server.tool(
        name="calendar_time_status_bundle",
        description="返回 Wave 5C 日历 / free-busy / time-blocking 摘要。",
    )(
        _build_calendar_time_status_bundle_tool(
            fact_db_path=fact_db_path,
            runtime_config=effective_runtime_config,
            bundle_handler=calendar_time_bundle_handler,
        )
    )
    server.tool(
        name="lifelog_skill_status_bundle",
        description="返回 Wave 5D LifeLog skill / blocker 摘要。",
    )(
        _build_lifelog_skill_status_bundle_tool(
            fact_db_path=fact_db_path,
            runtime_config=effective_runtime_config,
            bundle_handler=lifelog_skill_bundle_handler,
        )
    )
    server.tool(
        name="lifelog_review_hub_bundle",
        description="返回 Wave 7 LifeLog review hub 只读聚合面。",
    )(
        _build_lifelog_review_hub_bundle_tool(
            fact_db_path=fact_db_path,
            runtime_config=effective_runtime_config,
            bundle_handler=lifelog_review_hub_bundle_handler,
        )
    )
    server.tool(
        name="netweave_operator_review_bundle",
        description="返回 Wave 7 NetWeave operator review / decision queue 聚合面。",
    )(
        _build_netweave_operator_review_bundle_tool(
            fact_db_path=fact_db_path,
            runtime_config=effective_runtime_config,
            bundle_handler=netweave_operator_review_bundle_handler,
        )
    )
    server.tool(
        name="world_intelligence_entity_search",
        description="按实体名称（人物/组织/地点）搜索关联的世界情报事件。支持中英文实体名归一化。",
    )(
        _build_world_intelligence_entity_search_tool(
            fact_db_path=fact_db_path,
            search_handler=world_intelligence_entity_search_handler,
        )
    )
    server.tool(
        name="preview_world_intelligence_governance_actions",
        description="预演 merge/relink/split/reclassify 情报治理动作，不写库。",
    )(
        _build_preview_world_intelligence_governance_actions_tool(
            fact_db_path=fact_db_path,
            runtime_config=effective_runtime_config,
            principal_id=principal_id,
            capability_profile=capability_profile,
            cockpit_name=cockpit_name,
            session_id=session_id,
            preview_handler=preview_world_intelligence_governance_actions_handler,
        )
    )
    server.tool(
        name="preview_world_intelligence_batch_actions",
        description=(
            "预演 L1 情报读状态批量动作，不写库。action_type 支持 mark_read、mark_read_by_event_ids、"
            "mark_unread_by_event_ids、cleanup_low_signal_unread、mark_read_except_followup；"
            "mark_read_by_event_ids 支持 event_ids 或 before/after/timezone/state_filter/category_filter/"
            "source_filter/importance_filter/attention_tier_filter/limit 筛选；detail_mode=compact/sample/full。"
        ),
    )(
        _build_preview_world_intelligence_batch_actions_tool(
            fact_db_path=fact_db_path,
            runtime_config=effective_runtime_config,
            principal_id=principal_id,
            capability_profile=capability_profile,
            cockpit_name=cockpit_name,
            session_id=session_id,
            preview_handler=preview_world_intelligence_batch_actions_handler,
        )
    )
    server.tool(
        name="execute_approved_world_intelligence_governance_actions",
        description="执行用户确认后的情报治理动作，并记录 receipt。",
    )(
        _build_execute_approved_world_intelligence_governance_actions_tool(
            fact_db_path=fact_db_path,
            runtime_config=effective_runtime_config,
            execution_handler=execute_approved_world_intelligence_governance_actions_handler,
        )
    )
    server.tool(
        name="inspect_world_intelligence_governance_action_receipts",
        description="读取情报治理动作 receipt 与逐项结果。",
    )(
        _build_inspect_world_intelligence_governance_action_receipts_tool(
            fact_db_path=fact_db_path,
            runtime_config=effective_runtime_config,
            receipts_handler=inspect_world_intelligence_governance_action_receipts_handler,
        )
    )
    server.tool(
        name="execute_approved_world_intelligence_batch_actions",
        description=(
            "执行显式确认后的 L1 情报读状态批量动作并生成 receipt；需要 request_id/reviewed_by/reason/actions "
            "和用户确认，不需要 L2 approval_verdict/execution_lease。治理动作会阻断并引导到 "
            "preview_world_intelligence_governance_actions + execute_approved_world_intelligence_governance_actions。"
        ),
    )(
        _build_execute_approved_world_intelligence_batch_actions_tool(
            fact_db_path=fact_db_path,
            runtime_config=effective_runtime_config,
            principal_id=principal_id,
            capability_profile=capability_profile,
            cockpit_name=cockpit_name,
            session_id=session_id,
            execution_handler=execute_approved_world_intelligence_batch_actions_handler,
        )
    )
    server.tool(
        name="inspect_world_intelligence_batch_action_receipts",
        description="读取情报层批量处置 receipt 与逐项结果。",
    )(
        _build_inspect_world_intelligence_batch_action_receipts_tool(
            fact_db_path=fact_db_path,
            runtime_config=effective_runtime_config,
            receipts_handler=inspect_world_intelligence_batch_action_receipts_handler,
        )
    )
    if str(capability_profile or "").strip():
        _prune_server_tools_for_capability_profile(
            server=server,
            capability_profile=capability_profile,
            cockpit_name=cockpit_name,
            principal_id=principal_id,
            session_id=session_id,
        )
    return server


def main() -> None:
    """从现有运行时配置启动控制平面，支持 stdio 或 SSE transport。"""
    parser = argparse.ArgumentParser(description="solo-agent control-plane server")
    parser.add_argument(
        "--transport",
        choices=["stdio", "sse"],
        default="stdio",
        help="MCP transport type (default: stdio)",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=8765,
        help="Port for SSE transport (default: 8765)",
    )
    parser.add_argument(
        "--host",
        default="0.0.0.0",
        help="Host for SSE transport (default: 0.0.0.0)",
    )
    add_session_scope_arguments(parser)
    args = parser.parse_args(sys.argv[1:])
    if args.transport == "sse":
        session_scope = resolve_session_scope_args(
            args,
            default_principal_id=SSE_DEFAULT_PRINCIPAL_ID,
            default_capability_profile=SSE_DEFAULT_CAPABILITY_PROFILE,
            default_cockpit_name=SSE_DEFAULT_COCKPIT_NAME,
            default_session_id=SSE_DEFAULT_SESSION_ID,
        )
    else:
        session_scope = resolve_session_scope_args(args)
    create_kwargs = {}
    if any(str(value or "").strip() for value in session_scope.values()):
        create_kwargs.update(session_scope)
    if args.transport == "sse":
        create_kwargs.update(
            {
                "server_host": args.host,
                "server_port": args.port,
            }
        )
    config = load_runtime_config()
    fact_db_path = str(config["state"].get("fact_db", "") or "").strip()
    if not fact_db_path:
        raise RuntimeError("state.fact_db 未配置，无法启动控制平面")
    init_trace_db(fact_db_path)
    server = create_control_plane_server(
        fact_db_path=fact_db_path,
        runtime_config=config,
        **create_kwargs,
    )
    try:
        if args.transport == "sse":
            server.run(transport="sse")
        else:
            server.run()
    except KeyboardInterrupt:
        return


def _build_recent_traces_tool(*, fact_db_path: str, trace_lister=None):
    """构造 recent_traces MCP 工具函数。"""

    def tool(limit: int = 10) -> dict:
        """读取最近 traces。"""
        return recent_traces(
            fact_db_path,
            limit=limit,
            trace_lister=trace_lister,
        )

    return tool


def _prune_server_tools_for_capability_profile(
    *,
    server,
    capability_profile: str,
    cockpit_name: str,
    principal_id: str,
    session_id: str,
) -> None:
    """按 scoped catalog 裁剪 server 真实可见工具，形成硬边界。"""
    catalog = build_tool_catalog(
        capability_profile=capability_profile,
        cockpit_name=cockpit_name,
        principal_id=principal_id,
        session_id=session_id,
    )
    allowed_tool_names = {
        str(item.get("name", "") or "")
        for item in list(catalog.get("tools", []) or [])
        if str(item.get("name", "") or "")
    }
    if not allowed_tool_names:
        return
    for tool_mapping_attr in ("tools", "_tools"):
        tool_mapping = getattr(server, tool_mapping_attr, None)
        if not isinstance(tool_mapping, dict):
            continue
        for tool_name in list(tool_mapping):
            if tool_name not in allowed_tool_names:
                del tool_mapping[tool_name]
    tool_manager = getattr(server, "_tool_manager", None)
    tool_mapping = getattr(tool_manager, "_tools", None)
    if isinstance(tool_mapping, dict):
        for tool_name in list(tool_mapping):
            if tool_name not in allowed_tool_names:
                del tool_mapping[tool_name]


def _build_snapshot_backlog_tool(*, fact_db_path: str, backlog_handler=None):
    """构造 snapshot_backlog MCP 工具函数。"""

    def tool(since_hours: int = 48, limit: int = 10) -> dict:
        payload = snapshot_backlog_articles(fact_db_path, since_hours=since_hours, limit=limit, backlog_handler=backlog_handler)
        payload.setdefault("mode", "backlog_window")
        return _attach_helper_contract_metadata(
            payload,
            tool_name="snapshot_backlog",
            contract_name=SNAPSHOT_BACKLOG_CONTRACT_NAME,
            fact_db_path=fact_db_path,
        )

    return tool


def _build_incomplete_trace_audit_tool(*, fact_db_path: str, audit_handler=None):
    """构造 incomplete trace audit MCP 工具函数。"""

    def tool(run_id: str = "", limit: int = 10) -> dict:
        payload = incomplete_trace_runs(
            fact_db_path,
            run_id=str(run_id or "").strip() or None,
            limit=limit,
            audit_handler=audit_handler,
        )
        return _attach_helper_contract_metadata(
            payload,
            tool_name="incomplete_trace_audit",
            contract_name=INCOMPLETE_TRACE_AUDIT_CONTRACT_NAME,
            fact_db_path=fact_db_path,
        )

    return tool


def _build_incomplete_trace_summary_tool(*, fact_db_path: str, audit_handler=None):
    """构造 incomplete trace summary MCP 工具函数。"""

    def tool(limit: int = 10) -> dict:
        return _attach_helper_contract_metadata(
            incomplete_trace_summary(fact_db_path, limit=limit, audit_handler=audit_handler),
            tool_name="incomplete_trace_summary",
            contract_name=INCOMPLETE_TRACE_AUDIT_CONTRACT_NAME,
            fact_db_path=fact_db_path,
        )

    return tool


def _build_taskforge_dashboard_tool(*, fact_db_path: str, dashboard_handler=None):
    """构造 taskforge dashboard MCP 工具函数。"""

    def tool(limit: int = 5, since_days: int = 7) -> dict:
        return _attach_helper_contract_metadata(
            taskforge_dashboard_data(fact_db_path, limit=limit, since_days=since_days, dashboard_handler=dashboard_handler),
            tool_name="taskforge_dashboard",
            contract_name=TASKFORGE_DASHBOARD_CONTRACT_NAME,
            fact_db_path=fact_db_path,
        )

    return tool


def _build_taskforge_daily_review_tool(*, fact_db_path: str, review_handler=None):
    """构造 taskforge daily review MCP 工具函数。"""

    def tool(limit: int = 5, include_done: bool = False, due_soon_days: int = 3) -> dict:
        return _attach_helper_contract_metadata(
            taskforge_daily_review_data(
                fact_db_path,
                limit=limit,
                include_done=include_done,
                due_soon_days=due_soon_days,
                review_handler=review_handler,
            ),
            tool_name="taskforge_daily_review",
            contract_name=TASKFORGE_DAILY_REVIEW_CONTRACT_NAME,
            fact_db_path=fact_db_path,
        )

    return tool


def _build_taskforge_project_controls_tool(*, fact_db_path: str, controls_handler=None):
    """构造 taskforge project controls MCP 工具函数。"""

    def tool(limit: int = 5) -> dict:
        return _attach_helper_contract_metadata(
            taskforge_project_controls_data(fact_db_path, limit=limit, controls_handler=controls_handler),
            tool_name="taskforge_project_controls",
            contract_name=TASKFORGE_PROJECT_CONTROLS_CONTRACT_NAME,
            fact_db_path=fact_db_path,
        )

    return tool


def _build_taskforge_control_history_tool(*, fact_db_path: str, history_handler=None):
    """构造 taskforge control history MCP 工具函数。"""

    def tool(scope: str = "all", limit: int = 20) -> dict:
        return _attach_helper_contract_metadata(
            taskforge_control_history_data(fact_db_path, scope=scope, limit=limit, history_handler=history_handler),
            tool_name="taskforge_control_history",
            contract_name=TASKFORGE_CONTROL_HISTORY_CONTRACT_NAME,
            fact_db_path=fact_db_path,
        )

    return tool


def _build_taskforge_governance_snapshot_tool(*, fact_db_path: str, governance_handler=None):
    """构造 taskforge governance snapshot MCP 工具函数。"""

    def tool(since_days: int = 7, project_limit: int = 5) -> dict:
        return _attach_helper_contract_metadata(
            taskforge_governance_snapshot_data(
                fact_db_path,
                since_days=since_days,
                project_limit=project_limit,
                governance_handler=governance_handler,
            ),
            tool_name="taskforge_governance_snapshot",
            contract_name=TASKFORGE_GOVERNANCE_SNAPSHOT_CONTRACT_NAME,
            fact_db_path=fact_db_path,
        )

    return tool


def _build_taskforge_autopilot_history_tool(*, fact_db_path: str, history_handler=None):
    """构造 taskforge autopilot history MCP 工具函数。"""

    def tool(scope: str = "all", limit: int = 20) -> dict:
        return _attach_helper_contract_metadata(
            taskforge_autopilot_history_data(fact_db_path, scope=scope, limit=limit, history_handler=history_handler),
            tool_name="taskforge_autopilot_history",
            contract_name=TASKFORGE_AUTOPILOT_HISTORY_CONTRACT_NAME,
            fact_db_path=fact_db_path,
        )

    return tool


def _build_taskforge_project_review_tool(*, fact_db_path: str, review_handler=None):
    """构造 taskforge project review MCP 工具函数。"""

    def tool(project_id: str = "", limit: int = 5) -> dict:
        """读取单个 TaskForge 项目的控制视图与诊断摘要。"""
        return _run_required_input_tool(
            project_id,
            input_name="project_id",
            tool_name="taskforge_project_review",
            contract_name=TASKFORGE_PROJECT_REVIEW_CONTRACT_NAME,
            fact_db_path=fact_db_path,
            payload_builder=lambda normalized_project_id: taskforge_project_review_data(
                fact_db_path,
                project_id=normalized_project_id,
                limit=limit,
                review_handler=review_handler,
            ),
        )

    return tool


def _build_taskforge_today_plan_tool(*, fact_db_path: str, plan_handler=None):
    """构造 taskforge today plan MCP 工具函数。"""

    def tool(
        limit: int = 5,
        max_commitments: int = 5,
        max_in_progress: int = 2,
        max_new_starts: int = 2,
    ) -> dict:
        return _attach_helper_contract_metadata(
            taskforge_today_plan_data(
                fact_db_path,
                limit=limit,
                max_commitments=max_commitments,
                max_in_progress=max_in_progress,
                max_new_starts=max_new_starts,
                plan_handler=plan_handler,
            ),
            tool_name="taskforge_today_plan",
            contract_name=TASKFORGE_TODAY_PLAN_CONTRACT_NAME,
            fact_db_path=fact_db_path,
        )

    return tool


def _build_taskforge_reminders_tool(*, fact_db_path: str, reminders_handler=None):
    """构造 taskforge reminders MCP 工具函数。"""

    def tool(due_soon_days: int = 3, stale_days: int = 5, limit: int = 10) -> dict:
        """读取 TaskForge reminders 与 escalation 摘要。"""
        payload = taskforge_reminders_data(
            fact_db_path,
            due_soon_days=due_soon_days,
            stale_days=stale_days,
            limit=limit,
            reminders_handler=reminders_handler,
        )
        return _attach_helper_contract_metadata(
            payload,
            tool_name="taskforge_reminders",
            contract_name=TASKFORGE_REMINDERS_CONTRACT_NAME,
            fact_db_path=fact_db_path,
        )

    return tool


def _build_taskforge_control_actions_tool(*, fact_db_path: str, actions_handler=None):
    """构造 taskforge control actions MCP 工具函数。"""

    def tool(limit: int = 5, since_days: int = 7) -> dict:
        """读取 TaskForge 控制面 action board。"""
        payload = taskforge_control_actions_data(
            fact_db_path,
            limit=limit,
            since_days=since_days,
            actions_handler=actions_handler,
        )
        return _attach_helper_contract_metadata(
            payload,
            tool_name="taskforge_control_actions",
            contract_name=TASKFORGE_CONTROL_ACTIONS_CONTRACT_NAME,
            fact_db_path=fact_db_path,
        )

    return tool


def _build_taskforge_control_remediation_tool(*, fact_db_path: str, remediation_handler=None):
    """构造 taskforge control remediation MCP 工具函数。"""

    def tool(limit: int = 5, since_days: int = 7) -> dict:
        """读取 TaskForge remediation hooks。"""
        payload = taskforge_control_remediation_data(
            fact_db_path,
            limit=limit,
            since_days=since_days,
            remediation_handler=remediation_handler,
        )
        return _attach_helper_contract_metadata(
            payload,
            tool_name="taskforge_control_remediation",
            contract_name=TASKFORGE_CONTROL_REMEDIATION_CONTRACT_NAME,
            fact_db_path=fact_db_path,
        )

    return tool


def _build_taskforge_project_feedback_preview_tool(*, fact_db_path: str, feedback_handler=None):
    """构造 taskforge project feedback preview MCP 工具函数。"""

    def tool(since_days: int = 7, limit: int = 5) -> dict:
        """读取 TaskForge project feedback preview。"""
        payload = taskforge_project_feedback_preview_data(
            fact_db_path,
            since_days=since_days,
            limit=limit,
            feedback_handler=feedback_handler,
        )
        return _attach_helper_contract_metadata(
            payload,
            tool_name="taskforge_project_feedback_preview",
            contract_name=TASKFORGE_PROJECT_FEEDBACK_PREVIEW_CONTRACT_NAME,
            fact_db_path=fact_db_path,
        )

    return tool


def _build_taskforge_inbox_batch_preview_tool(*, fact_db_path: str, batch_handler=None):
    """构造 taskforge inbox batch preview MCP 工具函数。"""

    def tool(limit: int = 10, accept_threshold: int = 85) -> dict:
        """读取 TaskForge inbox batch preview。"""
        payload = taskforge_inbox_batch_preview_data(
            fact_db_path,
            limit=limit,
            accept_threshold=accept_threshold,
            batch_handler=batch_handler,
        )
        return _attach_helper_contract_metadata(
            payload,
            tool_name="taskforge_inbox_batch_preview",
            contract_name=TASKFORGE_INBOX_BATCH_PREVIEW_CONTRACT_NAME,
            fact_db_path=fact_db_path,
        )

    return tool


def _build_taskforge_inbox_tool(*, fact_db_path: str, inbox_handler=None):
    """构造 taskforge inbox MCP 工具函数。"""

    def tool(limit: int = 10) -> dict:
        """读取 TaskForge inbox。"""
        payload = taskforge_inbox_data(
            fact_db_path,
            limit=limit,
            inbox_handler=inbox_handler,
        )
        return _attach_helper_contract_metadata(
            payload,
            tool_name="taskforge_inbox",
            contract_name=TASKFORGE_INBOX_CONTRACT_NAME,
            fact_db_path=fact_db_path,
        )

    return tool


def _build_taskforge_task_memory_tool(*, fact_db_path: str, memory_handler=None):
    """构造 taskforge task memory MCP 工具函数。"""

    def tool(task_id: str = "", limit: int = 10) -> dict:
        """读取单个 TaskForge task memory。"""
        return _run_required_input_tool(
            task_id,
            input_name="task_id",
            tool_name="taskforge_task_memory",
            contract_name=TASKFORGE_TASK_MEMORY_CONTRACT_NAME,
            fact_db_path=fact_db_path,
            payload_builder=lambda normalized_task_id: taskforge_task_memory_data(
                fact_db_path,
                task_id=normalized_task_id,
                limit=limit,
                memory_handler=memory_handler,
            ),
        )

    return tool


def _build_taskforge_task_execution_brief_tool(*, fact_db_path: str, brief_handler=None):
    """构造 taskforge task execution brief MCP 工具函数。"""

    def tool(task_id: str = "", event_limit: int = 8, child_limit: int = 8) -> dict:
        """读取单个 TaskForge 任务的执行简报。"""
        return _run_required_input_tool(
            task_id,
            input_name="task_id",
            tool_name="taskforge_task_execution_brief",
            contract_name=TASKFORGE_TASK_EXECUTION_BRIEF_CONTRACT_NAME,
            fact_db_path=fact_db_path,
            payload_builder=lambda normalized_task_id: taskforge_task_execution_brief_data(
                fact_db_path,
                task_id=normalized_task_id,
                event_limit=event_limit,
                child_limit=child_limit,
                brief_handler=brief_handler,
            ),
        )

    return tool


def _build_topic_research_history_tool(*, fact_db_path: str, history_handler=None):
    """构造 topic research history MCP 工具函数。"""

    def tool(limit: int = 10, run_type: str = "", locale: str = "") -> dict:
        return _attach_helper_contract_metadata(
            topic_research_history_data(
                fact_db_path,
                limit=limit,
                run_type=run_type,
                locale=locale,
                history_handler=history_handler,
            ),
            tool_name="topic_research_history",
            contract_name=TOPIC_RESEARCH_HISTORY_CONTRACT_NAME,
            fact_db_path=fact_db_path,
        )

    return tool


def _build_topic_research_closeout_bundle_tool(*, fact_db_path: str, closeout_handler=None):
    """构造 topic research closeout bundle MCP 工具函数。"""

    def tool(
        run_id: str = "",
        watchlist_set: str = "default",
        min_task_score: int = 80,
        preview_limit: int = 5,
        history_limit: int = 5,
    ) -> dict:
        return _attach_helper_contract_metadata(
            topic_research_closeout_bundle_data(
                fact_db_path,
                run_id=run_id,
                watchlist_set=watchlist_set,
                min_task_score=min_task_score,
                preview_limit=preview_limit,
                history_limit=history_limit,
                closeout_handler=closeout_handler,
            ),
            tool_name="topic_research_closeout_bundle",
            contract_name=TOPIC_RESEARCH_CLOSEOUT_BUNDLE_CONTRACT_NAME,
            fact_db_path=fact_db_path,
        )

    return tool


def _build_topic_research_run_detail_tool(*, fact_db_path: str, detail_handler=None):
    """构造 topic research run detail MCP 工具函数。"""

    def tool(run_id: str = "") -> dict:
        return _run_required_input_tool(
            run_id,
            input_name="run_id",
            tool_name="topic_research_run_detail",
            contract_name=TOPIC_RESEARCH_RUN_DETAIL_CONTRACT_NAME,
            fact_db_path=fact_db_path,
            payload_builder=lambda normalized_run_id: topic_research_run_detail_data(
                fact_db_path,
                run_id=normalized_run_id,
                detail_handler=detail_handler,
            ),
        )

    return tool


def _build_topic_research_findings_tool(*, fact_db_path: str, findings_handler=None):
    """构造 topic research findings MCP 工具函数。"""

    def tool(run_id: str = "", topic: str = "", locale: str = "", limit: int = 20) -> dict:
        return _attach_helper_contract_metadata(
            topic_research_findings_data(
                fact_db_path,
                run_id=run_id,
                topic=topic,
                locale=locale,
                limit=limit,
                findings_handler=findings_handler,
            ),
            tool_name="topic_research_findings",
            contract_name=TOPIC_RESEARCH_FINDINGS_CONTRACT_NAME,
            fact_db_path=fact_db_path,
        )

    return tool


def _build_topic_watchlist_registry_tool(*, fact_db_path: str, watchlist_handler=None):
    """构造 topic watchlist registry MCP 工具函数。"""

    def tool(watchlist_set: str = "default", enabled_only: bool = True, limit: int = 20) -> dict:
        return _attach_helper_contract_metadata(
            topic_watchlist_registry_data(
                fact_db_path,
                watchlist_set=watchlist_set,
                enabled_only=enabled_only,
                limit=limit,
                watchlist_handler=watchlist_handler,
            ),
            tool_name="topic_watchlist_registry",
            contract_name=TOPIC_WATCHLIST_REGISTRY_CONTRACT_NAME,
            fact_db_path=fact_db_path,
        )

    return tool


def _build_upsert_topic_watchlist_tool(
    *,
    runtime_config: dict,
    principal_id: str,
    cockpit_name: str,
    execution_handler=None,
):
    """构造 topic watchlist upsert MCP 工具函数。"""

    def tool(
        topic: str = "",
        watchlist_set: str = "default",
        locales: list[str] | None = None,
        notes: str = "",
        enabled: bool = True,
        reason: str = "",
        request_id: str = "",
    ) -> dict:
        return upsert_topic_watchlist_data(
            runtime_config=runtime_config,
            topic=topic,
            watchlist_set=watchlist_set,
            locales=locales,
            notes=notes,
            enabled=enabled,
            reason=reason,
            request_id=request_id,
            principal_id=principal_id,
            cockpit_name=cockpit_name,
            execution_handler=execution_handler,
        )

    return tool


def _build_topic_research_kb_candidates_tool(*, fact_db_path: str, candidates_handler=None):
    """构造 topic research KB candidates MCP 工具函数。"""

    def tool(run_id: str = "", status: str = "", limit: int = 20) -> dict:
        return _attach_helper_contract_metadata(
            topic_research_kb_candidates_data(
                fact_db_path,
                run_id=run_id,
                status=status,
                limit=limit,
                candidates_handler=candidates_handler,
            ),
            tool_name="topic_research_kb_candidates",
            contract_name=TOPIC_RESEARCH_KB_CANDIDATES_CONTRACT_NAME,
            fact_db_path=fact_db_path,
        )

    return tool


def _build_monthly_topic_landscape_status_tool(*, fact_db_path: str, history_handler=None):
    """构造 monthly topic landscape status MCP 工具函数。"""

    def tool(limit: int = 10) -> dict:
        return _attach_helper_contract_metadata(
            monthly_topic_landscape_status_data(
                fact_db_path,
                limit=limit,
                history_handler=history_handler,
            ),
            tool_name="monthly_topic_landscape_status",
            contract_name=MONTHLY_TOPIC_LANDSCAPE_STATUS_CONTRACT_NAME,
            fact_db_path=fact_db_path,
        )

    return tool

def _build_execute_actuation_adapter_tool(*, runtime_config: dict, execution_handler=None):
    """构造 actuation adapter execution MCP 工具函数。"""

    def tool(
        adapter_name: str = "",
        operation: str = "",
        approval_token: dict | None = None,
    ) -> dict:
        return execute_actuation_adapter_data(
            runtime_config=runtime_config,
            adapter_name=adapter_name,
            operation=operation,
            approval_token=dict(approval_token or {}),
            execution_handler=execution_handler,
        )

    return tool


def _build_preview_topic_research_tool(*, runtime_config: dict, execution_handler=None):
    """构造 topic research preview MCP 工具函数。"""

    def tool(
        topic: str = "",
        locale: str = "dual",
        window_days: int = 30,
        depth: str = "standard",
        delivery_mode: str = "kb_only",
    ) -> dict:
        return preview_topic_research_data(
            runtime_config=runtime_config,
            topic=topic,
            locale=locale,
            window_days=window_days,
            depth=depth,
            delivery_mode=delivery_mode,
            preview_handler=execution_handler,
        )

    return tool


def _build_preview_topic_research_execution_request_tool(*, runtime_config: dict, preview_handler=None):
    """构造 topic research execution request preview MCP 工具函数。"""

    def tool(
        topic: str = "",
        preview_payload: dict | None = None,
        watchlist_set: str = "default",
        locale: str = "dual",
        window_days: int = 30,
        depth: str = "standard",
        delivery_mode: str = "kb_only",
    ) -> dict:
        handler = preview_handler or preview_topic_research_execution_request_data
        return handler(
            runtime_config=runtime_config,
            topic=topic,
            preview_payload=preview_payload or {},
            watchlist_set=watchlist_set,
            locale=locale,
            window_days=window_days,
            depth=depth,
            delivery_mode=delivery_mode,
        )

    return tool


def _build_execute_topic_research_tool(
    *,
    runtime_config: dict,
    principal_id: str,
    cockpit_name: str,
    execution_handler=None,
):
    """构造 topic research execute MCP 工具函数。"""

    def tool(
        topic: str = "",
        locale: str = "dual",
        window_days: int = 30,
        depth: str = "standard",
        delivery_mode: str = "kb_only",
        reason: str = "",
        request_id: str = "",
    ) -> dict:
        return execute_topic_research_data(
            runtime_config=runtime_config,
            topic=topic,
            locale=locale,
            window_days=window_days,
            depth=depth,
            delivery_mode=delivery_mode,
            reason=reason,
            request_id=request_id,
            principal_id=principal_id,
            cockpit_name=cockpit_name,
            execution_handler=execution_handler,
        )

    return tool


def _build_preview_monthly_topic_landscape_tool(*, runtime_config: dict, execution_handler=None):
    """构造 monthly topic landscape preview MCP 工具函数。"""

    def tool(
        watchlist_set: str = "default",
        locale: str = "dual",
        window_days: int = 30,
        depth: str = "standard",
    ) -> dict:
        return preview_monthly_topic_landscape_data(
            runtime_config=runtime_config,
            watchlist_set=watchlist_set,
            locale=locale,
            window_days=window_days,
            depth=depth,
            preview_handler=execution_handler,
        )

    return tool


def _build_execute_monthly_topic_landscape_tool(
    *,
    runtime_config: dict,
    principal_id: str,
    cockpit_name: str,
    execution_handler=None,
):
    """构造 monthly topic landscape execute MCP 工具函数。"""

    def tool(
        watchlist_set: str = "default",
        locale: str = "dual",
        window_days: int = 30,
        depth: str = "standard",
        reason: str = "",
        request_id: str = "",
    ) -> dict:
        return execute_monthly_topic_landscape_data(
            runtime_config=runtime_config,
            watchlist_set=watchlist_set,
            locale=locale,
            window_days=window_days,
            depth=depth,
            reason=reason,
            request_id=request_id,
            principal_id=principal_id,
            cockpit_name=cockpit_name,
            execution_handler=execution_handler,
        )

    return tool


def _build_publish_topic_research_report_tool(
    *,
    runtime_config: dict,
    principal_id: str,
    cockpit_name: str,
    execution_handler=None,
):
    """构造 topic research report publish MCP 工具函数。"""

    def tool(run_id: str = "", request_id: str = "", reason: str = "", reviewed_by: str = "") -> dict:
        return publish_topic_research_report_data(
            runtime_config=runtime_config,
            run_id=run_id,
            request_id=request_id,
            reason=reason,
            reviewed_by=reviewed_by,
            principal_id=principal_id,
            cockpit_name=cockpit_name,
            publish_handler=execution_handler,
        )

    return tool


def _build_request_parent_side_effect_approval_tool(
    *,
    runtime_config: dict,
    principal_id: str,
    capability_profile: str,
    cockpit_name: str,
    session_id: str,
    approval_handler=None,
):
    """构造 parent side-effect approval bundle MCP 工具函数。"""

    def tool(parent_run_id: str = "", requested_side_effects: list[str] | str | None = None) -> dict:
        """为既有 parent run 生成 approval request/verdict/lease bundle。"""
        return request_parent_side_effect_approval_data(
            runtime_config=runtime_config,
            parent_run_id=parent_run_id,
            requested_side_effects=requested_side_effects or [],
            principal_id=principal_id,
            capability_profile=capability_profile,
            cockpit_name=cockpit_name,
            session_id=session_id,
            approval_handler=approval_handler,
        )

    return tool


def _build_execute_approved_parent_side_effects_tool(
    *,
    runtime_config: dict,
    principal_id: str,
    capability_profile: str,
    cockpit_name: str,
    session_id: str,
    execution_handler=None,
):
    """构造 approval-gated parent side-effect 执行 MCP 工具函数。"""

    def tool(
        parent_run_id: str = "",
        approval_verdict: dict | None = None,
        execution_lease: dict | None = None,
    ) -> dict:
        """执行显式批准过的 bounded parent side effects。"""
        return execute_approved_parent_side_effects_data(
            runtime_config=runtime_config,
            parent_run_id=parent_run_id,
            approval_verdict=approval_verdict,
            execution_lease=execution_lease,
            principal_id=principal_id,
            capability_profile=capability_profile,
            cockpit_name=cockpit_name,
            session_id=session_id,
            execution_handler=execution_handler,
        )

    return tool


def _build_preview_parent_kb_reconcile_tool(
    *,
    runtime_config: dict,
    principal_id: str,
    capability_profile: str,
    cockpit_name: str,
    session_id: str,
    preview_handler=None,
):
    """构造 parent KB reconcile preview MCP 工具函数。"""

    def tool(parent_run_id: str = "") -> dict:
        """为既有 parent run 生成 KB reconcile preview 与 approval bundle。"""
        return preview_parent_kb_reconcile_data(
            runtime_config=runtime_config,
            parent_run_id=parent_run_id,
            principal_id=principal_id,
            capability_profile=capability_profile,
            cockpit_name=cockpit_name,
            session_id=session_id,
            preview_handler=preview_handler,
        )

    return tool


def _build_execute_approved_parent_kb_reconcile_tool(
    *,
    runtime_config: dict,
    principal_id: str,
    capability_profile: str,
    cockpit_name: str,
    session_id: str,
    execution_handler=None,
):
    """构造 approval-gated parent KB reconcile 执行 MCP 工具函数。"""

    def tool(
        parent_run_id: str = "",
        approval_verdict: dict | None = None,
        execution_lease: dict | None = None,
    ) -> dict:
        """执行显式批准过的 parent KB reconcile。"""
        return execute_approved_parent_kb_reconcile_data(
            runtime_config=runtime_config,
            parent_run_id=parent_run_id,
            approval_verdict=approval_verdict,
            execution_lease=execution_lease,
            principal_id=principal_id,
            capability_profile=capability_profile,
            cockpit_name=cockpit_name,
            session_id=session_id,
            execution_handler=execution_handler,
        )

    return tool


def _build_preview_taskforge_inbox_batch_apply_tool(
    *,
    runtime_config: dict,
    principal_id: str,
    capability_profile: str,
    cockpit_name: str,
    session_id: str,
    preview_handler=None,
):
    """构造 TaskForge inbox batch apply approval bundle MCP 工具函数。"""

    def tool(limit: int = 20, accept_threshold: int = 85) -> dict:
        """生成 TaskForge inbox batch apply 的 preview 与 approval bundle。"""
        return preview_taskforge_inbox_batch_apply_data(
            runtime_config=runtime_config,
            limit=limit,
            accept_threshold=accept_threshold,
            principal_id=principal_id,
            capability_profile=capability_profile,
            cockpit_name=cockpit_name,
            session_id=session_id,
            preview_handler=preview_handler,
        )

    return tool


def _build_execute_approved_taskforge_inbox_batch_apply_tool(
    *,
    runtime_config: dict,
    principal_id: str,
    capability_profile: str,
    cockpit_name: str,
    session_id: str,
    execution_handler=None,
):
    """构造 approval-gated TaskForge inbox batch apply MCP 工具函数。"""

    def tool(
        parent_run_id: str = "",
        approval_verdict: dict | None = None,
        execution_lease: dict | None = None,
    ) -> dict:
        """执行显式批准过的 TaskForge inbox batch apply。"""
        return execute_approved_taskforge_inbox_batch_apply_data(
            runtime_config=runtime_config,
            parent_run_id=parent_run_id,
            approval_verdict=approval_verdict,
            execution_lease=execution_lease,
            principal_id=principal_id,
            capability_profile=capability_profile,
            cockpit_name=cockpit_name,
            session_id=session_id,
            execution_handler=execution_handler,
        )

    return tool


def _build_inspect_parent_approval_ledger_tool(*, runtime_config: dict, ledger_handler=None):
    """构造 bounded write approval ledger MCP 工具函数。"""

    def tool(lane: str = "", parent_run_id: str = "", limit: int = 20) -> dict:
        """读取 bounded write approval ledger。"""
        return inspect_parent_approval_ledger_data(
            runtime_config=runtime_config,
            lane=lane,
            parent_run_id=parent_run_id,
            limit=limit,
            ledger_handler=ledger_handler,
        )

    return tool


def _build_inspect_parent_execution_receipts_tool(*, runtime_config: dict, receipts_handler=None):
    """构造 bounded write execution receipts MCP 工具函数。"""

    def tool(lane: str = "", parent_run_id: str = "", limit: int = 20) -> dict:
        """读取 bounded write execution receipts。"""
        return inspect_parent_execution_receipts_data(
            runtime_config=runtime_config,
            lane=lane,
            parent_run_id=parent_run_id,
            limit=limit,
            receipts_handler=receipts_handler,
        )

    return tool


def _build_control_plane_operator_actions_tool(*, runtime_config: dict, actions_handler=None):
    """构造 operator action cockpit MCP 工具函数。"""

    def tool(limit: int = 10) -> dict:
        """返回当前 bounded write queue 与推荐动作。"""
        return control_plane_operator_actions_data(
            runtime_config=runtime_config,
            limit=limit,
            actions_handler=actions_handler,
        )

    return tool


def _build_control_plane_batch_governance_tool(*, runtime_config: dict, governance_handler=None):
    """构造按 lane 聚合的 batch governance MCP 工具函数。"""

    def tool(limit: int = 10, lease_warning_minutes: int = 30) -> dict:
        """返回 lane 级 queue、expiring lease 与推荐焦点。"""
        return control_plane_batch_governance_data(
            runtime_config=runtime_config,
            limit=limit,
            lease_warning_minutes=lease_warning_minutes,
            governance_handler=governance_handler,
        )

    return tool


def _build_control_plane_guided_workflow_tool(*, runtime_config: dict, workflow_handler=None):
    """构造 guided workflow MCP 工具函数。"""

    def tool(limit: int = 10) -> dict:
        """返回 bounded write operator 的 guided workflow。"""
        return control_plane_guided_workflow_data(
            runtime_config=runtime_config,
            limit=limit,
            workflow_handler=workflow_handler,
        )

    return tool

def _build_operator_kpi_cockpit_tool(*, fact_db_path: str, summary_handler=None):
    """构造统一 operator KPI cockpit MCP 工具函数。"""

    def tool(since_days: int = 7, limit: int = 5, account: str = "", max_gap_hours: int = 28) -> dict:
        return _attach_helper_contract_metadata(
            operator_kpi_cockpit_data(
                fact_db_path,
                since_days=since_days,
                limit=limit,
                account=account,
                max_gap_hours=max_gap_hours,
                summary_handler=summary_handler,
            ),
            tool_name="operator_kpi_cockpit",
            contract_name=OPERATOR_KPI_COCKPIT_CONTRACT_NAME,
            fact_db_path=fact_db_path,
        )

    return tool


def _build_control_plane_operator_gate_tool(
    *,
    fact_db_path: str,
    runtime_config: dict,
    principal_id: str,
    capability_profile: str,
    cockpit_name: str,
    session_id: str,
    gate_handler=None,
):
    """构造 control plane operator gate MCP 工具函数。"""

    def tool(profile: str = "metadata-only", max_gap_hours: int = 28) -> dict:
        return _attach_helper_contract_metadata(
            control_plane_operator_gate_data(
                runtime_config=runtime_config,
                profile=profile,
                max_gap_hours=max_gap_hours,
                principal_id=principal_id,
                capability_profile=capability_profile,
                cockpit_name=cockpit_name,
                session_id=session_id,
                gate_handler=gate_handler,
            ),
            tool_name="control_plane_operator_gate",
            contract_name=CONTROL_PLANE_OPERATOR_GATE_CONTRACT_NAME,
            fact_db_path=fact_db_path,
        )

    return tool

def _build_youtube_intake_review_tool(*, fact_db_path: str, runtime_config: dict, review_handler=None):
    """构造 YouTube intake review MCP 工具函数。"""

    def tool(limit: int = 5) -> dict:
        return _attach_helper_contract_metadata(
            youtube_intake_review_data(
                runtime_config=runtime_config,
                limit=limit,
                review_handler=review_handler,
            ),
            tool_name="youtube_intake_review",
            contract_name=YOUTUBE_INTAKE_REVIEW_CONTRACT_NAME,
            fact_db_path=fact_db_path,
        )

    return tool


def _build_youtube_receipts_tool(*, fact_db_path: str, runtime_config: dict, receipts_handler=None):
    """构造 YouTube staging receipts MCP 工具函数。"""

    def tool(run_id: str = "", limit: int = 20) -> dict:
        return _attach_helper_contract_metadata(
            youtube_receipts_data(
                runtime_config=runtime_config,
                run_id=run_id,
                limit=limit,
                receipts_handler=receipts_handler,
            ),
            tool_name="youtube_receipts",
            contract_name=YOUTUBE_RECEIPTS_CONTRACT_NAME,
            fact_db_path=fact_db_path,
        )

    return tool


def _build_wealthpulse_review_tool(*, fact_db_path: str, review_handler=None):
    """构造 wealthpulse review MCP 工具函数。"""

    def tool(since_days: int = 30, account: str = "") -> dict:
        return _attach_helper_contract_metadata(
            wealthpulse_review_data(fact_db_path, since_days=since_days, account=account, review_handler=review_handler),
            tool_name="wealthpulse_review",
            contract_name=WEALTHPULSE_REVIEW_CONTRACT_NAME,
            fact_db_path=fact_db_path,
        )

    return tool


def _build_private_knowledge_base_search_tool(*, fact_db_path: str, runtime_config: dict, kb_search_handler=None):
    """构造 private knowledge base search MCP 工具函数。"""

    def tool(query: str = "", top_k: int = 5) -> dict:
        """执行私有知识库的只读语义搜索。"""
        return _run_required_input_tool(
            query,
            input_name="query",
            tool_name="private_knowledge_base_search",
            contract_name=PRIVATE_KNOWLEDGE_BASE_SEARCH_CONTRACT_NAME,
            fact_db_path=fact_db_path,
            payload_builder=lambda normalized_query: private_knowledge_base_search_data(
                query=normalized_query,
                top_k=top_k,
                runtime_config=runtime_config,
                kb_search_handler=kb_search_handler,
            ),
        )

    return tool


def _build_ckr_merge_health_check_tool(*, runtime_config: dict, merge_health_handler=None):
    """构造 CKR merge health check MCP 工具函数。"""

    def tool(limit: int = 8, lookback_days: int = 10) -> dict:
        """运行 CKR merge 健康检查。"""
        return ckr_merge_health_check_data(
            runtime_config=runtime_config,
            limit=limit,
            lookback_days=lookback_days,
            execution_handler=merge_health_handler,
        )

    return tool


def _build_preview_knowledge_governance_decisions_tool(
    *,
    runtime_config: dict,
    preview_handler=None,
):
    """构造知识层治理 preview MCP 工具函数。"""

    def tool(decisions: list[dict] | None = None) -> dict:
        return preview_knowledge_governance_decisions_data(
            runtime_config=runtime_config,
            decisions=decisions,
            preview_handler=preview_handler,
        )

    return tool


def _build_execute_approved_knowledge_governance_decisions_tool(
    *,
    runtime_config: dict,
    principal_id: str,
    cockpit_name: str,
    execution_handler=None,
):
    """构造知识层治理 execute MCP 工具函数。"""

    def tool(
        request_id: str = "",
        reviewed_by: str = "",
        reason: str = "",
        decisions: list[dict] | None = None,
        approval_verdict: dict | None = None,
        execution_lease: dict | None = None,
    ) -> dict:
        return execute_approved_knowledge_governance_decisions_data(
            runtime_config=runtime_config,
            request_id=request_id,
            reviewed_by=reviewed_by,
            reason=reason,
            decisions=decisions,
            approval_verdict=approval_verdict,
            execution_lease=execution_lease,
            principal_id=principal_id,
            cockpit_name=cockpit_name,
            execution_handler=execution_handler,
        )

    return tool


def _build_inspect_knowledge_governance_receipts_tool(
    *,
    runtime_config: dict,
    receipts_handler=None,
):
    """构造知识层治理 receipt 读取 MCP 工具函数。"""

    def tool(request_id: str = "", limit: int = 20) -> dict:
        return inspect_knowledge_governance_receipts_data(
            runtime_config=runtime_config,
            request_id=request_id,
            limit=limit,
            receipts_handler=receipts_handler,
        )

    return tool


def _build_preview_knowledge_merge_actions_tool(
    *,
    runtime_config: dict,
    preview_handler=None,
):
    """构造 CKR merge preview MCP 工具函数。"""

    def tool(actions: list[dict] | None = None) -> dict:
        return preview_knowledge_merge_actions_data(
            runtime_config=runtime_config,
            actions=actions,
            preview_handler=preview_handler,
        )

    return tool


def _build_execute_approved_knowledge_merge_actions_tool(
    *,
    runtime_config: dict,
    principal_id: str,
    cockpit_name: str,
    execution_handler=None,
):
    """构造 CKR merge execute MCP 工具函数。"""

    def tool(
        request_id: str = "",
        reviewed_by: str = "",
        reason: str = "",
        actions: list[dict] | None = None,
        approval_verdict: dict | None = None,
        execution_lease: dict | None = None,
    ) -> dict:
        return execute_approved_knowledge_merge_actions_data(
            runtime_config=runtime_config,
            request_id=request_id,
            reviewed_by=reviewed_by,
            reason=reason,
            actions=actions,
            approval_verdict=approval_verdict,
            execution_lease=execution_lease,
            principal_id=principal_id,
            cockpit_name=cockpit_name,
            execution_handler=execution_handler,
        )

    return tool


def _build_inspect_knowledge_merge_action_receipts_tool(
    *,
    runtime_config: dict,
    receipts_handler=None,
):
    """构造 CKR merge receipt 读取 MCP 工具函数。"""

    def tool(request_id: str = "", limit: int = 20) -> dict:
        return inspect_knowledge_merge_action_receipts_data(
            runtime_config=runtime_config,
            request_id=request_id,
            limit=limit,
            receipts_handler=receipts_handler,
        )

    return tool


def _build_cancel_parent_write_request_tool(
    *,
    runtime_config: dict,
    principal_id: str,
    capability_profile: str,
    cockpit_name: str,
    session_id: str,
):
    """构造取消 pending write request 的治理工具。"""

    def tool(request_id: str = "", lane: str = "", reason: str = "") -> dict:
        """取消一个尚未完成的 bounded write request。"""
        return cancel_parent_write_request_data(
            runtime_config=runtime_config,
            request_id=request_id,
            lane=lane,
            reason=reason,
            principal_id=principal_id,
            capability_profile=capability_profile,
            cockpit_name=cockpit_name,
            session_id=session_id,
        )

    return tool


def _build_list_control_plane_tools_tool(
    *,
    capability_profile: str,
    cockpit_name: str,
    principal_id: str,
    session_id: str,
):
    """构造 list_control_plane_tools MCP 工具函数。"""

    def tool() -> dict:
        """读取控制平面工具目录。"""
        return build_tool_catalog(
            capability_profile=capability_profile,
            cockpit_name=cockpit_name,
            principal_id=principal_id,
            session_id=session_id,
        )

    return tool


def _build_control_plane_about_tool(
    *,
    fact_db_path: str,
    artifact_root: str,
    capability_profile: str,
    cockpit_name: str,
    principal_id: str,
    session_id: str,
):
    """构造 control_plane_about MCP 工具函数。"""

    def tool() -> dict:
        """读取控制平面的基础状态与配置摘要。"""
        return build_about_payload(
            fact_db_path=fact_db_path,
            artifact_root=artifact_root,
            capability_profile=capability_profile,
            cockpit_name=cockpit_name,
            principal_id=principal_id,
            session_id=session_id,
        )

    return tool


def _build_subsystem_inventory_tool(
    *,
    fact_db_path: str,
    runtime_config: dict,
):
    """构造 subsystem inventory MCP 工具函数。"""

    def tool() -> dict:
        return _attach_helper_contract_metadata(
            subsystem_inventory_data(runtime_config=runtime_config),
            tool_name="subsystem_inventory",
            contract_name=SUBSYSTEM_INVENTORY_CONTRACT_NAME,
            fact_db_path=fact_db_path,
        )

    return tool


def _build_action_catalog_tool(
    *,
    fact_db_path: str,
    runtime_config: dict,
    capability_profile: str,
    cockpit_name: str,
    principal_id: str,
    session_id: str,
):
    """构造 action catalog MCP 工具函数。"""

    def tool() -> dict:
        return _attach_helper_contract_metadata(
            action_catalog_data(
                runtime_config=runtime_config,
                capability_profile=capability_profile,
                cockpit_name=cockpit_name,
                principal_id=principal_id,
                session_id=session_id,
            ),
            tool_name="action_catalog",
            contract_name=ACTION_CATALOG_CONTRACT_NAME,
            fact_db_path=fact_db_path,
        )

    return tool


def _build_session_start_bundle_tool(
    *,
    fact_db_path: str,
    artifact_root: str,
    runtime_config: dict,
    principal_id: str,
    capability_profile: str,
    cockpit_name: str,
    session_id: str,
    bundle_handler=None,
):
    """构造 session start bundle MCP 工具函数。"""

    def tool(limit: int = 5, max_gap_hours: int = 28) -> dict:
        return _attach_helper_contract_metadata(
            session_start_bundle_data(
                runtime_config=runtime_config,
                artifact_root=artifact_root,
                principal_id=principal_id,
                capability_profile=capability_profile,
                cockpit_name=cockpit_name,
                session_id=session_id,
                limit=limit,
                max_gap_hours=max_gap_hours,
                bundle_handler=bundle_handler,
            ),
            tool_name="session_start_bundle",
            contract_name=SESSION_START_BUNDLE_CONTRACT_NAME,
            fact_db_path=fact_db_path,
        )

    return tool


def _build_agent_cockpit_operator_brief_tool(
    *,
    fact_db_path: str,
    artifact_root: str,
    runtime_config: dict,
    principal_id: str,
    capability_profile: str,
    cockpit_name: str,
    session_id: str,
    bundle_handler=None,
):
    """构造 agent cockpit operator brief MCP 工具函数。"""

    def _session_bundle_builder(**kwargs):
        return session_start_bundle_data(
            **kwargs,
            bundle_handler=bundle_handler,
        )

    def tool(limit: int = 8, focus: str = "") -> dict:
        return _attach_helper_contract_metadata(
            agent_cockpit_operator_brief_data(
                runtime_config=runtime_config,
                artifact_root=artifact_root,
                limit=limit,
                focus=focus,
                principal_id=principal_id,
                capability_profile=capability_profile,
                cockpit_name=cockpit_name,
                session_id=session_id,
                session_bundle_builder=_session_bundle_builder,
            ),
            tool_name="agent_cockpit_operator_brief",
            contract_name=AGENT_COCKPIT_OPERATOR_BRIEF_CONTRACT_NAME,
            fact_db_path=fact_db_path,
        )

    return tool


def _build_agent_cockpit_action_plan_preview_tool(
    *,
    fact_db_path: str,
    runtime_config: dict,
    principal_id: str,
    capability_profile: str,
    cockpit_name: str,
    session_id: str,
):
    """构造 agent cockpit action plan preview MCP 工具函数。"""

    def tool(user_intent: str, scope: str = "", max_steps: int = 8) -> dict:
        return _attach_helper_contract_metadata(
            agent_cockpit_action_plan_preview_data(
                runtime_config=runtime_config,
                user_intent=user_intent,
                scope=scope,
                max_steps=max_steps,
                principal_id=principal_id,
                capability_profile=capability_profile,
                cockpit_name=cockpit_name,
                session_id=session_id,
            ),
            tool_name="agent_cockpit_action_plan_preview",
            contract_name=AGENT_COCKPIT_ACTION_PLAN_PREVIEW_CONTRACT_NAME,
            fact_db_path=fact_db_path,
        )

    return tool


def _build_agent_cockpit_permission_explain_tool(
    *,
    fact_db_path: str,
    runtime_config: dict,
    principal_id: str,
    capability_profile: str,
    cockpit_name: str,
    session_id: str,
):
    """构造 agent cockpit permission explain MCP 工具函数。"""

    def tool(include_hidden: bool = False, focus: str = "") -> dict:
        return _attach_helper_contract_metadata(
            agent_cockpit_permission_explain_data(
                runtime_config=runtime_config,
                include_hidden=include_hidden,
                focus=focus,
                principal_id=principal_id,
                capability_profile=capability_profile,
                cockpit_name=cockpit_name,
                session_id=session_id,
            ),
            tool_name="agent_cockpit_permission_explain",
            contract_name=AGENT_COCKPIT_PERMISSION_EXPLAIN_CONTRACT_NAME,
            fact_db_path=fact_db_path,
        )

    return tool


def _build_command_center_bundle_tool(
    *,
    fact_db_path: str,
    artifact_root: str,
    runtime_config: dict,
    principal_id: str,
    capability_profile: str,
    cockpit_name: str,
    session_id: str,
    bundle_handler=None,
):
    """构造 command center bundle MCP 工具函数。"""

    def tool(limit: int = 5, max_gap_hours: int = 28) -> dict:
        return _attach_helper_contract_metadata(
            command_center_bundle_data(
                runtime_config=runtime_config,
                artifact_root=artifact_root,
                principal_id=principal_id,
                capability_profile=capability_profile,
                cockpit_name=cockpit_name,
                session_id=session_id,
                limit=limit,
                max_gap_hours=max_gap_hours,
                bundle_handler=bundle_handler,
            ),
            tool_name="command_center_bundle",
            contract_name=COMMAND_CENTER_BUNDLE_CONTRACT_NAME,
            fact_db_path=fact_db_path,
        )

    return tool


def _build_hotlist_status_bundle_tool(
    *,
    fact_db_path: str,
    runtime_config: dict,
    bundle_handler=None,
):
    """构造热点层 frontdoor bundle MCP 工具函数。"""

    def tool(limit: int = 5) -> dict:
        return _attach_helper_contract_metadata(
            hotlist_status_bundle_data(
                runtime_config=runtime_config,
                fact_db_path=fact_db_path,
                limit=limit,
                bundle_handler=bundle_handler,
            ),
            tool_name="hotlist_status_bundle",
            contract_name=HOTLIST_STATUS_BUNDLE_CONTRACT_NAME,
            fact_db_path=fact_db_path,
        )

    return tool


def _build_hotlist_radar_pack_tool(
    *,
    fact_db_path: str,
    runtime_config: dict,
    bundle_handler=None,
):
    """构造热点雷达 MCP 工具函数。"""

    def tool(limit: int = 20, platform_filter: str = "") -> dict:
        return _attach_helper_contract_metadata(
            hotlist_radar_pack_data(
                runtime_config=runtime_config,
                fact_db_path=fact_db_path,
                limit=limit,
                platform_filter=platform_filter,
                bundle_handler=bundle_handler,
            ),
            tool_name="hotlist_radar_pack",
            contract_name=HOTLIST_RADAR_PACK_CONTRACT_NAME,
            fact_db_path=fact_db_path,
        )

    return tool


def _build_content_headline_candidates_tool(
    *,
    fact_db_path: str,
    runtime_config: dict,
    candidates_handler=None,
):
    """构造 Content Workspace 头条候选 MCP 工具函数。"""

    def tool(limit: int = 5, focus_hint: str = "") -> dict:
        return _attach_helper_contract_metadata(
            content_headline_candidates_data(
                runtime_config=runtime_config,
                fact_db_path=fact_db_path,
                limit=limit,
                focus_hint=focus_hint,
                candidates_handler=candidates_handler,
            ),
            tool_name="content_headline_candidates",
            contract_name=CONTENT_HEADLINE_CANDIDATES_CONTRACT_NAME,
            fact_db_path=fact_db_path,
        )

    return tool


def _build_content_headline_project_create_tool(
    *,
    fact_db_path: str,
    runtime_config: dict,
    principal_id: str,
    cockpit_name: str,
    create_handler=None,
):
    """构造 Content Workspace 项目创建 MCP 工具函数。"""

    def tool(request_id: str, candidate: dict, created_by: str = "", reason: str = "") -> dict:
        return _attach_helper_contract_metadata(
            content_headline_project_create_data(
                runtime_config=runtime_config,
                fact_db_path=fact_db_path,
                request_id=request_id,
                candidate=candidate,
                created_by=created_by,
                reason=reason,
                principal_id=principal_id,
                cockpit_name=cockpit_name,
                create_handler=create_handler,
            ),
            tool_name="content_headline_project_create",
            contract_name=CONTENT_HEADLINE_PROJECT_CREATE_CONTRACT_NAME,
            fact_db_path=fact_db_path,
        )

    return tool


def _build_content_headline_draft_context_tool(
    *,
    fact_db_path: str,
    runtime_config: dict,
    context_handler=None,
):
    """构造 Content Workspace 写作上下文 MCP 工具函数。"""

    def tool(project_id: str) -> dict:
        return _attach_helper_contract_metadata(
            content_headline_draft_context_data(
                runtime_config=runtime_config,
                fact_db_path=fact_db_path,
                project_id=project_id,
                context_handler=context_handler,
            ),
            tool_name="content_headline_draft_context",
            contract_name=CONTENT_HEADLINE_DRAFT_CONTEXT_CONTRACT_NAME,
            fact_db_path=fact_db_path,
        )

    return tool


def _build_content_headline_draft_record_tool(
    *,
    fact_db_path: str,
    runtime_config: dict,
    principal_id: str,
    cockpit_name: str,
    record_handler=None,
):
    """构造 Content Workspace 母稿记录 MCP 工具函数。"""

    def tool(
        request_id: str,
        project_id: str,
        title: str,
        body: str,
        self_review: dict,
        revision_notes: str = "",
        created_by: str = "",
        reason: str = "",
        quality_override_reason: str = "",
    ) -> dict:
        return _attach_helper_contract_metadata(
            content_headline_draft_record_data(
                runtime_config=runtime_config,
                fact_db_path=fact_db_path,
                request_id=request_id,
                project_id=project_id,
                title=title,
                body=body,
                self_review=self_review,
                revision_notes=revision_notes,
                created_by=created_by,
                reason=reason,
                quality_override_reason=quality_override_reason,
                principal_id=principal_id,
                cockpit_name=cockpit_name,
                record_handler=record_handler,
            ),
            tool_name="content_headline_draft_record",
            contract_name=CONTENT_HEADLINE_DRAFT_RECORD_CONTRACT_NAME,
            fact_db_path=fact_db_path,
        )

    return tool


def _build_preview_hotlist_intake_tool(
    *,
    fact_db_path: str,
    runtime_config: dict,
    preview_handler=None,
):
    """构造 hotlist intake preview MCP 工具函数。"""

    def tool(items: list[dict] | None = None) -> dict:
        return _attach_helper_contract_metadata(
            preview_hotlist_intake_data(
                runtime_config=runtime_config,
                fact_db_path=fact_db_path,
                items=items,
                preview_handler=preview_handler,
            ),
            tool_name="preview_hotlist_intake",
            contract_name=PREVIEW_HOTLIST_INTAKE_CONTRACT_NAME,
            fact_db_path=fact_db_path,
            tool_access="preview_only",
        )

    return tool


def _build_record_hotlist_candidate_tool(
    *,
    fact_db_path: str,
    runtime_config: dict,
    principal_id: str,
    cockpit_name: str,
    record_handler=None,
):
    """构造 hotlist candidate append-only MCP 工具函数。"""

    def tool(request_id: str = "", actor: str = "", reason: str = "", item: dict | None = None) -> dict:
        return _attach_helper_contract_metadata(
            record_hotlist_candidate_data(
                runtime_config=runtime_config,
                fact_db_path=fact_db_path,
                request_id=request_id,
                actor=actor,
                reason=reason,
                item=item or {},
                principal_id=principal_id,
                cockpit_name=cockpit_name,
                record_handler=record_handler,
            ),
            tool_name="record_hotlist_candidate",
            contract_name=RECORD_HOTLIST_CANDIDATE_CONTRACT_NAME,
            fact_db_path=fact_db_path,
            tool_access="append_only_write",
        )

    return tool


def _build_execute_approved_hotlist_intake_tool(
    *,
    fact_db_path: str,
    runtime_config: dict,
    principal_id: str,
    cockpit_name: str,
    execution_handler=None,
):
    """构造 hotlist intake execute MCP 工具函数。"""

    def tool(
        request_id: str = "",
        reviewed_by: str = "",
        reason: str = "",
        items: list[dict] | None = None,
        approval_verdict: dict | None = None,
        execution_lease: dict | None = None,
    ) -> dict:
        return _attach_helper_contract_metadata(
            execute_approved_hotlist_intake_data(
                runtime_config=runtime_config,
                fact_db_path=fact_db_path,
                request_id=request_id,
                reviewed_by=reviewed_by,
                reason=reason,
                items=items,
                approval_verdict=approval_verdict,
                execution_lease=execution_lease,
                principal_id=principal_id,
                cockpit_name=cockpit_name,
                execution_handler=execution_handler,
            ),
            tool_name="execute_approved_hotlist_intake",
            contract_name=EXECUTE_APPROVED_HOTLIST_INTAKE_CONTRACT_NAME,
            fact_db_path=fact_db_path,
            tool_access="approval_gated_write",
        )

    return tool


def _build_inspect_hotlist_intake_receipts_tool(
    *,
    fact_db_path: str,
    runtime_config: dict,
    receipts_handler=None,
):
    """构造 hotlist intake receipt MCP 工具函数。"""

    def tool(request_id: str = "", limit: int = 20) -> dict:
        return _attach_helper_contract_metadata(
            inspect_hotlist_intake_receipts_data(
                runtime_config=runtime_config,
                fact_db_path=fact_db_path,
                request_id=request_id,
                limit=limit,
                receipts_handler=receipts_handler,
            ),
            tool_name="inspect_hotlist_intake_receipts",
            contract_name=HOTLIST_INTAKE_RECEIPTS_CONTRACT_NAME,
            fact_db_path=fact_db_path,
        )

    return tool


def _build_world_intelligence_frontdoor_bundle_tool(
    *,
    fact_db_path: str,
    runtime_config: dict,
    bundle_handler=None,
):
    """构造情报层 frontdoor bundle MCP 工具函数。"""

    def tool(limit: int = 5, metadata_level: str = "full", zombie_filter: str = "exclude") -> dict:
        return _attach_helper_contract_metadata(
            world_intelligence_frontdoor_bundle_data(
                runtime_config=runtime_config,
                limit=limit,
                metadata_level=metadata_level,
                zombie_filter=zombie_filter,
                bundle_handler=bundle_handler,
            ),
            tool_name="world_intelligence_frontdoor_bundle",
            contract_name=WORLD_INTELLIGENCE_FRONTDOOR_BUNDLE_CONTRACT_NAME,
            fact_db_path=fact_db_path,
            metadata_level=metadata_level,
        )

    return tool


def _build_world_intelligence_event_detail_tool(
    *,
    fact_db_path: str,
    runtime_config: dict,
    detail_handler=None,
):
    """构造情报事件详情 MCP 工具函数。"""

    def tool(event_id: str = "", fields: list[str] | str | None = None, metadata_level: str = "full") -> dict:
        return world_intelligence_event_detail_data(
            runtime_config=runtime_config,
            fact_db_path=fact_db_path,
            event_id=event_id,
            fields=fields,
            metadata_level=metadata_level,
            detail_handler=detail_handler,
        )

    return tool


def _build_world_intelligence_attention_pack_tool(
    *,
    fact_db_path: str,
    runtime_config: dict,
    pack_handler=None,
):
    """构造情报 attention pack MCP 工具函数。"""

    def tool(
        since_hours: int = 24,
        priority_limit: int = 5,
        watch_limit: int = 10,
        followup_limit: int = 5,
        weak_signal_limit: int = 5,
        detail_level: str = "full",
        metadata_level: str = "full",
    ) -> dict:
        return _attach_helper_contract_metadata(
            world_intelligence_attention_pack_data(
                runtime_config=runtime_config,
                fact_db_path=fact_db_path,
                since_hours=since_hours,
                priority_limit=priority_limit,
                watch_limit=watch_limit,
                followup_limit=followup_limit,
                weak_signal_limit=weak_signal_limit,
                detail_level=detail_level,
                metadata_level=metadata_level,
                pack_handler=pack_handler,
            ),
            tool_name="world_intelligence_attention_pack",
            contract_name=WORLD_INTELLIGENCE_ATTENTION_PACK_CONTRACT_NAME,
            fact_db_path=fact_db_path,
            metadata_level=metadata_level,
        )

    return tool


def _build_world_intelligence_event_decision_card_tool(
    *,
    fact_db_path: str,
    runtime_config: dict,
    card_handler=None,
):
    """构造情报事件决策卡 MCP 工具函数。"""

    def tool(event_id: str = "") -> dict:
        return world_intelligence_event_decision_card_data(
            runtime_config=runtime_config,
            fact_db_path=fact_db_path,
            event_id=event_id,
            card_handler=card_handler,
        )

    return tool


def _build_world_intelligence_attention_policy_tool(
    *,
    runtime_config: dict,
):
    """构造情报 attention policy MCP 工具函数。"""

    def tool(
        priority_limit: int = 5,
        watch_limit: int = 10,
        followup_limit: int = 5,
        weak_signal_limit: int = 5,
    ) -> dict:
        return world_intelligence_attention_policy_data(
            runtime_config=runtime_config,
            priority_limit=priority_limit,
            watch_limit=watch_limit,
            followup_limit=followup_limit,
            weak_signal_limit=weak_signal_limit,
        )

    return tool


def _build_preview_world_intelligence_feedback_tool(
    *,
    fact_db_path: str,
    runtime_config: dict,
    principal_id: str,
    cockpit_name: str,
    preview_handler=None,
):
    """构造情报轻反馈 preview MCP 工具函数。"""

    def tool(event_id: str = "", feedback_type: str = "", reason: str = "", request_id: str = "") -> dict:
        return preview_world_intelligence_feedback_data(
            runtime_config=runtime_config,
            fact_db_path=fact_db_path,
            event_id=event_id,
            feedback_type=feedback_type,
            reason=reason,
            request_id=request_id,
            principal_id=principal_id,
            cockpit_name=cockpit_name,
            preview_handler=preview_handler,
        )

    return tool


def _build_list_intelligence_event_ids_tool(
    *,
    fact_db_path: str,
    runtime_config: dict,
    list_handler=None,
):
    """构造轻量情报事件 ID 列表 MCP 工具函数。"""

    def tool(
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
    ) -> dict:
        return list_intelligence_event_ids_data(
            runtime_config=runtime_config,
            fact_db_path=fact_db_path,
            before=before,
            after=after,
            timezone=timezone,
            state_filter=state_filter,
            category_filter=category_filter,
            source_filter=source_filter,
            importance_filter=importance_filter,
            attention_tier_filter=attention_tier_filter,
            limit=limit,
            offset=offset,
            list_handler=list_handler,
        )

    return tool


def _build_list_intelligence_event_titles_tool(
    *,
    fact_db_path: str,
    runtime_config: dict,
    list_handler=None,
):
    """构造轻量情报事件标题列表 MCP 工具函数。"""

    def tool(
        state_filter: str = "unread",
        sort_by: str = "sort_time",
        category_filter: str = "",
        source_filter: str = "",
        importance_filter: str = "",
        attention_tier_filter: str = "",
        limit: int = 100,
        offset: int = 0,
    ) -> dict:
        return list_intelligence_event_titles_data(
            runtime_config=runtime_config,
            fact_db_path=fact_db_path,
            state_filter=state_filter,
            sort_by=sort_by,
            category_filter=category_filter,
            source_filter=source_filter,
            importance_filter=importance_filter,
            attention_tier_filter=attention_tier_filter,
            limit=limit,
            offset=offset,
            list_handler=list_handler,
        )

    return tool


def _build_record_world_intelligence_feedback_tool(
    *,
    fact_db_path: str,
    runtime_config: dict,
    principal_id: str,
    cockpit_name: str,
    record_handler=None,
):
    """构造情报轻反馈记录 MCP 工具函数。"""

    def tool(event_id: str = "", feedback_type: str = "", reason: str = "", request_id: str = "") -> dict:
        return record_world_intelligence_feedback_data(
            runtime_config=runtime_config,
            fact_db_path=fact_db_path,
            event_id=event_id,
            feedback_type=feedback_type,
            reason=reason,
            request_id=request_id,
            principal_id=principal_id,
            cockpit_name=cockpit_name,
            record_handler=record_handler,
        )

    return tool


def _build_world_intelligence_mark_read_tool(
    *,
    fact_db_path: str,
    runtime_config: dict,
    principal_id: str,
    cockpit_name: str,
    mark_read_handler=None,
):
    """构造情报单事件已读标记 MCP 工具函数。"""

    def tool(event_id: str = "", reason: str = "", request_id: str = "") -> dict:
        return world_intelligence_mark_read_data(
            runtime_config=runtime_config,
            fact_db_path=fact_db_path,
            event_id=event_id,
            reason=reason,
            request_id=request_id,
            principal_id=principal_id,
            cockpit_name=cockpit_name,
            mark_read_handler=mark_read_handler,
        )

    return tool


def _build_world_intelligence_batch_mark_read_tool(
    *,
    fact_db_path: str,
    runtime_config: dict,
    principal_id: str,
    cockpit_name: str,
    mark_read_handler=None,
):
    """构造情报批量已读标记 MCP 工具函数。"""

    def tool(event_ids: list[str] | None = None, reason: str = "", request_id: str = "", actor: str = "") -> dict:
        return world_intelligence_batch_mark_read_data(
            runtime_config=runtime_config,
            fact_db_path=fact_db_path,
            event_ids=event_ids or [],
            reason=reason,
            request_id=request_id,
            actor=actor,
            principal_id=principal_id,
            cockpit_name=cockpit_name,
            mark_read_handler=mark_read_handler,
        )

    return tool


def _build_inspect_world_intelligence_feedback_receipts_tool(
    *,
    fact_db_path: str,
    runtime_config: dict,
    receipts_handler=None,
):
    """构造情报轻反馈 receipt 读取 MCP 工具函数。"""

    def tool(request_id: str = "", event_id: str = "", limit: int = 20) -> dict:
        return inspect_world_intelligence_feedback_receipts_data(
            runtime_config=runtime_config,
            fact_db_path=fact_db_path,
            request_id=request_id,
            event_id=event_id,
            limit=limit,
            receipts_handler=receipts_handler,
        )

    return tool


def _build_world_intelligence_unified_search_tool(
    *,
    fact_db_path: str,
    runtime_config: dict,
    search_handler=None,
):
    """构造情报/知识统一搜索 MCP 工具函数。"""

    def tool(query: str = "", limit: int = 20) -> dict:
        return world_intelligence_unified_search_data(
            runtime_config=runtime_config,
            fact_db_path=fact_db_path,
            query=query,
            limit=limit,
            search_handler=search_handler,
        )

    return tool


def _build_world_intelligence_period_views_bundle_tool(
    *,
    fact_db_path: str,
    runtime_config: dict,
    views_handler=None,
):
    """构造情报日/周/月 views MCP 工具函数。"""

    def tool(
        period: str = "daily",
        date_key: str = "",
        year: int | None = None,
        week: int | None = None,
        month: int | None = None,
        limit: int = 20,
    ) -> dict:
        return _attach_helper_contract_metadata(
            world_intelligence_period_views_bundle_data(
                runtime_config=runtime_config,
                fact_db_path=fact_db_path,
                period=period,
                date_key=date_key,
                year=year,
                week=week,
                month=month,
                limit=limit,
                views_handler=views_handler,
            ),
            tool_name="world_intelligence_period_views_bundle",
            contract_name=WORLD_INTELLIGENCE_PERIOD_VIEWS_BUNDLE_CONTRACT_NAME,
            fact_db_path=fact_db_path,
        )

    return tool


def _build_knowledge_review_queue_list_tool(
    *,
    fact_db_path: str,
    runtime_config: dict,
    queue_handler=None,
):
    """构造知识 review queue 分页列表 MCP 工具函数。"""

    def tool(
        limit: int = 20,
        offset: int = 0,
        topic_filter: str = "",
        object_type_filter: str = "",
        governance_status_filter: str = "under_review",
    ) -> dict:
        return _attach_helper_contract_metadata(
            knowledge_review_queue_list_data(
                runtime_config=runtime_config,
                limit=limit,
                offset=offset,
                topic_filter=topic_filter,
                object_type_filter=object_type_filter,
                governance_status_filter=governance_status_filter,
                queue_handler=queue_handler,
            ),
            tool_name="knowledge_review_queue_list",
            contract_name=KNOWLEDGE_REVIEW_QUEUE_LIST_CONTRACT_NAME,
            fact_db_path=fact_db_path,
        )

    return tool


def _build_knowledge_material_pool_dead_letters_tool(
    *,
    fact_db_path: str,
    runtime_config: dict,
    dead_letters_handler=None,
):
    """构造 knowledge material pool dead letters MCP 工具函数。"""

    def tool(
        limit: int = 50,
        offset: int = 0,
        lane_filter: str = "routine",
        failure_stage_filter: str = "",
    ) -> dict:
        return _attach_helper_contract_metadata(
            knowledge_material_pool_dead_letters_data(
                runtime_config=runtime_config,
                limit=limit,
                offset=offset,
                lane_filter=lane_filter,
                failure_stage_filter=failure_stage_filter,
                dead_letters_handler=dead_letters_handler,
            ),
            tool_name="knowledge_material_pool_dead_letters",
            contract_name=KNOWLEDGE_MATERIAL_POOL_DEAD_LETTERS_CONTRACT_NAME,
            fact_db_path=fact_db_path,
        )

    return tool


def _build_knowledge_frontdoor_bundle_tool(
    *,
    fact_db_path: str,
    runtime_config: dict,
    bundle_handler=None,
):
    """构造知识层 frontdoor bundle MCP 工具函数。"""

    def tool(limit: int = 5, metadata_level: str = "full") -> dict:
        return _attach_helper_contract_metadata(
            knowledge_frontdoor_bundle_data(
                runtime_config=runtime_config,
                limit=limit,
                metadata_level=metadata_level,
                bundle_handler=bundle_handler,
            ),
            tool_name="knowledge_frontdoor_bundle",
            contract_name=KNOWLEDGE_FRONTDOOR_BUNDLE_CONTRACT_NAME,
            fact_db_path=fact_db_path,
            metadata_level=metadata_level,
        )

    return tool


def _build_knowledge_views_bundle_tool(
    *,
    fact_db_path: str,
    runtime_config: dict,
    views_handler=None,
):
    """构造知识产品/wiki views MCP 工具函数。"""

    def tool(view_id: str = "", limit: int = 20) -> dict:
        return _attach_helper_contract_metadata(
            knowledge_views_bundle_data(
                runtime_config=runtime_config,
                view_id=view_id,
                limit=limit,
                views_handler=views_handler,
            ),
            tool_name="knowledge_views_bundle",
            contract_name=KNOWLEDGE_VIEWS_BUNDLE_CONTRACT_NAME,
            fact_db_path=fact_db_path,
        )

    return tool


def _build_knowledge_retrieval_health_tool(
    *,
    fact_db_path: str,
    runtime_config: dict,
    health_handler=None,
):
    """构造知识检索健康检查 MCP 工具函数。"""

    def tool() -> dict:
        return _attach_helper_contract_metadata(
            knowledge_retrieval_health_data(
                runtime_config=runtime_config,
                health_handler=health_handler,
            ),
            tool_name="knowledge_retrieval_health",
            contract_name=KNOWLEDGE_RETRIEVAL_HEALTH_CONTRACT_NAME,
            fact_db_path=fact_db_path,
        )

    return tool


def _build_world_intelligence_maintenance_candidates_bundle_tool(
    *,
    fact_db_path: str,
    runtime_config: dict,
    bundle_handler=None,
):
    """构造情报层维护候选 bundle MCP 工具函数。"""

    def tool(limit: int = 5, metadata_level: str = "full", zombie_filter: str = "include") -> dict:
        return _attach_helper_contract_metadata(
            world_intelligence_maintenance_candidates_bundle_data(
                runtime_config=runtime_config,
                limit=limit,
                metadata_level=metadata_level,
                zombie_filter=zombie_filter,
                bundle_handler=bundle_handler,
            ),
            tool_name="world_intelligence_maintenance_candidates_bundle",
            contract_name=WORLD_INTELLIGENCE_MAINTENANCE_CANDIDATES_BUNDLE_CONTRACT_NAME,
            fact_db_path=fact_db_path,
            metadata_level=metadata_level,
        )

    return tool


def _build_knowledge_maintenance_candidates_bundle_tool(
    *,
    fact_db_path: str,
    runtime_config: dict,
    bundle_handler=None,
):
    """构造知识层维护候选 bundle MCP 工具函数。"""

    def tool(limit: int = 5) -> dict:
        return _attach_helper_contract_metadata(
            knowledge_maintenance_candidates_bundle_data(
                runtime_config=runtime_config,
                limit=limit,
                bundle_handler=bundle_handler,
            ),
            tool_name="knowledge_maintenance_candidates_bundle",
            contract_name=KNOWLEDGE_MAINTENANCE_CANDIDATES_BUNDLE_CONTRACT_NAME,
            fact_db_path=fact_db_path,
        )

    return tool


def _build_knowledge_context_pack_tool(
    *,
    fact_db_path: str,
    runtime_config: dict,
    pack_handler=None,
):
    """构造知识上下文材料包 MCP 工具函数。"""

    def tool(
        query: str = "",
        topic: str = "",
        use_case: str = "",
        limit: int = 8,
        authority_floor: str = "",
        include_raw: bool = False,
        freshness_window: str = "",
    ) -> dict:
        return _attach_helper_contract_metadata(
            knowledge_context_pack_data(
                runtime_config=runtime_config,
                query=query,
                topic=topic,
                use_case=use_case,
                limit=limit,
                authority_floor=authority_floor,
                include_raw=include_raw,
                freshness_window=freshness_window,
                pack_handler=pack_handler,
            ),
            tool_name="knowledge_context_pack",
            contract_name=KNOWLEDGE_CONTEXT_PACK_CONTRACT_NAME,
            fact_db_path=fact_db_path,
        )

    return tool


def _build_knowledge_object_decision_card_tool(
    *,
    fact_db_path: str,
    runtime_config: dict,
    card_handler=None,
):
    """构造 CKR object decision card MCP 工具函数。"""

    def tool(knowledge_id: str = "") -> dict:
        return _run_required_input_tool(
            knowledge_id,
            input_name="knowledge_id",
            tool_name="knowledge_object_decision_card",
            contract_name=KNOWLEDGE_OBJECT_DECISION_CARD_CONTRACT_NAME,
            fact_db_path=fact_db_path,
            payload_builder=lambda normalized_knowledge_id: knowledge_object_decision_card_data(
                runtime_config=runtime_config,
                knowledge_id=normalized_knowledge_id,
                card_handler=card_handler,
            ),
        )

    return tool


def _build_knowledge_learning_pack_tool(
    *,
    fact_db_path: str,
    runtime_config: dict,
    learning_handler=None,
):
    """构造知识学习材料包 MCP 工具函数。"""

    def tool(topic: str = "", limit: int = 12, min_authority: str = "") -> dict:
        return _run_required_input_tool(
            topic,
            input_name="topic",
            tool_name="knowledge_learning_pack",
            contract_name=KNOWLEDGE_LEARNING_PACK_CONTRACT_NAME,
            fact_db_path=fact_db_path,
            payload_builder=lambda normalized_topic: knowledge_learning_pack_data(
                runtime_config=runtime_config,
                topic=normalized_topic,
                limit=limit,
                min_authority=min_authority,
                learning_handler=learning_handler,
            ),
        )

    return tool


def _build_knowledge_governance_attention_pack_tool(
    *,
    fact_db_path: str,
    runtime_config: dict,
    attention_handler=None,
):
    """构造知识治理注意力队列 MCP 工具函数。"""

    def tool(limit: int = 8) -> dict:
        return _attach_helper_contract_metadata(
            knowledge_governance_attention_pack_data(
                runtime_config=runtime_config,
                limit=limit,
                attention_handler=attention_handler,
            ),
            tool_name="knowledge_governance_attention_pack",
            contract_name=KNOWLEDGE_GOVERNANCE_ATTENTION_PACK_CONTRACT_NAME,
            fact_db_path=fact_db_path,
        )

    return tool


def _build_record_knowledge_feedback_tool(
    *,
    fact_db_path: str,
    runtime_config: dict,
    principal_id: str,
    cockpit_name: str,
    record_handler=None,
):
    """构造 CKR append-only feedback MCP 工具函数。"""

    def tool(
        knowledge_id: str = "",
        feedback_type: str = "",
        feedback_text: str = "",
        reason: str = "",
        request_id: str = "",
        actor: str = "",
    ) -> dict:
        return record_knowledge_feedback_data(
            runtime_config=runtime_config,
            knowledge_id=knowledge_id,
            feedback_type=feedback_type,
            feedback_text=feedback_text,
            reason=reason,
            request_id=request_id,
            actor=actor,
            principal_id=principal_id,
            cockpit_name=cockpit_name,
            record_handler=record_handler,
        )

    return tool


def _build_inspect_knowledge_feedback_receipts_tool(
    *,
    fact_db_path: str,
    runtime_config: dict,
    inspect_handler=None,
):
    """构造 CKR feedback receipt 查询 MCP 工具函数。"""

    def tool(
        request_id: str = "",
        knowledge_id: str = "",
        limit: int = 20,
    ) -> dict:
        return inspect_knowledge_feedback_receipts_data(
            runtime_config=runtime_config,
            request_id=request_id,
            knowledge_id=knowledge_id,
            limit=limit,
            inspect_handler=inspect_handler,
        )

    return tool


def _build_list_knowledge_objects_tool(
    *,
    fact_db_path: str,
    runtime_config: dict,
    list_handler=None,
):
    """构造知识对象轻量列表 MCP 工具函数。"""

    def tool(
        topic_filter: str = "",
        object_type_filter: str = "",
        governance_status_filter: str = "",
        authority_filter: str = "",
        updated_before: str = "",
        updated_after: str = "",
        timezone: str = "Asia/Shanghai",
        limit: int = 100,
        offset: int = 0,
    ) -> dict:
        return list_knowledge_objects_data(
            runtime_config=runtime_config,
            topic_filter=topic_filter,
            object_type_filter=object_type_filter,
            governance_status_filter=governance_status_filter,
            authority_filter=authority_filter,
            updated_before=updated_before,
            updated_after=updated_after,
            timezone=timezone,
            limit=limit,
            offset=offset,
            list_handler=list_handler,
        )

    return tool


def _build_preview_knowledge_dead_letter_actions_tool(
    *,
    fact_db_path: str,
    runtime_config: dict,
    principal_id: str,
    cockpit_name: str,
    preview_handler=None,
):
    """构造知识死信批量操作预览 MCP 工具函数。"""

    def tool(actions: list[dict] | None = None) -> dict:
        return preview_knowledge_dead_letter_actions_data(
            runtime_config=runtime_config,
            actions=actions,
            principal_id=principal_id,
            cockpit_name=cockpit_name,
            preview_handler=preview_handler,
        )

    return tool


def _build_execute_approved_knowledge_dead_letter_actions_tool(
    *,
    fact_db_path: str,
    runtime_config: dict,
    principal_id: str,
    cockpit_name: str,
    execution_handler=None,
):
    """构造知识死信批量操作执行 MCP 工具函数。"""

    def tool(
        request_id: str = "",
        reviewed_by: str = "",
        reason: str = "",
        actions: list[dict] | None = None,
        approval_verdict: dict | None = None,
        execution_lease: dict | None = None,
    ) -> dict:
        return execute_approved_knowledge_dead_letter_actions_data(
            runtime_config=runtime_config,
            request_id=request_id,
            reviewed_by=reviewed_by,
            reason=reason,
            actions=actions,
            approval_verdict=approval_verdict,
            execution_lease=execution_lease,
            principal_id=principal_id,
            cockpit_name=cockpit_name,
            execution_handler=execution_handler,
        )

    return tool


def _build_inspect_knowledge_dead_letter_action_receipts_tool(
    *,
    fact_db_path: str,
    runtime_config: dict,
    inspect_handler=None,
):
    """构造知识死信批量操作 receipt 查询 MCP 工具函数。"""

    def tool(request_id: str = "", limit: int = 20) -> dict:
        return inspect_knowledge_dead_letter_action_receipts_data(
            runtime_config=runtime_config,
            request_id=request_id,
            limit=limit,
            inspect_handler=inspect_handler,
        )

    return tool


def _build_inspect_control_plane_recent_receipts_tool(
    *,
    fact_db_path: str,
    runtime_config: dict,
):
    """构造统一 receipt 搜索 MCP 工具函数。"""

    def tool(
        request_id: str = "",
        lane: str = "",
        query: str = "",
        limit: int = 20,
    ) -> dict:
        return inspect_control_plane_recent_receipts_data(
            runtime_config=runtime_config,
            fact_db_path=fact_db_path,
            request_id=request_id,
            lane=lane,
            query=query,
            limit=limit,
        )

    return tool


def _build_control_plane_receipt_lookup_by_request_id_tool(
    *,
    fact_db_path: str,
    runtime_config: dict,
):
    """构造 request_id 跨 lane receipt 查询 MCP 工具函数。"""

    def tool(request_id: str = "", limit: int = 20) -> dict:
        return control_plane_receipt_lookup_by_request_id_data(
            runtime_config=runtime_config,
            fact_db_path=fact_db_path,
            request_id=request_id,
            limit=limit,
        )

    return tool


def _build_operator_today_bundle_tool(
    *,
    fact_db_path: str,
    runtime_config: dict,
    principal_id: str,
    capability_profile: str,
    cockpit_name: str,
    session_id: str,
):
    """构造 Hermes daily cockpit 聚合工具函数。"""

    def tool(limit: int = 5) -> dict:
        return operator_today_bundle_data(
            runtime_config=runtime_config,
            fact_db_path=fact_db_path,
            limit=limit,
            capability_profile=capability_profile or "hermes_operator",
            cockpit_name=cockpit_name or "hermes_operator",
            principal_id=principal_id,
            session_id=session_id,
        )

    return tool


def _build_profile_tool_coverage_diff_tool(
    *,
    runtime_config: dict,
    capability_profile: str,
):
    """构造 profile 覆盖差异说明工具函数。"""

    def tool(profile: str = "", include_backend: bool = True) -> dict:
        return profile_tool_coverage_diff_data(
            runtime_config=runtime_config,
            profile=profile or capability_profile or "hermes_operator",
            include_backend=include_backend,
        )

    return tool


def _build_control_plane_tool_health_matrix_tool(
    *,
    fact_db_path: str,
    runtime_config: dict,
    capability_profile: str,
):
    """构造工具健康矩阵 MCP 工具函数。"""

    def tool(limit: int = 100, subsystem: str = "") -> dict:
        return control_plane_tool_health_matrix_data(
            runtime_config=runtime_config,
            fact_db_path=fact_db_path,
            capability_profile=capability_profile or "hermes_operator",
            subsystem=subsystem,
            limit=limit,
        )

    return tool


def _build_mark_test_artifact_tool(
    *,
    fact_db_path: str,
    runtime_config: dict,
    principal_id: str,
    cockpit_name: str,
):
    """构造 append-only 测试产物标记工具函数。"""

    def tool(
        request_id: str = "",
        actor: str = "",
        reason: str = "",
        target_type: str = "",
        target_id: str = "",
        selector: dict | None = None,
        marker: str = "test_artifact",
    ) -> dict:
        return mark_test_artifact_data(
            runtime_config=runtime_config,
            fact_db_path=fact_db_path,
            request_id=request_id,
            actor=actor,
            reason=reason,
            target_type=target_type,
            target_id=target_id,
            selector=selector or {},
            marker=marker,
            principal_id=principal_id,
            cockpit_name=cockpit_name,
        )

    return tool


def _build_survival_pack_status_bundle_tool(
    *,
    fact_db_path: str,
    runtime_config: dict,
    repo_root: str,
    bundle_handler=None,
):
    """构造 survival pack status bundle MCP 工具函数。"""

    def tool() -> dict:
        return _attach_helper_contract_metadata(
            survival_pack_status_bundle_data(
                runtime_config=runtime_config,
                repo_root=repo_root,
                bundle_handler=bundle_handler,
            ),
            tool_name="survival_pack_status_bundle",
            contract_name=SURVIVAL_PACK_STATUS_BUNDLE_CONTRACT_NAME,
            fact_db_path=fact_db_path,
        )

    return tool


def _build_actuation_status_bundle_tool(
    *,
    fact_db_path: str,
    runtime_config: dict,
    bundle_handler=None,
):
    """构造 actuation status bundle MCP 工具函数。"""

    def tool(limit: int = 5) -> dict:
        return _attach_helper_contract_metadata(
            actuation_status_bundle_data(
                runtime_config=runtime_config,
                limit=limit,
                bundle_handler=bundle_handler,
            ),
            tool_name="actuation_status_bundle",
            contract_name=ACTUATION_STATUS_BUNDLE_CONTRACT_NAME,
            fact_db_path=fact_db_path,
        )

    return tool


def _build_mail_triage_status_bundle_tool(
    *,
    fact_db_path: str,
    runtime_config: dict,
    bundle_handler=None,
):
    """构造 mail triage status bundle MCP 工具函数。"""

    def tool(
        source: str = "fixture",
        fixture_dir: str = "",
        limit: int = 20,
        unread_only: bool = True,
    ) -> dict:
        return _attach_helper_contract_metadata(
            mail_triage_status_bundle_data(
                runtime_config=runtime_config,
                source=source,
                fixture_dir=fixture_dir,
                limit=limit,
                unread_only=unread_only,
                bundle_handler=bundle_handler,
            ),
            tool_name="mail_triage_status_bundle",
            contract_name=MAIL_TRIAGE_STATUS_BUNDLE_CONTRACT_NAME,
            fact_db_path=fact_db_path,
            tool_access="preview_only",
        )

    return tool


def _build_calendar_time_status_bundle_tool(
    *,
    fact_db_path: str,
    runtime_config: dict,
    bundle_handler=None,
):
    """构造 calendar time status bundle MCP 工具函数。"""

    def tool(target_date: str = "") -> dict:
        return _attach_helper_contract_metadata(
            calendar_time_status_bundle_data(
                runtime_config=runtime_config,
                target_date=target_date,
                bundle_handler=bundle_handler,
            ),
            tool_name="calendar_time_status_bundle",
            contract_name=CALENDAR_TIME_STATUS_BUNDLE_CONTRACT_NAME,
            fact_db_path=fact_db_path,
        )

    return tool


def _build_lifelog_skill_status_bundle_tool(
    *,
    fact_db_path: str,
    runtime_config: dict,
    bundle_handler=None,
):
    """构造 lifelog skill status bundle MCP 工具函数。"""

    def tool(target_date: str = "") -> dict:
        return _attach_helper_contract_metadata(
            lifelog_skill_status_bundle_data(
                runtime_config=runtime_config,
                target_date=target_date,
                bundle_handler=bundle_handler,
            ),
            tool_name="lifelog_skill_status_bundle",
            contract_name=LIFELOG_SKILL_STATUS_BUNDLE_CONTRACT_NAME,
            fact_db_path=fact_db_path,
        )

    return tool


def _build_lifelog_review_hub_bundle_tool(
    *,
    fact_db_path: str,
    runtime_config: dict,
    bundle_handler=None,
):
    """构造 Wave 7 lifelog review hub bundle MCP 工具函数。"""

    def tool() -> dict:
        return _attach_helper_contract_metadata(
            lifelog_review_hub_bundle_data(
                runtime_config=runtime_config,
                bundle_handler=bundle_handler,
            ),
            tool_name="lifelog_review_hub_bundle",
            contract_name=LIFELOG_REVIEW_HUB_BUNDLE_CONTRACT_NAME,
            fact_db_path=fact_db_path,
        )

    return tool


def _build_netweave_operator_review_bundle_tool(
    *,
    fact_db_path: str,
    runtime_config: dict,
    bundle_handler=None,
):
    """构造 Wave 7 netweave operator review bundle MCP 工具函数。"""

    def tool(session_id: str = "", limit: int = 10, due_within_days: int = 7) -> dict:
        return _attach_helper_contract_metadata(
            netweave_operator_review_bundle_data(
                runtime_config=runtime_config,
                session_id=session_id,
                limit=limit,
                due_within_days=due_within_days,
                bundle_handler=bundle_handler,
            ),
            tool_name="netweave_operator_review_bundle",
            contract_name=NETWEAVE_OPERATOR_REVIEW_BUNDLE_CONTRACT_NAME,
            fact_db_path=fact_db_path,
        )

    return tool


def _load_fastmcp_class():
    """延迟导入 FastMCP，避免未安装额外依赖时影响主 CLI。"""
    try:
        from mcp.server.fastmcp import FastMCP
    except ImportError as exc:  # pragma: no cover - 通过注入 fake class 测试
        raise RuntimeError(
            "未安装 MCP 运行时，请先使用 uv sync --extra mcp 或安装 solo-agent[mcp]。"
        ) from exc
    return FastMCP


def _default_control_plane_artifact_root(fact_db_path: str) -> str:
    """基于 fact db 邻近目录推导控制平面的默认导出目录。"""
    return str(Path(fact_db_path).expanduser().resolve().parent / "control-plane-artifacts")


def _normalize_metadata_level(metadata_level: str | None) -> str:
    normalized = str(metadata_level or "full").strip().lower()
    if normalized in {"none", "off", "omit", "false", "0"}:
        return "none"
    if normalized in {"compact", "summary", "ref"}:
        return "compact"
    return "full"


def _attach_helper_contract_metadata(
    payload: dict,
    *,
    tool_name: str,
    contract_name: str,
    fact_db_path: str,
    artifact_root: str | None = None,
    tool_access: str = "read_only",
    metadata_level: str = "full",
) -> dict:
    normalized_payload = dict(payload or {})
    normalized_payload.setdefault("status", "ok")
    normalized_metadata_level = _normalize_metadata_level(metadata_level)
    contract_field, contract_payload, contract_tool_access = _resolve_helper_contract_payload(contract_name)
    resolved_tool_access = tool_access
    if tool_access == "read_only" and contract_tool_access:
        resolved_tool_access = contract_tool_access
    if normalized_metadata_level == "none":
        normalized_payload.pop("operator_surface", None)
        normalized_payload.pop("shared_contract", None)
        normalized_payload.pop("write_contract", None)
        normalized_payload.pop("execution_contract", None)
        return normalized_payload
    if normalized_metadata_level == "compact":
        normalized_payload["operator_surface"] = {
            "tool_name": tool_name,
            "tool_access": resolved_tool_access,
            "contract_name": contract_name,
        }
        if contract_field == "shared_contract":
            normalized_payload["shared_contract"] = {
                "contract_name": contract_name,
                "required_fields": list(contract_payload.get("required_fields") or []),
            }
            normalized_payload.pop("write_contract", None)
            normalized_payload.pop("execution_contract", None)
        elif contract_field == "write_contract":
            normalized_payload["write_contract"] = {
                "contract_name": contract_name,
                "required_inputs": list(contract_payload.get("required_inputs") or []),
                "summary_fields": list(contract_payload.get("summary_fields") or []),
                "operator_tool_access": str(contract_payload.get("operator_tool_access") or resolved_tool_access),
            }
            normalized_payload.pop("shared_contract", None)
            normalized_payload.pop("execution_contract", None)
        else:
            normalized_payload["execution_contract"] = {"contract_name": contract_name}
            normalized_payload.pop("shared_contract", None)
            normalized_payload.pop("write_contract", None)
        return normalized_payload
    operator_surface = build_operator_surface_metadata(
        fact_db_path=fact_db_path,
        artifact_root=artifact_root,
    )
    operator_surface["tool_name"] = tool_name
    operator_surface["tool_access"] = resolved_tool_access
    operator_surface["contract_name"] = contract_name
    normalized_payload["operator_surface"] = operator_surface
    normalized_payload[contract_field] = contract_payload
    for stale_contract_field in {"shared_contract", "write_contract", "execution_contract"} - {contract_field}:
        normalized_payload.pop(stale_contract_field, None)
    return normalized_payload


def _resolve_helper_contract_payload(contract_name: str) -> tuple[str, dict, str]:
    try:
        return "shared_contract", build_shared_contract_payload(contract_name), ""
    except KeyError:
        pass
    try:
        write_contract = build_write_contract_payload(contract_name)
        return "write_contract", write_contract, str(write_contract.get("operator_tool_access") or "")
    except KeyError:
        pass
    execution_contract = build_execution_contract_payload(contract_name)
    return "execution_contract", execution_contract, str(execution_contract.get("operator_tool_access") or "")


def _build_missing_input_payload(contract_name: str) -> dict:
    contract = build_shared_contract_payload(contract_name)
    return {
        "status": "missing_input",
        "missing_input_failure": dict(contract.get("missing_input_failure") or {"status": "missing_input"}),
    }


def _run_required_input_tool(
    raw_value: str,
    *,
    input_name: str,
    tool_name: str,
    contract_name: str,
    fact_db_path: str,
    payload_builder,
) -> dict:
    normalized_value = str(raw_value or "").strip()
    if not normalized_value:
        payload = _build_missing_input_payload(contract_name)
        payload["shared_contract"] = build_shared_contract_payload(contract_name)
        payload["shared_contract"]["required_inputs"] = [input_name]
        payload["missing_input_failure"] = {
            "status": "missing_input",
            "reason": f"{input_name}_required",
        }
        return _attach_helper_contract_metadata(
            payload,
            tool_name=tool_name,
            contract_name=contract_name,
            fact_db_path=fact_db_path,
        )
    return _attach_helper_contract_metadata(
        payload_builder(normalized_value),
        tool_name=tool_name,
        contract_name=contract_name,
        fact_db_path=fact_db_path,
    )


# ---------------------------------------------------------------------------
# World Intelligence entity search tool
# ---------------------------------------------------------------------------

def _build_world_intelligence_entity_search_tool(*, fact_db_path: str, search_handler=None):
    """构造 world intelligence 实体搜索 MCP 工具函数。"""
    from services.app.world_intelligence_entities import search_events_by_entity

    def tool(entity_name: str, limit: int = 20) -> dict:
        """Search world intelligence events by entity name (person, organization, or place).
        Supports both Chinese and English names with automatic normalization
        (e.g., 'Trump' → '特朗普'). Returns linked events sorted by recency."""
        handler = search_handler or search_events_by_entity
        payload = dict(handler(
            fact_db_path,
            entity_name=entity_name,
            limit=limit,
        ))
        return _attach_helper_contract_metadata(
            payload,
            tool_name="world_intelligence_entity_search",
            contract_name=WORLD_INTELLIGENCE_ENTITY_SEARCH_CONTRACT_NAME,
            fact_db_path=fact_db_path,
        )

    return tool


def _build_preview_world_intelligence_batch_actions_tool(
    *,
    fact_db_path: str,
    runtime_config: dict,
    principal_id: str,
    capability_profile: str,
    cockpit_name: str,
    session_id: str,
    preview_handler=None,
):
    """构造情报层批量处置 preview MCP 工具函数。"""

    def tool(
        actions: list[dict] | None = None,
        detail_mode: str = "compact",
        sample_limit: int = 10,
    ) -> dict:
        return _attach_helper_contract_metadata(
            preview_world_intelligence_batch_actions_data(
                runtime_config=runtime_config,
                actions=actions,
                detail_mode=detail_mode,
                sample_limit=sample_limit,
                principal_id=principal_id,
                capability_profile=capability_profile,
                cockpit_name=cockpit_name,
                session_id=session_id,
                preview_handler=preview_handler,
            ),
            tool_name="preview_world_intelligence_batch_actions",
            contract_name=PREVIEW_WORLD_INTELLIGENCE_BATCH_ACTIONS_CONTRACT_NAME,
            fact_db_path=fact_db_path,
            tool_access="preview_only",
        )

    return tool


def _build_preview_world_intelligence_governance_actions_tool(
    *,
    fact_db_path: str,
    runtime_config: dict,
    principal_id: str,
    capability_profile: str,
    cockpit_name: str,
    session_id: str,
    preview_handler=None,
):
    """构造情报治理动作 preview MCP 工具函数。"""

    def tool(actions: list[dict] | None = None) -> dict:
        return _attach_helper_contract_metadata(
            preview_world_intelligence_governance_actions_data(
                runtime_config=runtime_config,
                actions=actions,
                principal_id=principal_id,
                capability_profile=capability_profile,
                cockpit_name=cockpit_name,
                session_id=session_id,
                preview_handler=preview_handler,
            ),
            tool_name="preview_world_intelligence_governance_actions",
            contract_name=PREVIEW_WORLD_INTELLIGENCE_GOVERNANCE_ACTIONS_CONTRACT_NAME,
            fact_db_path=fact_db_path,
            tool_access="approval_request",
        )

    return tool


def _build_execute_approved_world_intelligence_batch_actions_tool(
    *,
    fact_db_path: str,
    runtime_config: dict,
    principal_id: str,
    capability_profile: str,
    cockpit_name: str,
    session_id: str,
    execution_handler=None,
):
    """构造情报层批量处置 execute MCP 工具函数。"""

    def tool(
        request_id: str,
        reviewed_by: str,
        reason: str,
        actions: list[dict] | None = None,
        approval_verdict: dict | None = None,
        execution_lease: dict | None = None,
    ) -> dict:
        return _attach_helper_contract_metadata(
            execute_approved_world_intelligence_batch_actions_data(
                runtime_config=runtime_config,
                request_id=request_id,
                reviewed_by=reviewed_by,
                reason=reason,
                actions=actions,
                approval_verdict=approval_verdict,
                execution_lease=execution_lease,
                principal_id=principal_id,
                capability_profile=capability_profile,
                cockpit_name=cockpit_name,
                session_id=session_id,
                execution_handler=execution_handler,
            ),
            tool_name="execute_approved_world_intelligence_batch_actions",
            contract_name=EXECUTE_APPROVED_WORLD_INTELLIGENCE_BATCH_ACTIONS_CONTRACT_NAME,
            fact_db_path=fact_db_path,
            tool_access="state_write",
        )

    return tool


def _build_execute_approved_world_intelligence_governance_actions_tool(
    *,
    fact_db_path: str,
    runtime_config: dict,
    execution_handler=None,
):
    """构造情报治理动作 execute MCP 工具函数。"""

    def tool(
        request_id: str,
        reviewed_by: str,
        reason: str,
        actions: list[dict] | None = None,
        approval_verdict: dict | None = None,
        execution_lease: dict | None = None,
    ) -> dict:
        return _attach_helper_contract_metadata(
            execute_approved_world_intelligence_governance_actions_data(
                runtime_config=runtime_config,
                request_id=request_id,
                reviewed_by=reviewed_by,
                reason=reason,
                actions=actions,
                approval_verdict=approval_verdict,
                execution_lease=execution_lease,
                execution_handler=execution_handler,
            ),
            tool_name="execute_approved_world_intelligence_governance_actions",
            contract_name=EXECUTE_APPROVED_WORLD_INTELLIGENCE_GOVERNANCE_ACTIONS_CONTRACT_NAME,
            fact_db_path=fact_db_path,
            tool_access="approval_gated_write",
        )

    return tool


def _build_inspect_world_intelligence_governance_action_receipts_tool(
    *,
    fact_db_path: str,
    runtime_config: dict,
    receipts_handler=None,
):
    """构造情报治理动作 receipt MCP 工具函数。"""

    def tool(request_id: str = "", limit: int = 20) -> dict:
        return _attach_helper_contract_metadata(
            inspect_world_intelligence_governance_action_receipts_data(
                runtime_config=runtime_config,
                request_id=request_id,
                limit=limit,
                receipts_handler=receipts_handler,
            ),
            tool_name="inspect_world_intelligence_governance_action_receipts",
            contract_name=WORLD_INTELLIGENCE_GOVERNANCE_ACTION_RECEIPTS_CONTRACT_NAME,
            fact_db_path=fact_db_path,
        )

    return tool


def _build_inspect_world_intelligence_batch_action_receipts_tool(
    *,
    fact_db_path: str,
    runtime_config: dict,
    receipts_handler=None,
):
    """构造情报层批量处置 receipt MCP 工具函数。"""

    def tool(request_id: str = "", limit: int = 20) -> dict:
        return _attach_helper_contract_metadata(
            inspect_world_intelligence_batch_action_receipts_data(
                runtime_config=runtime_config,
                request_id=request_id,
                limit=limit,
                receipts_handler=receipts_handler,
            ),
            tool_name="inspect_world_intelligence_batch_action_receipts",
            contract_name=WORLD_INTELLIGENCE_BATCH_ACTION_RECEIPTS_CONTRACT_NAME,
            fact_db_path=fact_db_path,
        )

    return tool
