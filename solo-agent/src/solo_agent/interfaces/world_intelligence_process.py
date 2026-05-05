"""CLI surface for world intelligence queue processor."""

from __future__ import annotations

import argparse
import faulthandler
import json
import logging
import os
import sys

from services.app.world_intelligence_build import (
    execute_world_intelligence_processing_pass,
    mark_latest_world_intel_processing_run_status,
)
from services.sqlite_runtime import observe_sqlite_operation


logger = logging.getLogger(__name__)


def run_world_intelligence_process(
    *,
    fact_db_path: str,
    since_hours: int = 24,
    process_fn=None,
) -> dict:
    processor = process_fn or execute_world_intelligence_processing_pass
    return dict(processor(fact_db_path, since_hours=since_hours))


def mark_world_intelligence_process_timeout(
    *,
    fact_db_path: str,
    timeout_seconds: int,
    mark_fn=None,
) -> dict:
    marker = mark_fn or mark_latest_world_intel_processing_run_status
    return dict(
        marker(
            fact_db_path,
            from_status="running",
            status="timeout",
            summary_updates={
                "phase": "timeout",
                "timeout_reason": "tick_timeout",
                "timeout_seconds": int(timeout_seconds),
            },
        )
    )


def arm_world_intelligence_process_stack_dump(
    *,
    timeout_seconds: int,
    lead_seconds: int = 20,
    dump_later_fn=None,
) -> dict:
    normalized_timeout = max(0, int(timeout_seconds or 0))
    if normalized_timeout <= 1:
        return {"armed": False, "delay_seconds": 0}
    delay_seconds = max(1, normalized_timeout - max(1, int(lead_seconds or 0)))
    scheduler = dump_later_fn or faulthandler.dump_traceback_later
    scheduler(delay_seconds, repeat=False, file=sys.stderr)
    return {"armed": True, "delay_seconds": delay_seconds}


def _summarize_process_report(report: dict) -> dict:
    """提取 process report 的核心统计字段，丢弃完整 events 清单和深层 payload，
    避免每 15s tick 一次把数百行 JSON 打到 journalctl。
    """
    summary: dict = {}
    # 保留关键统计/运行元数据
    for key in (
        "status",
        "run_id",
        "processor_mode",
        "claimed_story_count",
        "processed_story_count",
        "processed_event_count",
        "review_count",
        "pending_raw_count",
        "reclaimed_claim_count",
        "window_raw_item_count",
        "frontdoor_event_count",
        "frontdoor_unread_count",
        "active_unread_count",
        "frontdoor_incremental_count",
        "frontdoor_continuing_count",
        "llm_story_budget",
        "llm_classification_story_budget",
        "llm_importance_story_budget",
        "llm_merge_story_budget",
        "llm_classification_attempted_count",
        "llm_classification_succeeded_count",
        "llm_classification_failed_count",
        "llm_importance_attempted_count",
        "llm_importance_succeeded_count",
        "llm_importance_failed_count",
        "llm_merge_cloud_used_count",
        "llm_health_state",
        "warnings",
        "timings_ms",
        "story_step_timings_ms",
        "soft_deadline_phase",
    ):
        if key in report:
            summary[key] = report[key]
    # events 仅保留计数，不打印完整 payload
    events = report.get("events")
    processed_event_count = int(report.get("processed_event_count") or 0)
    frontdoor_event_count = int(report.get("frontdoor_event_count") or 0)
    if isinstance(events, list):
        processed_event_count = max(processed_event_count, len(events))
        summary["events_count"] = frontdoor_event_count or len(events)
    elif frontdoor_event_count:
        summary["events_count"] = frontdoor_event_count
    summary["processed_event_count"] = processed_event_count
    claimed_story_count = int(report.get("claimed_story_count") or 0)
    processed_story_count = int(report.get("processed_story_count") or 0)
    pending_raw_count = int(report.get("pending_raw_count") or 0)
    window_raw_item_count = int(report.get("window_raw_item_count") or 0)
    if claimed_story_count > 0 or processed_story_count > 0 or processed_event_count > 0:
        summary["work_state"] = "processing_active"
    elif window_raw_item_count > 0 and frontdoor_event_count > 0:
        summary["work_state"] = "idle_window_covered"
    elif pending_raw_count > 0:
        summary["work_state"] = "idle_backlog_pending"
    elif window_raw_item_count > 0:
        summary["work_state"] = "idle_window_empty"
    else:
        summary["work_state"] = "idle_no_input"
    # prune_report 只保留顶层统计
    prune = report.get("prune_report")
    if isinstance(prune, dict):
        summary["prune_report"] = {
            k: v for k, v in prune.items()
            if not isinstance(v, (list, dict))
        }
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description="world intelligence process")
    parser.add_argument("--fact-db", required=True)
    parser.add_argument("--since-hours", type=int, default=24)
    parser.add_argument("--mark-timeout", action="store_true")
    parser.add_argument("--timeout-seconds", type=int, default=0)
    args = parser.parse_args()
    if bool(args.mark_timeout):
        with observe_sqlite_operation(
            worker="world-intelligence-processor",
            stage="mark_timeout",
            db_path=str(args.fact_db),
            logger=logger,
        ):
            payload = mark_world_intelligence_process_timeout(
                fact_db_path=str(args.fact_db),
                timeout_seconds=max(1, int(args.timeout_seconds or 0)),
            )
        print(json.dumps(payload, ensure_ascii=False))
        return
    arm_world_intelligence_process_stack_dump(
        timeout_seconds=int(str(os.getenv("WORLD_INTEL_PROCESS_TIMEOUT_SECONDS", "") or 0) or 0),
    )
    with observe_sqlite_operation(
        worker="world-intelligence-processor",
        stage="process_pass",
        db_path=str(args.fact_db),
        logger=logger,
    ):
        report = run_world_intelligence_process(
            fact_db_path=str(args.fact_db),
            since_hours=int(args.since_hours),
        )
    print(json.dumps(_summarize_process_report(dict(report)), ensure_ascii=False))


if __name__ == "__main__":
    main()
