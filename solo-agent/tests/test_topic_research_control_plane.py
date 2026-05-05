"""Topic research control-plane integration tests."""

from solo_agent.control_plane import read_models
from solo_agent.control_plane.server import create_control_plane_server


class FakeFastMCP:
    def __init__(self, name: str, instructions: str = ""):
        self.name = name
        self.instructions = instructions
        self.tools: dict[str, dict] = {}

    def tool(self, name: str, description: str = ""):
        def decorator(func):
            self.tools[name] = {"func": func, "description": description}
            return func

        return decorator


def test_preview_topic_research_data_attaches_execution_contract():
    result = read_models.preview_topic_research_data(
        runtime_config={"state": {"fact_db": "/tmp/fact.db"}},
        topic="AI infra",
        preview_handler=lambda **kwargs: {
            "status": "ok",
            "mode": "preview",
            "run": {"run_id": "run-1"},
        },
    )

    assert result["status"] == "ok"
    assert result["execution_contract"]["contract_name"] == "preview_topic_research_v1"
    assert result["operator_surface"]["tool_name"] == "preview_topic_research"


def test_upsert_topic_watchlist_data_attaches_execution_contract():
    result = read_models.upsert_topic_watchlist_data(
        runtime_config={"state": {"fact_db": "/tmp/fact.db"}},
        topic="AI coding agents",
        watchlist_set="default",
        locales=["en"],
        reason="operator watchlist update",
        request_id="watchlist-req-1",
        principal_id="operator",
        cockpit_name="copilot_cli",
        execution_handler=lambda *args, **kwargs: {
            "topic": kwargs["topic"],
            "watchlist_set": kwargs["watchlist_set"],
            "locales": kwargs["locales"],
            "enabled": kwargs["enabled"],
        },
    )

    assert result["status"] == "ok"
    assert result["execution_contract"]["contract_name"] == "upsert_topic_watchlist_v1"
    assert result["item"]["topic"] == "AI coding agents"


def test_topic_research_closeout_bundle_data_attaches_shared_contract():
    result = read_models.topic_research_closeout_bundle_data(
        fact_db_path="/tmp/fact.db",
        run_id="run-1",
        closeout_handler=lambda fact_db_path, **kwargs: {
            "status": "ok",
            "selected_run": {"run_id": kwargs["run_id"]},
            "taskforge_preview": {"status": "ok", "mode": "preview", "summary": {"selected_count": 1}},
            "monthly_replay": {"count": 1, "items": [{"replay_key": "default:dual:30"}]},
        },
    )

    assert result["status"] == "ok"
    assert result["selected_run"]["run_id"] == "run-1"
    assert result["taskforge_preview"]["mode"] == "preview"
    assert result["shared_contract"]["contract_name"] == "topic_research_closeout_bundle_v1"
    assert result["operator_surface"]["tool_name"] == "topic_research_closeout_bundle"


def test_control_plane_server_registers_topic_research_tools():
    server = create_control_plane_server(
        fact_db_path="/tmp/fact.db",
        fastmcp_cls=FakeFastMCP,
        runtime_config={
            "state": {"fact_db": "/tmp/fact.db"},
            "telegram": {"bot_token": "", "chat_id": ""},
            "archival": {"staging_dir": "/tmp/staging/daily-briefing"},
        },
        preview_topic_research_handler=lambda **kwargs: {"status": "ok", "mode": "preview", "run": {"run_id": "run-1"}},
        execute_topic_research_handler=lambda **kwargs: {"status": "ok", "mode": "execute", "run": {"run_id": "run-2"}},
    )

    assert "preview_topic_research" in server.tools
    assert "execute_topic_research" in server.tools
    assert "upsert_topic_watchlist" in server.tools
    assert "topic_research_closeout_bundle" in server.tools
    preview_result = server.tools["preview_topic_research"]["func"](topic="AI infra")
    assert preview_result["execution_contract"]["contract_name"] == "preview_topic_research_v1"
    upsert_result = server.tools["upsert_topic_watchlist"]["func"](topic="AI coding agents", locales=["en"])
    assert upsert_result["execution_contract"]["contract_name"] == "upsert_topic_watchlist_v1"


def test_command_center_bundle_tool_attaches_shared_contract():
    server = create_control_plane_server(
        fact_db_path="/tmp/fact.db",
        control_plane_artifact_root="/tmp/control-plane-artifacts",
        fastmcp_cls=FakeFastMCP,
        runtime_config={"state": {"fact_db": "/tmp/fact.db"}},
        principal_id="hermes-bot",
        capability_profile="hermes_operator",
        cockpit_name="hermes_operator",
        command_center_bundle_handler=lambda runtime_config, **kwargs: {
            "status": "ok",
            "session_bootstrap": {"contract_name": "control_plane_session_bootstrap_v1"},
            "operator_gate": {"status": "ok"},
            "transcript_resume": {"status": "ok"},
            "cockpit_artifacts": {"summary": {"available_count": 2}, "items": []},
        },
    )

    result = server.tools["command_center_bundle"]["func"](limit=4)

    assert result["status"] == "ok"
    assert result["session_bootstrap"]["contract_name"] == "control_plane_session_bootstrap_v1"
    assert result["shared_contract"]["contract_name"] == "command_center_bundle_v1"
    assert result["operator_surface"]["tool_name"] == "command_center_bundle"
