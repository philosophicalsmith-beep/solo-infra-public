"""Archive commit result update helpers for fact_store."""

from pathlib import Path

from solo_agent.core.fact_db import connect_fact_db


def mark_shadow_daily_commit_publish_result(
    db_path: str,
    parent_run_id: str,
    *,
    applied: bool,
    delivery_mode: str = "",
    error: str = "",
    commit_status: str | None = None,
) -> None:
    """Update parent commit audit after applying telegram-only publish or failure."""
    conn = connect_fact_db(str(Path(db_path).expanduser()))
    conn.execute(
        """
        UPDATE shadow_daily_commit_runs
        SET publish_applied = ?,
            publish_delivery_mode = ?,
            publish_applied_at = CASE WHEN ? THEN CURRENT_TIMESTAMP ELSE publish_applied_at END,
            publish_error = ?,
            commit_status = COALESCE(?, commit_status)
        WHERE parent_run_id = ?
        """,
        (
            1 if applied else 0,
            delivery_mode,
            1 if applied else 0,
            error,
            commit_status,
            parent_run_id,
        ),
    )
    conn.commit()
    conn.close()


def mark_shadow_daily_commit_readback_result(
    db_path: str,
    parent_run_id: str,
    *,
    applied: bool,
    delivery_mode: str = "",
    error: str = "",
    commit_status: str | None = None,
) -> None:
    """Update parent commit audit after applying parent readback or failure."""
    conn = connect_fact_db(str(Path(db_path).expanduser()))
    conn.execute(
        """
        UPDATE shadow_daily_commit_runs
        SET readback_applied = ?,
            readback_delivery_mode = ?,
            readback_applied_at = CASE WHEN ? THEN CURRENT_TIMESTAMP ELSE readback_applied_at END,
            readback_error = ?,
            commit_status = COALESCE(?, commit_status)
        WHERE parent_run_id = ?
        """,
        (
            1 if applied else 0,
            delivery_mode,
            1 if applied else 0,
            error,
            commit_status,
            parent_run_id,
        ),
    )
    conn.commit()
    conn.close()


def mark_shadow_daily_commit_settlement_result(
    db_path: str,
    parent_run_id: str,
    *,
    applied: bool,
    delivery_mode: str = "",
    error: str = "",
    commit_status: str | None = None,
) -> None:
    """Update parent commit audit after applying parent settlement or failure."""
    conn = connect_fact_db(str(Path(db_path).expanduser()))
    conn.execute(
        """
        UPDATE shadow_daily_commit_runs
        SET settlement_applied = ?,
            settlement_delivery_mode = ?,
            settlement_applied_at = CASE WHEN ? THEN CURRENT_TIMESTAMP ELSE settlement_applied_at END,
            settlement_error = ?,
            commit_status = COALESCE(?, commit_status)
        WHERE parent_run_id = ?
        """,
        (
            1 if applied else 0,
            delivery_mode,
            1 if applied else 0,
            error,
            commit_status,
            parent_run_id,
        ),
    )
    conn.commit()
    conn.close()


def mark_shadow_daily_commit_archive_result(
    db_path: str,
    parent_run_id: str,
    *,
    applied: bool,
    delivery_mode: str = "",
    error: str = "",
    commit_status: str | None = None,
) -> None:
    """Update parent commit audit after applying parent archive export or failure."""
    conn = connect_fact_db(str(Path(db_path).expanduser()))
    conn.execute(
        """
        UPDATE shadow_daily_commit_runs
        SET archive_applied = ?,
            archive_delivery_mode = ?,
            archive_applied_at = CASE WHEN ? THEN CURRENT_TIMESTAMP ELSE archive_applied_at END,
            archive_error = ?,
            commit_status = COALESCE(?, commit_status)
        WHERE parent_run_id = ?
        """,
        (
            1 if applied else 0,
            delivery_mode,
            1 if applied else 0,
            error,
            commit_status,
            parent_run_id,
        ),
    )
    conn.commit()
    conn.close()


def mark_shadow_daily_commit_kb_result(
    db_path: str,
    parent_run_id: str,
    *,
    applied: bool,
    delivery_mode: str = "",
    receipt_path: str = "",
    imported_count: int = 0,
    skipped_count: int = 0,
    failed_count: int = 0,
    error: str = "",
    commit_status: str | None = None,
) -> None:
    """Update parent commit audit after reconciling KB parent-staging ingestion."""
    conn = connect_fact_db(str(Path(db_path).expanduser()))
    conn.execute(
        """
        UPDATE shadow_daily_commit_runs
        SET kb_reconciled = ?,
            kb_delivery_mode = ?,
            kb_reconciled_at = CASE WHEN ? THEN CURRENT_TIMESTAMP ELSE kb_reconciled_at END,
            kb_error = ?,
            kb_receipt_path = ?,
            kb_imported_count = ?,
            kb_skipped_count = ?,
            kb_failed_count = ?,
            commit_status = COALESCE(?, commit_status)
        WHERE parent_run_id = ?
        """,
        (
            1 if applied else 0,
            delivery_mode,
            1 if applied else 0,
            error,
            receipt_path,
            int(imported_count or 0),
            int(skipped_count or 0),
            int(failed_count or 0),
            commit_status,
            parent_run_id,
        ),
    )
    conn.commit()
    conn.close()
