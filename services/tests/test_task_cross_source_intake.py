"""Cross-source intake tests."""

from pathlib import Path

from services.app.task_cross_source_intake import ingest_from_governance, ingest_from_note_lines, ingest_from_task_review
from services.taskforge.store import create_project, create_task, set_task_blocked_reason


def test_cross_source_intake_can_project_review_and_governance_to_inbox(tmp_path):
    db_path = str(tmp_path / "fact.db")
    project = create_project(db_path, name="治理项目", priority="P1")
    overdue = create_task(db_path, title="逾期任务", priority="P1", project_id=project["id"], due_date="2026-03-30")
    blocked = create_task(db_path, title="阻塞任务", priority="P1", project_id=project["id"])
    set_task_blocked_reason(db_path, blocked["id"], blocked_reason="等待外部输入")

    review_items = ingest_from_task_review(db_path, limit=5)
    governance_items = ingest_from_governance(db_path, limit=5)

    assert review_items[0]["source_type"] == "task_review"
    assert "source=task_review" in review_items[0]["policy_reason"]
    assert any(item["source_type"] == "task_governance" for item in governance_items)


def test_cross_source_intake_can_project_note_lines_to_inbox(tmp_path):
    db_path = str(tmp_path / "fact.db")
    note_path = Path(tmp_path / "notes.txt")
    note_path.write_text("# 标题\n推进 autopilot\n补 governance\n", encoding="utf-8")

    items = ingest_from_note_lines(db_path, str(note_path), default_priority="P2", limit=5)

    assert len(items) == 2
    assert items[0]["source_type"] == "notes"
    assert "score=" in items[0]["policy_reason"]
