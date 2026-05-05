"""CLI surface for world intelligence raw collect."""

from __future__ import annotations

import argparse
import json
import logging

from services.app.world_intelligence_source_router import execute_world_intelligence_collect
from services.sqlite_runtime import observe_sqlite_operation


logger = logging.getLogger(__name__)


def run_world_intelligence_collect(
    *,
    fact_db_path: str,
    since_hours: int = 24,
    sources: list[str] | None = None,
    collect_fn=None,
) -> dict:
    collector = collect_fn or execute_world_intelligence_collect
    return dict(collector(fact_db_path, since_hours=since_hours, sources=sources))


def _summarize_collect_report(report: dict) -> dict:
    """提取 collect report 的核心字段，丢弃深层嵌套，避免 journalctl 被污染。"""
    summary: dict = {}
    for key in (
        "status",
        "source",
        "enabled_sources",
        "inserted_raw_count",
        "fetched_count",
        "skipped_count",
        "error",
        "run_id",
    ):
        if key in report:
            summary[key] = report[key]
    # details 只保留每个来源的 summary 而不是完整清单
    details = report.get("details")
    if isinstance(details, list):
        summary["sources_summary"] = [
            {k: v for k, v in (item if isinstance(item, dict) else {}).items()
             if k in ("source", "status", "inserted_raw_count", "fetched_count", "error")}
            for item in details
        ]
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description="world intelligence collect")
    parser.add_argument("--fact-db", required=True)
    parser.add_argument("--since-hours", type=int, default=24)
    parser.add_argument("--sources", default="")
    args = parser.parse_args()
    sources = [item.strip() for item in str(args.sources or "").split(",") if item.strip()] or None
    with observe_sqlite_operation(
        worker="world-intelligence-poller",
        stage="collect",
        db_path=str(args.fact_db),
        logger=logger,
    ):
        report = run_world_intelligence_collect(
            fact_db_path=str(args.fact_db),
            since_hours=int(args.since_hours),
            sources=sources,
        )
    print(json.dumps(_summarize_collect_report(dict(report)), ensure_ascii=False))


if __name__ == "__main__":
    main()
