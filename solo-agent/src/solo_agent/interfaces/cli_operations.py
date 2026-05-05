"""Operational CLI routing helpers for maintenance-style commands.

[V4.5 Freeze]
- This shell is frozen as operational routing only.
- Resume/failure/maintenance contracts may be adapted here, but new business semantics must not grow here.
"""

import argparse
from datetime import datetime
import inspect
import shlex

from services.spine.resume_policy import classify_resume_candidates
from solo_agent.core.legacy_registry import get_legacy_entrypoint

OPERATION_ARGUMENTS = (
    ("--resume-run", {"action": "store_true", "help": "基于指定 incomplete trace 做受控恢复；当前支持入口重跑，以及普通 agent flow 的 replay-safe transcript continuation"}),
    ("--replay-archive-failures", {"action": "store_true", "help": "重放失败的归档导出，不重跑简报"}),
)


class FailureContractError(Exception):
    """Exception wrapper carrying one normalized runtime failure contract."""

    def __init__(self, failure_contract: dict):
        self.failure_contract = dict(failure_contract)
        super().__init__(
            str(
                self.failure_contract.get("error_detail")
                or self.failure_contract.get("operator_message")
                or self.failure_contract.get("result_summary")
                or "runtime failure"
            )
        )


def build_runtime_failure_contract(*, failure_type: str, error_detail: str, skill: str | None = None) -> dict:
    result_summary = "agent flow failed; unified failure contract invoked"
    operator_message = f"[solo-agent] 运行失败：{error_detail}"

    if failure_type == "removed_entrypoint":
        operator_message = f"[solo-agent] 新链路失败；legacy fallback 已移除：{error_detail}"
    elif failure_type == "resume_preflight":
        result_summary = "resume run failed; unified failure contract invoked"
        operator_message = f"[solo-agent] resume-run 当前不可执行：{error_detail}"
    elif failure_type == "unsupported_skill":
        result_summary = "skill resolution failed; unified failure contract invoked"
        operator_message = f"[solo-agent] skill 解析失败：{error_detail}"
    elif failure_type == "agent_runtime_preflight":
        operator_message = f"[solo-agent] 新链路缺少运行前提：{error_detail}"
    elif failure_type == "continuation_blocked":
        operator_message = f"[solo-agent] transcript continuation 当前不可执行：{error_detail}"

    contract = {
        "failure_type": failure_type,
        "result_summary": result_summary,
        "operator_message": operator_message,
        "error_detail": error_detail,
    }
    if failure_type == "removed_entrypoint" and skill:
        contract.update(
            {
                "handler_name": "handle_removed_entrypoint",
                "handler_args": (skill,),
                "handler_kwargs": {
                    "presentation_payload": build_removed_entrypoint_presentation_payload(skill),
                },
            }
        )
    return contract


def raise_failure_contract(failure_contract: dict) -> None:
    raise SystemExit(str(failure_contract.get("operator_message") or failure_contract.get("result_summary") or "runtime failure"))


def register_arguments(parser: argparse.ArgumentParser) -> None:
    """Register operational flags onto the main CLI parser."""
    for option, kwargs in OPERATION_ARGUMENTS:
        parser.add_argument(option, **kwargs)


def build_cli_command_contracts(
    args: argparse.Namespace,
    *,
    fact_db_path: str,
    runtime_config: dict,
    handlers: dict[str, object],
) -> tuple[dict, ...]:
    """Build the frozen ordered command-dispatch contracts for the top-level CLI facade."""
    contracts = [
        {
            "handler_name": "taskforge",
            "handler_args": (args,),
            "handler_kwargs": {
                "fact_db_path": fact_db_path,
                "telegram_config": runtime_config.get("telegram", {}),
                "human_notes_path": runtime_config.get("state", {}).get("human_notes", ""),
            },
        },
        {
            "handler_name": "pre_audit",
            "handler_args": (args,),
            "handler_kwargs": {
                "fact_db_path": fact_db_path,
                "runtime_config": runtime_config,
                "handlers": {
                    "replay_archive_failures": handlers["replay_archive_failures"],
                },
            },
        },
        {
            "handler_name": "audits",
            "handler_args": (args,),
            "handler_kwargs": {
                "fact_db_path": fact_db_path,
                "handlers": {
                    "snapshot_backlog": handlers["snapshot_backlog"],
                    "incomplete_trace_audit": handlers["incomplete_trace_audit"],
                },
            },
        },
    ]
    if "phase_de" in handlers:
        contracts.insert(
            4,
            {
                "handler_name": "phase_de",
                "handler_args": (args,),
                "handler_kwargs": {
                    "fact_db_path": fact_db_path,
                    "runtime_config": runtime_config,
                    "handlers": {
                        "daily_health_audit": handlers["daily_health_audit"],
                        "v2_eval_summary": handlers["v2_eval_summary"],
                        "v2_risky_pairs": handlers["v2_risky_pairs"],
                        "v2_cutover_readiness": handlers["v2_cutover_readiness"],
                        "v2_event_cluster_benchmark_gate": handlers["v2_event_cluster_benchmark_gate"],
                        "v2_event_cluster_trial_gate": handlers["v2_event_cluster_trial_gate"],
                        "v2_production_trial_preflight": handlers["v2_production_trial_preflight"],
                        "v2_production_trial_review_artifact": handlers["v2_production_trial_review_artifact"],
                        "v2_parent_side_effect_readiness": handlers["v2_parent_side_effect_readiness"],
                        "v2_observation_snapshot": handlers["v2_observation_snapshot"],
                        "v2_relation_residuals": handlers["v2_relation_residuals"],
                        "v2_duplicate_replay": handlers["v2_duplicate_replay"],
                        "v2_relation_replay": handlers["v2_relation_replay"],
                        "v2_suspicious_incrementals": handlers["v2_suspicious_incrementals"],
                        "v2_watchlist_registry": handlers["v2_watchlist_registry"],
                        "v2_relation_llm_summary": handlers["v2_relation_llm_summary"],
                        "v2_relation_llm_disagreements": handlers["v2_relation_llm_disagreements"],
                        "v2_relation_llm_prompt_compare": handlers["v2_relation_llm_prompt_compare"],
                        "v2_relation_llm_prompt_compare_summary": handlers["v2_relation_llm_prompt_compare_summary"],
                        "v2_relation_llm_prompt_upgrade_readiness": handlers["v2_relation_llm_prompt_upgrade_readiness"],
                        "v2_role_simulation": handlers["v2_role_simulation"],
                        "v2_role_diff_review": handlers["v2_role_diff_review"],
                        "v2_role_diff_stability": handlers["v2_role_diff_stability"],
                        "v2_role_cutover_candidates": handlers["v2_role_cutover_candidates"],
                        "v2_role_cutover_readiness": handlers["v2_role_cutover_readiness"],
                        "v2_role_cutover_observation": handlers["v2_role_cutover_observation"],
                    },
                },
            },
        )
    return tuple(contracts)


def invoke_cli_command_contracts(command_contracts: tuple[dict, ...], *, handlers: dict[str, object]) -> dict | None:
    """Invoke frozen ordered command contracts and stop after the first match."""
    for command_contract in command_contracts:
        handler = handlers[command_contract["handler_name"]]
        result = handler(*command_contract["handler_args"], **command_contract["handler_kwargs"])
        if result is not None:
            return result
    return None


def build_execution_route_contract(
    args: argparse.Namespace,
    *,
    skill: str,
    run_id: str,
    config: dict,
) -> dict:
    """Build one normalized dispatch contract for the frozen runtime shell."""
    if getattr(args, "resume_mode", None) == "continue_from_transcript":
        return {
            "mode": "continuation",
            "handler_name": "run_continuation_flow",
            "handler_args": (skill, args.prompt, run_id, config),
            "handler_kwargs": {
                "dry_run": args.dry_run,
                "daily_batch_index": args.daily_batch_index,
                "resume_transcript": getattr(args, "resume_transcript", None),
                "resume_recovery_point": getattr(args, "resume_recovery_point", None),
                "resume_continuation_entrypoint": getattr(args, "resume_continuation_entrypoint", None),
                "resume_tool_state_snapshot": getattr(args, "resume_tool_state_snapshot", None),
            },
        }

    return {
        "mode": "agent_flow",
        "handler_name": "run_agent_flow",
        "handler_args": (skill, args.prompt, run_id, config),
        "handler_kwargs": {
            "dry_run": args.dry_run,
            "daily_batch_index": args.daily_batch_index,
        },
    }


def invoke_execution_route_contract(route_contract: dict, *, handlers: dict[str, object]) -> dict:
    """Invoke the normalized execution route contract using the provided frozen handlers."""
    handler = handlers[route_contract["handler_name"]]
    return handler(*route_contract["handler_args"], **route_contract["handler_kwargs"])


def build_removed_entrypoint_failure_contract(*, skill: str, error: str) -> dict:
    """Build the only runtime failure contract still honored by the frozen shell."""
    return build_runtime_failure_contract(
        failure_type="removed_entrypoint",
        skill=skill,
        error_detail=error,
    )


def invoke_failure_contract(*, handlers: dict[str, object], failure_contract: dict) -> None:
    """Invoke the normalized removed-entrypoint contract using the provided handlers."""
    handler_name = str(failure_contract.get("handler_name", "") or "").strip()
    handler_args = tuple(failure_contract.get("handler_args") or ())
    handler_kwargs = dict(failure_contract.get("handler_kwargs") or {})
    handler = handlers[handler_name]
    if not handler_kwargs:
        handler(*handler_args)
        return

    signature = inspect.signature(handler)
    accepts_var_kwargs = any(parameter.kind == inspect.Parameter.VAR_KEYWORD for parameter in signature.parameters.values())
    if accepts_var_kwargs:
        handler(*handler_args, **handler_kwargs)
        return

    accepted_kwargs = {
        key: value
        for key, value in handler_kwargs.items()
        if key in signature.parameters
    }
    handler(*handler_args, **accepted_kwargs)


def dispatch_runtime_failure_contract(
    *,
    handlers: dict[str, object],
    failure_contract: dict,
    emit=None,
) -> None:
    """Dispatch one normalized runtime failure contract through the frozen shell surface."""
    emitter = emit or (lambda message: None)
    operator_message = str(
        failure_contract.get("operator_message")
        or failure_contract.get("result_summary")
        or ""
    )
    if operator_message:
        emitter(operator_message)
    if failure_contract.get("handler_name"):
        invoke_failure_contract(handlers=handlers, failure_contract=failure_contract)
        return
    raise_failure_contract(failure_contract)


def build_resume_execution_args_contract(
    *,
    base_args: argparse.Namespace,
    trace_row: dict,
    resume_strategy: dict,
) -> argparse.Namespace:
    """Build one normalized resumed argparse namespace from the frozen resume strategy contract."""
    trace = dict(trace_row or {})
    resume_context = dict(trace.get("resume_context") or {})
    operator_mode = str(resume_strategy.get("operator_resume_mode") or "").strip() or "restart_from_entrypoint"

    resumed_args = argparse.Namespace(**vars(base_args))
    resumed_args.resume_run = False
    resumed_args.skill = str(resume_context.get("skill", "") or "").strip()
    resumed_args.prompt = resume_context.get("prompt")
    resumed_args.dry_run = bool(resume_context.get("dry_run", False))
    resumed_args.daily_batch_index = resume_context.get("daily_batch_index")
    resumed_args.resume_source_run_id = str(trace.get("run_id", "") or "")
    resumed_args.resume_mode = operator_mode
    resumed_args.resume_stop_reason = str(trace.get("stop_reason", "") or "")
    resumed_args.resume_current_phase = str(
        (trace.get("recovery_point") or {}).get("current_phase")
        or trace.get("current_phase", "")
        or ""
    )
    resumed_args.resume_transcript = None
    resumed_args.resume_recovery_point = None
    resumed_args.resume_continuation_entrypoint = None
    resumed_args.resume_tool_state_snapshot = None

    if operator_mode == "restart_from_entrypoint":
        restart_args = dict(resume_strategy.get("restart_plan") or {})
        resumed_args.prompt = restart_args.get("prompt")
        resumed_args.dry_run = bool(restart_args.get("dry_run", False))
        resumed_args.daily_batch_index = restart_args.get("daily_batch_index")
        resumed_args.resume_source_run_id = str(restart_args.get("resume_source_run_id", "") or "")
        resumed_args.resume_mode = str(restart_args.get("resume_mode", "restart_from_entrypoint") or "restart_from_entrypoint")
        resumed_args.resume_stop_reason = str(restart_args.get("resume_stop_reason", "") or "")
        resumed_args.resume_current_phase = str(restart_args.get("resume_current_phase", "") or "")
        return resumed_args

    if operator_mode == "continue_from_transcript":
        resumed_args.resume_transcript = list(trace.get("transcript") or [])
        resumed_args.resume_recovery_point = dict(trace.get("recovery_point") or {})
        resumed_args.resume_continuation_entrypoint = dict(trace.get("continuation_entrypoint") or {})
        resumed_args.resume_tool_state_snapshot = dict(trace.get("tool_state_snapshot") or {})

    return resumed_args


def maybe_build_resume_execution_args(
    args: argparse.Namespace,
    *,
    fact_db_path: str,
    handlers: dict[str, object] | None = None,
) -> argparse.Namespace:
    """Rewrite CLI args for a controlled restart from one incomplete trace."""
    if not getattr(args, "resume_run", False):
        return args
    if not getattr(args, "run_id", None):
        raise_failure_contract(
            build_runtime_failure_contract(
                failure_type="resume_preflight",
                error_detail="--resume-run 当前必须与 --run-id 一起使用",
            )
        )

    command_handlers = dict(handlers or {})
    list_incomplete_runs = command_handlers["list_incomplete_runs"]
    validate_execution_args = command_handlers.get("validate_execution_args")
    inspect_execution_args = command_handlers.get("inspect_execution_args")
    emit = command_handlers.get("emit", lambda message: None)

    rows = list_incomplete_runs(fact_db_path, run_id=args.run_id, limit=1)
    if not rows:
        raise_failure_contract(
            build_runtime_failure_contract(
                failure_type="resume_preflight",
                error_detail=f"--resume-run 未找到 incomplete trace: {args.run_id}",
            )
        )

    trace_row = dict(rows[0])
    if not trace_row.get("resume_context_recorded") or not trace_row.get("recovery_point_recorded"):
        raise_failure_contract(
            build_runtime_failure_contract(
                failure_type="resume_preflight",
                error_detail="--resume-run 对应 trace 缺少 resume_context 或 recovery_point，无法安全重建入口",
            )
        )

    resume_candidate_loader = command_handlers.get("list_resume_recovery_candidates")
    resume_candidate = None
    if resume_candidate_loader is None:
        try:
            from solo_agent.tracing.tracer import list_resume_recovery_candidates as resume_candidate_loader
        except Exception:
            resume_candidate_loader = None
    if resume_candidate_loader is not None:
        try:
            candidates = list(
                resume_candidate_loader(
                    fact_db_path,
                    run_id=args.run_id,
                    limit=1,
                )
                or []
            )
        except Exception:
            candidates = []
        if candidates:
            resume_candidate = dict(candidates[0])

    resume_strategy = build_resume_strategy(
        {
            **trace_row,
            "resume_policy_candidate": resume_candidate,
            "resume_policy_now": datetime.now().astimezone().replace(microsecond=0),
        },
        inspect_execution_args=inspect_execution_args or _build_inspect_execution_args_fallback(validate_execution_args),
    )
    if resume_strategy["operator_resume_status"] != "ready":
        error_parts = []
        if resume_strategy["restart_blockers"]:
            error_parts.append(f"restart blockers: {','.join(resume_strategy['restart_blockers'])}")
        if resume_strategy["restart_validation_blockers"]:
            error_parts.append(
                "restart validation blockers: "
                + ",".join(resume_strategy["restart_validation_blockers"])
            )
        if resume_strategy["continuation_blockers"]:
            error_parts.append(
                "continuation blockers: " + ",".join(resume_strategy["continuation_blockers"])
            )
        if resume_strategy["operator_resume_blockers"]:
            error_parts.append(
                "operator blockers: " + ",".join(resume_strategy["operator_resume_blockers"])
            )
        raise_failure_contract(
            build_runtime_failure_contract(
                failure_type="resume_preflight",
                error_detail="--resume-run 对应 trace 当前不可安全恢复，" + "; ".join(error_parts),
            )
        )

    resumed_args = build_resume_execution_args_contract(
        base_args=args,
        trace_row=trace_row,
        resume_strategy=resume_strategy,
    )
    skill = str(getattr(resumed_args, "skill", "") or "").strip()

    if validate_execution_args is not None:
        validate_execution_args(resumed_args, skill=skill)

    emit(
        format_resume_execution_preview(
            build_resume_execution_preview_payload(
                resume_strategy=resume_strategy,
                resumed_args=resumed_args,
            )
        )
    )
    return resumed_args


def build_resume_strategy(trace_row: dict, *, inspect_execution_args=None) -> dict:
    restart_plan = build_restart_plan(trace_row, inspect_execution_args=inspect_execution_args)
    continuation_plan = _build_continuation_plan(trace_row)
    resume_policy_gate = _build_resume_policy_gate(trace_row)

    available_resume_modes: list[str] = []
    if continuation_plan["continuation_ready"] and resume_policy_gate["resume_policy_status"] == "ready":
        available_resume_modes.append("continue_from_transcript")
    if restart_plan["restart_preflight_ready"] and resume_policy_gate["resume_policy_status"] == "ready":
        available_resume_modes.append("restart_from_entrypoint")

    preferred_resume_mode = ""
    if continuation_plan["continuation_ready"]:
        preferred_resume_mode = "continue_from_transcript"
    elif restart_plan["restart_preflight_ready"]:
        preferred_resume_mode = "restart_from_entrypoint"

    operator_resume = _build_operator_resume_contract(
        preferred_resume_mode=preferred_resume_mode,
        restart_plan=restart_plan,
        continuation_plan=continuation_plan,
        trace_row=trace_row,
        resume_policy_gate=resume_policy_gate,
    )

    return {
        "resume_strategy_status": "ready" if available_resume_modes else "blocked",
        "preferred_resume_mode": preferred_resume_mode,
        "available_resume_modes": available_resume_modes,
        "restart_ready": restart_plan["restart_ready"],
        "restart_preflight_ready": restart_plan["restart_preflight_ready"],
        "restart_blockers": restart_plan["restart_blockers"],
        "restart_validation_blockers": restart_plan["restart_validation_blockers"],
        "restart_validation_errors": restart_plan["restart_validation_errors"],
        "restart_plan": restart_plan["restart_args"],
        "restart_command_preview": restart_plan["restart_command_preview"],
        "restart_preview_payload": restart_plan["restart_preview_payload"],
        "continuation_ready": continuation_plan["continuation_ready"],
        "continuation_blockers": continuation_plan["continuation_blockers"],
        "continuation_plan": continuation_plan["continuation_plan"],
        "resume_policy_status": resume_policy_gate["resume_policy_status"],
        "resume_policy_decision": resume_policy_gate["resume_policy_decision"],
        "resume_policy_reason_codes": resume_policy_gate["resume_policy_reason_codes"],
        "resume_policy_retry_count": resume_policy_gate["resume_policy_retry_count"],
        "resume_policy_age_minutes": resume_policy_gate["resume_policy_age_minutes"],
        "resume_policy_cooldown_remaining_minutes": resume_policy_gate["resume_policy_cooldown_remaining_minutes"],
        "operator_resume_status": operator_resume["operator_resume_status"],
        "operator_resume_mode": operator_resume["operator_resume_mode"],
        "operator_resume_reason": operator_resume["operator_resume_reason"],
        "operator_resume_scope": operator_resume["operator_resume_scope"],
        "operator_resume_is_fallback": operator_resume["operator_resume_is_fallback"],
        "operator_resume_blockers": operator_resume["operator_resume_blockers"],
        "operator_resume_command_preview": operator_resume["operator_resume_command_preview"],
        "operator_resume_preview_payload": operator_resume["operator_resume_preview_payload"],
    }


def build_restart_plan(trace_row: dict, *, inspect_execution_args=None) -> dict:
    trace = dict(trace_row or {})
    resume_context = dict(trace.get("resume_context") or {})
    recovery_point = dict(trace.get("recovery_point") or {})
    resume_context_recorded = bool(trace.get("resume_context_recorded", bool(resume_context)))
    recovery_point_recorded = bool(trace.get("recovery_point_recorded", bool(recovery_point)))
    blockers = [
        str(blocker or "").strip()
        for blocker in list(trace.get("restart_blockers") or [])
        if str(blocker or "").strip()
    ]
    if not resume_context_recorded and "resume_context_missing" not in blockers:
        blockers.append("resume_context_missing")
    if not recovery_point_recorded and "recovery_point_missing" not in blockers:
        blockers.append("recovery_point_missing")

    skill = str(resume_context.get("skill", "") or "").strip()
    if not skill and "resume_skill_missing" not in blockers:
        blockers.append("resume_skill_missing")

    if blockers:
        return {
            "restart_ready": False,
            "restart_blockers": blockers,
            "restart_args": None,
            "restart_command_preview": "",
            "restart_preview_payload": {},
            "restart_validation_errors": [],
            "restart_validation_blockers": [],
            "restart_preflight_ready": False,
        }

    restart_args = {
        "skill": skill,
        "prompt": resume_context.get("prompt"),
        "dry_run": bool(resume_context.get("dry_run", False)),
        "daily_batch_index": resume_context.get("daily_batch_index"),
        "resume_source_run_id": str(trace.get("run_id", "") or ""),
        "resume_mode": "restart_from_entrypoint",
        "resume_stop_reason": str(trace.get("stop_reason", "") or ""),
        "resume_current_phase": str(
            recovery_point.get("current_phase") or trace.get("current_phase", "") or ""
        ),
    }
    validation_errors: list[dict[str, str]] = []
    if inspect_execution_args is not None:
        inspection = inspect_execution_args(_restart_args_namespace(restart_args), skill=skill)
        validation_errors = [
            {
                "code": str(error.get("code", "") or "").strip(),
                "message": str(error.get("message", "") or "").strip(),
            }
            for error in list((inspection or {}).get("errors") or [])
            if str(error.get("code", "") or "").strip()
        ]
    validation_blockers = [error["code"] for error in validation_errors]

    restart_preview_payload = build_restart_preview_payload(restart_args)

    return {
        "restart_ready": True,
        "restart_blockers": [],
        "restart_args": restart_args,
        "restart_command_preview": restart_preview_payload["command"]["text"],
        "restart_preview_payload": restart_preview_payload,
        "restart_validation_errors": validation_errors,
        "restart_validation_blockers": validation_blockers,
        "restart_preflight_ready": not validation_blockers,
    }


def build_command_preview_payload(command_parts: list[str]) -> dict:
    argv = [str(part) for part in command_parts if str(part or "").strip()]
    return {
        "argv": argv,
        "text": " ".join(shlex.quote(part) for part in argv),
    }


def build_restart_preview_payload(restart_args: dict) -> dict:
    command = ["solo-agent", "--skill", str(restart_args.get("skill", "") or "")]
    prompt = restart_args.get("prompt")
    if prompt is not None:
        command.extend(["--prompt", str(prompt)])
    if restart_args.get("dry_run"):
        command.append("--dry-run")
    if restart_args.get("daily_batch_index") is not None:
        command.extend(["--daily-batch-index", str(restart_args.get("daily_batch_index"))])
    return {
        "preview_type": "restart_from_entrypoint",
        "headline": "[solo-agent] resume-run 将按原入口重跑，不会从中间轮次继续：",
        "command": build_command_preview_payload(command),
    }


def _format_restart_command_preview(restart_args: dict) -> str:
    return build_restart_preview_payload(restart_args)["command"]["text"]


def build_continue_from_transcript_preview_payload(run_id: str) -> dict:
    return {
        "preview_type": "continue_from_transcript",
        "headline": "[solo-agent] resume-run 将从 transcript continuation 继续执行：",
        "command": build_command_preview_payload(["solo-agent", "--resume-run", "--run-id", str(run_id or "")]),
    }


def _format_resume_run_command_preview(run_id: str) -> str:
    return build_continue_from_transcript_preview_payload(run_id)["command"]["text"]


def build_resume_execution_preview_payload(*, resume_strategy: dict, resumed_args: argparse.Namespace) -> dict:
    operator_preview_payload = dict(resume_strategy.get("operator_resume_preview_payload") or {})
    preview_payload = {
        "headline": str(operator_preview_payload.get("headline", "") or ""),
        "command": dict(operator_preview_payload.get("command") or {}),
        "resume_source_run_id": str(getattr(resumed_args, "resume_source_run_id", "") or ""),
        "resume_mode": str(getattr(resumed_args, "resume_mode", "") or ""),
        "operator_resume_scope": str(resume_strategy.get("operator_resume_scope", "") or "blocked"),
        "resume_stop_reason": str(getattr(resumed_args, "resume_stop_reason", "") or ""),
        "resume_current_phase": str(getattr(resumed_args, "resume_current_phase", "") or ""),
        "preferred_resume_mode": str(resume_strategy.get("preferred_resume_mode", "") or "blocked"),
        "operator_resume_mode": str(resume_strategy.get("operator_resume_mode", "") or "blocked"),
        "operator_resume_reason": str(resume_strategy.get("operator_resume_reason", "") or ""),
        "operator_resume_is_fallback": bool(resume_strategy.get("operator_resume_is_fallback", False)),
        "available_resume_modes": list(resume_strategy.get("available_resume_modes") or []),
    }
    if not preview_payload["headline"]:
        preview_payload["headline"] = "[solo-agent] resume-run 当前不可执行："
    return preview_payload


def format_resume_execution_preview(preview_payload: dict) -> str:
    return (
        f"{preview_payload['headline']}"
        f"source_run={preview_payload['resume_source_run_id']}, mode={preview_payload['resume_mode']}, "
        f"scope={preview_payload['operator_resume_scope']}, "
        f"stop_reason={preview_payload['resume_stop_reason']}, current_phase={preview_payload['resume_current_phase']}, "
        f"preferred_mode={preview_payload['preferred_resume_mode']}, "
        f"operator_mode={preview_payload['operator_resume_mode']}, "
        f"operator_reason={preview_payload['operator_resume_reason']}, "
        f"operator_fallback={'yes' if preview_payload['operator_resume_is_fallback'] else 'no'}, "
        f"available_modes={','.join(preview_payload['available_resume_modes']) or 'none'}, "
        f"command={str((preview_payload.get('command') or {}).get('text', '') or '')}"
    )


def _build_continuation_plan(trace_row: dict) -> dict:
    trace = dict(trace_row or {})
    continuation_blockers = [
        str(blocker or "").strip()
        for blocker in list(trace.get("continuation_blockers") or [])
        if str(blocker or "").strip()
    ]
    continuation_entrypoint = dict(trace.get("continuation_entrypoint") or {})
    transcript = list(trace.get("transcript") or [])

    continuation_ready = bool(trace.get("continuation_ready", False))
    if continuation_blockers:
        continuation_ready = False

    if not continuation_entrypoint:
        return {
            "continuation_ready": continuation_ready,
            "continuation_blockers": continuation_blockers,
            "continuation_plan": None,
        }

    pending_tool_call_ids = [
        str(tool_call_id or "").strip()
        for tool_call_id in list(continuation_entrypoint.get("pending_tool_call_ids") or [])
        if str(tool_call_id or "").strip()
    ]
    raw_pending_contracts = continuation_entrypoint.get("pending_tool_contracts") or {}
    pending_tool_contracts: dict[str, dict] = {}
    if isinstance(raw_pending_contracts, dict):
        for tool_call_id, contract in raw_pending_contracts.items():
            if not isinstance(contract, dict):
                continue
            pending_tool_contracts[str(tool_call_id)] = {
                "tool_name": str(contract.get("tool_name", "") or "").strip(),
                "kind": str(contract.get("kind", "") or "").strip(),
                "continuation_mode": str(contract.get("continuation_mode", "") or "").strip(),
                "snapshot_fields_required": [
                    str(field or "").strip()
                    for field in list(contract.get("snapshot_fields_required") or [])
                    if str(field or "").strip()
                ],
            }

    continuation_plan = {
        "resume_mode": "continue_from_transcript",
        "resume_source_run_id": str(trace.get("run_id", "") or ""),
        "resume_stop_reason": str(trace.get("stop_reason", "") or ""),
        "resume_current_phase": str(
            continuation_entrypoint.get("current_phase") or trace.get("current_phase", "") or ""
        ),
        "resume_from_message_index": continuation_entrypoint.get("resume_from_message_index"),
        "transcript_message_count": len(transcript),
        "pending_tool_call_ids": pending_tool_call_ids,
        "pending_tool_contracts": pending_tool_contracts,
        "pending_snapshot_required_tools": [
            str(tool_name or "").strip()
            for tool_name in list(trace.get("pending_snapshot_required_tools") or [])
            if str(tool_name or "").strip()
        ],
        "missing_snapshot_tools": [
            str(tool_name or "").strip()
            for tool_name in list(trace.get("missing_snapshot_tools") or [])
            if str(tool_name or "").strip()
        ],
        "incomplete_snapshot_tools": [
            str(tool_name or "").strip()
            for tool_name in list(trace.get("incomplete_snapshot_tools") or [])
            if str(tool_name or "").strip()
        ],
    }
    return {
        "continuation_ready": continuation_ready,
        "continuation_blockers": continuation_blockers,
        "continuation_plan": continuation_plan,
    }


def _build_operator_resume_contract(
    *,
    preferred_resume_mode: str,
    restart_plan: dict,
    continuation_plan: dict,
    trace_row: dict,
    resume_policy_gate: dict,
) -> dict:
    if resume_policy_gate.get("resume_policy_status") != "ready":
        policy_decision = str(resume_policy_gate.get("resume_policy_decision", "") or "blocked")
        reason_codes = [
            str(reason_code or "").strip()
            for reason_code in list(resume_policy_gate.get("resume_policy_reason_codes") or [])
            if str(reason_code or "").strip()
        ]
        return {
            "operator_resume_status": "blocked",
            "operator_resume_mode": "",
            "operator_resume_reason": f"resume_policy_{policy_decision}",
            "operator_resume_scope": "",
            "operator_resume_is_fallback": False,
            "operator_resume_blockers": [f"resume_policy:{policy_decision}", *reason_codes],
            "operator_resume_command_preview": "",
            "operator_resume_preview_payload": {},
        }

    source_run_id = str((trace_row or {}).get("run_id", "") or "")

    if preferred_resume_mode == "continue_from_transcript" and continuation_plan["continuation_ready"]:
        continuation_preview_payload = build_continue_from_transcript_preview_payload(source_run_id)
        return {
            "operator_resume_status": "ready",
            "operator_resume_mode": "continue_from_transcript",
            "operator_resume_reason": "continuation_executor_ready",
            "operator_resume_scope": "replay_safe_transcript_continuation",
            "operator_resume_is_fallback": False,
            "operator_resume_blockers": [],
            "operator_resume_command_preview": continuation_preview_payload["command"]["text"],
            "operator_resume_preview_payload": continuation_preview_payload,
        }

    if restart_plan["restart_preflight_ready"]:
        return {
            "operator_resume_status": "ready",
            "operator_resume_mode": "restart_from_entrypoint",
            "operator_resume_reason": "restart_preflight_ready",
            "operator_resume_scope": "entrypoint_restart",
            "operator_resume_is_fallback": False,
            "operator_resume_blockers": [],
            "operator_resume_command_preview": restart_plan["restart_command_preview"],
            "operator_resume_preview_payload": restart_plan["restart_preview_payload"],
        }

    if continuation_plan["continuation_ready"]:
        return {
            "operator_resume_status": "blocked",
            "operator_resume_mode": "",
            "operator_resume_reason": "continuation_ready_but_executor_unavailable",
            "operator_resume_scope": "",
            "operator_resume_is_fallback": False,
            "operator_resume_blockers": ["continuation_executor_unavailable"],
            "operator_resume_command_preview": "",
            "operator_resume_preview_payload": {},
        }

    operator_blockers = [
        str(blocker or "").strip()
        for blocker in [
            *list(restart_plan.get("restart_blockers") or []),
            *list(restart_plan.get("restart_validation_blockers") or []),
            *list(continuation_plan.get("continuation_blockers") or []),
        ]
        if str(blocker or "").strip()
    ]
    deduped_blockers: list[str] = []
    for blocker in operator_blockers:
        if blocker not in deduped_blockers:
            deduped_blockers.append(blocker)

    return {
        "operator_resume_status": "blocked",
        "operator_resume_mode": "",
        "operator_resume_reason": "no_safe_operator_action",
        "operator_resume_scope": "",
        "operator_resume_is_fallback": False,
        "operator_resume_blockers": deduped_blockers,
        "operator_resume_command_preview": "",
        "operator_resume_preview_payload": {},
    }


def _build_resume_policy_gate(trace_row: dict) -> dict:
    candidate = dict((trace_row or {}).get("resume_policy_candidate") or {})
    if not candidate:
        return {
            "resume_policy_status": "blocked",
            "resume_policy_decision": "unavailable",
            "resume_policy_reason_codes": ["resume_policy_candidate_missing"],
            "resume_policy_retry_count": 0,
            "resume_policy_age_minutes": 0,
            "resume_policy_cooldown_remaining_minutes": 0,
        }

    now = (trace_row or {}).get("resume_policy_now")
    classified = list(
        classify_resume_candidates(
            [candidate],
            now=now if isinstance(now, datetime) else None,
        )
        or []
    )
    if not classified:
        return {
            "resume_policy_status": "blocked",
            "resume_policy_decision": "unavailable",
            "resume_policy_reason_codes": ["resume_policy_classification_unavailable"],
            "resume_policy_retry_count": 0,
            "resume_policy_age_minutes": 0,
            "resume_policy_cooldown_remaining_minutes": 0,
        }

    item = dict(classified[0])
    decision = str(item.get("decision", "") or "resume_now")
    return {
        "resume_policy_status": "ready" if decision == "resume_now" else "blocked",
        "resume_policy_decision": decision,
        "resume_policy_reason_codes": [
            str(reason_code or "").strip()
            for reason_code in list(item.get("reason_codes") or [])
            if str(reason_code or "").strip()
        ],
        "resume_policy_retry_count": max(int(item.get("retry_count", 0) or 0), 0),
        "resume_policy_age_minutes": max(int(item.get("age_minutes", 0) or 0), 0),
        "resume_policy_cooldown_remaining_minutes": max(int(item.get("cooldown_remaining_minutes", 0) or 0), 0),
    }


def build_removed_entrypoint_presentation_payload(skill: str) -> dict:
    legacy_entrypoint = get_legacy_entrypoint(skill)
    if legacy_entrypoint is not None:
        return {
            "entrypoint_removed_message": str(legacy_entrypoint["removed_message"]),
            "replacement_command": str(legacy_entrypoint["replacement_command"]),
            "operator_dry_run_command": str(legacy_entrypoint["operator_dry_run_command"]),
        }

    return {
        "entrypoint_removed_message": "[solo-agent] legacy briefing 入口已退出当前正式主线：当前不会再尝试任何 legacy fallback。",
        "replacement_command": "scripts/run_solo_agent_skill.sh <skill>",
        "operator_dry_run_command": "bash scripts/check_world_intelligence_local_surface.sh",
    }


def format_removed_entrypoint_presentation(presentation_payload: dict) -> str:
    payload = dict(presentation_payload or {})
    return "\n".join(
        [
            str(payload.get("entrypoint_removed_message", "") or ""),
            f"[solo-agent] 当前 skill 替代入口：{str(payload.get('replacement_command', '') or '')}",
            f"[solo-agent] operator dry-run 替代入口：{str(payload.get('operator_dry_run_command', '') or '')}",
        ]
    )


def _restart_args_namespace(restart_args: dict) -> argparse.Namespace:
    return argparse.Namespace(
        dry_run=bool(restart_args.get("dry_run", False)),
        daily_batch_index=restart_args.get("daily_batch_index"),
    )


def _build_inspect_execution_args_fallback(validate_execution_args):
    if validate_execution_args is None:
        return None

    def _inspect_execution_args(args: argparse.Namespace, *, skill: str | None) -> dict:
        try:
            validate_execution_args(args, skill=skill)
        except SystemExit as exc:
            return {
                "valid": False,
                "errors": [
                    {
                        "code": "validate_execution_args_failed",
                        "message": str(exc),
                    }
                ],
            }
        return {"valid": True, "errors": []}

    return _inspect_execution_args


def maybe_handle_pre_audit_command(
    args: argparse.Namespace,
    *,
    fact_db_path: str,
    runtime_config: dict | None,
    handlers: dict[str, object] | None = None,
) -> dict | None:
    """Dispatch commands that must run before audit routing."""
    command_handlers = dict(handlers or {})
    default_handler = globals().get("_replay_archive_failures")
    if default_handler is not None:
        command_handlers.setdefault("replay_archive_failures", default_handler)

    if args.replay_archive_failures:
        archival_config = (runtime_config or {}).get("archival", {})
        return command_handlers["replay_archive_failures"](
            fact_db_path,
            staging_dir=archival_config.get("staging_dir", ""),
            run_id=args.run_id,
        )
    return None
