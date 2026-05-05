"""Runtime shell helpers for traced CLI skill execution."""

import json

import solo_agent.interfaces.cli_operations as _operations


# [KEEP-FROZEN] traced runtime façade：执行入口转发、统一 failure contract、trace ledger 落账。
def run_skill_with_trace(
    args,
    *,
    skill: str,
    config: dict,
    trace_db: str,
    handlers: dict[str, object],
) -> dict:
    """Execute one skill command, handle fallback, and persist one trace row."""
    emit = handlers.get("emit", lambda message: None)
    json_dumps = handlers.get("json_dumps", lambda payload: json.dumps(payload, ensure_ascii=False))
    now = handlers["now"]()
    start = handlers["time"]()
    run_id = handlers["build_run_id"](
        skill,
        daily_shadow_serial_run=False,
        now=now,
    )
    error = None
    result = None
    status = "completed"
    stop_reason = "completed"
    result_summary = "agent flow attempted"
    tool_calls_json = "[]"
    recovery_point_json = "{}"
    transcript_json = "[]"
    continuation_entrypoint_json = "{}"
    tool_state_snapshot_json = "{}"
    resume_context_json = json_dumps(_build_resume_context(args, skill=skill))
    token_input = None
    token_output = None
    round_count = None
    tool_call_count = 0
    current_phase = ""

    try:
        result = handlers["execute_skill_command"](args, skill, run_id, config)
        result_summary = result["final_text"] or result_summary
        tool_calls_json = json_dumps(result["tool_calls"])
        recovery_point_json = json_dumps(result.get("recovery_point", {}))
        transcript_json = json_dumps(result.get("transcript", []))
        continuation_entrypoint_json = json_dumps(result.get("continuation_entrypoint", {}))
        tool_state_snapshot_json = json_dumps(result.get("tool_state_snapshot", {}))
        token_input = result["token_input"]
        token_output = result["token_output"]
        status = str(result.get("status", "completed") or "completed")
        stop_reason = str(result.get("stop_reason", status) or status)
        round_count = result.get("round_count")
        tool_call_count = len(result.get("tool_calls", []))
        current_phase = str(result.get("current_phase", "") or "")
        emit(result["final_text"])
    except Exception as exc:
        failure_contract = None
        if isinstance(exc, _operations.FailureContractError):
            failure_contract = dict(exc.failure_contract)
            error = str(failure_contract.get("error_detail") or exc)
        else:
            error = str(exc)
        status = "failed"
        stop_reason = "exception"
        if args.no_fallback:
            raise
        if failure_contract is None:
            failure_contract = _operations.build_removed_entrypoint_failure_contract(
                skill=skill,
                error=error,
            )
        result_summary = failure_contract["result_summary"]
        _operations.dispatch_runtime_failure_contract(
            handlers=handlers,
            failure_contract=failure_contract,
            emit=emit,
        )
    finally:
        handlers["save_trace"](
            trace_db,
            {
                "run_id": run_id,
                "triggered_at": now.astimezone().isoformat(),
                "skill": skill,
                "trigger_source": _resolve_trigger_source(args),
                "model": config["llm"]["model"],
                "tool_calls_json": tool_calls_json,
                "token_input": token_input,
                "token_output": token_output,
                "duration_ms": int((handlers["time"]() - start) * 1000),
                "result_summary": result_summary,
                "error": error,
                "status": status,
                "stop_reason": stop_reason,
                "recovery_point_json": recovery_point_json,
                "transcript_json": transcript_json,
                "continuation_entrypoint_json": continuation_entrypoint_json,
                "tool_state_snapshot_json": tool_state_snapshot_json,
                "resume_context_json": resume_context_json,
                "round_count": round_count,
                "tool_call_count": tool_call_count,
                "current_phase": current_phase,
            },
        )

    return {
        "run_id": run_id,
        "result": result,
        "error": error,
        "result_summary": result_summary,
    }


# [KEEP-FROZEN] trace payload helper：只为 tracer 构造 resume_context。
# V4.5-MIGRATE: target=skill.resume_contract reason=daily shadow serial 特有字段仍在 runtime shell payload 中显式展开。
def _build_resume_context(args, *, skill: str) -> dict:
    context = {
        "skill": skill,
        "prompt": getattr(args, "prompt", None),
        "dry_run": bool(getattr(args, "dry_run", False)),
        "daily_batch_index": getattr(args, "daily_batch_index", None),
    }
    if getattr(args, "resume_source_run_id", None):
        context.update(
            {
                "resume_source_run_id": getattr(args, "resume_source_run_id", None),
                "resume_mode": getattr(args, "resume_mode", None),
            }
        )
    return context


# [KEEP-FROZEN] trigger provenance helper：只把 CLI 与 CLI-resume 归一化成 trace trigger_source。
def _resolve_trigger_source(args) -> str:
    if getattr(args, "resume_source_run_id", None):
        return "cli-resume"
    return "cli"
