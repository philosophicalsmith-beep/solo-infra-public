"""Shadow serial batch execution helpers for legacy CLI daily runs."""

from datetime import datetime
import json
import time

from solo_agent.core.spine_quota import resolve_runtime_quota


def execute_shadow_serial_batches(
    *,
    prompt: str | None,
    parent_run_id: str,
    config: dict,
    fact_db_path: str,
    requested_batch_count: int | None,
    precomputed_daily_plan: dict,
    max_cumulative_tokens: int | None = None,
    handlers: dict[str, object],
) -> dict:
    """Execute legacy shadow serial child batches and return aggregated batch state."""
    full_window_requested = requested_batch_count is None
    quota_config = resolve_runtime_quota(
        "cli_shadow_serial",
        runtime_config=config,
        aliases=("daily_briefing_dry_run",),
        required_keys=("max_cumulative_tokens",),
    )
    resolved_max_cumulative_tokens = max_cumulative_tokens
    if resolved_max_cumulative_tokens is None:
        resolved_max_cumulative_tokens = None if full_window_requested else quota_config.get("max_cumulative_tokens")

    child_batches: list[dict] = []
    batch_outputs: list[dict] = []
    handoff_history: list[dict] = []
    cumulative_token_input = 0
    cumulative_token_output = 0
    planned_batch_count = len(precomputed_daily_plan.get("batches", []) or [])
    window_event_count = 0
    stopped_reason = "requested_batches_completed"
    target_batch_count = planned_batch_count if full_window_requested else int(requested_batch_count or 0)

    json_dumps = handlers.get("json_dumps", lambda payload: json.dumps(payload, ensure_ascii=False))
    now = handlers.get("now", lambda: datetime.now())
    clock = handlers.get("time", time.time)

    for batch_index in range(1, target_batch_count + 1):
        if planned_batch_count and batch_index > planned_batch_count:
            stopped_reason = "planned_batches_exhausted"
            break

        child_run_id = f"{parent_run_id}-batch-{batch_index:02d}"
        child_start = clock()
        child_error = None
        child_result = {
            "final_text": "",
            "tool_calls": [],
            "token_input": 0,
            "token_output": 0,
        }
        try:
            child_result = handlers["run_agent_flow"](
                "daily-briefing",
                handlers["compose_shadow_serial_prompt"](prompt, handoff_history),
                child_run_id,
                config,
                dry_run=True,
                daily_batch_index=batch_index,
                precomputed_daily_plan=precomputed_daily_plan,
                serial_handoff_history=handoff_history,
            )
        except Exception as exc:
            child_error = str(exc)
            child_result["final_text"] = child_error

        child_tool_calls = child_result.get("tool_calls", [])
        child_token_input = int(child_result.get("token_input", 0) or 0)
        child_token_output = int(child_result.get("token_output", 0) or 0)
        cumulative_token_input += child_token_input
        cumulative_token_output += child_token_output
        child_summary = child_result.get("final_text", "") or (
            "shadow batch failed" if child_error else "shadow batch completed"
        )
        handlers["save_trace"](
            fact_db_path,
            {
                "run_id": child_run_id,
                "triggered_at": now().astimezone().isoformat(),
                "skill": "daily-briefing",
                "trigger_source": "cli-shadow-serial",
                "model": config["llm"]["model"],
                "tool_calls_json": json_dumps(child_tool_calls),
                "token_input": child_token_input,
                "token_output": child_token_output,
                "duration_ms": int((clock() - child_start) * 1000),
                "result_summary": child_summary,
                "error": child_error,
            },
        )

        batch_audit = handlers["get_daily_batch_run_audit"](fact_db_path, child_run_id) or {}
        window_audit = handlers["get_daily_window_run_audit"](fact_db_path, child_run_id) or {}
        cluster_run = handlers["get_cluster_run_audit"](fact_db_path, child_run_id)
        soft_merge_run = handlers["get_soft_merge_run_audit"](fact_db_path, child_run_id)
        soft_merge_judgement_run = handlers["get_soft_merge_judgement_run_audit"](fact_db_path, child_run_id)
        health_summary = (
            handlers["build_daily_health_summary"](
                cluster_run=cluster_run,
                daily_window_run=window_audit,
                soft_merge_run=soft_merge_run,
                soft_merge_judgement_run=soft_merge_judgement_run,
            )
            if cluster_run
            else {"health_state": "unknown"}
        )

        planned_batch_count = max(planned_batch_count, int(batch_audit.get("planned_batch_count", 0) or 0))
        window_event_count = max(window_event_count, int(window_audit.get("window_event_count", 0) or 0))
        batch_outputs.append(
            {
                "batch_index": batch_index,
                "child_run_id": child_run_id,
                "scored_articles": handlers["extract_scored_articles"](child_tool_calls),
            }
        )
        handoff_summary = handlers["extract_handoff_summary"](child_tool_calls)
        child_batches.append(
            {
                "batch_index": batch_index,
                "child_run_id": child_run_id,
                "event_count": int((cluster_run or {}).get("cluster_count", 0) or 0),
                "preview_item_count": handlers["extract_preview_item_count"](child_tool_calls),
                "handoff_item_count": int(handoff_summary.get("item_count", 0) or 0),
                "handoff_summary": handoff_summary,
                "health_state": health_summary.get("health_state", "unknown"),
                "token_input": child_token_input,
                "token_output": child_token_output,
                "result_summary": child_summary,
                "error": child_error or "",
            }
        )
        if handoff_summary.get("item_count", 0):
            handoff_history.append(handoff_summary)

        if child_error:
            stopped_reason = "child_error"
            break
        if health_summary.get("health_state") == "attention_required":
            stopped_reason = "health_attention_required"
            break
        if (
            resolved_max_cumulative_tokens
            and cumulative_token_input + cumulative_token_output >= resolved_max_cumulative_tokens
        ):
            stopped_reason = "max_cumulative_tokens"
            break
        if planned_batch_count and batch_index >= planned_batch_count:
            stopped_reason = "planned_batches_exhausted"
            break

    completed_batch_count = sum(1 for batch in child_batches if not batch.get("error"))
    summary = {
        "requested_batch_count": target_batch_count,
        "executed_batch_count": len(child_batches),
        "completed_batch_count": completed_batch_count,
        "window_event_count": window_event_count,
        "planned_batch_count": planned_batch_count,
        "cumulative_token_input": cumulative_token_input,
        "cumulative_token_output": cumulative_token_output,
        "stopped_reason": stopped_reason,
        "full_window_requested": full_window_requested,
    }
    return {
        "summary": summary,
        "child_batches": child_batches,
        "batch_outputs": batch_outputs,
    }
