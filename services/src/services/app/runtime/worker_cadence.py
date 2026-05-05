"""Helpers for backlog-aware worker sleep cadence and shell profiles."""

from __future__ import annotations

import argparse
import json
import os
import shlex
import sys
from typing import Any


WORKER_PROFILES: dict[str, dict[str, tuple[tuple[str, ...], int | str]]] = {
    "knowledge-extract": {
        "IDLE_POLL_SECONDS": (("KNOWLEDGE_EXTRACT_IDLE_POLL_SECONDS", "KNOWLEDGE_EXTRACT_POLL_SECONDS"), 120),
        "HOT_POLL_SECONDS": (("KNOWLEDGE_EXTRACT_HOT_POLL_SECONDS",), 30),
        "LIMIT": (("KNOWLEDGE_EXTRACT_LIMIT", "KNOWLEDGE_WORKER_LIMIT"), 40),
    },
    "knowledge-triage": {
        "IDLE_POLL_SECONDS": (("KNOWLEDGE_TRIAGE_IDLE_POLL_SECONDS", "KNOWLEDGE_TRIAGE_POLL_SECONDS"), 300),
        "HOT_POLL_SECONDS": (("KNOWLEDGE_TRIAGE_HOT_POLL_SECONDS",), 60),
        "LIMIT": (("KNOWLEDGE_TRIAGE_LIMIT", "KNOWLEDGE_WORKER_LIMIT"), 8),
    },
    "knowledge-write": {
        "IDLE_POLL_SECONDS": (("KNOWLEDGE_WRITE_IDLE_POLL_SECONDS", "KNOWLEDGE_WRITE_POLL_SECONDS"), 120),
        "HOT_POLL_SECONDS": (("KNOWLEDGE_WRITE_HOT_POLL_SECONDS",), 30),
        "LIMIT": (("KNOWLEDGE_WRITE_LIMIT", "KNOWLEDGE_WORKER_LIMIT"), 40),
    },
    "knowledge-rss-ingress": {
        "POLL_SECONDS": (("KNOWLEDGE_RSS_POLL_SECONDS", "KNOWLEDGE_POLL_SECONDS"), 300),
    },
    "knowledge-telegram-ingress": {
        "POLL_SECONDS": (("KNOWLEDGE_TELEGRAM_POLL_SECONDS", "KNOWLEDGE_POLL_SECONDS"), 180),
    },
    "knowledge-index": {
        "POLL_SECONDS": (("KNOWLEDGE_INDEX_POLL_SECONDS",), 300),
        "BATCH_SIZE": (("KNOWLEDGE_INDEX_BATCH_SIZE",), 1000),
    },
    "knowledge-pipeline": {
        "POLL_SECONDS": (("KNOWLEDGE_POLL_SECONDS",), 600),
        "SOURCE": (("KNOWLEDGE_SOURCE",), "all"),
        "WORKER_LIMIT": (("KNOWLEDGE_WORKER_LIMIT",), 20),
    },
    "world-intelligence-processor": {
        "SINCE_HOURS": (("SINCE_HOURS",), 168),
        "PROCESSOR_IDLE_SECONDS": (("PROCESSOR_IDLE_SECONDS",), 180),
        "PROCESSOR_HOT_SECONDS": (("PROCESSOR_HOT_SECONDS",), 20),
    },
    "world-intelligence-poller": {
        "SINCE_HOURS": (("SINCE_HOURS",), 168),
        "POLL_SECONDS": (("POLL_SECONDS",), 300),
    },
}


def resolve_world_intel_processor_sleep_seconds(
    report: dict[str, Any],
    *,
    idle_seconds: int,
    hot_seconds: int,
) -> int:
    if _is_active(report, keys=("claimed_story_count", "processed_story_count", "pending_raw_count")):
        return max(1, int(hot_seconds))
    return max(1, int(idle_seconds))


def resolve_knowledge_worker_sleep_seconds(
    report: dict[str, Any],
    *,
    idle_seconds: int,
    hot_seconds: int,
) -> int:
    if _is_active(report, keys=("claimed", "done", "failed", "dead_letter")):
        return max(1, int(hot_seconds))
    return max(1, int(idle_seconds))


def _is_active(report: dict[str, Any], *, keys: tuple[str, ...]) -> bool:
    for key in keys:
        try:
            if int(report.get(key, 0) or 0) > 0:
                return True
        except (TypeError, ValueError):
            continue
    return False


def resolve_worker_profile(profile_name: str, *, environ: dict[str, str] | None = None) -> dict[str, int | str]:
    spec = WORKER_PROFILES.get(str(profile_name or "").strip())
    if spec is None:
        raise ValueError(f"unsupported worker profile: {profile_name}")
    env = environ or os.environ
    resolved: dict[str, int | str] = {}
    for output_key, (env_names, default_value) in spec.items():
        raw_value = ""
        for env_name in env_names:
            candidate = str(env.get(env_name, "") or "").strip()
            if candidate:
                raw_value = candidate
                break
        if isinstance(default_value, int):
            resolved[output_key] = int(raw_value or default_value)
        else:
            resolved[output_key] = raw_value or default_value
    return resolved


def emit_worker_profile(profile_name: str, *, environ: dict[str, str] | None = None) -> str:
    profile = resolve_worker_profile(profile_name, environ=environ)
    return "\n".join(
        f"{key}={shlex.quote(str(value))}"
        for key, value in profile.items()
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Resolve worker cadence or emit shell profiles")
    parser.add_argument("--emit-profile", choices=tuple(sorted(WORKER_PROFILES)))
    parser.add_argument("--kind", choices=("world-intel", "knowledge"))
    parser.add_argument("--idle-seconds", type=int)
    parser.add_argument("--hot-seconds", type=int)
    args, unknown = parser.parse_known_args(argv)

    if args.emit_profile:
        if unknown:
            parser.error(f"unrecognized arguments: {' '.join(unknown)}")
        print(emit_worker_profile(args.emit_profile))
        return 0
    if unknown:
        parser.error(f"unrecognized arguments: {' '.join(unknown)}")
    if args.kind is None or args.idle_seconds is None or args.hot_seconds is None:
        parser.error("--kind, --idle-seconds, and --hot-seconds are required unless --emit-profile is used")

    raw = sys.stdin.read().strip()
    payload_text = raw.splitlines()[-1] if raw else "{}"
    report = json.loads(payload_text) if payload_text else {}
    if args.kind == "world-intel":
        sleep_seconds = resolve_world_intel_processor_sleep_seconds(
            report,
            idle_seconds=args.idle_seconds,
            hot_seconds=args.hot_seconds,
        )
    else:
        sleep_seconds = resolve_knowledge_worker_sleep_seconds(
            report,
            idle_seconds=args.idle_seconds,
            hot_seconds=args.hot_seconds,
        )
    print(int(sleep_seconds))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
