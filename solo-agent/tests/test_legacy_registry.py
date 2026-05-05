from solo_agent.core.legacy_registry import (
    CURRENT_SKILL_ENTRYPOINTS,
    LEGACY_DAILY_BRIEFING_DRY_RUN_SCOPE,
    LEGACY_DAILY_BRIEFING_DRY_RUN_TOOL,
    LEGACY_DAILY_BRIEFING_SKILL,
    LEGACY_ENTRYPOINT_REGISTRY,
    LEGACY_URGENT_SCAN_SKILL,
    get_legacy_entrypoint,
    is_removed_legacy_entrypoint,
    supported_skill_names,
)


def test_legacy_registry_declares_reasons_replacements_and_deletion_prerequisites():
    for skill in (LEGACY_DAILY_BRIEFING_SKILL, LEGACY_URGENT_SCAN_SKILL):
        entry = get_legacy_entrypoint(skill)

        assert entry is not None
        assert entry["retention_reason"]
        assert entry["replacement_command"] == "bash scripts/run_world_intelligence_loop.sh"
        assert entry["operator_dry_run_command"] == "bash scripts/check_world_intelligence_local_surface.sh"
        assert entry["deletion_prerequisites"]


def test_legacy_registry_distinguishes_compat_runtime_from_removed_entrypoint():
    assert LEGACY_ENTRYPOINT_REGISTRY[LEGACY_DAILY_BRIEFING_SKILL]["status"] == "compatibility_runtime"
    assert is_removed_legacy_entrypoint(LEGACY_DAILY_BRIEFING_SKILL) is False
    assert is_removed_legacy_entrypoint(LEGACY_URGENT_SCAN_SKILL) is True


def test_supported_skill_names_include_current_and_accepted_legacy_names():
    supported = supported_skill_names()

    assert CURRENT_SKILL_ENTRYPOINTS <= supported
    assert LEGACY_DAILY_BRIEFING_SKILL in supported
    assert LEGACY_URGENT_SCAN_SKILL in supported


def test_control_plane_legacy_dry_run_scope_is_registered_once():
    assert LEGACY_DAILY_BRIEFING_DRY_RUN_TOOL == "daily_briefing_dry_run"
    assert LEGACY_DAILY_BRIEFING_DRY_RUN_SCOPE == "daily_briefing_dry_run_only"
