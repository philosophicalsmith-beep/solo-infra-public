"""CLI entry for solo-agent.

This file is part of the legacy runtime freeze zone.
It should remain a thin facade that wires parser, command routing, runtime adapters,
and compatibility fallbacks without accumulating new business semantics.
"""

import argparse
import json
from pathlib import Path
import sys
import time

from services.app.archive_staging import export_archives
from services.freshrss.client import get_auth_token
from services.freshrss.marker import mark_articles_as_read
from services.telegram.sender import send_message
from solo_agent.core.fact_store import (
    get_failed_archive_exports,
    get_ingested_article,
    init_fact_tables,
    list_alerted_unsettled_articles,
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
from solo_agent.core.config import load_runtime_config
from solo_agent.core.llm import LlmClient
from solo_agent.core.orchestrator import Orchestrator
from solo_agent.core.profile_loader import load_profile, render_profile_for_prompt
from solo_agent.core.skill_loader import load_skill
from solo_agent.tools.briefing_tools import (
    BriefingRuntime,
    build_shadow_parent_commit_plan,
    prepare_shadow_daily_plan,
)
from solo_agent.tracing.tracer import init_trace_db, list_incomplete_runs, save_trace
from solo_agent.interfaces import cli_agent_runtime as _agent_runtime
from solo_agent.interfaces import cli_audits as _audits
from solo_agent.interfaces import cli_briefing as _briefing
from solo_agent.interfaces import cli_execution as _execution
from solo_agent.interfaces import cli_operations as _operations
from solo_agent.interfaces import cli_parent_dispatch as _parent_dispatch
from solo_agent.interfaces import cli_prompt_runtime as _prompt_runtime
from solo_agent.interfaces import cli_runtime as _runtime
from solo_agent.interfaces import cli_runtime_entrypoints as _runtime_entrypoints
from solo_agent.interfaces import cli_runtime_operations as _runtime_operations
from solo_agent.interfaces import cli_taskforge as _taskforge
from solo_agent.interfaces import cli_shadow_parent as _shadow_parent
from solo_agent.interfaces import cli_shadow_serial_runtime
from solo_agent.interfaces import cli_shadow_runtime_helpers as _shadow_runtime_helpers
from solo_agent.interfaces import cli_shadow_serial as _shadow_serial


# Retirement discipline for the frozen CLI compat surface.
# These symbols remain intentionally classified until their downstream seams are retired.
_RUNTIME_COMPAT_SYMBOL_RETIREMENT = {
    "stable_shims": {
        "_maybe_handle_cli_command": {
            "reason": "top-level CLI bootstrap still routes command handling through this frozen facade shim",
            "consumers": (
                "cli_agent_runtime.run_cli_main",
                "focused_cli_dispatch_tests",
            ),
        },
    },
    "test_seams": {
        "_handle_removed_briefing_entrypoint": {
            "reason": "internal removed-entrypoint presentation helper kept as a direct focused-test seam",
            "consumers": (
                "focused_cli_tests",
            ),
        },
    },
    "retired_residues": (
        "_run_legacy_briefing",
        "_run_agent_flow",
        "_run_continuation_flow",
        "_run_shadow_serial_daily",
        "_compose_shadow_serial_prompt",
        "_extract_scored_articles",
        "_extract_handoff_summary",
        "_extract_preview_item_count",
    ),
}


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="solo-agent bootstrap CLI")
    parser.add_argument("prompt", nargs="?", help="自然语言输入（Phase 1 暂未启用）")
    parser.add_argument("--skill", help="直接运行指定 skill")
    parser.add_argument("--dry-run", action="store_true", help="只跑新链路，不发送 Telegram、不回写已读")
    _briefing.register_arguments(parser)
    _taskforge.register_arguments(parser)
    parser.add_argument("--no-fallback", action="store_true", help="新链路失败时不回退旧流程")
    parser.add_argument("--run-id", help="配合 --replay-archive-failures，仅重放指定 run 的失败导出")
    _operations.register_arguments(parser)
    _audits.register_arguments(parser)
    parser.add_argument("--output-path", help="配合部分审计命令，把结果写入指定文件")
    parser.add_argument("--limit", type=int, default=10, help="审计查询返回上限")
    parser.add_argument("--since-hours", type=int, default=48, help="审计查询时间窗口（小时）")
    return parser


def _maybe_handle_cli_command(
    args: argparse.Namespace,
    *,
    fact_db_path: str,
    runtime_config: dict,
) -> dict | None:
    """Compatibility-only CLI facade wrapper for the frozen shared command contracts."""
    command_contracts = _operations.build_cli_command_contracts(
        args,
        fact_db_path=fact_db_path,
        runtime_config=runtime_config,
        handlers={
            "taskforge": _taskforge.maybe_handle_command,
            "pre_audit": _operations.maybe_handle_pre_audit_command,
            "audits": _audits.maybe_handle_read_only_command,
            "replay_archive_failures": _replay_archive_failures,
            "snapshot_backlog": _snapshot_backlog,
            "incomplete_trace_audit": _incomplete_trace_audit,
        },
    )
    return _operations.invoke_cli_command_contracts(
        command_contracts,
        handlers={
            "taskforge": _taskforge.maybe_handle_command,
            "pre_audit": _operations.maybe_handle_pre_audit_command,
            "audits": _audits.maybe_handle_read_only_command,
        },
    )


def main() -> None:
    parser = _build_parser()
    args = parser.parse_args()
    _agent_runtime.run_cli_main(
        args,
        handlers={
            "load_runtime_config": load_runtime_config,
            "apply_runtime_cli_overrides": lambda config, _args: config,
            "init_fact_tables": init_fact_tables,
            "init_trace_db": init_trace_db,
            "maybe_build_resume_execution_args": _operations.maybe_build_resume_execution_args,
            "list_incomplete_runs": list_incomplete_runs,
            "validate_execution_args": _briefing.validate_execution_args,
            "emit": print,
            "json_dumps": lambda payload: json.dumps(payload, ensure_ascii=False),
            "maybe_handle_cli_command": _maybe_handle_cli_command,
            "resolve_skill": _execution.resolve_skill,
            "match_skill_from_prompt": _match_skill_from_prompt,
            "build_trace_runtime_handlers": lambda: _runtime_entrypoints.build_trace_runtime_handlers(
                emit=print,
                json_dumps=lambda payload: json.dumps(payload, ensure_ascii=False),
            ),
            "run_skill_with_trace": _runtime.run_skill_with_trace,
        },
    )


def _match_skill_from_prompt(prompt: str | None) -> str | None:
    if not prompt:
        return None
    if any(token in prompt for token in ("月度总结", "每月回顾", "上个月", "watchlist")):
        return "monthly-topic-landscape"
    if any(token in prompt for token in ("近30天", "过去30天", "主题研究")):
        return "topic-research"
    if any(token in prompt for token in ("知识维基", "wiki 编译", "knowledge wiki", "obsidian wiki")):
        return "knowledge-wiki-compile"
    if "新闻" in prompt or "简报" in prompt:
        return "daily-briefing"
    return None


def _handle_removed_briefing_entrypoint(skill: str, presentation_payload: dict | None = None) -> None:
    payload = dict(presentation_payload or _operations.build_removed_entrypoint_presentation_payload(skill))
    print(_operations.format_removed_entrypoint_presentation(payload))
    raise SystemExit(1)


def _replay_archive_failures(fact_db_path: str, staging_dir: str, run_id: str | None = None) -> dict:
    failed_exports = get_failed_archive_exports(fact_db_path, run_id=run_id)
    replayable = [item for item in failed_exports if item.get("payload")]
    skipped = len(failed_exports) - len(replayable)
    if not replayable:
        return {
            "status": "skipped",
            "run_id": run_id or "",
            "failed_count": len(failed_exports),
            "replayed_count": 0,
            "exported_count": 0,
            "skipped_count": skipped,
            "reason": "no_replayable_payloads",
        }

    replay_results: list[dict] = []
    for failed_group in _group_failed_exports_by_run(replayable).values():
        group_run_id = failed_group[0]["run_id"]
        group_results = export_archives(
            run_id=group_run_id,
            records=[item["payload"] for item in failed_group],
            staging_dir=staging_dir,
        )
        group_results = _attach_replay_context(failed_group, group_results)
        record_archive_exports(fact_db_path, group_run_id, group_results)
        replay_results.extend(group_results)

    return {
        "status": "replayed",
        "run_id": run_id or "",
        "failed_count": len(failed_exports),
        "replayed_count": len(replayable),
        "exported_count": sum(1 for item in replay_results if item["status"] == "exported"),
        "skipped_count": skipped,
    }


def _snapshot_backlog(fact_db_path: str, since_hours: int = 48, limit: int = 10) -> dict:
    return _audits.snapshot_backlog(fact_db_path, since_hours=since_hours, limit=limit)


def _incomplete_trace_audit(fact_db_path: str, run_id: str | None = None, limit: int = 10) -> dict:
    return _audits.incomplete_trace_audit(fact_db_path, run_id=run_id, limit=limit)


def _write_json_output(output_path: str | None, payload: dict) -> dict:
    if not output_path:
        return payload
    destination = Path(output_path).expanduser()
    destination.parent.mkdir(parents=True, exist_ok=True)
    with destination.open("w", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False, indent=2)
    enriched = dict(payload)
    enriched["output_path"] = str(destination)
    return enriched


def _render_shadow_serial_summary(
    parent_run_id: str,
    summary: dict,
    batches: list[dict],
    commit_summary: dict | None = None,
    parent_publish_result: dict | None = None,
    parent_readback_result: dict | None = None,
    parent_settlement_result: dict | None = None,
    parent_archive_result: dict | None = None,
) -> str:
    return _shadow_parent.render_shadow_serial_summary(
        parent_run_id,
        summary,
        batches,
        commit_summary=commit_summary,
        parent_publish_result=parent_publish_result,
        parent_readback_result=parent_readback_result,
        parent_settlement_result=parent_settlement_result,
        parent_archive_result=parent_archive_result,
    )


def _maybe_apply_parent_publish(
    fact_db_path: str,
    parent_run_id: str,
    commit_plan: dict,
    config: dict,
    apply_parent_publish: bool = False,
) -> dict | None:
    return _shadow_parent.maybe_apply_parent_publish(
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


def _maybe_apply_parent_readback(
    fact_db_path: str,
    parent_run_id: str,
    commit_plan: dict,
    config: dict,
    apply_parent_readback: bool = False,
    parent_publish_result: dict | None = None,
) -> dict | None:
    return _shadow_parent.maybe_apply_parent_readback(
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


def _maybe_apply_parent_settlement(
    fact_db_path: str,
    parent_run_id: str,
    commit_plan: dict,
    child_batches: list[dict],
    apply_parent_settlement: bool = False,
    parent_publish_result: dict | None = None,
    parent_readback_result: dict | None = None,
) -> dict | None:
    return _shadow_parent.maybe_apply_parent_settlement(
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
    return _shadow_parent.maybe_apply_parent_archive(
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


def _group_failed_exports_by_run(failed_exports: list[dict]) -> dict[str, list[dict]]:
    grouped: dict[str, list[dict]] = {}
    for item in failed_exports:
        grouped.setdefault(item["run_id"], []).append(item)
    return grouped


if __name__ == "__main__":
    main()
