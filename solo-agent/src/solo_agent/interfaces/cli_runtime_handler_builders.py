"""Direct runtime entrypoint handler builders.

抽离 `cli_runtime_entrypoints.py` 中的 wiring 细节，保持 entrypoint 本身只做转发。
"""

from __future__ import annotations

import solo_agent.interfaces.cli_agent_runtime as cli_agent_runtime


def build_agent_runtime_entrypoint_handlers(
    *,
    load_skill,
    load_profile,
    render_profile_for_prompt,
    BriefingRuntime,
    LlmClient,
    Orchestrator,
    build_agent_user_input,
) -> dict[str, object]:
    return cli_agent_runtime.build_agent_runtime_handlers(
        load_skill=load_skill,
        load_profile=load_profile,
        render_profile_for_prompt=render_profile_for_prompt,
        BriefingRuntime=BriefingRuntime,
        LlmClient=LlmClient,
        Orchestrator=Orchestrator,
        build_agent_user_input=build_agent_user_input,
    )


def build_shadow_serial_runtime_entrypoint_handlers(
    *,
    prepare_shadow_daily_plan,
    execute_shadow_serial_batches,
    run_agent_flow,
    compose_shadow_serial_prompt,
    save_trace,
    get_daily_batch_run_audit,
    get_daily_window_run_audit,
    get_cluster_run_audit,
    get_soft_merge_run_audit,
    get_soft_merge_judgement_run_audit,
    build_daily_health_summary,
    extract_scored_articles,
    extract_handoff_summary,
    extract_preview_item_count,
    record_shadow_daily_serial_run,
    build_shadow_parent_commit_plan,
    record_shadow_daily_commit_run,
    apply_parent_side_effects,
    publish_parent_side_effect,
    readback_parent_side_effect,
    settlement_parent_side_effect,
    archive_parent_side_effect,
    parent_side_effect_readiness,
    render_shadow_serial_summary,
) -> dict[str, object]:
    return cli_agent_runtime.build_shadow_serial_runtime_handlers(
        prepare_shadow_daily_plan=prepare_shadow_daily_plan,
        execute_shadow_serial_batches=execute_shadow_serial_batches,
        run_agent_flow=run_agent_flow,
        compose_shadow_serial_prompt=compose_shadow_serial_prompt,
        save_trace=save_trace,
        get_daily_batch_run_audit=get_daily_batch_run_audit,
        get_daily_window_run_audit=get_daily_window_run_audit,
        get_cluster_run_audit=get_cluster_run_audit,
        get_soft_merge_run_audit=get_soft_merge_run_audit,
        get_soft_merge_judgement_run_audit=get_soft_merge_judgement_run_audit,
        build_daily_health_summary=build_daily_health_summary,
        extract_scored_articles=extract_scored_articles,
        extract_handoff_summary=extract_handoff_summary,
        extract_preview_item_count=extract_preview_item_count,
        record_shadow_daily_serial_run=record_shadow_daily_serial_run,
        build_shadow_parent_commit_plan=build_shadow_parent_commit_plan,
        record_shadow_daily_commit_run=record_shadow_daily_commit_run,
        apply_parent_side_effects=apply_parent_side_effects,
        publish_parent_side_effect=publish_parent_side_effect,
        readback_parent_side_effect=readback_parent_side_effect,
        settlement_parent_side_effect=settlement_parent_side_effect,
        archive_parent_side_effect=archive_parent_side_effect,
        parent_side_effect_readiness=parent_side_effect_readiness,
        render_shadow_serial_summary=render_shadow_serial_summary,
    )


def build_trace_runtime_entrypoint_handlers(
    *,
    build_run_id,
    execute_skill_command,
    run_shadow_serial_daily,
    run_agent_flow,
    run_continuation_flow,
    handle_removed_entrypoint,
    save_trace,
    emit,
    json_dumps,
    now,
    time,
) -> dict[str, object]:
    return cli_agent_runtime.build_trace_runtime_handlers(
        build_run_id=build_run_id,
        execute_skill_command=execute_skill_command,
        run_shadow_serial_daily=run_shadow_serial_daily,
        run_agent_flow=run_agent_flow,
        run_continuation_flow=run_continuation_flow,
        handle_removed_entrypoint=handle_removed_entrypoint,
        save_trace=save_trace,
        emit=emit,
        json_dumps=json_dumps,
        now=now,
        time=time,
    )
