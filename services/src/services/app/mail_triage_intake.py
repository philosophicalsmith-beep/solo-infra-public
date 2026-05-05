"""Mail intake adapter contract for local fixture-backed triage."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path


def execute(
    *,
    source: str = "fixture",
    fixture_dir: str = "",
    unread_only: bool = False,
    limit: int = 20,
    now: datetime | None = None,
) -> dict:
    """Load one normalized mailbox snapshot from a local adapter."""
    current = (now or datetime.now()).replace(microsecond=0)
    items = _load_messages(source=source, fixture_dir=fixture_dir)
    if unread_only:
        items = [item for item in items if item["is_unread"]]
    bounded_items = items[: max(int(limit), 1)]
    summary = {
        "total_messages": len(bounded_items),
        "unread_messages": sum(1 for item in bounded_items if item["is_unread"]),
        "thread_count": len({item["thread_id"] for item in bounded_items if item["thread_id"]}),
    }
    payload = {
        "generated_at": current.isoformat(),
        "source": source,
        "items": bounded_items,
        "summary": summary,
        "message": (
            f"Mail intake loaded {summary['total_messages']} message(s)"
            f" from {source} adapter."
        ),
    }
    return payload


def _load_messages(*, source: str, fixture_dir: str) -> list[dict]:
    if source != "fixture":
        raise ValueError(f"Unsupported mail intake source: {source}")
    return _load_fixture_messages(fixture_dir)


def _load_fixture_messages(fixture_dir: str) -> list[dict]:
    root = Path(fixture_dir).expanduser()
    if not fixture_dir.strip():
        raise ValueError("fixture_dir is required when source='fixture'")
    if not root.exists():
        raise FileNotFoundError(f"Mail fixture directory does not exist: {root}")
    items: list[dict] = []
    for path in sorted(root.glob("*.json")):
        raw = json.loads(path.read_text(encoding="utf-8"))
        rows = raw if isinstance(raw, list) else [raw]
        items.extend(_normalize_message(item) for item in rows)
    return items


def _normalize_message(item: dict) -> dict:
    return {
        "sender": str(item.get("sender", item.get("from", "")) or "").strip(),
        "subject": str(item.get("subject", "") or "").strip(),
        "summary": str(item.get("summary", item.get("snippet", "")) or "").strip(),
        "received_at": str(item.get("received_at", "") or "").strip(),
        "is_unread": bool(item.get("is_unread", False)),
        "thread_id": str(item.get("thread_id", "") or "").strip(),
    }
