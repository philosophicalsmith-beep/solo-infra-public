from __future__ import annotations


def test_world_intel_eval_records_cases_and_scores_actions(tmp_path):
    from services.app.world_intelligence_eval import (
        record_world_intel_eval_case,
        run_world_intel_governance_eval,
        summarize_world_intel_eval_report,
    )

    db_path = str(tmp_path / "fact.db")
    record_world_intel_eval_case(
        db_path,
        {
            "case_id": "case-merge-1",
            "case_type": "merge",
            "input_event": {"event_id": "wi_new", "event_version": 1},
            "candidate_events": [{"event_id": "wi_old", "event_version": 4}],
            "expected_action": {
                "action_type": "merge",
                "source_event_id": "wi_new",
                "target_event_id": "wi_old",
            },
            "source": "regression",
        },
    )
    record_world_intel_eval_case(
        db_path,
        {
            "case_id": "case-noop-1",
            "case_type": "noop",
            "input_event": {"event_id": "wi_unclear", "event_version": 1},
            "candidate_events": [],
            "expected_action": {
                "action_type": "noop",
                "source_event_id": "wi_unclear",
            },
            "source": "regression",
        },
    )

    def runner(payload: dict) -> dict:
        if payload["case_id"] == "case-merge-1":
            return {
                "action_type": "merge",
                "source_event_id": "wi_new",
                "target_event_id": "wi_old",
            }
        return {
            "action_type": "merge",
            "source_event_id": "wi_unclear",
            "target_event_id": "wrong",
        }

    report = run_world_intel_governance_eval(db_path, llm_runner=runner, now="2026-04-25T00:00:00Z")

    assert report["status"] == "ok"
    assert report["case_count"] == 2
    assert report["passed_count"] == 1
    assert report["failed_count"] == 1
    assert report["metrics"]["accuracy"] == 0.5
    assert report["metrics"]["by_expected_action"]["merge"]["passed"] == 1
    assert report["metrics"]["by_expected_action"]["noop"]["failed"] == 1

    summary = summarize_world_intel_eval_report(db_path)
    assert summary["status"] == "ok"
    assert summary["latest_run"]["run_id"] == report["run_id"]
    assert summary["latest_run"]["failed_count"] == 1


def test_world_intel_eval_compares_reclassify_fields(tmp_path):
    from services.app.world_intelligence_eval import record_world_intel_eval_case, run_world_intel_governance_eval

    db_path = str(tmp_path / "fact.db")
    record_world_intel_eval_case(
        db_path,
        {
            "case_id": "case-reclassify-1",
            "case_type": "reclassify",
            "input_event": {"event_id": "wi_geo", "event_version": 1},
            "candidate_events": [],
            "expected_action": {
                "action_type": "reclassify",
                "source_event_id": "wi_geo",
                "new_geo": "china",
                "new_category": "科技",
            },
            "source": "manual",
        },
    )

    report = run_world_intel_governance_eval(
        db_path,
        llm_runner=lambda _payload: {
            "action_type": "reclassify",
            "source_event_id": "wi_geo",
            "new_geo": "china",
            "new_category": "金融",
        },
        now="2026-04-25T00:00:00Z",
    )

    assert report["failed_count"] == 1
    assert report["case_results"][0]["mismatches"] == ["new_category"]
