from __future__ import annotations

from services.app.world_intelligence_ingest import connect_world_intelligence_db, init_world_intelligence_tables
from solo_agent.interfaces.world_intelligence_manual_ops_cli import run_manual_event_operation


def _seed_event(db_path: str, event_id: str, title_cn: str, **kw) -> None:
    init_world_intelligence_tables(db_path)
    with connect_world_intelligence_db(db_path) as conn:
        conn.execute(
            """
            INSERT INTO world_intel_events
                (event_id, run_id, story_key, window_start, window_end,
                 title_cn, title_original, summary_cn, main_category,
                 source_count, importance_judgement, created_at,
                 active_in_window, primary_geo, first_seen_at, last_seen_at)
            VALUES (?, 'run1', ?, '2026-01-01', '2026-01-01',
                    ?, ?, ?, ?, 1, ?, datetime('now'), 1, ?,
                    '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z')
            """,
            (
                event_id,
                kw.get("story_key", f"sk_{event_id}"),
                title_cn,
                kw.get("title_original", title_cn),
                kw.get("summary_cn", ""),
                kw.get("main_category", "国际"),
                kw.get("importance", "medium"),
                kw.get("primary_geo", "foreign"),
            ),
        )
        conn.commit()


def test_run_manual_event_operation_merge_uses_governance_contract(tmp_path):
    db = str(tmp_path / "fact.db")
    _seed_event(db, "ev_src", "来源事件")
    _seed_event(db, "ev_tgt", "目标事件")

    result = run_manual_event_operation(
        fact_db_path=db,
        command="merge",
        source_event_id="ev_src",
        target_event_id="ev_tgt",
        operator="cli-test",
    )

    with connect_world_intelligence_db(db, read_only=True) as conn:
        correction = conn.execute(
            """
            SELECT operation_type, idempotency_key
            FROM world_intel_manual_corrections
            ORDER BY created_at DESC
            LIMIT 1
            """
        ).fetchone()

    assert result["ok"] is True
    assert result["source_deactivated"] is True
    assert correction is not None
    assert correction[0] == "merge"
    assert str(correction[1] or "").strip() != ""


def test_run_manual_event_operation_relink_uses_governance_contract(tmp_path):
    db = str(tmp_path / "fact.db")
    _seed_event(db, "ev_src", "增量事件")
    _seed_event(db, "ev_tgt", "主线事件")

    result = run_manual_event_operation(
        fact_db_path=db,
        command="relink",
        source_event_id="ev_src",
        target_event_id="ev_tgt",
        operator="cli-test",
    )

    with connect_world_intelligence_db(db, read_only=True) as conn:
        correction = conn.execute(
            """
            SELECT operation_type, idempotency_key
            FROM world_intel_manual_corrections
            ORDER BY created_at DESC
            LIMIT 1
            """
        ).fetchone()

    assert result["ok"] is True
    assert result["source_deactivated"] is True
    assert correction is not None
    assert correction[0] == "relink"
    assert str(correction[1] or "").strip() != ""


def test_run_manual_event_operation_split_uses_governance_contract(tmp_path):
    db = str(tmp_path / "fact.db")
    _seed_event(db, "ev_src", "复合事件")

    result = run_manual_event_operation(
        fact_db_path=db,
        command="split",
        event_id="ev_src",
        new_title_cn="拆分后的新事件",
        operator="cli-test",
        expected_source_version=1,
    )

    with connect_world_intelligence_db(db, read_only=True) as conn:
        correction = conn.execute(
            """
            SELECT operation_type, idempotency_key
            FROM world_intel_manual_corrections
            ORDER BY created_at DESC
            LIMIT 1
            """
        ).fetchone()

    assert result["ok"] is True
    assert str(result.get("new_event_id") or "").startswith("wi_")
    assert correction is not None
    assert correction[0] == "split"
    assert str(correction[1] or "").strip() != ""
