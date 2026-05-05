"""Governance scorecard tests."""

from services.app.task_governance import build_governance_scorecard


def test_build_governance_scorecard_returns_all_dimensions():
    governance = build_governance_scorecard(
        {
            "total_tasks": 10,
            "done_tasks": 4,
            "stale_open_tasks": 2,
            "briefing_completion_rate": 0.5,
            "inbox_total_count": 6,
            "inbox_new_count": 2,
            "inbox_accepted_count": 3,
            "inbox_rejected_count": 1,
            "project_controls": [
                {"control": {"next_action": "先清理 inbox", "health": "on_track"}},
                {"control": {"next_action": "", "health": "blocked"}},
            ],
        }
    )

    assert 0 <= governance["governance_score"] <= 100
    assert 0 <= governance["inbox_discipline_score"] <= 100
    assert 0 <= governance["execution_focus_score"] <= 100
    assert 0 <= governance["project_clarity_score"] <= 100
    assert 0 <= governance["completion_hygiene_score"] <= 100
    assert "inbox_discipline" in governance["scorecard"]
    assert governance["scorecard"]["project_clarity"]["label"] == "Project Clarity"
