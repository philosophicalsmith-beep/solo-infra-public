import pytest
from solo_agent.core.governance_tier_policy import (
    classify_governance_condition,
    evaluate_production_readiness,
    BLOCKER_CONDITIONS,
    WARNING_CONDITIONS,
    INFO_CONDITIONS,
)

@pytest.mark.parametrize("condition", BLOCKER_CONDITIONS)
def test_blocker_conditions_classified_correctly(condition):
    assert classify_governance_condition(condition) == "BLOCKER"

@pytest.mark.parametrize("condition", WARNING_CONDITIONS)
def test_warning_conditions_classified_correctly(condition):
    assert classify_governance_condition(condition) == "WARNING"

@pytest.mark.parametrize("condition", INFO_CONDITIONS)
def test_info_conditions_classified_correctly(condition):
    assert classify_governance_condition(condition) == "INFO"

def test_unknown_condition_is_info():
    assert classify_governance_condition("some_unknown_condition") == "INFO"

def test_trial_stage_with_no_blockers():
    result = evaluate_production_readiness(
        blockers=[],
        warnings=["overconservative_singleton_ratio"],
        stage="trial",
    )
    assert result["verdict"] == "GO_WITH_ALERTS"
    assert result["is_blocked"] is False
    assert result["can_proceed_with_alerts"] is True

def test_trial_stage_with_blocker():
    result = evaluate_production_readiness(
        blockers=["event_id_drift_watchlist_active"],
        warnings=[],
        stage="trial",
    )
    assert result["verdict"] == "STOP"
    assert result["is_blocked"] is True
    assert len(result["hard_blockers"]) == 1

def test_full_production_ignores_warnings():
    result = evaluate_production_readiness(
        blockers=[],
        warnings=["relation_residual_present", "batch_coverage_gap"],
        stage="full_production",
    )
    assert result["verdict"] == "GO"
    assert result["is_blocked"] is False

def test_full_production_still_stops_on_blocker():
    result = evaluate_production_readiness(
        blockers=["benchmark_not_ready"],
        warnings=[],
        stage="full_production",
    )
    assert result["verdict"] == "STOP"
    assert result["is_blocked"] is True

def test_blocker_demoted_from_warning():
    result = evaluate_production_readiness(
        blockers=[],
        warnings=["relation_residual_present"],
        stage="trial",
    )
    assert result["verdict"] == "GO_WITH_ALERTS"
    assert result["is_blocked"] is False
