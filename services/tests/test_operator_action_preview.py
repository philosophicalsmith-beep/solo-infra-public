"""Tests for operator action preview surface."""

from datetime import datetime

from services.taskforge.store import create_inbox_item, create_project, create_task


def test_operator_action_preview_collects_preview_only_actions(tmp_path):
    from services.app.operator_action_preview import execute

    db_path = str(tmp_path / "fact.db")
    project = create_project(db_path, name="Preview Actions", priority="P1")
    create_task(
        db_path,
        title="逾期任务",
        project_id=project["id"],
        priority="P1",
        due_date="2026-04-09",
    )
    create_inbox_item(
        db_path,
        title="候选 inbox",
        priority="P1",
        policy_action="accept",
        urgency_score=95,
    )

    result = execute(db_path, limit=5, now=datetime(2026, 4, 10, 10, 0, 0))

    assert result["summary"]["total_count"] >= 1
    assert result["summary"]["read_only"] is True
    assert result["contract"]["read_only"] is True
    assert result["contract"]["write_operations"] == []
    assert result["candidate_actions"][0]["mode"] == "preview"
    assert "reason_codes" in result["candidate_actions"][0]
    assert "read_only_contract=enabled" in result["markdown"]
    assert "## Candidate Actions" in result["markdown"]
