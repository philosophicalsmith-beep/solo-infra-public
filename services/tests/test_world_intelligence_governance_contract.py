from __future__ import annotations

from services.app.world_intelligence_governance_contract import apply_world_intel_governance_action
from services.app.world_intelligence_ingest import connect_world_intelligence_db
from services.app.world_intelligence_ingest import init_world_intelligence_tables


def _seed_event(
    db_path: str,
    *,
    event_id: str,
    title_cn: str,
    event_version: int = 1,
    created_at: str = "2026-04-24T12:00:00Z",
) -> None:
    init_world_intelligence_tables(db_path)
    with connect_world_intelligence_db(db_path) as conn:
        conn.execute(
            """
            INSERT INTO world_intel_events (
                event_id, run_id, story_key, window_start, window_end,
                title_cn, title_original, summary_cn, main_category, topic_tags_json,
                source_count, rough_authority_count, importance_judgement, continuity_state,
                why_included, classification_confidence, merge_confidence,
                source_mix_json, rank_bucket, rank_tuple_json, read_state, attention_state,
                first_seen_at, last_seen_at, last_material_update_at, material_update_reason,
                last_read_at, read_version, active_in_window, window_bucket_day,
                window_bucket_week, window_bucket_month, created_at, primary_geo,
                event_version, merged_into_event_id, governance_state
            ) VALUES (
                ?, 'test-run', ?, ?, ?, ?, ?, '', '国际', '[]',
                1, 1, 'medium', 'new',
                '', 1.0, 1.0,
                '[]', 'mid', '[]', 'unread', 'fresh',
                ?, ?, ?, '',
                '', 0, 1, '2026-04-24',
                '2026-W17', '2026-04', ?, '',
                ?, '', 'stable'
            )
            """,
            (
                event_id,
                f"story-{event_id}",
                created_at,
                created_at,
                title_cn,
                title_cn,
                created_at,
                created_at,
                created_at,
                created_at,
                event_version,
            ),
        )
        conn.commit()


def test_init_world_intelligence_tables_creates_governance_contract_tables(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)

    with connect_world_intelligence_db(db_path, read_only=True) as conn:
        event_cols = {row[1] for row in conn.execute("PRAGMA table_info(world_intel_events)").fetchall()}
        correction_cols = {row[1] for row in conn.execute("PRAGMA table_info(world_intel_manual_corrections)").fetchall()}
        queue_tables = {
            row[0]
            for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }

    assert "event_version" in event_cols
    assert "merged_into_event_id" in event_cols
    assert "governance_state" in event_cols
    assert "reason" in correction_cols
    assert "candidate_snapshot_json" in correction_cols
    assert "before_state_json" in correction_cols
    assert "after_state_json" in correction_cols
    assert "superseded_by_correction_id" in correction_cols
    assert "world_intel_governance_jobs" in queue_tables
    assert "world_intel_governance_memory" in queue_tables


def test_init_world_intelligence_tables_creates_unique_idempotency_index(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)

    with connect_world_intelligence_db(db_path, read_only=True) as conn:
        indexes = conn.execute(
            """
            PRAGMA index_list(world_intel_manual_corrections)
            """
        ).fetchall()

    assert any(
        str(row[1] or "") == "idx_world_intel_manual_corrections_idempotency_unique"
        and int(row[2] or 0) == 1
        for row in indexes
    )


def test_apply_merge_requires_matching_event_version(tmp_path):
    db_path = str(tmp_path / "fact.db")
    _seed_event(db_path, event_id="wi_source", title_cn="来源事件", event_version=2)
    _seed_event(db_path, event_id="wi_target", title_cn="目标事件", event_version=4)

    result = apply_world_intel_governance_action(
        db_path,
        action_type="merge",
        source_event_id="wi_source",
        target_event_id="wi_target",
        expected_source_version=3,
        expected_target_version=4,
        actor="governance-worker",
        idempotency_key="job-merge-version-mismatch",
    )

    assert result["status"] == "conflict"
    assert result["reason"] == "event_version_mismatch"


def test_apply_merge_is_idempotent_on_duplicate_key(tmp_path):
    db_path = str(tmp_path / "fact.db")
    _seed_event(db_path, event_id="wi_source", title_cn="来源事件")
    _seed_event(db_path, event_id="wi_target", title_cn="目标事件")

    first = apply_world_intel_governance_action(
        db_path,
        action_type="merge",
        source_event_id="wi_source",
        target_event_id="wi_target",
        expected_source_version=1,
        expected_target_version=1,
        actor="governance-worker",
        idempotency_key="job-merge-once",
    )
    second = apply_world_intel_governance_action(
        db_path,
        action_type="merge",
        source_event_id="wi_source",
        target_event_id="wi_target",
        expected_source_version=1,
        expected_target_version=1,
        actor="governance-worker",
        idempotency_key="job-merge-once",
    )

    assert first["status"] == "ok"
    assert second["status"] == "idempotent_replay"
    assert second["correction_id"] == first["correction_id"]


def test_apply_merge_respects_cooldown_after_recent_reverse_action(tmp_path):
    db_path = str(tmp_path / "fact.db")
    _seed_event(db_path, event_id="wi_left", title_cn="左侧事件")
    _seed_event(db_path, event_id="wi_right", title_cn="右侧事件")

    first = apply_world_intel_governance_action(
        db_path,
        action_type="merge",
        source_event_id="wi_left",
        target_event_id="wi_right",
        expected_source_version=1,
        expected_target_version=1,
        actor="manual",
        idempotency_key="job-merge-left-right",
        now="2026-04-24T12:00:00Z",
    )
    result = apply_world_intel_governance_action(
        db_path,
        action_type="merge",
        source_event_id="wi_right",
        target_event_id="wi_left",
        expected_source_version=2,
        expected_target_version=1,
        actor="governance-worker",
        idempotency_key="job-merge-right-left",
        now="2026-04-24T12:05:00Z",
    )

    assert first["status"] == "ok"
    assert result["status"] == "cooldown"
    assert result["reason"] == "anti_thrashing_cooldown"


def test_apply_merge_persists_idempotency_key_on_first_correction_write(tmp_path):
    db_path = str(tmp_path / "fact.db")
    _seed_event(db_path, event_id="wi_source", title_cn="来源事件")
    _seed_event(db_path, event_id="wi_target", title_cn="目标事件")

    result = apply_world_intel_governance_action(
        db_path,
        action_type="merge",
        source_event_id="wi_source",
        target_event_id="wi_target",
        expected_source_version=1,
        expected_target_version=1,
        actor="governance-worker",
        idempotency_key="job-merge-direct-idem",
        reason="merge",
    )

    with connect_world_intelligence_db(db_path, read_only=True) as conn:
        row = conn.execute(
            """
            SELECT idempotency_key, reason, before_state_json, after_state_json
            FROM world_intel_manual_corrections
            WHERE correction_id = ?
            """,
            (str(result["correction_id"] or ""),),
        ).fetchone()

    assert result["status"] == "ok"
    assert row is not None
    assert row[0] == "job-merge-direct-idem"
    assert row[1] == "merge"
    assert str(row[2] or "").startswith("{")
    assert str(row[3] or "").startswith("{")


def test_apply_merge_resolves_inactive_target_to_canonical_event(tmp_path):
    db_path = str(tmp_path / "fact.db")
    _seed_event(db_path, event_id="wi_source", title_cn="来源事件")
    _seed_event(db_path, event_id="wi_old_target", title_cn="旧目标事件")
    _seed_event(db_path, event_id="wi_canonical", title_cn="最终主事件", event_version=3)
    with connect_world_intelligence_db(db_path) as conn:
        conn.execute(
            """
            UPDATE world_intel_events
            SET active_in_window = 0,
                governance_state = 'merged',
                merged_into_event_id = 'wi_canonical',
                event_version = 2
            WHERE event_id = 'wi_old_target'
            """
        )
        conn.commit()

    result = apply_world_intel_governance_action(
        db_path,
        action_type="merge",
        source_event_id="wi_source",
        target_event_id="wi_old_target",
        expected_source_version=1,
        expected_target_version=2,
        expected_canonical_target_version=3,
        actor="governance-worker",
        idempotency_key="job-merge-canonical-target",
        reason="ambiguous_merge",
    )

    with connect_world_intelligence_db(db_path, read_only=True) as conn:
        source_row = conn.execute(
            """
            SELECT governance_state, active_in_window, merged_into_event_id
            FROM world_intel_events
            WHERE event_id = 'wi_source'
            """
        ).fetchone()
        correction_row = conn.execute(
            """
            SELECT target_event_id, before_state_json, after_state_json
            FROM world_intel_manual_corrections
            WHERE idempotency_key = 'job-merge-canonical-target'
            """
        ).fetchone()

    assert result["status"] == "ok"
    assert result["target_event_id"] == "wi_canonical"
    assert source_row == ("merged", 0, "wi_canonical")
    assert correction_row is not None
    assert correction_row[0] == "wi_canonical"
    assert "wi_old_target" in str(correction_row[1] or "")
    assert "canonical_target_path" in str(correction_row[2] or "")


def test_apply_relink_resolves_inactive_target_chain_to_canonical_event(tmp_path):
    db_path = str(tmp_path / "fact.db")
    _seed_event(db_path, event_id="wi_source", title_cn="来源事件")
    _seed_event(db_path, event_id="wi_old_target", title_cn="旧目标事件")
    _seed_event(db_path, event_id="wi_mid_target", title_cn="中间目标事件")
    _seed_event(db_path, event_id="wi_canonical", title_cn="最终主事件")
    with connect_world_intelligence_db(db_path) as conn:
        conn.execute(
            """
            UPDATE world_intel_events
            SET active_in_window = 0,
                governance_state = 'merged',
                merged_into_event_id = 'wi_mid_target',
                event_version = 2
            WHERE event_id = 'wi_old_target'
            """
        )
        conn.execute(
            """
            UPDATE world_intel_events
            SET active_in_window = 0,
                governance_state = 'merged',
                merged_into_event_id = 'wi_canonical',
                event_version = 2
            WHERE event_id = 'wi_mid_target'
            """
        )
        conn.commit()

    result = apply_world_intel_governance_action(
        db_path,
        action_type="relink_as_increment",
        source_event_id="wi_source",
        target_event_id="wi_old_target",
        expected_source_version=1,
        expected_target_version=2,
        expected_canonical_target_version=1,
        actor="governance-worker",
        idempotency_key="job-relink-canonical-target",
        reason="ambiguous_merge",
    )

    with connect_world_intelligence_db(db_path, read_only=True) as conn:
        source_row = conn.execute(
            """
            SELECT governance_state, active_in_window, merged_into_event_id
            FROM world_intel_events
            WHERE event_id = 'wi_source'
            """
        ).fetchone()
        correction_row = conn.execute(
            """
            SELECT operation_type, target_event_id, after_state_json
            FROM world_intel_manual_corrections
            WHERE idempotency_key = 'job-relink-canonical-target'
            """
        ).fetchone()

    assert result["status"] == "ok"
    assert result["target_event_id"] == "wi_canonical"
    assert source_row == ("merged", 0, "wi_canonical")
    assert correction_row is not None
    assert correction_row[0] == "relink"
    assert correction_row[1] == "wi_canonical"
    assert "wi_mid_target" in str(correction_row[2] or "")


def test_apply_merge_idempotent_replay_does_not_bump_versions_or_duplicate_corrections(tmp_path):
    db_path = str(tmp_path / "fact.db")
    _seed_event(db_path, event_id="wi_source", title_cn="来源事件")
    _seed_event(db_path, event_id="wi_target", title_cn="目标事件")

    first = apply_world_intel_governance_action(
        db_path,
        action_type="merge",
        source_event_id="wi_source",
        target_event_id="wi_target",
        expected_source_version=1,
        expected_target_version=1,
        actor="governance-worker",
        idempotency_key="race-key",
    )
    second = apply_world_intel_governance_action(
        db_path,
        action_type="merge",
        source_event_id="wi_source",
        target_event_id="wi_target",
        expected_source_version=1,
        expected_target_version=1,
        actor="governance-worker",
        idempotency_key="race-key",
    )

    with connect_world_intelligence_db(db_path, read_only=True) as conn:
        source_row = conn.execute(
            "SELECT event_version, active_in_window FROM world_intel_events WHERE event_id = 'wi_source'"
        ).fetchone()
        target_row = conn.execute(
            "SELECT event_version, source_count FROM world_intel_events WHERE event_id = 'wi_target'"
        ).fetchone()
        count_row = conn.execute(
            "SELECT count(*) FROM world_intel_manual_corrections WHERE idempotency_key = 'race-key'"
        ).fetchone()

    assert first["status"] == "ok"
    assert second["status"] == "idempotent_replay"
    assert source_row == (2, 0)
    assert target_row == (2, 2)
    assert count_row == (1,)


def test_apply_split_uses_governance_contract_and_is_idempotent(tmp_path):
    db_path = str(tmp_path / "fact.db")
    _seed_event(db_path, event_id="wi_source", title_cn="来源事件", event_version=2)

    first = apply_world_intel_governance_action(
        db_path,
        action_type="split",
        source_event_id="wi_source",
        expected_source_version=2,
        actor="manual",
        idempotency_key="job-split-once",
        reason="split",
        new_title_cn="拆分后的事件",
        new_summary_cn="拆分摘要",
    )
    second = apply_world_intel_governance_action(
        db_path,
        action_type="split",
        source_event_id="wi_source",
        expected_source_version=2,
        actor="manual",
        idempotency_key="job-split-once",
        reason="split",
        new_title_cn="拆分后的事件",
        new_summary_cn="拆分摘要",
    )

    with connect_world_intelligence_db(db_path, read_only=True) as conn:
        source_row = conn.execute(
            "SELECT event_version FROM world_intel_events WHERE event_id = 'wi_source'"
        ).fetchone()
        new_row = conn.execute(
            "SELECT title_cn, event_version FROM world_intel_events WHERE event_id = ?",
            (str(first.get("new_event_id") or ""),),
        ).fetchone()
        count_row = conn.execute(
            "SELECT count(*) FROM world_intel_manual_corrections WHERE idempotency_key = 'job-split-once'"
        ).fetchone()

    assert first["status"] == "ok"
    assert str(first.get("new_event_id") or "").startswith("wi_")
    assert second["status"] == "idempotent_replay"
    assert second["correction_id"] == first["correction_id"]
    assert source_row == (3,)
    assert new_row == ("拆分后的事件", 1)
    assert count_row == (1,)


def test_apply_noop_settles_provisional_event_to_stable_and_is_idempotent(tmp_path):
    db_path = str(tmp_path / "fact.db")
    _seed_event(db_path, event_id="wi_source", title_cn="来源事件", event_version=1)

    with connect_world_intelligence_db(db_path) as conn:
        conn.execute(
            """
            UPDATE world_intel_events
            SET governance_state = 'provisional'
            WHERE event_id = 'wi_source'
            """
        )
        conn.commit()

    first = apply_world_intel_governance_action(
        db_path,
        action_type="noop",
        source_event_id="wi_source",
        expected_source_version=1,
        actor="governance-worker",
        idempotency_key="job-noop-once",
        reason="no_change_needed",
    )
    second = apply_world_intel_governance_action(
        db_path,
        action_type="noop",
        source_event_id="wi_source",
        expected_source_version=1,
        actor="governance-worker",
        idempotency_key="job-noop-once",
        reason="no_change_needed",
    )

    with connect_world_intelligence_db(db_path, read_only=True) as conn:
        row = conn.execute(
            """
            SELECT governance_state, event_version
            FROM world_intel_events
            WHERE event_id = 'wi_source'
            """
        ).fetchone()
        count_row = conn.execute(
            """
            SELECT count(*)
            FROM world_intel_manual_corrections
            WHERE idempotency_key = 'job-noop-once'
            """
        ).fetchone()

    assert first["status"] == "ok"
    assert second["status"] == "idempotent_replay"
    assert row == ("stable", 2)
    assert count_row == (1,)


# ---------------------------------------------------------------------------
# 新增测试：canonical_target_inactive_terminal 自动重定向
# ---------------------------------------------------------------------------

def test_canonical_target_inactive_redirect_to_active_canonical(tmp_path):
    """目标 inactive 但有 merged_into_event_id 指向活跃 canonical 时，应自动重定向。
    未提供 expected_canonical_target_version → 返回 conflict 要求 re-preview。"""
    db_path = str(tmp_path / "redirect.db")
    _seed_event(db_path, event_id="wi-target-inactive", title_cn="旧事件（已 inactive）",
                created_at="2026-04-24T10:00:00Z")
    _seed_event(db_path, event_id="wi-target-active", title_cn="活跃 canonical 事件",
                created_at="2026-04-24T11:00:00Z")
    _seed_event(db_path, event_id="wi-source", title_cn="新事件需要合并",
                created_at="2026-04-24T12:00:00Z")
    with connect_world_intelligence_db(db_path) as conn:
        conn.execute(
            "UPDATE world_intel_events SET active_in_window = 0, governance_state = 'merged', merged_into_event_id = ? WHERE event_id = ?",
            ("wi-target-active", "wi-target-inactive"),
        )
        source_version = conn.execute(
            "SELECT event_version FROM world_intel_events WHERE event_id = 'wi-source'"
        ).fetchone()[0]
        target_version = conn.execute(
            "SELECT event_version FROM world_intel_events WHERE event_id = 'wi-target-inactive'"
        ).fetchone()[0]
        conn.commit()

    # 未传 expected_canonical_target_version → 应返回 conflict
    result = apply_world_intel_governance_action(
        db_path,
        action_type="merge",
        source_event_id="wi-source",
        target_event_id="wi-target-inactive",
        actor="system",
        idempotency_key="test-redirect-1",
        now="2026-04-24T12:30:00Z",
        expected_source_version=source_version,
        expected_target_version=target_version,
    )
    assert result["status"] == "conflict", f"缺少 canonical version 应返回 conflict: {result}"
    assert result["reason"] == "canonical_target_redirect_requires_repreview", f"应提示 re-preview: {result}"
    assert result.get("canonical_event_id") == "wi-target-active", f"应返回 canonical id: {result}"


def test_canonical_target_inactive_redirect_with_canonical_version_success(tmp_path):
    """提供 expected_canonical_target_version 后 redirect 应成功。"""
    db_path = str(tmp_path / "redirect2.db")
    _seed_event(db_path, event_id="wi-target-inactive", title_cn="旧事件（已 inactive）",
                created_at="2026-04-24T10:00:00Z")
    _seed_event(db_path, event_id="wi-target-active", title_cn="活跃 canonical 事件",
                created_at="2026-04-24T11:00:00Z")
    _seed_event(db_path, event_id="wi-source2", title_cn="新事件需要合并",
                created_at="2026-04-24T12:00:00Z")
    with connect_world_intelligence_db(db_path) as conn:
        conn.execute(
            "UPDATE world_intel_events SET active_in_window = 0, governance_state = 'merged', merged_into_event_id = ? WHERE event_id = ?",
            ("wi-target-active", "wi-target-inactive"),
        )
        source_version = conn.execute(
            "SELECT event_version FROM world_intel_events WHERE event_id = 'wi-source2'"
        ).fetchone()[0]
        target_inactive_version = conn.execute(
            "SELECT event_version FROM world_intel_events WHERE event_id = 'wi-target-inactive'"
        ).fetchone()[0]
        canonical_version = conn.execute(
            "SELECT event_version FROM world_intel_events WHERE event_id = 'wi-target-active'"
        ).fetchone()[0]
        conn.commit()

    result = apply_world_intel_governance_action(
        db_path,
        action_type="merge",
        source_event_id="wi-source2",
        target_event_id="wi-target-inactive",
        actor="system",
        idempotency_key="test-redirect-ok",
        now="2026-04-24T12:30:00Z",
        expected_source_version=source_version,
        expected_target_version=target_inactive_version,
        expected_canonical_target_version=canonical_version,
    )
    assert result["status"] == "ok", f"提供 canonical version 应成功: {result}"


def test_canonical_target_redirect_rejects_bypass_without_canonical_version(tmp_path):
    """复现：A(version=1, inactive→B) B(version=99)，传 expected_target_version=1 不能写 B。"""
    db_path = str(tmp_path / "bypass.db")
    _seed_event(db_path, event_id="wi-old", title_cn="旧事件",
                created_at="2026-04-24T10:00:00Z")
    _seed_event(db_path, event_id="wi-active", title_cn="活跃事件",
                created_at="2026-04-24T11:00:00Z")
    _seed_event(db_path, event_id="wi-src", title_cn="源事件",
                created_at="2026-04-24T12:00:00Z")
    with connect_world_intelligence_db(db_path) as conn:
        conn.execute(
            "UPDATE world_intel_events SET active_in_window = 0, governance_state = 'merged', merged_into_event_id = ? WHERE event_id = ?",
            ("wi-active", "wi-old"),
        )
        # bump B 的版本到 99
        conn.execute(
            "UPDATE world_intel_events SET event_version = 99 WHERE event_id = 'wi-active'"
        )
        source_version = conn.execute(
            "SELECT event_version FROM world_intel_events WHERE event_id = 'wi-src'"
        ).fetchone()[0]
        conn.commit()

    result = apply_world_intel_governance_action(
        db_path,
        action_type="merge",
        source_event_id="wi-src",
        target_event_id="wi-old",         # 传旧 inactive
        actor="system",
        idempotency_key="test-bypass",
        now="2026-04-24T12:30:00Z",
        expected_source_version=source_version,
        expected_target_version=1,        # 只传旧 target version=1，试图绕开
    )
    # 必须返回 conflict，不能成功写入 B(version=99)
    assert result["status"] == "conflict", f"应拒绝绕过 canonical version 检查: {result}"
    assert result["reason"] == "canonical_target_redirect_requires_repreview", f"原因应为 re-preview: {result}"


def test_relink_as_increment_allows_inactive_terminal_target(tmp_path):
    """inactive_terminal 对 relink 是可挂接主线，不应反复进入 dead-letter。"""
    db_path = str(tmp_path / "relink-inactive.db")
    _seed_event(db_path, event_id="wi-terminal-main", title_cn="持续战争主线", created_at="2026-04-24T10:00:00Z")
    _seed_event(db_path, event_id="wi-increment", title_cn="持续战争新进展", created_at="2026-04-24T12:00:00Z")
    with connect_world_intelligence_db(db_path) as conn:
        conn.execute(
            "UPDATE world_intel_events SET active_in_window = 0, merged_into_event_id = '' WHERE event_id = 'wi-terminal-main'"
        )
        source_version = conn.execute(
            "SELECT event_version FROM world_intel_events WHERE event_id = 'wi-increment'"
        ).fetchone()[0]
        target_version = conn.execute(
            "SELECT event_version FROM world_intel_events WHERE event_id = 'wi-terminal-main'"
        ).fetchone()[0]
        conn.commit()

    result = apply_world_intel_governance_action(
        db_path,
        action_type="relink_as_increment",
        source_event_id="wi-increment",
        target_event_id="wi-terminal-main",
        actor="system",
        idempotency_key="test-relink-inactive",
        now="2026-04-24T12:30:00Z",
        expected_source_version=source_version,
        expected_target_version=target_version,
    )

    with connect_world_intelligence_db(db_path, read_only=True) as conn:
        source_row = conn.execute(
            "SELECT active_in_window, merged_into_event_id FROM world_intel_events WHERE event_id = 'wi-increment'"
        ).fetchone()
        target_row = conn.execute(
            "SELECT active_in_window FROM world_intel_events WHERE event_id = 'wi-terminal-main'"
        ).fetchone()

    assert result["status"] == "ok"
    assert source_row == (0, "wi-terminal-main")
    assert target_row == (0,)


def test_canonical_target_inactive_terminal_blocked_with_recovery_info(tmp_path):
    """目标 inactive 且无活跃 canonical 时，应返回 recovery 信息而非反复 dead-letter。"""
    db_path = str(tmp_path / "terminal.db")
    _seed_event(db_path, event_id="wi-terminal", title_cn="已死亡事件（无 canonical）",
                created_at="2026-04-24T10:00:00Z")
    _seed_event(db_path, event_id="wi-source2", title_cn="新事件尝试合并",
                created_at="2026-04-24T12:00:00Z")
    with connect_world_intelligence_db(db_path) as conn:
        conn.execute(
            "UPDATE world_intel_events SET active_in_window = 0, merged_into_event_id = '' WHERE event_id = 'wi-terminal'"
        )
        source_version = conn.execute(
            "SELECT event_version FROM world_intel_events WHERE event_id = 'wi-source2'"
        ).fetchone()[0]
        target_version = conn.execute(
            "SELECT event_version FROM world_intel_events WHERE event_id = 'wi-terminal'"
        ).fetchone()[0]
        conn.commit()

    result = apply_world_intel_governance_action(
        db_path,
        action_type="merge",
        source_event_id="wi-source2",
        target_event_id="wi-terminal",
        actor="system",
        idempotency_key="test-terminal-1",
        now="2026-04-24T12:30:00Z",
        expected_source_version=source_version,
        expected_target_version=target_version,
    )
    assert result["status"] == "error", f"应返回 error 状态: {result}"
    target_resolution = result.get("target_resolution") or {}
    assert target_resolution.get("status") == "inactive_terminal", f"应标记为 inactive_terminal: {result}"
    assert "recovery_note" in target_resolution, f"应包含 recovery 信息: {result}"
    assert "active_in_window" in str(target_resolution).lower() or "recovery" in str(target_resolution).lower()
