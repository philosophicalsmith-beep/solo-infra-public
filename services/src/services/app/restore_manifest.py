"""Minimum survival pack / restore manifest helpers."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

import yaml  # type: ignore[import-untyped]

BLOCKING_SURVIVAL_KEYS = {
    "runtime_config",
    "current_state",
    "runbooks_dir",
    "fact_db",
    "human_notes",
}


def build_restore_manifest(
    root_dir: str,
    *,
    fact_db_path: str = "",
    human_notes_path: str = "",
    now: datetime | None = None,
) -> dict:
    """Build one local restore manifest from repo structure plus runtime config."""
    root = Path(root_dir).expanduser().resolve()
    current = (now or datetime.now()).replace(microsecond=0)
    state_paths = _resolve_state_paths(
        root=root,
        fact_db_path=fact_db_path,
        human_notes_path=human_notes_path,
    )
    required_assets = [
        _build_asset("runtime_config", root / "solo-agent" / "config.yaml", category="config"),
        _build_asset("current_state", root / "docs" / "current-state.md", category="docs"),
        _build_asset("runbooks_dir", root / "docs" / "runbooks", category="docs"),
        _build_asset("profiles_dir", root / "profiles", category="profiles"),
        _build_asset("skills_dir", root / "skills", category="skills"),
        _build_asset(
            "taskforge_schedules",
            root / "services" / "src" / "services" / "heart" / "taskforge_schedules.yaml",
            category="runtime",
        ),
        _build_asset("fact_db", state_paths["fact_db"], category="state"),
        _build_asset("human_notes", state_paths["human_notes"], category="state"),
    ]
    blocking_missing_keys: list[str] = []
    advisory_missing_keys: list[str] = []
    for item in required_assets:
        if item["exists"]:
            continue
        if item["key"] in BLOCKING_SURVIVAL_KEYS:
            blocking_missing_keys.append(item["key"])
        else:
            advisory_missing_keys.append(item["key"])

    if blocking_missing_keys:
        recovery_readiness = "blocked"
    elif advisory_missing_keys:
        recovery_readiness = "degraded"
    else:
        recovery_readiness = "ready"

    summary = {
        "total_required": len(required_assets),
        "existing_required": sum(1 for item in required_assets if item["exists"]),
        "missing_required": sum(1 for item in required_assets if not item["exists"]),
        "recovery_readiness": recovery_readiness,
    }
    recovery_entrypoints = [
        _build_asset("current_state", root / "docs" / "current-state.md", category="docs"),
        _build_asset("runbooks_dir", root / "docs" / "runbooks", category="docs"),
        _build_asset("runtime_config", root / "solo-agent" / "config.yaml", category="config"),
        _build_asset("survival_pack_check", root / "scripts" / "check_min_survival_pack.sh", category="runtime"),
    ]
    status = "ready" if recovery_readiness == "ready" else "attention"
    payload = {
        "generated_at": current.isoformat(),
        "root_dir": str(root),
        "required_assets": required_assets,
        "summary": summary,
        "status": status,
        "blocking_missing_keys": blocking_missing_keys,
        "advisory_missing_keys": advisory_missing_keys,
        "recovery_entrypoints": recovery_entrypoints,
    }
    payload["markdown"] = render_restore_manifest(payload)
    return payload


def render_restore_manifest(payload: dict) -> str:
    """Render one human-readable restore manifest."""
    summary = dict(payload.get("summary", {}) or {})
    assets = list(payload.get("required_assets", []) or [])
    lines = [
        "# Minimum Survival Pack",
        "",
        f"- 生成时间：{payload.get('generated_at', '')}",
        f"- 仓库根目录：{payload.get('root_dir', '')}",
        (
            f"- Required assets：{summary.get('total_required', 0)}"
            f" | 已存在 {summary.get('existing_required', 0)}"
            f" | 缺失 {summary.get('missing_required', 0)}"
        ),
        "",
        "## Required Assets",
        "",
    ]
    for item in assets:
        status = "PASS" if item["exists"] else "MISS"
        lines.append(f"- [{status}] {item['key']} | {item['path']}")
    return "\n".join(lines).strip()


def _resolve_state_paths(*, root: Path, fact_db_path: str, human_notes_path: str) -> dict:
    config_path = root / "solo-agent" / "config.yaml"
    parsed: dict[str, object] = {}
    if config_path.exists():
        parsed = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}
    raw_state = parsed.get("state", {})
    state = dict(raw_state) if isinstance(raw_state, dict) else {}
    resolved_fact_db = str(fact_db_path or state.get("fact_db", "") or "").strip()
    resolved_human_notes = str(human_notes_path or state.get("human_notes", "") or "").strip()
    return {
        "fact_db": Path(resolved_fact_db).expanduser() if resolved_fact_db else root / ".missing" / "fact.db",
        "human_notes": Path(resolved_human_notes).expanduser() if resolved_human_notes else root / ".missing" / "human-notes",
    }


def _build_asset(key: str, path: Path, *, category: str) -> dict:
    return {
        "key": key,
        "category": category,
        "path": str(path),
        "exists": path.exists(),
        "is_dir": path.is_dir(),
    }
