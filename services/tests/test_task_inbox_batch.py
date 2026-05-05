"""Inbox batch triage tests."""

from services.app.task_inbox_batch import execute
from services.taskforge.store import create_inbox_item, list_inbox_items, list_task_runs


def test_task_inbox_batch_can_preview_and_apply_policy_actions(tmp_path):
    db_path = str(tmp_path / "fact.db")
    create_inbox_item(
        db_path,
        title="高价值候选",
        priority="P1",
        policy_action="accept",
        policy_reason="高价值",
        urgency_score=95,
    )
    create_inbox_item(
        db_path,
        title="低价值噪音",
        priority="P3",
        policy_action="reject",
        policy_reason="低价值",
        urgency_score=20,
    )

    preview = execute(db_path, limit=10, accept_threshold=85, apply_changes=False)
    preview_runs = list_task_runs(db_path, limit=10)
    applied = execute(db_path, limit=10, accept_threshold=85, apply_changes=True)
    all_runs = list_task_runs(db_path, limit=10)
    inbox_items = list_inbox_items(db_path, limit=10)

    assert preview["summary"]["candidate_accept_count"] == 1
    assert preview["summary"]["candidate_reject_count"] == 1
    assert preview["summary"]["accepted_count"] == 0
    assert "run_record" not in preview
    assert preview_runs == []
    assert any(item["decision"]["action"] == "accept" for item in preview["decisions"])
    assert applied["summary"]["accepted_count"] == 1
    assert applied["summary"]["rejected_count"] == 1
    assert applied["run_record"]["run_type"] == "inbox_batch_apply"
    assert len(all_runs) == 1
    assert {item["status"] for item in inbox_items} == {"accepted", "rejected"}
