"""Three-tier governance policy for production gating.

Tier definitions:
- BLOCKER: system foundation unstable, must stop
- WARNING: can continue but must mark/alert
- INFO: observe only, no action required
"""

from __future__ import annotations

BLOCKER_CONDITIONS = {
    "benchmark_not_ready",
    "event_id_drift_watchlist_active",
    # Trial-gate hard blockers — command scope or safety violations
    "trial_command_validation_failed",
    "trial_command_must_remain_dry_run_shell",
    "trial_command_must_use_shadow_serial",
    "trial_command_must_enable_parent_publish",
    "trial_scope_exceeds_parent_publish",
    # Preflight safety gates — must not be demoted to WARNING
    "legacy_daily_path_unverified",
}

WARNING_CONDITIONS = {
    "relation_residual_present",
    "batch_coverage_gap",
    "publish_selection_clipped",
    "readback_fanout_large",
    "trial_health_attention_required",
    "observation_relation_residual_present",
    "watchlist_escalation",
    "phase_de_not_ready",
    "trial_gate_blocked",
    "relation_distinct_not_stably_zero",
    "relation_needs_review_present",
    "incremental_signal_missing",
    "overconservative_singleton_ratio",
    "duplicate_signal_absent",
    "latest_window_duplicate_absent",
    "same_event_plateau",
    "latest_window_high_severity_pairs_present",
    "recurring_high_severity_pairs_present",
    "benchmark_accuracy_below_threshold",
    "benchmark_has_review_misses",
}

INFO_CONDITIONS = {
    "benchmark_gating_sample_thin",
    "relation_llm_shadow_thin",
    "batch_coverage_watch",
    "readback_fanout_info",
    "trial_max_batches_below_recommended",
}


def classify_governance_condition(condition: str) -> str:
    """Classify one condition into BLOCKER / WARNING / INFO."""
    normalized = str(condition or "").strip().lower()
    for blocker in BLOCKER_CONDITIONS:
        if blocker == condition or blocker.replace("_", " ") == normalized:
            return "BLOCKER"
    for warning in WARNING_CONDITIONS:
        if warning == condition or warning.replace("_", " ") == normalized:
            return "WARNING"
    return "INFO"


def evaluate_production_readiness(
    *,
    blockers: list[str],
    warnings: list[str],
    info_only: list[str] | None = None,
    stage: str = "trial",
) -> dict:
    """Evaluate production readiness using tiered policy.

    Args:
        blockers: raw blocker list from current gate
        warnings: raw warning list from current gate
        info_only: informational conditions
        stage: 'trial' or 'full_production'

    Returns:
        Dict with verdict, hard_blockers, active_warnings, and recommended_action.
    """
    info_only = list(info_only or [])
    hard_blockers = [b for b in blockers if classify_governance_condition(b) == "BLOCKER"]
    soft_warnings = (
        [b for b in blockers if classify_governance_condition(b) == "WARNING"]
        + list(warnings)
    )

    if stage == "full_production":
        verdict = "GO" if not hard_blockers else "STOP"
    else:
        verdict = "GO_WITH_ALERTS" if not hard_blockers else "STOP"

    return {
        "verdict": verdict,
        "stage": stage,
        "hard_blockers": hard_blockers,
        "active_warnings": soft_warnings,
        "info_conditions": info_only,
        "is_blocked": verdict == "STOP",
        "can_proceed_with_alerts": verdict == "GO_WITH_ALERTS",
    }
