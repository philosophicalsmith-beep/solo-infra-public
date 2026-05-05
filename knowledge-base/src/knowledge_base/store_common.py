"""知识库存储共享 helper。"""

import json
import sqlite3
from typing import Any

def _json_to_string(value: Any, *, default: Any) -> str:
    if isinstance(value, str):
        stripped = value.strip()
        if stripped:
            try:
                json.loads(stripped)
                return stripped
            except json.JSONDecodeError:
                pass
    return json.dumps(value if value is not None else default, ensure_ascii=False, sort_keys=True)

def _json_to_dict(value: Any, *, default: dict[str, Any]) -> dict[str, Any]:
    if isinstance(value, dict):
        return dict(value)
    if isinstance(value, str):
        stripped = value.strip()
        if stripped:
            try:
                loaded = json.loads(stripped)
            except json.JSONDecodeError:
                return dict(default)
            if isinstance(loaded, dict):
                return dict(loaded)
    return dict(default)

def _normalize_provenance_tags(value: Any) -> list[str]:
    if isinstance(value, str):
        raw_items = [part.strip() for part in value.split(",")]
    else:
        raw_items = [str(item or "").strip() for item in list(value or [])]
    normalized: list[str] = []
    seen: set[str] = set()
    for item in raw_items:
        if not item or item in seen:
            continue
        seen.add(item)
        normalized.append(item)
    return normalized

def _coerce_optional_bool(value: Any) -> bool | None:
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    normalized = str(value).strip().lower()
    if normalized in {"1", "true", "yes", "y", "on"}:
        return True
    if normalized in {"0", "false", "no", "n", "off"}:
        return False
    return bool(normalized)

def _row_to_dict(row: sqlite3.Row) -> dict:
    """将 SQLite Row 转为字典"""
    d = dict(row)
    if "tags" in d and isinstance(d["tags"], str):
        try:
            d["tags"] = json.loads(d["tags"])
        except json.JSONDecodeError:
            d["tags"] = []
    json_fallbacks: tuple[tuple[str, object], ...] = (
        ("metadata_json", {}),
        ("raw_payload_json", {}),
        ("provenance_json", {}),
        ("triage_payload_json", {}),
    )
    for key, fallback in json_fallbacks:
        if key in d and isinstance(d[key], str):
            try:
                d[key.replace("_json", "")] = json.loads(d[key])
            except json.JSONDecodeError:
                d[key.replace("_json", "")] = fallback
        elif key in d:
            d[key.replace("_json", "")] = fallback
        if key == "metadata_json":
            d.pop(key, None)
    return d

def _normalize_legacy_status(status: Any) -> str:
    normalized = str(status or "").strip()
    if normalized:
        return normalized
    return "shadow"

def _normalize_governance_status(
    governance_status: Any,
    *,
    legacy_status: Any,
    authority_level: Any,
) -> str:
    normalized = str(governance_status or "").strip()
    if normalized in {"candidate", "under_review", "promoted", "held", "rejected"}:
        return normalized
    normalized_legacy = _normalize_legacy_status(legacy_status)
    if normalized_legacy == "review_pending":
        return "candidate"
    if normalized_legacy == "shadow":
        return "held"
    if normalized_legacy in {"promoted", "rejected"}:
        return normalized_legacy
    if str(authority_level or "").strip() == "formal":
        return "promoted"
    return "candidate"

def _governance_to_legacy_status(governance_status: Any) -> str:
    normalized = str(governance_status or "").strip()
    return {
        "candidate": "review_pending",
        "under_review": "review_pending",
        "held": "shadow",
        "promoted": "promoted",
        "rejected": "rejected",
    }.get(normalized, "shadow")

def _knowledge_object_row_to_dict(row: sqlite3.Row) -> dict:
    d = dict(row)
    for key, fallback in (("facets_json", {}), ("source_refs_json", [])):
        raw_value = d.get(key)
        if isinstance(raw_value, str):
            try:
                d[key.replace("_json", "")] = json.loads(raw_value)
            except json.JSONDecodeError:
                d[key.replace("_json", "")] = fallback
        else:
            d[key.replace("_json", "")] = fallback
        d.pop(key, None)
    legacy_status = _normalize_legacy_status(d.get("status"))
    authority_level = str(d.get("authority_level", "") or "").strip()
    d["status"] = legacy_status
    d["processing_status"] = str(d.get("processing_status", "") or "").strip() or "written"
    d["governance_status"] = _normalize_governance_status(
        d.get("governance_status"),
        legacy_status=legacy_status,
        authority_level=authority_level,
    )
    d["index_sync_status"] = str(d.get("index_sync_status", "") or "").strip() or "pending"
    return d

def _view_registry_row_to_dict(row: sqlite3.Row) -> dict:
    d = dict(row)
    for key, fallback in (("generation_params_json", {}), ("depends_on_json", []), ("dependency_state_json", {})):
        raw_value = d.get(key)
        if isinstance(raw_value, str):
            try:
                d[key.replace("_json", "")] = json.loads(raw_value)
            except json.JSONDecodeError:
                d[key.replace("_json", "")] = fallback
        else:
            d[key.replace("_json", "")] = fallback
        d.pop(key, None)
    d["allow_auto_refresh"] = bool(int(d.get("allow_auto_refresh", 0) or 0))
    return d

__all__ = ['_json_to_string', '_json_to_dict', '_normalize_provenance_tags', '_coerce_optional_bool', '_row_to_dict', '_normalize_legacy_status', '_normalize_governance_status', '_governance_to_legacy_status', '_knowledge_object_row_to_dict', '_view_registry_row_to_dict']
