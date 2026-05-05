"""Tests for world_intelligence_entities module."""

from __future__ import annotations

from services.app.world_intelligence_entities import (
    backfill_entities,
    extract_and_link_entities,
    extract_entities_rules,
    init_entity_tables,
    link_entity_to_event,
    list_top_entities,
    normalize_entity_name,
    search_events_by_entity,
    upsert_entity,
)
from services.app.world_intelligence_ingest import (
    connect_world_intelligence_db,
    init_world_intelligence_tables,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _seed_event(db_path: str, event_id: str, title_cn: str, summary_cn: str = "", **kw) -> None:
    init_world_intelligence_tables(db_path)
    with connect_world_intelligence_db(db_path) as conn:
        conn.execute(
            """
            INSERT INTO world_intel_events
                (event_id, run_id, story_key, window_start, window_end,
                 title_cn, title_original, summary_cn, main_category,
                 source_count, importance_judgement, created_at,
                 active_in_window, primary_geo)
            VALUES (?, 'run1', 'sk1', '2026-01-01', '2026-01-01',
                    ?, ?, ?, ?, 1, ?, datetime('now'), 1, ?)
            """,
            (
                event_id,
                title_cn,
                kw.get("title_original", title_cn),
                summary_cn,
                kw.get("main_category", "国际"),
                kw.get("importance", "medium"),
                kw.get("primary_geo", "foreign"),
            ),
        )


# ---------------------------------------------------------------------------
# Test normalize_entity_name
# ---------------------------------------------------------------------------

class TestNormalize:
    def test_known_alias(self):
        assert normalize_entity_name("Trump") == "特朗普"
        assert normalize_entity_name("donald trump") == "特朗普"

    def test_unknown_passthrough(self):
        assert normalize_entity_name("马克龙") == "马克龙"

    def test_case_insensitive(self):
        assert normalize_entity_name("PUTIN") == "普京"
        assert normalize_entity_name("Biden") == "拜登"


# ---------------------------------------------------------------------------
# Test extract_entities_rules
# ---------------------------------------------------------------------------

class TestExtractRules:
    def test_extracts_person(self):
        entities = extract_entities_rules("总统特朗普宣布新关税")
        names = [e["name"] for e in entities]
        assert any("特朗普" in n for n in names)

    def test_extracts_organization(self):
        entities = extract_entities_rules("国防部发布声明，外交部回应")
        names = [e["name"] for e in entities]
        assert any("国防部" in n for n in names)

    def test_extracts_place(self):
        entities = extract_entities_rules("美国对霍尔木兹海峡加强封锁")
        types = {e["name"]: e["type"] for e in entities}
        assert any("海峡" in name for name in types)

    def test_dedup(self):
        entities = extract_entities_rules("总统特朗普说话，总统特朗普再说")
        person_names = [e["name"] for e in entities if e["type"] == "person"]
        assert len(set(person_names)) == len(person_names)

    def test_empty_text(self):
        assert extract_entities_rules("") == []


# ---------------------------------------------------------------------------
# Test upsert_entity + link
# ---------------------------------------------------------------------------

class TestUpsertAndLink:
    def test_upsert_creates_new(self, tmp_path):
        db = str(tmp_path / "fact.db")
        eid = upsert_entity(db, name="特朗普", entity_type="person")
        assert eid.startswith("ent_")

    def test_upsert_returns_existing(self, tmp_path):
        db = str(tmp_path / "fact.db")
        e1 = upsert_entity(db, name="特朗普", entity_type="person")
        e2 = upsert_entity(db, name="Trump", entity_type="person")
        assert e1 == e2  # normalized to same canonical name

    def test_link_entity_to_event(self, tmp_path):
        db = str(tmp_path / "fact.db")
        _seed_event(db, "ev1", "测试事件")
        eid = upsert_entity(db, name="特朗普", entity_type="person")
        link_entity_to_event(db, entity_id=eid, event_id="ev1")
        init_entity_tables(db)
        with connect_world_intelligence_db(db) as conn:
            row = conn.execute(
                "SELECT entity_id, event_id FROM world_intel_entity_links WHERE event_id = 'ev1'"
            ).fetchone()
        assert row is not None
        assert row[0] == eid

    def test_link_idempotent(self, tmp_path):
        db = str(tmp_path / "fact.db")
        _seed_event(db, "ev1", "测试事件")
        eid = upsert_entity(db, name="特朗普", entity_type="person")
        link_entity_to_event(db, entity_id=eid, event_id="ev1")
        link_entity_to_event(db, entity_id=eid, event_id="ev1")  # no error
        init_entity_tables(db)
        with connect_world_intelligence_db(db) as conn:
            count = conn.execute(
                "SELECT COUNT(*) FROM world_intel_entity_links WHERE event_id = 'ev1'"
            ).fetchone()[0]
        assert count == 1

    def test_mention_count_not_inflated_by_reprocess(self, tmp_path):
        """mention_count only increments on new link, not repeat upsert."""
        db = str(tmp_path / "fact.db")
        _seed_event(db, "ev1", "特朗普声明")
        _seed_event(db, "ev2", "特朗普发言")
        eid = upsert_entity(db, name="特朗普", entity_type="person")
        link_entity_to_event(db, entity_id=eid, event_id="ev1")
        link_entity_to_event(db, entity_id=eid, event_id="ev1")  # duplicate
        link_entity_to_event(db, entity_id=eid, event_id="ev2")  # new link
        upsert_entity(db, name="特朗普", entity_type="person")  # re-upsert
        init_entity_tables(db)
        with connect_world_intelligence_db(db) as conn:
            mc = conn.execute(
                "SELECT mention_count FROM world_intel_entities WHERE entity_id = ?",
                (eid,),
            ).fetchone()[0]
        assert mc == 2  # 2 real links, not 3+


# ---------------------------------------------------------------------------
# Test extract_and_link_entities
# ---------------------------------------------------------------------------

class TestExtractAndLink:
    def test_extracts_and_links(self, tmp_path):
        db = str(tmp_path / "fact.db")
        _seed_event(db, "ev1", "总统特朗普宣布对华关税", "外交部回应")
        linked = extract_and_link_entities(
            db, event_id="ev1", title_cn="总统特朗普宣布对华关税", summary_cn="外交部回应"
        )
        assert len(linked) > 0
        assert any(e["name"] == "特朗普" or "特朗普" in e["name"] for e in linked)

    def test_no_entities_returns_empty(self, tmp_path):
        db = str(tmp_path / "fact.db")
        _seed_event(db, "ev1", "今天天气不错")
        linked = extract_and_link_entities(
            db, event_id="ev1", title_cn="今天天气不错"
        )
        assert linked == []

    def test_reextract_replaces_stale_links(self, tmp_path):
        """Re-extracting with changed text must replace old entity links."""
        db = str(tmp_path / "fact.db")
        _seed_event(db, "ev1", "总统特朗普宣布新关税")
        # First extraction: links to 特朗普
        linked1 = extract_and_link_entities(
            db, event_id="ev1", title_cn="总统特朗普宣布新关税"
        )
        assert any(e["name"] == "特朗普" for e in linked1)
        with connect_world_intelligence_db(db) as conn:
            trump_count_before = conn.execute(
                "SELECT mention_count FROM world_intel_entities WHERE name_canonical = '特朗普'"
            ).fetchone()[0]
            assert trump_count_before == 1
            links_before = conn.execute(
                "SELECT COUNT(*) FROM world_intel_entity_links WHERE event_id = 'ev1'"
            ).fetchone()[0]
            assert links_before >= 1

        # Re-extract with different text: now mentions 拜登, NOT 特朗普
        linked2 = extract_and_link_entities(
            db, event_id="ev1", title_cn="总统拜登发表讲话"
        )
        assert any(e["name"] == "拜登" for e in linked2)
        assert not any(e["name"] == "特朗普" for e in linked2)

        with connect_world_intelligence_db(db) as conn:
            # 特朗普 mention_count should be decremented back to 0
            trump_count_after = conn.execute(
                "SELECT mention_count FROM world_intel_entities WHERE name_canonical = '特朗普'"
            ).fetchone()[0]
            assert trump_count_after == 0
            # 拜登 should have mention_count == 1
            biden_count = conn.execute(
                "SELECT mention_count FROM world_intel_entities WHERE name_canonical = '拜登'"
            ).fetchone()[0]
            assert biden_count == 1
            # Only 拜登 link should remain for ev1
            remaining = conn.execute(
                "SELECT el.entity_id, e.name_canonical FROM world_intel_entity_links el "
                "JOIN world_intel_entities e ON el.entity_id = e.entity_id "
                "WHERE el.event_id = 'ev1'"
            ).fetchall()
            names = [r[1] for r in remaining]
            assert "拜登" in names
            assert "特朗普" not in names

    def test_idempotent_reextract_same_text(self, tmp_path):
        """Re-extracting same text should not duplicate or change counts."""
        db = str(tmp_path / "fact.db")
        _seed_event(db, "ev1", "总统特朗普宣布新关税")
        extract_and_link_entities(
            db, event_id="ev1", title_cn="总统特朗普宣布新关税"
        )
        with connect_world_intelligence_db(db) as conn:
            count1 = conn.execute(
                "SELECT mention_count FROM world_intel_entities WHERE name_canonical = '特朗普'"
            ).fetchone()[0]

        # Re-extract identical text
        extract_and_link_entities(
            db, event_id="ev1", title_cn="总统特朗普宣布新关税"
        )
        with connect_world_intelligence_db(db) as conn:
            count2 = conn.execute(
                "SELECT mention_count FROM world_intel_entities WHERE name_canonical = '特朗普'"
            ).fetchone()[0]
            links = conn.execute(
                "SELECT COUNT(*) FROM world_intel_entity_links WHERE event_id = 'ev1'"
            ).fetchone()[0]

        assert count2 == count1  # mention_count unchanged
        assert links >= 1


# ---------------------------------------------------------------------------
# Test search_events_by_entity
# ---------------------------------------------------------------------------

class TestSearchByEntity:
    def test_search_found(self, tmp_path):
        db = str(tmp_path / "fact.db")
        _seed_event(db, "ev1", "总统特朗普宣布新政")
        _seed_event(db, "ev2", "总统特朗普签署法案")
        extract_and_link_entities(db, event_id="ev1", title_cn="总统特朗普宣布新政")
        extract_and_link_entities(db, event_id="ev2", title_cn="总统特朗普签署法案")
        result = search_events_by_entity(db, entity_name="Trump")
        assert result["status"] == "ok"
        assert len(result["events"]) == 2

    def test_search_not_found(self, tmp_path):
        db = str(tmp_path / "fact.db")
        init_entity_tables(db)
        result = search_events_by_entity(db, entity_name="不存在的人")
        assert result["status"] == "not_found"
        assert result["query_type"] == "entity_registry_lookup"
        assert "自由文本请用 world_intelligence_unified_search" in result["guidance"]
        assert result["events"] == []


# ---------------------------------------------------------------------------
# Test backfill_entities
# ---------------------------------------------------------------------------

class TestBackfill:
    def test_backfill_processes_unlinked(self, tmp_path):
        db = str(tmp_path / "fact.db")
        _seed_event(db, "ev1", "总统特朗普发布声明")
        _seed_event(db, "ev2", "外交部发言人回应制裁")
        _seed_event(db, "ev3", "今天天气不错")  # no entities
        result = backfill_entities(db)
        assert result["processed"] == 3
        assert result["links_created"] >= 2

    def test_backfill_skips_already_linked(self, tmp_path):
        db = str(tmp_path / "fact.db")
        _seed_event(db, "ev1", "总统特朗普发布声明")
        extract_and_link_entities(db, event_id="ev1", title_cn="总统特朗普发布声明")
        result = backfill_entities(db)
        assert result["processed"] == 0  # ev1 already linked


# ---------------------------------------------------------------------------
# Test list_top_entities
# ---------------------------------------------------------------------------

class TestListTopEntities:
    def test_list_all(self, tmp_path):
        db = str(tmp_path / "fact.db")
        _seed_event(db, "ev1", "总统特朗普发布声明")
        _seed_event(db, "ev2", "外交部发言人回应制裁")
        extract_and_link_entities(db, event_id="ev1", title_cn="总统特朗普发布声明")
        extract_and_link_entities(db, event_id="ev2", title_cn="外交部发言人回应制裁")
        entities = list_top_entities(db)
        assert len(entities) >= 1
        assert all("entity_id" in e and "name" in e for e in entities)

    def test_filter_by_type(self, tmp_path):
        db = str(tmp_path / "fact.db")
        _seed_event(db, "ev1", "总统特朗普发布声明")
        extract_and_link_entities(db, event_id="ev1", title_cn="总统特朗普发布声明")
        people = list_top_entities(db, entity_type="person")
        orgs = list_top_entities(db, entity_type="organization")
        for e in people:
            assert e["type"] == "person"
        for e in orgs:
            assert e["type"] == "organization"


# ---------------------------------------------------------------------------
# LLM NER tests
# ---------------------------------------------------------------------------


class TestExtractEntitiesLlm:
    def test_returns_empty_without_llm_fn(self):
        from services.app.world_intelligence_entities import extract_entities_llm
        assert extract_entities_llm("特朗普发布声明") == []

    def test_returns_empty_on_empty_text(self):
        from services.app.world_intelligence_entities import extract_entities_llm
        assert extract_entities_llm("", llm_fn=lambda s, t: []) == []

    def test_parses_list_response(self):
        from services.app.world_intelligence_entities import extract_entities_llm

        def mock_llm(system_prompt, text):
            return [
                {"name": "特朗普", "type": "person"},
                {"name": "白宫", "type": "organization"},
            ]

        result = extract_entities_llm("特朗普在白宫发布声明", llm_fn=mock_llm)
        assert len(result) == 2
        assert result[0]["name"] == "特朗普"
        assert result[1]["type"] == "organization"

    def test_parses_dict_response(self):
        from services.app.world_intelligence_entities import extract_entities_llm

        def mock_llm(system_prompt, text):
            return {"entities": [{"name": "拜登", "type": "person"}]}

        result = extract_entities_llm("拜登签署法案", llm_fn=mock_llm)
        assert len(result) == 1
        assert result[0]["name"] == "拜登"

    def test_dedup_and_filter(self):
        from services.app.world_intelligence_entities import extract_entities_llm

        def mock_llm(system_prompt, text):
            return [
                {"name": "特朗普", "type": "person"},
                {"name": "特朗普", "type": "person"},  # dup
                {"name": "X", "type": "person"},  # too short
                {"name": "有效实体", "type": "invalid_type"},  # bad type → unknown
            ]

        result = extract_entities_llm("test", llm_fn=mock_llm)
        assert len(result) == 2
        assert result[0]["name"] == "特朗普"
        assert result[1]["type"] == "unknown"

    def test_handles_exception(self):
        from services.app.world_intelligence_entities import extract_entities_llm

        def failing_llm(system_prompt, text):
            raise RuntimeError("API error")

        result = extract_entities_llm("text", llm_fn=failing_llm)
        assert result == []


class TestBackfillEntitiesWithLlm:
    def test_backfill_with_llm(self, tmp_path):
        from services.app.world_intelligence_entities import backfill_entities_with_llm

        db = str(tmp_path / "fact.db")
        _seed_event(db, "ev_llm", "马斯克宣布SpaceX新计划")

        def mock_llm(system_prompt, text):
            return [
                {"name": "马斯克", "type": "person"},
                {"name": "SpaceX", "type": "organization"},
            ]

        result = backfill_entities_with_llm(db, llm_fn=mock_llm, limit=10)
        assert result["processed"] == 1
        assert result["llm_extracted"] == 1
        assert result["links_created"] == 2

    def test_no_llm_fn_returns_error(self, tmp_path):
        from services.app.world_intelligence_entities import backfill_entities_with_llm

        db = str(tmp_path / "fact.db")
        result = backfill_entities_with_llm(db)
        assert result["processed"] == 0
        assert "error" in result
