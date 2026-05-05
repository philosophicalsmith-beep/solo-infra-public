from __future__ import annotations

from solo_agent.interfaces.world_intelligence_frontdoor import run_world_intelligence_frontdoor


def test_world_intelligence_frontdoor_cli_returns_frontdoor_payload(tmp_path):
    payload = run_world_intelligence_frontdoor(
        fact_db_path=str(tmp_path / "fact.db"),
        builder=lambda db_path: {"summary": {"unread_count": 3}, "priority_queue": []},
    )
    assert payload["status"] == "ok"
    assert payload["summary"]["unread_count"] == 3
