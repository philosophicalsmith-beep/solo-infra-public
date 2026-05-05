"""Runtime-side Spine quota compatibility helpers."""

from __future__ import annotations

from typing import Any

try:
    from services.spine.quota_registry import resolve_quota_config as _spine_resolve_quota_config
except Exception:
    _spine_resolve_quota_config = None


def resolve_runtime_quota(
    domain: str,
    *,
    runtime_config: dict | None = None,
    aliases: tuple[str, ...] = (),
    required_keys: tuple[str, ...] = (),
) -> dict[str, Any]:
    """Resolve one Spine quota payload with local compatibility fallback.

    The runtime shell must tolerate two compatibility gaps during migration:
    1. services.spine.quota_registry may be unavailable in older worktrees
    2. requested domain names may lag behind runtime-side naming
    """
    if _spine_resolve_quota_config is None:
        return {}

    for candidate in (domain, *aliases):
        try:
            payload = dict(_spine_resolve_quota_config(candidate, config=runtime_config) or {})
        except Exception:
            continue
        if required_keys and all(payload.get(key) is None for key in required_keys):
            continue
        return payload

    return {}


__all__ = ["resolve_runtime_quota"]