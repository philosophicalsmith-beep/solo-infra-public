"""CLI write surface for world intelligence read state."""

from __future__ import annotations

import argparse
import json

from services.app.world_intelligence_read_state import mark_event_read


def run_world_intelligence_mark_read(*, fact_db_path: str, event_id: str, mark_fn=None) -> dict:
    return dict((mark_fn or mark_event_read)(fact_db_path, event_id=event_id))


def main() -> None:
    parser = argparse.ArgumentParser(description="mark world intelligence event as read")
    parser.add_argument("--fact-db", required=True)
    parser.add_argument("--event-id", required=True)
    args = parser.parse_args()
    print(
        json.dumps(
            run_world_intelligence_mark_read(
                fact_db_path=str(args.fact_db),
                event_id=str(args.event_id),
            ),
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
