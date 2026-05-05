"""Tests for CLI runtime maintenance helpers."""

import solo_agent.interfaces.cli_runtime_operations as cli_runtime_operations


def _runtime_config(tmp_path):
    return {
        "daily_commit": {
            "parent_archive_staging_dir": str(tmp_path / "parent-staging"),
            "parent_archive_receipts_dir": str(tmp_path / "parent-staging" / "receipts"),
        }
    }


def test_reconcile_parent_kb_fails_on_receipt_run_id_mismatch(monkeypatch, tmp_path):
    receipt_dir = tmp_path / "parent-staging" / "receipts"
    receipt_dir.mkdir(parents=True)
    (receipt_dir / "parent-run-serial.json").write_text(
        '{"run_id":"other-run","imported":10,"skipped":0,"failed":0,"file_count":10}',
        encoding="utf-8",
    )
    recorded = {}
    monkeypatch.setattr(
        cli_runtime_operations,
        "get_shadow_daily_commit_run_audit",
        lambda db_path, run_id: {
            "run_id": run_id,
            "archive_applied": 1,
            "published_archive_count": 10,
            "commit_status": "archive_applied_shadow_kb_pending",
        },
    )
    monkeypatch.setattr(
        cli_runtime_operations,
        "mark_shadow_daily_commit_kb_result",
        lambda db_path, parent_run_id, **kwargs: recorded.update(
            {"db_path": db_path, "parent_run_id": parent_run_id, **kwargs}
        ),
    )

    result = cli_runtime_operations.reconcile_parent_kb(
        fact_db_path=str(tmp_path / "fact.db"),
        parent_run_id="parent-run-serial",
        config=_runtime_config(tmp_path),
    )

    assert result["status"] == "failed"
    assert result["reason"] == "receipt_run_id_mismatch"
    assert recorded["commit_status"] == "parent_kb_reconcile_failed"


def test_reconcile_parent_kb_blocks_on_incomplete_receipt(monkeypatch, tmp_path):
    receipt_dir = tmp_path / "parent-staging" / "receipts"
    receipt_dir.mkdir(parents=True)
    (receipt_dir / "parent-run-serial.json").write_text(
        '{"run_id":"parent-run-serial","imported":6,"skipped":1,"failed":0,"file_count":7}',
        encoding="utf-8",
    )
    monkeypatch.setattr(
        cli_runtime_operations,
        "get_shadow_daily_commit_run_audit",
        lambda db_path, run_id: {
            "run_id": run_id,
            "archive_applied": 1,
            "published_archive_count": 10,
            "commit_status": "archive_applied_shadow_kb_pending",
        },
    )

    result = cli_runtime_operations.reconcile_parent_kb(
        fact_db_path=str(tmp_path / "fact.db"),
        parent_run_id="parent-run-serial",
        config=_runtime_config(tmp_path),
    )

    assert result["status"] == "blocked"
    assert result["reason"] == "parent_kb_receipt_incomplete"
    assert result["delivered_count"] == 7


def test_reconcile_parent_kb_marks_full_commit(monkeypatch, tmp_path):
    receipt_dir = tmp_path / "parent-staging" / "receipts"
    receipt_dir.mkdir(parents=True)
    (receipt_dir / "parent-run-serial.json").write_text(
        '{"run_id":"parent-run-serial","imported":10,"skipped":0,"failed":0,"file_count":10}',
        encoding="utf-8",
    )
    recorded = {}
    monkeypatch.setattr(
        cli_runtime_operations,
        "get_shadow_daily_commit_run_audit",
        lambda db_path, run_id: {
            "run_id": run_id,
            "archive_applied": 1,
            "published_archive_count": 10,
            "commit_status": "archive_applied_shadow_kb_pending",
        },
    )
    monkeypatch.setattr(
        cli_runtime_operations,
        "mark_shadow_daily_commit_kb_result",
        lambda db_path, parent_run_id, **kwargs: recorded.update(
            {"db_path": db_path, "parent_run_id": parent_run_id, **kwargs}
        ),
    )

    result = cli_runtime_operations.reconcile_parent_kb(
        fact_db_path=str(tmp_path / "fact.db"),
        parent_run_id="parent-run-serial",
        config=_runtime_config(tmp_path),
    )

    assert result["status"] == "applied"
    assert result["commit_status"] == "full_commit_completed_parent_staging"
    assert recorded["applied"] is True
    assert recorded["delivery_mode"] == "parent_staging_receipt"
