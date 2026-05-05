"""Tests for active world-intelligence MCP entity-search and surface boundaries."""

from __future__ import annotations

import solo_agent.control_plane.server as server_module

from services.app.world_intelligence_ingest import (
    connect_world_intelligence_db,
    init_world_intelligence_tables,
)
from services.app.world_intelligence_entities import init_entity_tables


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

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


def _make_server(db_path: str, **handler_overrides):
    """Create a minimal MCP server with WI tools for testing."""
    from solo_agent.control_plane.server import create_control_plane_server

    class FakeMCP:
        def __init__(self, name, **kwargs):
            self.name = name
            self._tools = {}

        def tool(self, *, name, description):
            def decorator(fn):
                self._tools[name] = fn
                return fn
            return decorator

    server = create_control_plane_server(
        fact_db_path=db_path,
        fastmcp_cls=FakeMCP,
        **handler_overrides,
    )
    return server

class TestMCPEntitySearch:
    def test_entity_search_via_mcp(self, tmp_path):
        db = str(tmp_path / "fact.db")
        _seed_event(db, "ev1", "总统特朗普宣布新关税")
        from services.app.world_intelligence_entities import extract_and_link_entities
        extract_and_link_entities(db, event_id="ev1", title_cn="总统特朗普宣布新关税")
        server = _make_server(db)
        tool_fn = server._tools["world_intelligence_entity_search"]
        result = tool_fn(entity_name="Trump")
        assert result["status"] == "ok"
        assert len(result["events"]) >= 1

    def test_entity_search_not_found(self, tmp_path):
        db = str(tmp_path / "fact.db")
        init_entity_tables(db)
        server = _make_server(db)
        tool_fn = server._tools["world_intelligence_entity_search"]
        result = tool_fn(entity_name="不存在实体")
        assert result["status"] == "not_found"


class TestToolRegistration:
    def test_all_wi_tools_registered(self, tmp_path):
        db = str(tmp_path / "fact.db")
        init_world_intelligence_tables(db)
        server = _make_server(db)
        expected = {
            "hotlist_status_bundle",
            "world_intelligence_frontdoor_bundle",
            "knowledge_frontdoor_bundle",
            "world_intelligence_entity_search",
            "preview_world_intelligence_governance_actions",
            "execute_approved_world_intelligence_governance_actions",
            "inspect_world_intelligence_governance_action_receipts",
            "preview_world_intelligence_batch_actions",
            "execute_approved_world_intelligence_batch_actions",
            "inspect_world_intelligence_batch_action_receipts",
        }
        registered = set(server._tools.keys())
        assert expected.issubset(registered), f"Missing tools: {expected - registered}"
        assert "world_intelligence_manual_merge" not in registered
        assert "world_intelligence_manual_split" not in registered
        assert "world_intelligence_manual_relink" not in registered


def test_legacy_manual_helper_symbols_are_removed():
    assert hasattr(server_module, "_build_world_intelligence_manual_merge_tool") is False
    assert hasattr(server_module, "_build_world_intelligence_manual_split_tool") is False
    assert hasattr(server_module, "_build_world_intelligence_manual_relink_tool") is False
