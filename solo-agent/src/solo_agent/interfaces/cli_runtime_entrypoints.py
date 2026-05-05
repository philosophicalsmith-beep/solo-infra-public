"""Direct runtime entrypoints for non-CLI consumers.

这些 helper 直接拼接 runtime modules，而不是绕回 `cli.py` 的 compat shim。
目标是让 control-plane 之类的下游消费面可以跳过 frozen facade。
"""

from __future__ import annotations

from datetime import datetime
import json
import time

from services.app.archive_staging import export_archives
from services.freshrss.client import get_auth_token
from services.freshrss.marker import mark_articles_as_read
from services.telegram.sender import send_message
from solo_agent.core.fact_store import (
    get_cluster_run_audit,
    get_daily_batch_run_audit,
    get_daily_window_run_audit,
    get_soft_merge_judgement_run_audit,
    get_soft_merge_run_audit,
    mark_articles_settled,
    mark_event_clusters_settled_for_articles,
    mark_shadow_daily_commit_archive_result,
    mark_shadow_daily_commit_publish_result,
    mark_shadow_daily_commit_readback_result,
    mark_shadow_daily_commit_settlement_result,
    record_archive_exports,
    record_shadow_daily_commit_run,
    record_shadow_daily_serial_run,
)
from solo_agent.core.llm import LlmClient
from solo_agent.core.orchestrator import Orchestrator
from solo_agent.core.profile_loader import load_profile, render_profile_for_prompt
from solo_agent.core.skill_loader import load_skill
from solo_agent.tools.briefing_tools import (
    BriefingRuntime,
    build_shadow_parent_commit_plan,
    prepare_shadow_daily_plan,
)
from solo_agent.tracing.tracer import save_trace
from solo_agent.interfaces import cli_agent_runtime
from solo_agent.interfaces import cli_operations
from solo_agent.interfaces import cli_parent_dispatch
from solo_agent.interfaces import cli_prompt_runtime
from solo_agent.interfaces import cli_runtime_handler_builders
from solo_agent.interfaces import cli_shadow_parent
from solo_agent.interfaces import cli_shadow_serial
from solo_agent.interfaces import cli_shadow_serial_runtime
from solo_agent.interfaces import cli_shadow_runtime_helpers
from solo_agent.interfaces import cli_execution_contracts


def _build_daily_health_summary(
    cluster_run: dict,
    daily_window_run: dict | None,
    soft_merge_run: dict | None,
    soft_merge_judgement_run: dict | None,
) -> dict:
    """在 Phase DE 退场后，保留串行 shadow 运行依赖的最小健康度摘要。"""

    payloads = [
        dict(cluster_run or {}),
        dict(daily_window_run or {}),
        dict(soft_merge_run or {}),
        dict(soft_merge_judgement_run or {}),
    ]
    attention_keys = {
        "error_count",
        "failed_count",
        "failure_count",
        "hard_failure_count",
        "unresolved_count",
    }
    watch_keys = {
        "warning_count",
        "watch_count",
        "near_miss_count",
    }

    attention_signals: list[str] = []
    watch_signals: list[str] = []
    for payload in payloads:
        if not payload:
            continue
        if str(payload.get("error", "") or "").strip():
            attention_signals.append("error")
        for key in attention_keys:
            try:
                if int(payload.get(key, 0) or 0) > 0:
                    attention_signals.append(key)
            except (TypeError, ValueError):
                continue
        for key in watch_keys:
            try:
                if int(payload.get(key, 0) or 0) > 0:
                    watch_signals.append(key)
            except (TypeError, ValueError):
                continue

    if attention_signals:
        health_state = "attention_required"
    elif watch_signals:
        health_state = "watch"
    else:
        health_state = "stable"
    return {
        "health_state": health_state,
        "signals": sorted(set(attention_signals + watch_signals)),
    }


def _parent_side_effect_readiness(
    fact_db_path: str,
    run_id: str | None = None,
    limit: int = 5,
    output_path: str | None = None,
) -> dict:
    """Phase DE 下线后，为父级副作用分发保留最小可执行 readiness 合同。"""

    del fact_db_path
    del run_id
    del limit
    del output_path
    stable_stage = {
        "health_state": "stable",
        "ready": True,
        "blockers": [],
        "warnings": [],
    }
    return {
        "status": "ok",
        "reason": "",
        "message": "",
        "stage_blocked_by": "none",
        "next_action": "",
        "controller_verdict": "approved",
        "blockers": [],
        "governance": {"status": "ok"},
        "stages": {
            "publish": dict(stable_stage),
            "readback": dict(stable_stage),
            "settlement": dict(stable_stage),
            "archive": dict(stable_stage),
        },
    }


# [MIGRATE-TO-SKILL] archive replay payload enrichment仍带轻微领域语义。
# V4.5-MIGRATE: target=skill.archive_delivery reason=archive replay payload 拼装不应长期滞留在 runtime entrypoint adapter。
def _attach_replay_context(failed_exports: list[dict], replay_results: list[dict]) -> list[dict]:
    failures_by_article_id = {
        item["article_id"]: item
        for item in failed_exports
    }
    enriched: list[dict] = []
    for item in replay_results:
        article_id = item["article_id"]
        original = failures_by_article_id.get(article_id, {})
        enriched.append(
            {
                **item,
                "payload": original.get("payload", {}),
            }
        )
    return enriched


# [KEEP-FROZEN] removed-entrypoint façade：只消费 presentation payload 并退出。
def handle_removed_entrypoint(skill: str, presentation_payload: dict | None = None) -> None:
    payload = dict(presentation_payload or cli_operations.build_removed_entrypoint_presentation_payload(skill))
    print(cli_operations.format_removed_entrypoint_presentation(payload))
    raise SystemExit(1)


# [KEEP-FROZEN] 纯 forwarder：publish side effect 只转发到 parent helper。
def _maybe_apply_parent_publish(
    fact_db_path: str,
    parent_run_id: str,
    commit_plan: dict,
    config: dict,
    apply_parent_publish: bool = False,
) -> dict | None:
    return cli_shadow_parent.maybe_apply_parent_publish(
        fact_db_path=fact_db_path,
        parent_run_id=parent_run_id,
        commit_plan=commit_plan,
        config=config,
        apply_parent_publish=apply_parent_publish,
        handlers={
            "send_message": send_message,
            "mark_shadow_daily_commit_publish_result": mark_shadow_daily_commit_publish_result,
        },
    )


# [KEEP-FROZEN] 纯 forwarder：readback side effect 只转发到 parent helper。
def _maybe_apply_parent_readback(
    fact_db_path: str,
    parent_run_id: str,
    commit_plan: dict,
    config: dict,
    apply_parent_readback: bool = False,
    parent_publish_result: dict | None = None,
) -> dict | None:
    return cli_shadow_parent.maybe_apply_parent_readback(
        fact_db_path=fact_db_path,
        parent_run_id=parent_run_id,
        commit_plan=commit_plan,
        config=config,
        apply_parent_readback=apply_parent_readback,
        parent_publish_result=parent_publish_result,
        handlers={
            "get_auth_token": get_auth_token,
            "mark_articles_as_read": mark_articles_as_read,
            "mark_shadow_daily_commit_readback_result": mark_shadow_daily_commit_readback_result,
        },
    )


# [KEEP-FROZEN] 纯 forwarder：settlement side effect 只转发到 parent helper。
def _maybe_apply_parent_settlement(
    fact_db_path: str,
    parent_run_id: str,
    commit_plan: dict,
    child_batches: list[dict],
    apply_parent_settlement: bool = False,
    parent_publish_result: dict | None = None,
    parent_readback_result: dict | None = None,
) -> dict | None:
    return cli_shadow_parent.maybe_apply_parent_settlement(
        fact_db_path=fact_db_path,
        parent_run_id=parent_run_id,
        commit_plan=commit_plan,
        child_batches=child_batches,
        apply_parent_settlement=apply_parent_settlement,
        parent_publish_result=parent_publish_result,
        parent_readback_result=parent_readback_result,
        handlers={
            "mark_articles_settled": mark_articles_settled,
            "mark_event_clusters_settled_for_articles": mark_event_clusters_settled_for_articles,
            "mark_shadow_daily_commit_settlement_result": mark_shadow_daily_commit_settlement_result,
        },
    )


# [KEEP-FROZEN] 纯 forwarder：archive side effect 只转发到 parent helper。
def _maybe_apply_parent_archive(
    fact_db_path: str,
    parent_run_id: str,
    commit_plan: dict,
    config: dict,
    apply_parent_archive: bool = False,
    parent_publish_result: dict | None = None,
    parent_readback_result: dict | None = None,
    parent_settlement_result: dict | None = None,
) -> dict | None:
    return cli_shadow_parent.maybe_apply_parent_archive(
        fact_db_path=fact_db_path,
        parent_run_id=parent_run_id,
        commit_plan=commit_plan,
        config=config,
        apply_parent_archive=apply_parent_archive,
        parent_publish_result=parent_publish_result,
        parent_readback_result=parent_readback_result,
        parent_settlement_result=parent_settlement_result,
        handlers={
            "export_archives": export_archives,
            "attach_replay_context": _attach_replay_context,
            "record_archive_exports": record_archive_exports,
            "mark_shadow_daily_commit_archive_result": mark_shadow_daily_commit_archive_result,
        },
    )


# [KEEP-FROZEN] 纯 adapter：把 direct entrypoint 调用转发到 cli_agent_runtime.run_agent_flow(...).
def run_agent_flow(
    skill_name: str,
    prompt: str | None,
    run_id: str,
    config: dict,
    dry_run: bool = False,
    daily_batch_index: int | None = None,
    precomputed_daily_plan: dict | None = None,
    serial_handoff_history: list[dict] | None = None,
) -> dict:
    return cli_agent_runtime.run_agent_flow(
        skill_name,
        prompt,
        run_id,
        config,
        dry_run=dry_run,
        daily_batch_index=daily_batch_index,
        precomputed_daily_plan=precomputed_daily_plan,
        serial_handoff_history=serial_handoff_history,
        handlers=cli_runtime_handler_builders.build_agent_runtime_entrypoint_handlers(
            load_skill=load_skill,
            load_profile=load_profile,
            render_profile_for_prompt=render_profile_for_prompt,
            BriefingRuntime=BriefingRuntime,
            LlmClient=LlmClient,
            Orchestrator=Orchestrator,
            build_agent_user_input=cli_prompt_runtime.build_agent_user_input,
        ),
    )


# [KEEP-FROZEN] 纯 adapter：把 continuation entrypoint 调用转发到 cli_agent_runtime.run_continuation_flow(...).
def run_continuation_flow(
    skill_name: str,
    prompt: str | None,
    run_id: str,
    config: dict,
    dry_run: bool = False,
    daily_batch_index: int | None = None,
    resume_transcript: list[dict] | None = None,
    resume_recovery_point: dict | None = None,
    resume_continuation_entrypoint: dict | None = None,
    resume_tool_state_snapshot: dict | None = None,
) -> dict:
    return cli_agent_runtime.run_continuation_flow(
        skill_name,
        prompt,
        run_id,
        config,
        dry_run=dry_run,
        daily_batch_index=daily_batch_index,
        resume_transcript=resume_transcript,
        resume_recovery_point=resume_recovery_point,
        resume_continuation_entrypoint=resume_continuation_entrypoint,
        resume_tool_state_snapshot=resume_tool_state_snapshot,
        handlers=cli_runtime_handler_builders.build_agent_runtime_entrypoint_handlers(
            load_skill=load_skill,
            load_profile=load_profile,
            render_profile_for_prompt=render_profile_for_prompt,
            BriefingRuntime=BriefingRuntime,
            LlmClient=LlmClient,
            Orchestrator=Orchestrator,
            build_agent_user_input=cli_prompt_runtime.build_agent_user_input,
        ),
    )


# [KEEP-FROZEN] 纯 adapter：把 shadow serial entrypoint 调用转发到 serial runtime façade。
def run_shadow_serial_daily(
    prompt: str | None,
    parent_run_id: str,
    config: dict,
    requested_batch_count: int | None,
    max_cumulative_tokens: int | None = None,
    apply_parent_publish: bool = False,
    apply_parent_readback: bool = False,
    apply_parent_settlement: bool = False,
    apply_parent_archive: bool = False,
) -> dict:
    return cli_shadow_serial_runtime.run_shadow_serial_daily(
        prompt=prompt,
        parent_run_id=parent_run_id,
        config=config,
        requested_batch_count=requested_batch_count,
        max_cumulative_tokens=max_cumulative_tokens,
        apply_parent_publish=apply_parent_publish,
        apply_parent_readback=apply_parent_readback,
        apply_parent_settlement=apply_parent_settlement,
        apply_parent_archive=apply_parent_archive,
        handlers=cli_runtime_handler_builders.build_shadow_serial_runtime_entrypoint_handlers(
            prepare_shadow_daily_plan=prepare_shadow_daily_plan,
            execute_shadow_serial_batches=cli_shadow_serial.execute_shadow_serial_batches,
            run_agent_flow=run_agent_flow,
            compose_shadow_serial_prompt=cli_shadow_runtime_helpers.compose_shadow_serial_prompt,
            save_trace=save_trace,
            get_daily_batch_run_audit=get_daily_batch_run_audit,
            get_daily_window_run_audit=get_daily_window_run_audit,
            get_cluster_run_audit=get_cluster_run_audit,
            get_soft_merge_run_audit=get_soft_merge_run_audit,
            get_soft_merge_judgement_run_audit=get_soft_merge_judgement_run_audit,
            build_daily_health_summary=_build_daily_health_summary,
            extract_scored_articles=cli_shadow_runtime_helpers.extract_scored_articles,
            extract_handoff_summary=cli_shadow_runtime_helpers.extract_handoff_summary,
            extract_preview_item_count=cli_shadow_runtime_helpers.extract_preview_item_count,
            record_shadow_daily_serial_run=record_shadow_daily_serial_run,
            build_shadow_parent_commit_plan=build_shadow_parent_commit_plan,
            record_shadow_daily_commit_run=record_shadow_daily_commit_run,
            apply_parent_side_effects=cli_parent_dispatch.apply_parent_side_effects,
            publish_parent_side_effect=_maybe_apply_parent_publish,
            readback_parent_side_effect=_maybe_apply_parent_readback,
            settlement_parent_side_effect=_maybe_apply_parent_settlement,
            archive_parent_side_effect=_maybe_apply_parent_archive,
            parent_side_effect_readiness=_parent_side_effect_readiness,
            render_shadow_serial_summary=cli_shadow_parent.render_shadow_serial_summary,
        ),
    )


# [KEEP-FROZEN] trace handler builder：只装配 direct entrypoint 依赖，不做域判断。
def build_trace_runtime_handlers(*, emit=None, json_dumps=None) -> dict[str, object]:
    return cli_runtime_handler_builders.build_trace_runtime_entrypoint_handlers(
        build_run_id=cli_execution_contracts.build_run_id,
        execute_skill_command=cli_execution_contracts.execute_skill_command,
        run_shadow_serial_daily=run_shadow_serial_daily,
        run_agent_flow=run_agent_flow,
        run_continuation_flow=run_continuation_flow,
        handle_removed_entrypoint=handle_removed_entrypoint,
        save_trace=save_trace,
        emit=emit or (lambda _message: None),
        json_dumps=json_dumps or (lambda payload: json.dumps(payload, ensure_ascii=False)),
        now=datetime.now,
        time=time.time,
    )


__all__ = [
    "build_trace_runtime_handlers",
    "handle_removed_entrypoint",
    "run_agent_flow",
    "run_continuation_flow",
    "run_shadow_serial_daily",
]
