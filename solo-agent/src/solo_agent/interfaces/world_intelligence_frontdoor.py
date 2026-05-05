"""CLI surface for world intelligence frontdoor."""

from __future__ import annotations

import argparse
import json

from services.app.world_intelligence_frontdoor import build_world_intelligence_frontdoor_from_db


def run_world_intelligence_frontdoor(*, fact_db_path: str, since_hours: int = 24, builder=None) -> dict:
    selected_builder = builder or build_world_intelligence_frontdoor_from_db
    try:
        payload = dict(selected_builder(fact_db_path, since_hours=since_hours))
    except TypeError:
        payload = dict(selected_builder(fact_db_path))
    return {"status": "ok", **payload}


def main() -> None:
    parser = argparse.ArgumentParser(description="world intelligence frontdoor")
    parser.add_argument("--fact-db", required=True)
    parser.add_argument("--since-hours", type=int, default=24)
    args = parser.parse_args()
    print(
        json.dumps(
            run_world_intelligence_frontdoor(
                fact_db_path=str(args.fact_db),
                since_hours=int(args.since_hours),
            ),
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
