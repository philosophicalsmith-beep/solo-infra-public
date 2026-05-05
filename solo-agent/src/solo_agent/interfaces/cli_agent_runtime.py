"""Agent runtime wiring helpers for CLI execution.

This module is part of the legacy runtime freeze zone.
It may build runtime adapters, but new business semantics must not accumulate here.
"""

import inspect

from solo_agent.core.spine_quota import resolve_runtime_quota
import solo_agent.interfaces.cli_operations as _operations


# [KEEP-FROZEN] 兼容适配 helper：只为 handler builder 过滤 monkeypatch/fake 不接受的 kwargs。
def _build_signature_compatible_handler(handler):
    signature = inspect.signature(handler)
    accepts_var_kwargs = any(parameter.kind == inspect.Parameter.VAR_KEYWORD for parameter in signature.parameters.values())
    accepted_kwargs = set(signature.parameters)

    def _invoke(*args, **kwargs):
        if not kwargs or accepts_var_kwargs:
            return handler(*args, **kwargs)
        filtered_kwargs = {key: value for key, value in kwargs.items() if key in accepted_kwargs}
        return handler(*args, **filtered_kwargs)

    return _invoke


# [KEEP-FROZEN] 纯 handler builder：只装配 agent runtime 依赖。
def build_agent_runtime_handlers(
    *,
    load_skill,
    load_profile,
    render_profile_for_prompt,
    BriefingRuntime,
    LlmClient,
    Orchestrator,
    build_agent_user_input,
) -> dict[str, object]:
    return {
        "load_skill": load_skill,
        "load_profile": load_profile,
        "render_profile_for_prompt": render_profile_for_prompt,
        "BriefingRuntime": BriefingRuntime,
        "LlmClient": LlmClient,
        "Orchestrator": Orchestrator,
        "build_agent_user_input": build_agent_user_input,
    }


# [KEEP-FROZEN] 纯 handler builder：只装配 shadow serial runtime 依赖。
def build_shadow_serial_runtime_handlers(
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
    return {
        "prepare_shadow_daily_plan": prepare_shadow_daily_plan,
        "execute_shadow_serial_batches": execute_shadow_serial_batches,
        "serial_batch_handlers": {
            "run_agent_flow": run_agent_flow,
            "compose_shadow_serial_prompt": compose_shadow_serial_prompt,
            "save_trace": save_trace,
            "get_daily_batch_run_audit": get_daily_batch_run_audit,
            "get_daily_window_run_audit": get_daily_window_run_audit,
            "get_cluster_run_audit": get_cluster_run_audit,
            "get_soft_merge_run_audit": get_soft_merge_run_audit,
            "get_soft_merge_judgement_run_audit": get_soft_merge_judgement_run_audit,
            "build_daily_health_summary": build_daily_health_summary,
            "extract_scored_articles": extract_scored_articles,
            "extract_handoff_summary": extract_handoff_summary,
            "extract_preview_item_count": extract_preview_item_count,
        },
        "record_shadow_daily_serial_run": record_shadow_daily_serial_run,
        "build_shadow_parent_commit_plan": _build_signature_compatible_handler(build_shadow_parent_commit_plan),
        "record_shadow_daily_commit_run": record_shadow_daily_commit_run,
        "apply_parent_side_effects": apply_parent_side_effects,
        "parent_side_effect_handlers": {
            "publish": publish_parent_side_effect,
            "readback": readback_parent_side_effect,
            "settlement": settlement_parent_side_effect,
            "archive": archive_parent_side_effect,
            "readiness": parent_side_effect_readiness,
        },
        "render_shadow_serial_summary": render_shadow_serial_summary,
    }


# [KEEP-FROZEN] trace façade builder：只把执行入口映射进 traced runtime handlers。
def build_trace_runtime_handlers(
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
    return {
        "build_run_id": build_run_id,
        "execute_skill_command": lambda runtime_args, runtime_skill, run_id, runtime_config: execute_skill_command(
            runtime_args,
            skill=runtime_skill,
            run_id=run_id,
            config=runtime_config,
            handlers={
                "run_shadow_serial_daily": run_shadow_serial_daily,
                "run_agent_flow": run_agent_flow,
                "run_continuation_flow": run_continuation_flow,
            },
        ),
        "handle_removed_entrypoint": handle_removed_entrypoint,
        "save_trace": save_trace,
        "emit": emit,
        "json_dumps": json_dumps,
        "now": now,
        "time": time,
    }


# [KEEP-FROZEN] CLI bootstrap façade：参数归一化 -> command short-circuit -> traced runtime 转发。
def run_cli_main(args, handlers: dict[str, object]):
    config = handlers["apply_runtime_cli_overrides"](handlers["load_runtime_config"](), args)
    trace_db = config["state"]["fact_db"]
    handlers["init_fact_tables"](trace_db)
    handlers["init_trace_db"](trace_db)

    args = handlers["maybe_build_resume_execution_args"](
        args,
        fact_db_path=trace_db,
        handlers={
            "list_incomplete_runs": handlers["list_incomplete_runs"],
            "validate_execution_args": handlers["validate_execution_args"],
            "emit": handlers["emit"],
        },
    )

    if not getattr(args, "resume_source_run_id", None):
        command_result = handlers["maybe_handle_cli_command"](
            args,
            fact_db_path=trace_db,
            runtime_config=config,
        )
        if command_result is not None:
            handlers["emit"](handlers["json_dumps"](command_result))
            return command_result

    skill = handlers["resolve_skill"](args, matcher=handlers["match_skill_from_prompt"])
    handlers["validate_execution_args"](args, skill=skill)
    return handlers["run_skill_with_trace"](
        args,
        skill=skill,
        config=config,
        trace_db=trace_db,
        handlers=handlers["build_trace_runtime_handlers"](),
    )


# [KEEP-FROZEN] runtime preflight façade：统一把缺失 API key 转成 failure contract。
def _require_agent_api_key(config: dict) -> None:
    if not config["llm"].get("api_key"):
        raise _operations.FailureContractError(
            _operations.build_runtime_failure_contract(
                failure_type="agent_runtime_preflight",
                error_detail="QWEN_API_KEY 未设置，无法运行新 agent 链路",
            )
        )


# [KEEP-FROZEN] max_rounds 解析仍是适配壳，但 shadow serial 默认额度现在优先消费 Spine quota。
# V4.5-DONE: consuming spine.quota_registry for shadow serial max_rounds defaults, while preserving config fallback compatibility.
def _resolve_max_rounds(
    config: dict,
    *,
    precomputed_daily_plan: dict | None,
    serial_handoff_history: list[dict] | None,
) -> int:
    max_rounds = config["agent"]["max_rounds"]
    if precomputed_daily_plan is not None or serial_handoff_history:
        quota_config = resolve_runtime_quota(
            "daily_briefing_dry_run",
            runtime_config=config,
            aliases=("cli_shadow_serial",),
            required_keys=("max_tool_calls",),
        )
        resolved_shadow_rounds = quota_config.get("max_tool_calls")
        if resolved_shadow_rounds not in (None, ""):
            return int(resolved_shadow_rounds)
        return config["agent"].get("shadow_serial_max_rounds", max_rounds)
    return max_rounds


# [KEEP-FROZEN] runtime dependency builder：只负责把 skill/profile/runtime/client/orchestrator 装配到一起。
# [KEEP-FROZEN] 这里直接消费 normalized skill contract，不再持有 profiles_required 默认语义。
def _build_agent_dependencies(
    skill_name: str,
    run_id: str,
    config: dict,
    *,
    dry_run: bool,
    daily_batch_index: int | None,
    precomputed_daily_plan: dict | None,
    serial_handoff_history: list[dict] | None,
    handlers: dict[str, object],
) -> tuple[dict, object]:
    skill = handlers["load_skill"](skill_name, config["paths"]["skills"])
    profile_mode = str(skill.get("prompt_profile_mode", "") or "").strip()
    profile_text = ""
    if profile_mode not in {"none", "subscription_scope"}:
        profile_name = skill["profiles_required"][0]
        profile = handlers["load_profile"](profile_name, config["paths"]["profiles"])
        profile_text = handlers["render_profile_for_prompt"](profile)

    runtime = handlers["BriefingRuntime"](
        config=config,
        skill_name=skill_name,
        run_id=run_id,
        fact_db_path=config["state"]["fact_db"],
        dry_run=dry_run,
        daily_batch_index=daily_batch_index,
        precomputed_daily_plan=precomputed_daily_plan,
        serial_handoff_history=list(serial_handoff_history or []),
    )
    registry = runtime.build_registry()
    client = handlers["LlmClient"](
        api_key=config["llm"]["api_key"],
        base_url=config["llm"]["base_url"],
        model=config["llm"]["model"],
        max_tokens=config["llm"].get("max_tokens"),
        temperature=config["llm"].get("temperature", 0.3),
    )
    orchestrator = handlers["Orchestrator"](
        llm_client=client,
        tool_registry=registry,
        skill=skill,
        profile_text=profile_text,
        run_id=run_id,
        max_rounds=_resolve_max_rounds(
            config,
            precomputed_daily_plan=precomputed_daily_plan,
            serial_handoff_history=serial_handoff_history,
        ),
        token_budget=config["agent"].get("token_budget"),
        runtime_config=config,
    )
    return skill, orchestrator


# [KEEP-FROZEN] continuation preflight façade：只消费 pending tool contract，不引入新业务逻辑。
def _validate_replay_safe_continuation(continuation_entrypoint: dict) -> None:
    pending_tool_contracts = dict(continuation_entrypoint.get("pending_tool_contracts") or {})
    blocked_tools = [
        str((contract or {}).get("tool_name", "") or "").strip()
        for contract in pending_tool_contracts.values()
        if str((contract or {}).get("continuation_mode", "") or "") != "replay_safe"
    ]
    blocked_tools = [tool_name for tool_name in blocked_tools if tool_name]
    if blocked_tools:
        raise _operations.FailureContractError(
            _operations.build_runtime_failure_contract(
                failure_type="continuation_blocked",
                error_detail="当前 continuation executor 仅支持 replay_safe tools，阻塞工具："
                + ", ".join(blocked_tools),
            )
        )

# [KEEP-FROZEN] 纯 adapter：构造 agent runtime 依赖并转发给 Orchestrator.run(...).
def run_agent_flow(
    skill_name: str,
    prompt: str | None,
    run_id: str,
    config: dict,
    *,
    dry_run: bool = False,
    daily_batch_index: int | None = None,
    precomputed_daily_plan: dict | None = None,
    serial_handoff_history: list[dict] | None = None,
    handlers: dict[str, object],
) -> dict:
    """Construct runtime dependencies and run one agent flow."""
    _require_agent_api_key(config)

    _, orchestrator = _build_agent_dependencies(
        skill_name,
        run_id,
        config,
        dry_run=dry_run,
        daily_batch_index=daily_batch_index,
        precomputed_daily_plan=precomputed_daily_plan,
        serial_handoff_history=serial_handoff_history,
        handlers=handlers,
    )
    user_input = handlers["build_agent_user_input"](
        skill_name=skill_name,
        prompt=prompt,
        dry_run=dry_run,
        daily_batch_index=daily_batch_index,
        precomputed_daily_plan=precomputed_daily_plan,
    )
    return orchestrator.run(user_input)

# [KEEP-FROZEN] 纯 adapter：构造 continuation runtime 依赖并转发给 Orchestrator.resume(...).
def run_continuation_flow(
    skill_name: str,
    prompt: str | None,
    run_id: str,
    config: dict,
    *,
    resume_transcript: list[dict] | None,
    resume_recovery_point: dict | None,
    resume_continuation_entrypoint: dict | None,
    resume_tool_state_snapshot: dict | None,
    dry_run: bool = False,
    daily_batch_index: int | None = None,
    handlers: dict[str, object],
) -> dict:
    """Construct runtime dependencies and continue one replay-safe agent flow."""
    _require_agent_api_key(config)

    _ = prompt
    _ = resume_tool_state_snapshot
    continuation_entrypoint = dict(resume_continuation_entrypoint or {})
    _validate_replay_safe_continuation(continuation_entrypoint)

    _, orchestrator = _build_agent_dependencies(
        skill_name,
        run_id,
        config,
        dry_run=dry_run,
        daily_batch_index=daily_batch_index,
        precomputed_daily_plan=None,
        serial_handoff_history=None,
        handlers=handlers,
    )
    return orchestrator.resume(
        transcript=list(resume_transcript or []),
        recovery_point=dict(resume_recovery_point or {}),
        continuation_entrypoint=continuation_entrypoint,
    )
