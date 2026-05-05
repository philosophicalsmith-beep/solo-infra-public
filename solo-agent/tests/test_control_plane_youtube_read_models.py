"""YouTube control plane read model tests."""

from __future__ import annotations

import solo_agent.control_plane.catalog as catalog_module
import solo_agent.control_plane.read_models as read_models
from solo_agent.control_plane.server import create_control_plane_server


class FakeFastMCP:
    """测试用的最小 FastMCP 替身。"""

    def __init__(self, name: str, instructions: str = ""):
        self.name = name
        self.instructions = instructions
        self.tools: dict[str, dict] = {}

    def tool(self, *, name: str, description: str):
        def decorator(func):
            self.tools[name] = {
                "description": description,
                "func": func,
            }
            return func

        return decorator

    def run(self) -> None:
        return None


def _base_server_kwargs() -> dict:
    return {
        "fact_db_path": "/tmp/fact.db",
        "fastmcp_cls": FakeFastMCP,
        "trace_lister": lambda fact_db_path, limit=10: [],
        "snapshot_backlog_handler": lambda fact_db_path, since_hours=48, limit=10: {"status": "ok", "articles": []},
        "audit_handler": lambda fact_db_path, run_id=None, limit=10: {"status": "ok", "runs": []},
    }


def test_youtube_intake_review_data_uses_runtime_config_and_adds_status():
    captured = {}

    result = read_models.youtube_intake_review_data(
        runtime_config={
            "youtube": {
                "state_db_path": "/tmp/youtube-intake.db",
            }
        },
        limit=0,
        review_handler=lambda db_path, limit=5: captured.update({"db_path": db_path, "limit": limit})
        or {
            "summary": {"total_runs": 2},
            "latest_runs": [{"run_id": "run-youtube-1"}],
            "recent_video_outcomes": [],
        },
    )

    assert result == {
        "status": "ok",
        "summary": {"total_runs": 2},
        "latest_runs": [{"run_id": "run-youtube-1"}],
        "recent_video_outcomes": [],
    }
    assert captured == {
        "db_path": "/tmp/youtube-intake.db",
        "limit": 10,
    }


def test_youtube_receipts_data_uses_runtime_config_and_adds_status():
    captured = {}

    result = read_models.youtube_receipts_data(
        runtime_config={
            "knowledge_base": {
                "youtube_staging_receipts_path": "/tmp/youtube-receipts",
            }
        },
        run_id=" run-youtube-1 ",
        limit=0,
        receipts_handler=lambda receipts_path, run_id=None, limit=20: captured.update(
            {
                "receipts_path": receipts_path,
                "run_id": run_id,
                "limit": limit,
            }
        )
        or {
            "receipt_count": 1,
            "receipts": [{"run_id": "run-youtube-1", "imported": 2, "skipped": 0, "failed": 0}],
            "summary": {"imported": 2, "skipped": 0, "failed": 0},
        },
    )

    assert result == {
        "status": "ok",
        "receipt_count": 1,
        "receipts": [{"run_id": "run-youtube-1", "imported": 2, "skipped": 0, "failed": 0}],
        "summary": {"imported": 2, "skipped": 0, "failed": 0},
    }
    assert captured == {
        "receipts_path": "/tmp/youtube-receipts",
        "run_id": "run-youtube-1",
        "limit": 10,
    }


def test_youtube_receipts_data_falls_back_to_youtube_staging_dir():
    captured = {}

    read_models.youtube_receipts_data(
        runtime_config={
            "youtube": {
                "staging_dir": "/tmp/youtube-staging",
            }
        },
        receipts_handler=lambda receipts_path, run_id=None, limit=20: captured.update(
            {
                "receipts_path": receipts_path,
                "run_id": run_id,
                "limit": limit,
            }
        )
        or {
            "receipt_count": 0,
            "receipts": [],
            "summary": {"imported": 0, "skipped": 0, "failed": 0},
        },
    )

    assert captured == {
        "receipts_path": "/tmp/youtube-staging/receipts",
        "run_id": None,
        "limit": 20,
    }


def test_catalog_registers_youtube_read_tools_and_contracts():
    result = catalog_module.build_tool_catalog()
    entries = {
        tool["name"]: tool
        for tool in result["tools"]
        if tool["name"] in {"youtube_intake_review", "youtube_receipts"}
    }

    assert result["category_counts"]["youtube"] == 2
    assert set(entries) == {"youtube_intake_review", "youtube_receipts"}
    assert entries["youtube_intake_review"]["shared_contract"] == {
        "contract_name": "youtube_intake_review_v1",
        "payload_modes": ["youtube_intake_review"],
        "required_fields": ["status", "generated_at", "summary", "latest_runs", "recent_video_outcomes"],
        "shared_consumers": ["control_plane", "smoke_client", "external_client"],
    }
    assert entries["youtube_intake_review"]["operator_surface"] == {
        "tool_name": "youtube_intake_review",
        "tool_access": "read_only",
        "contract_name": "youtube_intake_review_v1",
    }
    assert entries["youtube_receipts"]["shared_contract"] == {
        "contract_name": "youtube_receipts_v1",
        "payload_modes": ["youtube_receipts"],
        "required_fields": ["status", "receipt_count", "receipts", "summary"],
        "shared_consumers": ["control_plane", "smoke_client", "external_client"],
    }
    assert entries["youtube_receipts"]["operator_surface"] == {
        "tool_name": "youtube_receipts",
        "tool_access": "read_only",
        "contract_name": "youtube_receipts_v1",
    }


def test_server_registers_youtube_read_tools():
    captured = {}
    server = create_control_plane_server(
        **_base_server_kwargs(),
        runtime_config={
            "youtube": {
                "state_db_path": "/tmp/youtube-intake.db",
                "staging_dir": "/tmp/youtube-staging",
            }
        },
        youtube_intake_review_handler=lambda db_path, limit=5: captured.update(
            {
                "review_db_path": db_path,
                "review_limit": limit,
            }
        )
        or {
            "generated_at": "2026-04-08T10:00:00+08:00",
            "summary": {"total_runs": 1},
            "latest_runs": [{"run_id": "run-youtube-1"}],
            "recent_video_outcomes": [],
        },
        youtube_receipts_handler=lambda receipts_path, run_id=None, limit=20: captured.update(
            {
                "receipts_path": receipts_path,
                "receipts_run_id": run_id,
                "receipts_limit": limit,
            }
        )
        or {
            "receipt_count": 1,
            "receipts": [{"run_id": "run-youtube-1", "imported": 2, "skipped": 0, "failed": 0}],
            "summary": {"imported": 2, "skipped": 0, "failed": 0},
        },
    )

    review_result = server.tools["youtube_intake_review"]["func"](limit=6)
    receipts_result = server.tools["youtube_receipts"]["func"](run_id="run-youtube-1", limit=3)

    assert review_result["status"] == "ok"
    assert review_result["summary"] == {"total_runs": 1}
    assert review_result["shared_contract"]["contract_name"] == "youtube_intake_review_v1"
    assert review_result["operator_surface"]["fact_db_path"] == "/tmp/fact.db"
    assert review_result["operator_surface"]["tool_name"] == "youtube_intake_review"
    assert review_result["operator_surface"]["tool_access"] == "read_only"
    assert review_result["operator_surface"]["contract_name"] == "youtube_intake_review_v1"
    assert receipts_result["status"] == "ok"
    assert receipts_result["receipt_count"] == 1
    assert receipts_result["shared_contract"]["contract_name"] == "youtube_receipts_v1"
    assert receipts_result["operator_surface"]["fact_db_path"] == "/tmp/fact.db"
    assert receipts_result["operator_surface"]["tool_name"] == "youtube_receipts"
    assert receipts_result["operator_surface"]["tool_access"] == "read_only"
    assert receipts_result["operator_surface"]["contract_name"] == "youtube_receipts_v1"
    assert captured == {
        "review_db_path": "/tmp/youtube-intake.db",
        "review_limit": 6,
        "receipts_path": "/tmp/youtube-staging/receipts",
        "receipts_run_id": "run-youtube-1",
        "receipts_limit": 3,
    }
