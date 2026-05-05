"""Tests for operator night closeout surface."""

from datetime import datetime
import os

import pytest

from services.taskforge.store import create_project, create_task


def test_operator_night_closeout_renders_sleep_and_resume_brief(tmp_path):
    from services.app.operator_night_closeout import execute

    db_path = str(tmp_path / "fact.db")
    project = create_project(db_path, name="Night Closeout", priority="P1")
    create_task(
        db_path,
        title="明早第一步",
        project_id=project["id"],
        priority="P1",
        due_date="2026-04-10",
    )

    result = execute(
        db_path,
        limit=5,
        now=datetime(2026, 4, 10, 23, 0, 0),
        resume_candidates=[],
        free_windows=[],
    )

    assert result["summary"]["open_count"] >= 1
    assert result["summary"]["read_only"] is True
    assert "resume_pack" in result
    assert "decision_queue" in result
    assert "action_preview" in result
    assert "survival_pack" in result
    assert result["contract"]["read_only"] is True
    assert result["contract"]["write_operations"] == []
    assert result["resume_pack"]["summary"]["read_only"] is True
    assert result["action_preview"]["summary"]["read_only"] is True
    assert "read_only_contract=enabled" in result["markdown"]
    assert "## Tomorrow First Step" in result["markdown"]
    assert result["summary"]["overall_status"] in {"ok", "actionable", "attention_required"}


def test_operator_night_closeout_supports_read_only_taskforge_db(tmp_path):
    from services.app.operator_night_closeout import execute

    db_path = tmp_path / "fact.db"
    project = create_project(str(db_path), name="Read Only Night Closeout", priority="P1")
    create_task(
        str(db_path),
        title="只读库也能生成夜间收口",
        project_id=project["id"],
        priority="P1",
        due_date="2026-04-10",
    )

    original_mode = db_path.stat().st_mode
    os.chmod(db_path, 0o444)
    try:
        result = execute(
            str(db_path),
            limit=5,
            now=datetime(2026, 4, 10, 23, 0, 0),
            resume_candidates=[],
            free_windows=[],
        )
    finally:
        os.chmod(db_path, original_mode)

    assert result["summary"]["open_count"] >= 1
    assert "TaskForge Operator Closeout" in result["resume_pack"]["operator_review"]["markdown"]


@pytest.mark.parametrize(
    ("summary", "resume_summary", "expected"),
    [
        ({"missing_asset_count": 1, "decision_count": 0, "preview_count": 0}, {"overall_status": "ok"}, "attention_required"),
        ({"missing_asset_count": 0, "decision_count": 1, "preview_count": 0}, {"overall_status": "ok"}, "actionable"),
        ({"missing_asset_count": 0, "decision_count": 0, "preview_count": 1}, {"overall_status": "ok"}, "actionable"),
        ({"missing_asset_count": 0, "decision_count": 0, "preview_count": 0}, {"overall_status": "ok"}, "ok"),
        ({"missing_asset_count": 0, "decision_count": 0, "preview_count": 0}, {"overall_status": "actionable"}, "actionable"),
    ],
)
def test_operator_night_closeout_overall_status_semantics(summary, resume_summary, expected):
    from services.app.operator_night_closeout import _derive_night_closeout_overall_status

    assert _derive_night_closeout_overall_status(
        summary=summary,
        resume_pack={"summary": resume_summary},
    ) == expected
