"""Shadow serial orchestration helpers for CLI daily runs."""


def run_shadow_serial_daily(
    *,
    prompt: str | None,
    parent_run_id: str,
    config: dict,
    requested_batch_count: int | None,
    max_cumulative_tokens: int | None = None,
    apply_parent_publish: bool = False,
    apply_parent_readback: bool = False,
    apply_parent_settlement: bool = False,
    apply_parent_archive: bool = False,
    handlers: dict[str, object],
) -> dict:
    fact_db_path = config["state"]["fact_db"]
    precomputed_daily_plan = handlers["prepare_shadow_daily_plan"](
        config=config,
        fact_db_path=fact_db_path,
        run_id=parent_run_id,
    )
    serial_state = handlers["execute_shadow_serial_batches"](
        prompt=prompt,
        parent_run_id=parent_run_id,
        config=config,
        fact_db_path=fact_db_path,
        requested_batch_count=requested_batch_count,
        precomputed_daily_plan=precomputed_daily_plan,
        max_cumulative_tokens=max_cumulative_tokens,
        handlers=handlers.get("serial_batch_handlers", {}),
    )
    summary = serial_state["summary"]
    child_batches = serial_state["child_batches"]
    batch_outputs = serial_state["batch_outputs"]
    handlers["record_shadow_daily_serial_run"](
        fact_db_path,
        parent_run_id,
        "daily-briefing",
        summary,
        child_batches,
    )
    commit_plan = handlers["build_shadow_parent_commit_plan"](
        precomputed_daily_plan=precomputed_daily_plan,
        batch_outputs=batch_outputs,
        archival_config=config.get("archival", {}),
        child_batches=child_batches,
        requested_batch_count=requested_batch_count,
        publish_config=config.get("daily_commit", {}),
    )
    handlers["record_shadow_daily_commit_run"](
        fact_db_path,
        parent_run_id,
        "daily-briefing",
        commit_plan.get("summary", {}),
        commit_plan.get("items", []),
    )
    parent_side_effects = handlers["apply_parent_side_effects"](
        fact_db_path=fact_db_path,
        parent_run_id=parent_run_id,
        commit_plan=commit_plan,
        config=config,
        child_batches=child_batches,
        apply_parent_publish=apply_parent_publish,
        apply_parent_readback=apply_parent_readback,
        apply_parent_settlement=apply_parent_settlement,
        apply_parent_archive=apply_parent_archive,
        handlers=handlers.get("parent_side_effect_handlers", {}),
    )
    final_text = handlers["render_shadow_serial_summary"](
        parent_run_id,
        summary,
        child_batches,
        commit_plan.get("summary", {}),
        parent_publish_result=parent_side_effects["publish_result"],
        parent_readback_result=parent_side_effects["readback_result"],
        parent_settlement_result=parent_side_effects["settlement_result"],
        parent_archive_result=parent_side_effects["archive_result"],
    )
    tool_calls = [
        {
            "batch_index": batch["batch_index"],
            "child_run_id": batch["child_run_id"],
            "health_state": batch["health_state"],
            "preview_item_count": batch["preview_item_count"],
            "error": batch["error"],
        }
        for batch in child_batches
    ]
    tool_calls.extend(parent_side_effects.get("tool_calls", []))
    return {
        "final_text": final_text,
        "tool_calls": tool_calls,
        "token_input": summary["cumulative_token_input"],
        "token_output": summary["cumulative_token_output"],
    }