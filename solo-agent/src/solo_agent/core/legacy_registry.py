"""Registry for legacy entrypoints that remain visible for compatibility."""

from __future__ import annotations

LEGACY_DAILY_BRIEFING_SKILL = "daily-briefing"
LEGACY_URGENT_SCAN_SKILL = "urgent-scan"
LEGACY_DAILY_BRIEFING_DRY_RUN_TOOL = "daily_briefing_dry_run"
LEGACY_DAILY_BRIEFING_DRY_RUN_SCOPE = "daily_briefing_dry_run_only"

CURRENT_SKILL_ENTRYPOINTS = frozenset(
    {
        "event-followup",
        "ai-butaidong-headline",
        "topic-research",
        "monthly-topic-landscape",
        "knowledge-wiki-compile",
        "weekly-digest",
    }
)

LEGACY_ENTRYPOINT_REGISTRY = {
    LEGACY_DAILY_BRIEFING_SKILL: {
        "entrypoint_type": "skill",
        "status": "compatibility_runtime",
        "retention_reason": "historical run ids, knowledge staging archives, and audit records still use this skill name",
        "replacement_command": "bash scripts/run_world_intelligence_loop.sh",
        "operator_dry_run_command": "bash scripts/check_world_intelligence_local_surface.sh",
        "removed_message": "[solo-agent] legacy briefing 入口已退出当前正式主线：当前不会再尝试任何 legacy fallback。",
        "deletion_prerequisites": (
            "historical run_id lookups no longer require the skill name",
            "knowledge staging archive paths have migrated away from daily-briefing",
            "control-plane dry-run compatibility checks have a current-main replacement",
        ),
    },
    LEGACY_URGENT_SCAN_SKILL: {
        "entrypoint_type": "skill",
        "status": "retired_blocked_entrypoint",
        "retention_reason": "kept only to return an explicit retirement contract instead of an unsupported-skill error",
        "replacement_command": "bash scripts/run_world_intelligence_loop.sh",
        "operator_dry_run_command": "bash scripts/check_world_intelligence_local_surface.sh",
        "removed_message": "[solo-agent] urgent-scan 已退役：它不再作为常驻资讯 surface 运行；当前正式情报主线已切到 world-intelligence-v1。",
        "removed_error": "urgent-scan 已退役：不再作为常驻资讯 surface 运行，请改用 world-intelligence-v1 情报层主线。",
        "deletion_prerequisites": (
            "CLI compatibility tests no longer need the explicit removed-entrypoint contract",
            "operator docs no longer mention urgent-scan as an invokable command",
        ),
    },
}

ACCEPTED_LEGACY_SKILLS = frozenset(LEGACY_ENTRYPOINT_REGISTRY)
REMOVED_LEGACY_SKILLS = frozenset(
    skill
    for skill, entry in LEGACY_ENTRYPOINT_REGISTRY.items()
    if entry["status"] == "retired_blocked_entrypoint"
)


def get_legacy_entrypoint(skill: str) -> dict | None:
    entry = LEGACY_ENTRYPOINT_REGISTRY.get(skill)
    return dict(entry) if entry is not None else None


def is_removed_legacy_entrypoint(skill: str) -> bool:
    return skill in REMOVED_LEGACY_SKILLS


def supported_skill_names() -> frozenset[str]:
    return CURRENT_SKILL_ENTRYPOINTS | ACCEPTED_LEGACY_SKILLS


def unsupported_skill_error_detail() -> str:
    return (
        "当前正式 skill 入口聚焦 event-followup / ai-butaidong-headline / topic-research / "
        "monthly-topic-landscape / knowledge-wiki-compile；"
        "daily-briefing 仅保留 legacy compatibility 执行路径"
    )
