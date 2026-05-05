"""Tool registry tests."""

from solo_agent.tools.registry import ToolRegistry


def test_registry_generates_schema_and_calls_function():
    registry = ToolRegistry()

    @registry.register(description="测试工具", kind="write")
    def demo_tool(name: str, count: int) -> str:
        return f"{name}:{count}"

    llm_tools = registry.list_for_llm()

    assert llm_tools[0]["function"]["name"] == "demo_tool"
    assert llm_tools[0]["function"]["parameters"]["properties"]["count"]["type"] == "integer"
    assert registry.call("demo_tool", name="x", count=2) == "x:2"
    assert registry.is_write_tool("demo_tool") is True


def test_registry_defaults_tools_to_read_kind():
    registry = ToolRegistry()

    @registry.register(description="默认读工具")
    def read_tool() -> str:
        return "ok"

    assert registry.is_write_tool("read_tool") is False


def test_registry_can_filter_tools_for_llm_exposure():
    registry = ToolRegistry()

    @registry.register(description="读工具")
    def read_tool() -> str:
        return "read"

    @registry.register(description="写工具", kind="write")
    def write_tool() -> str:
        return "write"

    llm_tools = registry.list_for_llm(allowed_tools=["write_tool"])

    assert [tool["function"]["name"] for tool in llm_tools] == ["write_tool"]


def test_registry_can_mark_tool_as_replay_safe_for_continuation():
    registry = ToolRegistry()

    @registry.register(description="幂等写工具", kind="write", continuation_mode="replay_safe")
    def replayable_write_tool() -> str:
        return "ok"

    spec = registry.get_spec("replayable_write_tool")

    assert spec.kind == "write"
    assert spec.continuation_mode == "replay_safe"
    assert registry.is_replay_safe_for_continuation("replayable_write_tool") is True


def test_registry_marks_snapshot_required_tools_with_required_snapshot_fields():
    registry = ToolRegistry()

    @registry.register(description="发布工具", kind="write")
    def publish_briefing(payload: str) -> str:
        return payload

    contract = registry.get_continuation_contract("publish_briefing")

    assert contract == {
        "tool_name": "publish_briefing",
        "kind": "write",
        "continuation_mode": "snapshot_required",
        "snapshot_fields_required": ["args", "result", "round", "phase"],
    }
