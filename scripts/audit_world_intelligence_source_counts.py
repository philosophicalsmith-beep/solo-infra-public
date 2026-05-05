#!/usr/bin/env python3
"""Read-only audit for inflated world-intelligence source_count values."""

from __future__ import annotations

import argparse
from collections import defaultdict
from pathlib import Path
import sqlite3
from urllib.parse import urlparse


def _source_identity(*, publisher: str, url: str) -> str:
    normalized_publisher = " ".join(str(publisher or "").strip().lower().split())
    if normalized_publisher:
        return normalized_publisher
    host = urlparse(str(url or "")).netloc.lower()
    if host.startswith("www."):
        host = host[4:]
    return host


def audit_source_counts(db_path: str, *, limit: int) -> list[dict[str, object]]:
    uri = f"file:{Path(db_path).expanduser()}?mode=ro"
    with sqlite3.connect(uri, uri=True) as conn:
        conn.row_factory = sqlite3.Row
        events = conn.execute(
            """
            SELECT event_id, title_cn, source_count, governance_state, last_seen_at, created_at
            FROM world_intel_events
            WHERE COALESCE(source_count, 0) > 0
            ORDER BY last_seen_at DESC, created_at DESC
            """
        ).fetchall()
        sources = conn.execute(
            """
            SELECT event_id, publisher, url
            FROM world_intel_event_sources
            """
        ).fetchall()

    identities_by_event: dict[str, set[str]] = defaultdict(set)
    url_count_by_event: dict[str, int] = defaultdict(int)
    for source in sources:
        event_id = str(source["event_id"] or "")
        identity = _source_identity(publisher=str(source["publisher"] or ""), url=str(source["url"] or ""))
        if identity:
            identities_by_event[event_id].add(identity)
        url_count_by_event[event_id] += 1

    findings: list[dict[str, object]] = []
    for event in events:
        event_id = str(event["event_id"] or "")
        stored_count = int(event["source_count"] or 0)
        independent_count = len(identities_by_event.get(event_id, set()))
        if independent_count <= 0 or stored_count <= independent_count:
            continue
        findings.append(
            {
                "event_id": event_id,
                "title_cn": str(event["title_cn"] or ""),
                "stored_source_count": stored_count,
                "independent_source_count": independent_count,
                "url_source_count": int(url_count_by_event.get(event_id, 0)),
                "governance_state": str(event["governance_state"] or ""),
                "last_seen_at": str(event["last_seen_at"] or ""),
            }
        )
        if len(findings) >= max(int(limit or 0), 1):
            break
    return findings


def main() -> None:
    parser = argparse.ArgumentParser(description="Audit inflated world-intelligence source_count values.")
    parser.add_argument("db_path", help="Path to world-intelligence.fact.db")
    parser.add_argument("--limit", type=int, default=50)
    args = parser.parse_args()

    findings = audit_source_counts(args.db_path, limit=args.limit)
    if not findings:
        print("No inflated source_count rows found.")
        return
    print("event_id\tstored\tindependent\turls\tlast_seen_at\ttitle")
    for item in findings:
        print(
            "\t".join(
                [
                    str(item["event_id"]),
                    str(item["stored_source_count"]),
                    str(item["independent_source_count"]),
                    str(item["url_source_count"]),
                    str(item["last_seen_at"]),
                    str(item["title_cn"]),
                ]
            )
        )


if __name__ == "__main__":
    main()
