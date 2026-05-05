from __future__ import annotations

from solo_agent.interfaces.world_intelligence_mark_read import run_world_intelligence_mark_read


def test_world_intelligence_mark_read_cli_returns_write_receipt(tmp_path):
    payload = run_world_intelligence_mark_read(
        fact_db_path=str(tmp_path / "fact.db"),
        event_id="wi-1",
        mark_fn=lambda db_path, event_id: {"status": "ok", "event_id": event_id},
    )
    assert payload["status"] == "ok"
    assert payload["event_id"] == "wi-1"
