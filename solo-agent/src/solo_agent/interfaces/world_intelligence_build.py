"""CLI-friendly world intelligence daily build wrapper."""

from __future__ import annotations

import argparse
import json

from services.app.world_intelligence_build import execute_world_intelligence_build
from services.app.world_intelligence_frontdoor import build_world_intelligence_frontdoor_from_db
from services.app.world_intelligence_source_router import execute_world_intelligence_collect


def run_world_intelligence_build(
    *,
    fact_db_path: str,
    since_hours: int = 24,
    ingest_live: bool = False,
    collect_fn=None,
    build_fn=None,
) -> dict:
    collect_report: dict | None = None
    if ingest_live:
        collector = collect_fn or execute_world_intelligence_collect
        collect_report = dict(collector(fact_db_path, since_hours=since_hours))
    builder = build_fn or execute_world_intelligence_build
    bundle = dict(builder(fact_db_path, since_hours=since_hours))
    frontdoor = build_world_intelligence_frontdoor_from_db(fact_db_path, since_hours=since_hours)
    if int(dict(frontdoor.get("summary") or {}).get("event_count") or 0) <= 0 and bundle.get("summary"):
        frontdoor = dict(bundle)
    processor_report = dict(bundle.get("processor_report") or {})
    if not processor_report:
        processor_report = {
            "status": str(bundle.get("status") or "ok"),
            "run_id": str(bundle.get("run_id") or ""),
            "event_count": int(dict(bundle.get("summary") or {}).get("event_count") or 0),
        }
    payload = {
        "status": "ok",
        "headline": str(bundle.get("headline") or ""),
        "category_count": len(list(bundle.get("categories") or [])),
        "quality_report": dict(bundle.get("quality_report") or {}),
        "bundle": bundle,
        "processor_report": processor_report,
        "frontdoor": frontdoor,
    }
    if collect_report is not None:
        payload["collect_report"] = collect_report
    return payload


def main() -> None:
    parser = argparse.ArgumentParser(description="world intelligence daily build")
    parser.add_argument("--fact-db", required=True, help="shared fact db path")
    parser.add_argument("--since-hours", type=int, default=24, help="window size in hours")
    parser.add_argument(
        "--ingest-live",
        action="store_true",
        help="collect from configured world intelligence sources before building frontdoor",
    )
    args = parser.parse_args()
    payload = run_world_intelligence_build(
        fact_db_path=str(args.fact_db),
        since_hours=int(args.since_hours),
        ingest_live=bool(args.ingest_live),
    )
    print(json.dumps(payload, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
