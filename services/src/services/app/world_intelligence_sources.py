"""Helpers for federated world intelligence sources."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from typing import Any

from services.app.world_intelligence_models import day_bucket, format_dt, normalize_text, stable_source_item_id

WORLD_INTELLIGENCE_SOURCE_TYPES = ("cn_wire",)
WORLD_INTELLIGENCE_RETIRED_SOURCE_TYPES = ("gdelt",)
WORLD_INTELLIGENCE_SOURCE_ALIASES = {
    "intel_feed": "cn_wire",
}
DEFAULT_WORLD_INTELLIGENCE_ENABLED_SOURCES = ("cn_wire",)


def resolve_world_intelligence_sources(
    sources: list[str] | tuple[str, ...] | str | None = None,
    *,
    env: dict[str, str] | None = None,
) -> list[str]:
    selected_env = dict(os.environ if env is None else env)
    raw_value: list[str] | tuple[str, ...] | str | None = sources
    if raw_value is None:
        raw_value = selected_env.get("WORLD_INTEL_ENABLED_SOURCES", "")
    if isinstance(raw_value, str):
        parsed = [item.strip() for item in raw_value.split(",") if item.strip()]
    else:
        parsed = [str(item).strip() for item in list(raw_value or []) if str(item).strip()]
    if not parsed:
        parsed = list(DEFAULT_WORLD_INTELLIGENCE_ENABLED_SOURCES)
    resolved: list[str] = []
    for item in parsed:
        item = item.lower()
        item = WORLD_INTELLIGENCE_SOURCE_ALIASES.get(item, item)
        if item == "cn_hotlist":
            continue
        if item in WORLD_INTELLIGENCE_RETIRED_SOURCE_TYPES:
            raise ValueError(f"retired_world_intelligence_source:{item}")
        if item not in WORLD_INTELLIGENCE_SOURCE_TYPES:
            raise ValueError(f"unknown_world_intelligence_source:{item}")
        if item not in resolved:
            resolved.append(item)
    if not resolved:
        return list(DEFAULT_WORLD_INTELLIGENCE_ENABLED_SOURCES)
    return resolved


def load_world_intelligence_fixture_rows(
    *,
    env_key: str,
    fixture_path: str | None = None,
    env: dict[str, str] | None = None,
) -> list[dict[str, Any]]:
    selected_env = dict(os.environ if env is None else env)
    resolved_path = str(fixture_path or selected_env.get(env_key, "")).strip()
    if not resolved_path:
        return []
    payload = json.loads(Path(resolved_path).expanduser().read_text(encoding="utf-8"))
    if isinstance(payload, dict):
        items = payload.get("items") or []
    else:
        items = payload
    return [dict(item) for item in list(items or []) if isinstance(item, dict)]


def stable_world_intelligence_batch_id(
    source_name: str,
    items: list[dict[str, Any]],
    *,
    fallback_time: str | None = None,
) -> str:
    normalized_items = list(items or [])
    batch_anchor = max(
        (
            str(item.get("published_at") or item.get("fetched_at") or "").strip()
            for item in normalized_items
        ),
        default=str(fallback_time or format_dt()),
    )
    seeds: list[str] = []
    for item in normalized_items:
        seeds.append(
            str(item.get("source_item_id") or "")
            or stable_source_item_id(
                str(item.get("source_type") or source_name),
                str(item.get("url") or ""),
                str(item.get("title_original") or ""),
                str(item.get("published_at") or batch_anchor),
            )
        )
    digest = hashlib.sha1("|".join(sorted(seeds)).encode("utf-8")).hexdigest()[:12] if seeds else "empty"
    return f"{source_name}:{day_bucket(batch_anchor)}:{digest}"


def normalize_cluster_hints(value: Any, *, title: str = "") -> list[str]:
    hints: list[str] = []
    if isinstance(value, str):
        raw_hints = [value]
    else:
        raw_hints = [str(item) for item in list(value or []) if str(item).strip()]
    for item in raw_hints:
        normalized = normalize_text(item).replace("|", " ").replace(":", " ").strip()
        if normalized and normalized not in hints:
            hints.append(normalized)
    title_hint = normalize_text(title).strip()
    if title_hint and not hints:
        hints.append(title_hint)
    return hints[:3]
