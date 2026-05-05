"""CLI surface for frontdoor hotlist refresh."""

from __future__ import annotations

import argparse
import json
import logging

from services.app.world_intelligence_cn_hotlist import execute_world_intelligence_cn_hotlist_collect
from services.sqlite_runtime import observe_sqlite_operation


logger = logging.getLogger(__name__)


def main() -> None:
    parser = argparse.ArgumentParser(description="world intelligence hotlist collect")
    parser.add_argument("--fact-db", required=True)
    parser.add_argument("--since-hours", type=int, default=24)
    args = parser.parse_args()
    with observe_sqlite_operation(
        worker="world-intelligence-hotlist",
        stage="hotlist_collect",
        db_path=str(args.fact_db),
        logger=logger,
    ):
        report = execute_world_intelligence_cn_hotlist_collect(
            str(args.fact_db),
            since_hours=int(args.since_hours),
        )
    print(json.dumps(report, ensure_ascii=False))


if __name__ == "__main__":
    main()
