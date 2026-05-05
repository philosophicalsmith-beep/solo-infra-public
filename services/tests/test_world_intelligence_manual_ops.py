"""Tests for world_intelligence_manual_ops module."""

import json
import sqlite3

import pytest

from services.app.world_intelligence_ingest import (
    connect_world_intelligence_db,
    init_world_intelligence_tables,
)
from services.app.world_intelligence_manual_ops import (
    get_recent_corrections,
    init_manual_corrections_table,
    manual_merge_events,
    manual_relink_as_increment,
    manual_split_event,
    search_events_for_manual_ops,
)


def _seed_event(db_path: str, **overrides) -> str:
    """Insert a single test event and return its event_id."""
    import sqlite3
    init_world_intelligence_tables(db_path)
    defaults = {
        "event_id": "wi_test001",
        "run_id": "test-run",
        "story_key": "sk_test",
        "window_start": "2026-04-14T00:00:00",
        "window_end": "2026-04-15T00:00:00",
        "title_cn": "测试事件",
        "title_original": "Test Event",
        "summary_cn": "测试摘要",
        "main_category": "国际",
        "topic_tags_json": "[]",
        "source_count": 1,
        "rough_authority_count": 0,
        "importance_judgement": "medium",
        "continuity_state": "new",
        "why_included": "",
        "classification_confidence": 0.8,
        "merge_confidence": 0.5,
        "source_mix_json": '["legacy_feed"]',
        "rank_bucket": "",
        "rank_tuple_json": "[]",
        "read_state": "unread",
        "attention_state": "fresh",
        "first_seen_at": "2026-04-14T10:00:00",
        "last_seen_at": "2026-04-14T12:00:00",
        "last_material_update_at": "",
        "material_update_reason": "",
        "last_read_at": "",
        "read_version": 0,
        "active_in_window": 1,
        "window_bucket_day": "2026-04-14",
        "window_bucket_week": "2026-W16",
        "window_bucket_month": "2026-04",
        "created_at": "2026-04-14T10:00:00",
        "primary_geo": "",
    }
    defaults.update(overrides)
    conn = sqlite3.connect(db_path)
    conn.execute(
        """
        INSERT OR IGNORE INTO world_intel_events (
            event_id, run_id, story_key, window_start, window_end,
            title_cn, title_original, summary_cn,
            main_category, topic_tags_json,
            source_count, rough_authority_count,
            importance_judgement, continuity_state,
            why_included, classification_confidence, merge_confidence,
            source_mix_json, rank_bucket, rank_tuple_json,
            read_state, attention_state,
            first_seen_at, last_seen_at,
            last_material_update_at, material_update_reason,
            last_read_at, read_version,
            active_in_window, window_bucket_day,
            window_bucket_week, window_bucket_month,
            created_at, primary_geo
        ) VALUES (
            :event_id, :run_id, :story_key, :window_start, :window_end,
            :title_cn, :title_original, :summary_cn,
            :main_category, :topic_tags_json,
            :source_count, :rough_authority_count,
            :importance_judgement, :continuity_state,
            :why_included, :classification_confidence, :merge_confidence,
            :source_mix_json, :rank_bucket, :rank_tuple_json,
            :read_state, :attention_state,
            :first_seen_at, :last_seen_at,
            :last_material_update_at, :material_update_reason,
            :last_read_at, :read_version,
            :active_in_window, :window_bucket_day,
            :window_bucket_week, :window_bucket_month,
            :created_at, :primary_geo
        )
        """,
        defaults,
    )
    conn.commit()
    conn.close()
    return defaults["event_id"]


def _get_event(db_path: str, event_id: str) -> dict | None:
    with connect_world_intelligence_db(db_path) as conn:
        row = conn.execute(
            "SELECT event_id, active_in_window, source_count, first_seen_at, last_seen_at, "
            "continuity_state, source_mix_json, title_cn "
            "FROM world_intel_events WHERE event_id = ?",
            (event_id,),
        ).fetchone()
    if row is None:
        return None
    return {
        "event_id": row[0],
        "active_in_window": row[1],
        "source_count": row[2],
        "first_seen_at": row[3],
        "last_seen_at": row[4],
        "continuity_state": row[5],
        "source_mix_json": row[6],
        "title_cn": row[7],
    }


def _count_updates(db_path: str, event_id: str, update_kind: str = "") -> int:
    with connect_world_intelligence_db(db_path) as conn:
        if update_kind:
            return conn.execute(
                "SELECT COUNT(*) FROM world_intel_event_updates WHERE event_id = ? AND update_kind = ?",
                (event_id, update_kind),
            ).fetchone()[0]
        return conn.execute(
            "SELECT COUNT(*) FROM world_intel_event_updates WHERE event_id = ?",
            (event_id,),
        ).fetchone()[0]


def _seed_thread_memory(db_path: str, *, event_id: str, story_key: str, title_cn: str) -> None:
    with connect_world_intelligence_db(db_path) as conn:
        conn.execute(
            """
            INSERT INTO world_intel_thread_memory (
                event_id, canonical_story_key, title_cn, title_original, summary_cn, normalized_title,
                main_category, topic_tags_json, alias_story_keys_json, alias_titles_json, recent_titles_json,
                recall_text, continuity_state, importance_judgement, first_seen_at, last_seen_at,
                last_material_update_at, active_in_window, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                event_id,
                story_key,
                title_cn,
                title_cn,
                "测试摘要",
                title_cn,
                "国际",
                "[]",
                f"[\"{story_key}\"]",
                f"[\"{title_cn}\"]",
                "[]",
                title_cn,
                "continuing",
                "medium",
                "2026-04-14T10:00:00Z",
                "2026-04-14T12:00:00Z",
                "2026-04-14T12:00:00Z",
                1,
                "2026-04-14T12:00:00Z",
            ),
        )
        conn.execute(
            """
            INSERT INTO world_intel_thread_aliases (
                event_id, alias_kind, alias_value, normalized_value, first_seen_at, last_seen_at, hit_count
            ) VALUES (?, 'story_key', ?, ?, '2026-04-14T10:00:00Z', '2026-04-14T12:00:00Z', 1)
            """,
            (event_id, story_key, story_key),
        )
        conn.execute(
            """
            INSERT INTO world_intel_thread_aliases (
                event_id, alias_kind, alias_value, normalized_value, first_seen_at, last_seen_at, hit_count
            ) VALUES (?, 'title', ?, ?, '2026-04-14T10:00:00Z', '2026-04-14T12:00:00Z', 1)
            """,
            (event_id, title_cn, title_cn),
        )
        conn.commit()


# ---------------------------------------------------------------------------
# Merge tests
# ---------------------------------------------------------------------------


class TestManualMerge:
    def test_merge_basic(self, tmp_path):
        db = str(tmp_path / "test.db")
        _seed_event(db, event_id="wi_src", title_cn="来源事件",
                     source_mix_json='["cn_wire"]', source_count=2,
                     first_seen_at="2026-04-13T08:00:00",
                     last_seen_at="2026-04-13T20:00:00")
        _seed_event(db, event_id="wi_tgt", title_cn="目标事件",
                     source_mix_json='["legacy_feed"]', source_count=3,
                     first_seen_at="2026-04-14T10:00:00",
                     last_seen_at="2026-04-14T12:00:00")
        result = manual_merge_events(db, source_event_id="wi_src", target_event_id="wi_tgt")
        assert result["ok"] is True
        assert result["source_deactivated"] is True
        assert result["merged_source_count"] == 5
        # Source deactivated
        src = _get_event(db, "wi_src")
        assert src["active_in_window"] == 0
        # Target updated
        tgt = _get_event(db, "wi_tgt")
        assert tgt["active_in_window"] == 1
        assert tgt["source_count"] == 5
        assert tgt["first_seen_at"] == "2026-04-13T08:00:00"
        assert tgt["continuity_state"] == "continuing"
        mix = json.loads(tgt["source_mix_json"])
        assert "cn_wire" in mix
        assert "legacy_feed" in mix
        # Audit trail
        assert _count_updates(db, "wi_tgt", "manual_merge") == 1

    def test_merge_recounts_independent_sources_from_event_sources(self, tmp_path):
        db = str(tmp_path / "test.db")
        _seed_event(
            db,
            event_id="wi_src",
            title_cn="来源事件",
            source_count=20,
            source_mix_json='["legacy_feed"]',
        )
        _seed_event(
            db,
            event_id="wi_tgt",
            title_cn="目标事件",
            source_count=14,
            source_mix_json='["legacy_feed"]',
        )
        with connect_world_intelligence_db(db) as conn:
            conn.executemany(
                """
                INSERT INTO world_intel_event_sources (
                    event_id, publisher, url, source_type, published_at, title_original
                ) VALUES (?, ?, ?, 'rss', '2026-04-14T10:00:00Z', ?)
                """,
                [
                    ("wi_src", "Hindustan Times World", "https://ht.example/a", "同源稿 A"),
                    ("wi_src", "Hindustan Times World", "https://ht.example/b", "同源稿 B"),
                    ("wi_tgt", "Hindustan Times World", "https://ht.example/c", "同源稿 C"),
                    ("wi_tgt", "DW Top Stories", "https://dw.example/a", "独立信源"),
                ],
            )
            conn.commit()

        result = manual_merge_events(db, source_event_id="wi_src", target_event_id="wi_tgt")

        assert result["ok"] is True
        assert result["merged_source_count"] == 2
        assert _get_event(db, "wi_tgt")["source_count"] == 2

    def test_merge_source_not_found(self, tmp_path):
        db = str(tmp_path / "test.db")
        _seed_event(db, event_id="wi_tgt")
        result = manual_merge_events(db, source_event_id="wi_nope", target_event_id="wi_tgt")
        assert result["ok"] is False
        assert "not found" in result["error"]

    def test_merge_target_not_found(self, tmp_path):
        db = str(tmp_path / "test.db")
        _seed_event(db, event_id="wi_src")
        result = manual_merge_events(db, source_event_id="wi_src", target_event_id="wi_nope")
        assert result["ok"] is False
        assert "not found" in result["error"]

    def test_merge_same_event(self, tmp_path):
        db = str(tmp_path / "test.db")
        _seed_event(db, event_id="wi_same")
        result = manual_merge_events(db, source_event_id="wi_same", target_event_id="wi_same")
        assert result["ok"] is False
        assert "different" in result["error"]

    def test_merge_reassigns_updates(self, tmp_path):
        """Event updates from source should be reassigned to target."""
        db = str(tmp_path / "test.db")
        _seed_event(db, event_id="wi_src")
        _seed_event(db, event_id="wi_tgt")
        # Pre-seed an event_update on source
        import sqlite3
        conn = sqlite3.connect(db)
        conn.execute(
            """
            INSERT INTO world_intel_event_updates
                (update_id, event_id, story_key, update_kind,
                 title_cn, title_original, summary_cn,
                 created_at)
            VALUES ('upd_1', 'wi_src', 'sk', 'new_thread', '', '', '', '2026-04-14T10:00:00')
            """,
        )
        conn.commit()
        conn.close()
        assert _count_updates(db, "wi_src") == 1
        manual_merge_events(db, source_event_id="wi_src", target_event_id="wi_tgt")
        # Source's update now belongs to target
        assert _count_updates(db, "wi_src") == 0
        assert _count_updates(db, "wi_tgt") >= 2  # original + audit

    def test_merge_syncs_thread_memory_and_marks_source_inactive(self, tmp_path):
        db = str(tmp_path / "test.db")
        _seed_event(db, event_id="wi_src", story_key="story-src", title_cn="来源事件")
        _seed_event(db, event_id="wi_tgt", story_key="story-tgt", title_cn="目标事件")
        _seed_thread_memory(db, event_id="wi_src", story_key="story-src", title_cn="来源事件")
        _seed_thread_memory(db, event_id="wi_tgt", story_key="story-tgt", title_cn="目标事件")

        result = manual_merge_events(db, source_event_id="wi_src", target_event_id="wi_tgt")

        assert result["ok"] is True
        assert result["memory_rebuild"]["status"] == "synced"
        with connect_world_intelligence_db(db) as conn:
            target_row = conn.execute(
                """
                SELECT alias_story_keys_json, alias_titles_json, active_in_window
                FROM world_intel_thread_memory
                WHERE event_id = ?
                """,
                ("wi_tgt",),
            ).fetchone()
            source_row = conn.execute(
                """
                SELECT active_in_window
                FROM world_intel_thread_memory
                WHERE event_id = ?
                """,
                ("wi_src",),
            ).fetchone()

        assert target_row is not None
        assert "\"story-src\"" in target_row[0]
        assert "\"来源事件\"" in target_row[1]
        assert target_row[2] == 1
        assert source_row == (0,)


# ---------------------------------------------------------------------------
# Split tests
# ---------------------------------------------------------------------------


class TestManualSplit:
    def test_split_basic(self, tmp_path):
        db = str(tmp_path / "test.db")
        _seed_event(db, event_id="wi_orig", title_cn="原始事件",
                     main_category="政治", primary_geo="china",
                     importance_judgement="high")
        result = manual_split_event(db, event_id="wi_orig", new_title_cn="拆分后新事件")
        assert result["ok"] is True
        assert result["original_event_id"] == "wi_orig"
        new_id = result["new_event_id"]
        assert new_id.startswith("wi_")
        # Original unchanged
        orig = _get_event(db, "wi_orig")
        assert orig["active_in_window"] == 1
        assert orig["title_cn"] == "原始事件"
        # New event created
        new_ev = _get_event(db, new_id)
        assert new_ev is not None
        assert new_ev["active_in_window"] == 1
        assert new_ev["title_cn"] == "拆分后新事件"
        # Audit on both
        assert _count_updates(db, "wi_orig", "manual_split") == 1
        assert _count_updates(db, new_id, "manual_split") == 1

    def test_split_event_not_found(self, tmp_path):
        db = str(tmp_path / "test.db")
        init_world_intelligence_tables(db)
        result = manual_split_event(db, event_id="wi_nope", new_title_cn="test")
        assert result["ok"] is False
        assert "not found" in result["error"]

    def test_split_empty_title(self, tmp_path):
        db = str(tmp_path / "test.db")
        _seed_event(db, event_id="wi_orig")
        result = manual_split_event(db, event_id="wi_orig", new_title_cn="")
        assert result["ok"] is False
        assert "empty" in result["error"]

    def test_split_inherits_metadata(self, tmp_path):
        """New event should inherit category, geo, importance from original."""
        db = str(tmp_path / "test.db")
        _seed_event(db, event_id="wi_orig",
                     main_category="经济", primary_geo="china",
                     importance_judgement="critical",
                     window_bucket_week="2026-W16",
                     window_bucket_month="2026-04")
        result = manual_split_event(db, event_id="wi_orig", new_title_cn="新事件")
        new_id = result["new_event_id"]
        with connect_world_intelligence_db(db) as conn:
            row = conn.execute(
                "SELECT main_category, primary_geo, importance_judgement, "
                "window_bucket_week, window_bucket_month "
                "FROM world_intel_events WHERE event_id = ?",
                (new_id,),
            ).fetchone()
        assert row[0] == "经济"
        assert row[1] == "china"
        assert row[2] == "critical"
        assert row[3] == "2026-W16"
        assert row[4] == "2026-04"


# ---------------------------------------------------------------------------
# Relink tests
# ---------------------------------------------------------------------------


class TestManualRelink:
    def test_relink_basic(self, tmp_path):
        db = str(tmp_path / "test.db")
        _seed_event(db, event_id="wi_upd", title_cn="增量消息",
                     last_seen_at="2026-04-15T20:00:00")
        _seed_event(db, event_id="wi_main", title_cn="主事件",
                     last_seen_at="2026-04-14T12:00:00")
        result = manual_relink_as_increment(
            db, source_event_id="wi_upd", target_event_id="wi_main",
        )
        assert result["ok"] is True
        assert result["source_deactivated"] is True
        assert result["relinked_title"] == "增量消息"
        # Source deactivated
        src = _get_event(db, "wi_upd")
        assert src["active_in_window"] == 0
        # Target continuity updated
        tgt = _get_event(db, "wi_main")
        assert tgt["continuity_state"] == "continuing"
        assert tgt["last_seen_at"] == "2026-04-15T20:00:00"
        # Audit: relink update contains source's title
        assert _count_updates(db, "wi_main", "manual_relink") == 1

    def test_relink_source_not_found(self, tmp_path):
        db = str(tmp_path / "test.db")
        _seed_event(db, event_id="wi_main")
        result = manual_relink_as_increment(
            db, source_event_id="wi_nope", target_event_id="wi_main",
        )
        assert result["ok"] is False

    def test_relink_same_event(self, tmp_path):
        db = str(tmp_path / "test.db")
        _seed_event(db, event_id="wi_same")
        result = manual_relink_as_increment(
            db, source_event_id="wi_same", target_event_id="wi_same",
        )
        assert result["ok"] is False

    def test_relink_reassigns_source_updates_and_sources_to_target(self, tmp_path):
        db = str(tmp_path / "test.db")
        _seed_event(
            db,
            event_id="wi_src",
            title_cn="源事件",
            source_mix_json='["cn_wire"]',
            source_count=2,
            last_seen_at="2026-04-15T20:00:00",
        )
        _seed_event(
            db,
            event_id="wi_tgt",
            title_cn="目标事件",
            source_mix_json='["cn_hotlist"]',
            source_count=3,
            last_seen_at="2026-04-14T12:00:00",
        )
        with connect_world_intelligence_db(db) as conn:
            conn.execute(
                """
                INSERT INTO world_intel_event_updates
                    (update_id, event_id, story_key, update_kind, title_cn, title_original, summary_cn, created_at)
                VALUES ('upd_src_1', 'wi_src', 'sk_src', 'incremental_update', '源事件增量', 'Source Increment', '源事件已有增量', '2026-04-15T10:00:00')
                """
            )
            conn.execute(
                """
                INSERT INTO world_intel_event_sources
                    (event_id, publisher, url, source_type, published_at, title_original)
                VALUES ('wi_src', 'Reuters', 'https://example.com/source-1', 'cn_wire', '2026-04-15T09:00:00', 'Source One')
                """
            )
            conn.commit()

        result = manual_relink_as_increment(db, source_event_id="wi_src", target_event_id="wi_tgt")

        assert result["ok"] is True
        assert _count_updates(db, "wi_src") == 0
        assert _count_updates(db, "wi_tgt", "manual_relink") == 1
        with connect_world_intelligence_db(db) as conn:
            moved_update = conn.execute(
                "SELECT COUNT(*) FROM world_intel_event_updates WHERE update_id = 'upd_src_1' AND event_id = 'wi_tgt'"
            ).fetchone()[0]
            moved_source = conn.execute(
                "SELECT COUNT(*) FROM world_intel_event_sources WHERE event_id = 'wi_tgt' AND url = 'https://example.com/source-1'"
            ).fetchone()[0]
            leftover_source = conn.execute(
                "SELECT COUNT(*) FROM world_intel_event_sources WHERE event_id = 'wi_src'"
            ).fetchone()[0]
        assert moved_update == 1
        assert moved_source == 1
        assert leftover_source == 0

        tgt = _get_event(db, "wi_tgt")
        assert tgt["source_count"] == 5
        mix = json.loads(tgt["source_mix_json"])
        assert set(mix) == {"cn_wire", "cn_hotlist"}

    def test_relink_recounts_independent_sources_from_event_sources(self, tmp_path):
        db = str(tmp_path / "test.db")
        _seed_event(
            db,
            event_id="wi_src",
            title_cn="来源事件",
            source_count=20,
            source_mix_json='["legacy_feed"]',
        )
        _seed_event(
            db,
            event_id="wi_tgt",
            title_cn="目标事件",
            source_count=14,
            source_mix_json='["legacy_feed"]',
        )
        with connect_world_intelligence_db(db) as conn:
            conn.executemany(
                """
                INSERT INTO world_intel_event_sources (
                    event_id, publisher, url, source_type, published_at, title_original
                ) VALUES (?, ?, ?, 'rss', '2026-04-14T10:00:00Z', ?)
                """,
                [
                    ("wi_src", "Hindustan Times World", "https://ht.example/a", "同源稿 A"),
                    ("wi_src", "Hindustan Times World", "https://ht.example/b", "同源稿 B"),
                    ("wi_tgt", "Hindustan Times World", "https://ht.example/c", "同源稿 C"),
                    ("wi_tgt", "DW Top Stories", "https://dw.example/a", "独立信源"),
                ],
            )
            conn.commit()

        result = manual_relink_as_increment(db, source_event_id="wi_src", target_event_id="wi_tgt")

        assert result["ok"] is True
        assert result["merged_source_count"] == 2
        assert _get_event(db, "wi_tgt")["source_count"] == 2

    def test_relink_rejects_inactive_source_event(self, tmp_path):
        db = str(tmp_path / "test.db")
        _seed_event(db, event_id="wi_src", active_in_window=0, title_cn="旧增量事件")
        _seed_event(db, event_id="wi_tgt", active_in_window=1, title_cn="主事件")

        result = manual_relink_as_increment(db, source_event_id="wi_src", target_event_id="wi_tgt")

        assert result["ok"] is False
        assert "inactive" in result["error"]


# ---------------------------------------------------------------------------
# Entity link migration tests
# ---------------------------------------------------------------------------

class TestEntityLinkMigration:
    """Verify merge/relink transfers entity links from source to target."""

    def _setup_with_entities(self, db_path):
        from services.app.world_intelligence_entities import (
            extract_and_link_entities,
            init_entity_tables,
        )
        init_entity_tables(db_path)
        return extract_and_link_entities

    def test_merge_transfers_entity_links(self, tmp_path):
        db = str(tmp_path / "test.db")
        _seed_event(db, event_id="wi_src", title_cn="特朗普宣布新政策")
        _seed_event(db, event_id="wi_tgt", title_cn="美国总统政策")
        extract_fn = self._setup_with_entities(db)
        extract_fn(db, event_id="wi_src", title_cn="特朗普宣布新政策")

        result = manual_merge_events(db, source_event_id="wi_src", target_event_id="wi_tgt")
        assert result["ok"]

        from services.app.world_intelligence_entities import init_entity_tables
        init_entity_tables(db)
        with connect_world_intelligence_db(db) as conn:
            src_links = conn.execute(
                "SELECT COUNT(*) FROM world_intel_entity_links WHERE event_id = 'wi_src'"
            ).fetchone()[0]
            tgt_links = conn.execute(
                "SELECT COUNT(*) FROM world_intel_entity_links WHERE event_id = 'wi_tgt'"
            ).fetchone()[0]
        assert src_links == 0, "source entity links should be removed"
        assert tgt_links > 0, "target should have inherited entity links"

    def test_relink_transfers_entity_links(self, tmp_path):
        db = str(tmp_path / "test.db")
        _seed_event(db, event_id="wi_src2", title_cn="拜登访问欧洲")
        _seed_event(db, event_id="wi_tgt2", title_cn="美国外交活动")
        extract_fn = self._setup_with_entities(db)
        extract_fn(db, event_id="wi_src2", title_cn="拜登访问欧洲")

        result = manual_relink_as_increment(db, source_event_id="wi_src2", target_event_id="wi_tgt2")
        assert result["ok"]

        from services.app.world_intelligence_entities import init_entity_tables
        init_entity_tables(db)
        with connect_world_intelligence_db(db) as conn:
            src_links = conn.execute(
                "SELECT COUNT(*) FROM world_intel_entity_links WHERE event_id = 'wi_src2'"
            ).fetchone()[0]
            tgt_links = conn.execute(
                "SELECT COUNT(*) FROM world_intel_entity_links WHERE event_id = 'wi_tgt2'"
            ).fetchone()[0]
        assert src_links == 0
        assert tgt_links > 0


# ---------------------------------------------------------------------------
# Search tests
# ---------------------------------------------------------------------------


class TestSearchEventsForManualOps:
    def test_search_events_for_manual_ops(self, tmp_path):
        db = str(tmp_path / "test.db")
        _seed_event(db, event_id="wi_ev1", title_cn="美国经济复苏", active_in_window=1)
        _seed_event(db, event_id="wi_ev2", title_cn="美国大选动态", active_in_window=1)
        _seed_event(db, event_id="wi_ev3", title_cn="欧盟新规", active_in_window=1)
        results = search_events_for_manual_ops(db, keyword="美国")
        assert len(results) == 2
        ids = [r["event_id"] for r in results]
        assert "wi_ev1" in ids
        assert "wi_ev2" in ids
        assert "wi_ev3" not in ids
        assert all(int(item["event_version"]) >= 1 for item in results)

    def test_search_excludes_inactive(self, tmp_path):
        db = str(tmp_path / "test.db")
        _seed_event(db, event_id="wi_active", title_cn="活跃事件", active_in_window=1)
        _seed_event(db, event_id="wi_inactive", title_cn="活跃但停用", active_in_window=0)
        results = search_events_for_manual_ops(db, keyword="活跃")
        assert len(results) == 1
        assert results[0]["event_id"] == "wi_active"

    def test_search_by_title_original(self, tmp_path):
        db = str(tmp_path / "test.db")
        _seed_event(db, event_id="wi_eng", title_cn="", title_original="Trump tariff policy", active_in_window=1)
        results = search_events_for_manual_ops(db, keyword="Trump")
        assert len(results) == 1
        assert results[0]["event_id"] == "wi_eng"

    def test_search_prefers_stronger_representative_and_collapses_near_duplicates(self, tmp_path):
        db = str(tmp_path / "test.db")
        _seed_event(
            db,
            event_id="wi_noise",
            title_cn="霍尔木兹海峡重开：中东局势迎来新变数",
            source_count=3,
            importance_judgement="medium",
            created_at="2026-04-18T08:00:00",
        )
        _seed_event(
            db,
            event_id="wi_master",
            title_cn="霍尔木兹海峡局势升温 美伊展开激烈博弈",
            source_count=20,
            importance_judgement="high",
            created_at="2026-04-18T09:00:00",
        )
        _seed_event(
            db,
            event_id="wi_noise_2",
            title_cn="霍尔木兹海峡通行费争议成国际焦点",
            source_count=2,
            importance_judgement="low",
            created_at="2026-04-18T07:00:00",
        )

        results = search_events_for_manual_ops(db, keyword="霍尔木兹")

        assert results[0]["event_id"] == "wi_master"
        assert len(results) <= 2


# ---------------------------------------------------------------------------
# Corrections logging tests
# ---------------------------------------------------------------------------


class TestManualCorrectionsLogging:
    def test_manual_corrections_logged_on_merge(self, tmp_path):
        db = str(tmp_path / "test.db")
        _seed_event(db, event_id="wi_src", title_cn="来源事件")
        _seed_event(db, event_id="wi_tgt", title_cn="目标事件")
        result = manual_merge_events(db, source_event_id="wi_src", target_event_id="wi_tgt")
        assert result["ok"] is True
        with connect_world_intelligence_db(db) as conn:
            rows = conn.execute(
                "SELECT operation_type, source_event_id, target_event_id, source_title, target_title "
                "FROM world_intel_manual_corrections"
            ).fetchall()
        assert len(rows) == 1
        assert rows[0][0] == "merge"
        assert rows[0][1] == "wi_src"
        assert rows[0][2] == "wi_tgt"
        assert rows[0][3] == "来源事件"
        assert rows[0][4] == "目标事件"

    def test_manual_corrections_logged_on_split(self, tmp_path):
        db = str(tmp_path / "test.db")
        _seed_event(db, event_id="wi_orig", title_cn="原始事件")
        result = manual_split_event(db, event_id="wi_orig", new_title_cn="拆分事件")
        assert result["ok"] is True
        with connect_world_intelligence_db(db) as conn:
            rows = conn.execute(
                "SELECT operation_type, source_event_id, target_event_id, source_title, target_title "
                "FROM world_intel_manual_corrections"
            ).fetchall()
        assert len(rows) == 1
        assert rows[0][0] == "split"
        assert rows[0][1] == "wi_orig"
        assert rows[0][2] == result["new_event_id"]
        assert rows[0][3] == "原始事件"
        assert rows[0][4] == "拆分事件"

    def test_manual_corrections_logged_on_relink(self, tmp_path):
        db = str(tmp_path / "test.db")
        _seed_event(db, event_id="wi_src", title_cn="来源事件")
        _seed_event(db, event_id="wi_tgt", title_cn="目标事件")
        result = manual_relink_as_increment(db, source_event_id="wi_src", target_event_id="wi_tgt")
        assert result["ok"] is True
        with connect_world_intelligence_db(db) as conn:
            rows = conn.execute(
                "SELECT operation_type, source_event_id, target_event_id "
                "FROM world_intel_manual_corrections"
            ).fetchall()
        assert len(rows) == 1
        assert rows[0][0] == "relink"
        assert rows[0][1] == "wi_src"
        assert rows[0][2] == "wi_tgt"


# ---------------------------------------------------------------------------
# Split with update_id tests
# ---------------------------------------------------------------------------


class TestManualSplitWithUpdateId:
    def test_manual_split_with_update_id(self, tmp_path):
        db = str(tmp_path / "test.db")
        _seed_event(db, event_id="wi_orig", title_cn="原始事件")
        # Seed an event_update on the original event
        conn = sqlite3.connect(db)
        conn.execute(
            """
            INSERT INTO world_intel_event_updates
                (update_id, event_id, story_key, update_kind,
                 title_cn, title_original, summary_cn,
                 created_at)
            VALUES ('upd_split', 'wi_orig', 'sk', 'incremental_update',
                    '子事件标题', 'Sub Event', '子事件摘要',
                    '2026-04-14T10:00:00')
            """,
        )
        conn.commit()
        conn.close()

        result = manual_split_event(
            db,
            event_id="wi_orig",
            new_title_cn="子事件标题",
            update_id="upd_split",
        )
        assert result["ok"] is True
        new_id = result["new_event_id"]

        # The update should now belong to the new event
        with connect_world_intelligence_db(db) as conn:
            orig_upd = conn.execute(
                "SELECT COUNT(*) FROM world_intel_event_updates "
                "WHERE update_id = 'upd_split' AND event_id = 'wi_orig'"
            ).fetchone()[0]
            new_upd = conn.execute(
                "SELECT COUNT(*) FROM world_intel_event_updates "
                "WHERE update_id = 'upd_split' AND event_id = ?"
                , (new_id,)
            ).fetchone()[0]
        assert orig_upd == 0, "update should be moved away from original"
        assert new_upd == 1, "update should belong to new event"

    def test_manual_split_with_invalid_update_id(self, tmp_path):
        db = str(tmp_path / "test.db")
        _seed_event(db, event_id="wi_orig", title_cn="原始事件")
        result = manual_split_event(
            db,
            event_id="wi_orig",
            new_title_cn="子事件标题",
            update_id="nonexistent_upd",
        )
        assert result["ok"] is False
        assert "not found" in result["error"]


# ---------------------------------------------------------------------------
# Get recent corrections tests
# ---------------------------------------------------------------------------


class TestGetRecentCorrections:
    def test_get_recent_corrections(self, tmp_path):
        db = str(tmp_path / "test.db")
        _seed_event(db, event_id="wi_a", title_cn="事件A")
        _seed_event(db, event_id="wi_b", title_cn="事件B")
        _seed_event(db, event_id="wi_c", title_cn="事件C")
        # Generate corrections via actual operations
        manual_merge_events(db, source_event_id="wi_a", target_event_id="wi_b")
        manual_split_event(db, event_id="wi_c", new_title_cn="事件C拆分")

        corrections = get_recent_corrections(db, limit=10)
        assert len(corrections) == 2
        ops = sorted(c["operation_type"] for c in corrections)
        assert ops == ["merge", "split"]

    def test_get_recent_corrections_empty(self, tmp_path):
        db = str(tmp_path / "test.db")
        init_world_intelligence_tables(db)
        corrections = get_recent_corrections(db, limit=10)
        assert corrections == []


# ---------------------------------------------------------------------------
# Manual reclassify tests
# ---------------------------------------------------------------------------

class TestManualReclassify:
    def test_reclassify_geo(self, tmp_path):
        db = str(tmp_path / "test.db")
        eid = _seed_event(db, event_id="wi_reclass1", primary_geo="", main_category="国际", importance_judgement="medium")
        from services.app.world_intelligence_manual_ops import manual_reclassify_event
        result = manual_reclassify_event(db, event_id=eid, new_geo="china")
        assert result["ok"] is True
        assert result["changes"]["geo"]["old"] == ""
        assert result["changes"]["geo"]["new"] == "china"
        # Verify DB updated
        with connect_world_intelligence_db(db) as conn:
            row = conn.execute("SELECT primary_geo FROM world_intel_events WHERE event_id = ?", (eid,)).fetchone()
        assert row[0] == "china"

    def test_reclassify_category(self, tmp_path):
        db = str(tmp_path / "test.db")
        eid = _seed_event(db, event_id="wi_reclass2", main_category="国际", importance_judgement="medium")
        from services.app.world_intelligence_manual_ops import manual_reclassify_event
        result = manual_reclassify_event(db, event_id=eid, new_category="政治")
        assert result["ok"] is True
        assert result["changes"]["category"]["old"] == "国际"
        assert result["changes"]["category"]["new"] == "政治"

    def test_reclassify_importance(self, tmp_path):
        db = str(tmp_path / "test.db")
        eid = _seed_event(db, event_id="wi_reclass3", importance_judgement="low")
        from services.app.world_intelligence_manual_ops import manual_reclassify_event
        result = manual_reclassify_event(db, event_id=eid, new_importance="high")
        assert result["ok"] is True
        assert result["changes"]["importance"]["old"] == "low"
        assert result["changes"]["importance"]["new"] == "high"

    def test_reclassify_no_change_returns_error(self, tmp_path):
        db = str(tmp_path / "test.db")
        _seed_event(db, event_id="wi_reclass4")
        from services.app.world_intelligence_manual_ops import manual_reclassify_event
        result = manual_reclassify_event(db, event_id="wi_reclass4")
        assert result["ok"] is False

    def test_reclassify_nonexistent_event(self, tmp_path):
        db = str(tmp_path / "test.db")
        init_world_intelligence_tables(db)
        from services.app.world_intelligence_manual_ops import manual_reclassify_event
        result = manual_reclassify_event(db, event_id="wi_nonexistent", new_geo="china")
        assert result["ok"] is False

    def test_reclassify_logs_correction(self, tmp_path):
        db = str(tmp_path / "test.db")
        _seed_event(db, event_id="wi_reclass5", main_category="国际")
        from services.app.world_intelligence_manual_ops import manual_reclassify_event
        manual_reclassify_event(db, event_id="wi_reclass5", new_category="政治")
        corrections = get_recent_corrections(db, limit=10)
        assert len(corrections) == 1
        assert corrections[0]["operation_type"] == "reclassify"

    def test_reclassify_audit_trail(self, tmp_path):
        db = str(tmp_path / "test.db")
        _seed_event(db, event_id="wi_reclass6", main_category="国际")
        from services.app.world_intelligence_manual_ops import manual_reclassify_event
        manual_reclassify_event(db, event_id="wi_reclass6", new_category="经济", new_importance="high")
        count = _count_updates(db, "wi_reclass6", "manual_reclassify")
        assert count == 1

    def test_reclassify_wuxi_geo_adds_china(self, tmp_path):
        """Wuxi geo should also add china tag to geo table."""
        db = str(tmp_path / "test.db")
        eid = _seed_event(db, event_id="wi_reclass7", primary_geo="")
        from services.app.world_intelligence_manual_ops import manual_reclassify_event
        manual_reclassify_event(db, event_id=eid, new_geo="wuxi")
        with connect_world_intelligence_db(db) as conn:
            geo_rows = conn.execute(
                "SELECT geo_tag FROM world_intel_event_geo WHERE event_id = ? ORDER BY geo_tag",
                (eid,),
            ).fetchall()
        geo_tags = [r[0] for r in geo_rows]
        assert "china" in geo_tags
        assert "wuxi" in geo_tags
