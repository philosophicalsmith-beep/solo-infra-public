"""Read-only Wave 5A survival pack bundle."""

from __future__ import annotations

from pathlib import Path

from services.app.restore_manifest import build_restore_manifest


def build_survival_pack_bundle(
    *,
    repo_root: str = "",
    runtime_config: dict | None = None,
    manifest_builder=None,
) -> dict:
    """Build a read-only survival pack summary for recovery surfaces."""
    config = dict(runtime_config or {})
    state = dict(config.get("state", {}) or {})
    root = Path(repo_root or Path.cwd()).expanduser().resolve()
    restore_manifest = (manifest_builder or build_restore_manifest)(
        str(root),
        fact_db_path=str(state.get("fact_db", "") or ""),
        human_notes_path=str(state.get("human_notes", "") or ""),
    )
    blocking_missing_keys = list(restore_manifest.get("blocking_missing_keys", []) or [])
    advisory_missing_keys = list(restore_manifest.get("advisory_missing_keys", []) or [])
    summary = dict(restore_manifest.get("summary", {}) or {})
    recovery_entrypoints = list(restore_manifest.get("recovery_entrypoints", []) or [])
    return {
        "status": str(restore_manifest.get("status", "attention") or "attention"),
        "surface": "survival_pack",
        "generated_at": str(restore_manifest.get("generated_at", "") or ""),
        "recovery_readiness": str(summary.get("recovery_readiness", "blocked") or "blocked"),
        "blocking_missing_keys": blocking_missing_keys,
        "advisory_missing_keys": advisory_missing_keys,
        "restore_manifest": restore_manifest,
        "recovery_entrypoints": recovery_entrypoints,
        "recommended_next_steps": _build_survival_pack_recommendations(
            blocking_missing_keys=blocking_missing_keys,
            advisory_missing_keys=advisory_missing_keys,
            recovery_entrypoints=recovery_entrypoints,
        ),
    }


def _build_survival_pack_recommendations(
    *,
    blocking_missing_keys: list[str],
    advisory_missing_keys: list[str],
    recovery_entrypoints: list[dict],
) -> list[dict]:
    recommendations: list[dict] = []
    for item in recovery_entrypoints:
        key = str(item.get("key", "") or "").strip()
        path = str(item.get("path", "") or "").strip()
        if not key or not path:
            continue
        if key == "current_state":
            recommendations.append(
                {
                    "step": "read_current_state",
                    "reason": "确认当前有效口径与恢复入口",
                    "path": path,
                }
            )
        elif key == "runbooks_dir":
            recommendations.append(
                {
                    "step": "open_runbooks",
                    "reason": "定位可执行的恢复 runbook",
                    "path": path,
                }
            )
        elif key == "runtime_config":
            recommendations.append(
                {
                    "step": "inspect_runtime_config",
                    "reason": "确认 fact_db 与 human_notes 等状态路径",
                    "path": path,
                }
            )
    for key in blocking_missing_keys:
        recommendations.append(
            {
                "step": "restore_required_asset",
                "reason": "blocking_missing",
                "key": key,
            }
        )
    for key in advisory_missing_keys:
        recommendations.append(
            {
                "step": "restore_optional_asset",
                "reason": "advisory_missing",
                "key": key,
            }
        )
    if recommendations:
        return recommendations
    return [
        {
            "step": "verify_survival_pack",
            "reason": "survival_pack_ready",
        }
    ]
