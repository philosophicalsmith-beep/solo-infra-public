"""Orchestrator guardrail tests."""

import json
from pathlib import Path
from types import SimpleNamespace

from solo_agent.core import orchestrator as orchestrator_module
from solo_agent.core.orchestrator import Orchestrator
from solo_agent.tools.registry import ToolRegistry


class FakeLlm:
    def __init__(self, responses):
        self.responses = responses

    def complete(self, messages, tools):
        return self.responses.pop(0)


def _response_with_tool_call(name: str, arguments: str):
    return _response_with_tool_calls([(name, arguments)])


def _response_with_tool_calls(calls):
    message = SimpleNamespace(
        content="",
        tool_calls=[
            SimpleNamespace(
                id=f"tool-{index + 1}",
                function=SimpleNamespace(name=name, arguments=arguments),
            )
            for index, (name, arguments) in enumerate(calls)
        ],
    )
    return SimpleNamespace(
        choices=[SimpleNamespace(message=message)],
        usage=SimpleNamespace(prompt_tokens=1, completion_tokens=1),
    )


def _final_response(content: str = "done"):
    message = SimpleNamespace(content=content, tool_calls=None)
    return SimpleNamespace(
        choices=[SimpleNamespace(message=message)],
        usage=SimpleNamespace(prompt_tokens=1, completion_tokens=1),
    )


def test_orchestrator_source_marks_every_function_with_freeze_classification():
    source_lines = Path(orchestrator_module.__file__).read_text(encoding="utf-8").splitlines()
    function_lines = [index for index, line in enumerate(source_lines) if line.lstrip().startswith("def ")]

    assert function_lines, "expected orchestrator functions to exist"

    for index in function_lines:
        nearby_comments = "\n".join(source_lines[max(0, index - 3):index])
        assert (
            "[KEEP-FROZEN]" in nearby_comments
            or "[MIGRATE-TO-SPINE]" in nearby_comments
            or "[MIGRATE-TO-SKILL]" in nearby_comments
        ), f"missing freeze classification near: {source_lines[index].strip()}"

    source_text = "\n".join(source_lines)
    assert "# V4.5-DONE: consuming spine.quota_registry" in source_text
    assert "normalized skill contract" in source_text
    assert "target=skill.declaration" not in source_text
    assert "def _normalize_tool_phases" not in source_text


def test_orchestrator_consumes_spine_quota_when_available(monkeypatch):
    captured = {}

    monkeypatch.setattr(
        orchestrator_module,
        "resolve_runtime_quota",
        lambda domain, **kwargs: captured.update({"domain": domain, "kwargs": dict(kwargs)}) or {
            "domain": domain,
            "max_cumulative_tokens": 321,
            "max_tool_calls": 2,
        },
    )

    orchestrator = Orchestrator(
        llm_client=None,
        tool_registry=ToolRegistry(),
        skill={"body": "测试 skill"},
        profile_text="profile",
        run_id="run-spine-quota",
        runtime_config={"agent": {"max_rounds": 10, "token_budget": 400000}},
    )

    assert orchestrator.max_rounds == 2
    assert orchestrator.max_tool_calls == 2
    assert orchestrator.token_budget == 321
    assert captured == {
        "domain": "orchestrator",
        "kwargs": {
            "runtime_config": {"agent": {"max_rounds": 10, "token_budget": 400000}},
            "aliases": ("daily_briefing_dry_run", "cli_shadow_serial"),
            "required_keys": ("max_cumulative_tokens", "max_tool_calls"),
        },
    }


def test_orchestrator_falls_back_to_legacy_defaults_when_spine_quota_unavailable(monkeypatch):
    monkeypatch.setattr(
        orchestrator_module,
        "resolve_runtime_quota",
        lambda domain, **kwargs: {},
    )

    orchestrator = Orchestrator(
        llm_client=None,
        tool_registry=ToolRegistry(),
        skill={"body": "测试 skill"},
        profile_text="profile",
        run_id="run-spine-fallback",
    )

    assert orchestrator.max_rounds == 10
    assert orchestrator.max_tool_calls == 1
    assert orchestrator.token_budget is None


def test_orchestrator_stops_after_repeated_same_error():
    registry = ToolRegistry()

    @registry.register()
    def unstable_tool() -> str:
        raise ValueError("boom")

    responses = [
        _response_with_tool_call("unstable_tool", "{}"),
        _response_with_tool_call("unstable_tool", "{}"),
        _response_with_tool_call("unstable_tool", "{}"),
    ]
    orchestrator = Orchestrator(
        llm_client=FakeLlm(responses),
        tool_registry=registry,
        skill={"body": "测试 skill"},
        profile_text="profile",
        run_id="run-1",
        max_rounds=10,
    )

    result = orchestrator.run("do it")

    assert "提前终止" in result["final_text"]
    assert len(result["tool_calls"]) == 3


def test_orchestrator_blocks_multiple_write_tools_in_one_round():
    registry = ToolRegistry()
    executions = {"count": 0}

    @registry.register(kind="write")
    def publish_briefing(payload: str) -> str:
        executions["count"] += 1
        return payload

    responses = [
        _response_with_tool_calls(
            [
                ("publish_briefing", json.dumps({"payload": "first"})),
                ("publish_briefing", json.dumps({"payload": "second"})),
            ]
        ),
        _final_response(),
    ]
    orchestrator = Orchestrator(
        llm_client=FakeLlm(responses),
        tool_registry=registry,
        skill={"body": "测试 skill"},
        profile_text="profile",
        run_id="run-2",
        max_rounds=10,
    )

    result = orchestrator.run("do it")

    assert result["final_text"] == "done"
    assert executions["count"] == 1
    assert result["tool_calls"][1]["error"] == "每轮最多只能调用 1 次 Write Tool"


def test_orchestrator_returns_transcript_with_tool_roundtrip():
    registry = ToolRegistry()

    @registry.register()
    def get_articles() -> str:
        return "[]"

    orchestrator = Orchestrator(
        llm_client=FakeLlm([
            _response_with_tool_call("get_articles", "{}"),
            _final_response("done"),
        ]),
        tool_registry=registry,
        skill={"body": "测试 skill"},
        profile_text="profile",
        run_id="run-transcript",
        max_rounds=2,
    )

    result = orchestrator.run("do it")

    assert result["transcript"][0]["role"] == "system"
    assert result["transcript"][1] == {"role": "user", "content": "do it"}
    assert result["transcript"][2]["role"] == "assistant"
    assert result["transcript"][2]["tool_calls"][0]["function"]["name"] == "get_articles"
    assert result["transcript"][3] == {
        "role": "tool",
        "tool_call_id": "tool-1",
        "content": "[]",
    }


def test_orchestrator_can_resume_from_transcript_with_pending_replay_safe_tool_call():
    registry = ToolRegistry()

    @registry.register()
    def get_articles() -> str:
        return "[]"

    orchestrator = Orchestrator(
        llm_client=FakeLlm([
            _final_response("done after resume"),
        ]),
        tool_registry=registry,
        skill={"body": "测试 skill"},
        profile_text="profile",
        run_id="run-resume",
        max_rounds=2,
    )

    result = orchestrator.resume(
        transcript=[
            {"role": "system", "content": "system prompt"},
            {"role": "user", "content": "do it"},
            {
                "role": "assistant",
                "content": "",
                "tool_calls": [
                    {
                        "id": "tool-1",
                        "type": "function",
                        "function": {"name": "get_articles", "arguments": "{}"},
                    }
                ],
            },
        ],
        recovery_point={
            "current_phase": "default",
            "next_round": 2,
            "phase_success_counts": {},
        },
        continuation_entrypoint={
            "current_phase": "default",
            "resume_from_message_index": 3,
            "pending_tool_call_ids": ["tool-1"],
        },
    )

    assert result["final_text"] == "done after resume"
    assert result["tool_calls"][0]["tool_call_id"] == "tool-1"
    assert result["tool_calls"][0]["tool"] == "get_articles"
    assert result["transcript"][3] == {
        "role": "tool",
        "tool_call_id": "tool-1",
        "content": "[]",
    }


def test_system_prompt_contains_skill_body_not_hardcoded_rules():
    """orchestrator 的 system prompt 应该包含 skill body 内容，
    不应硬编码 daily-briefing 专属的业务规则。"""
    registry = ToolRegistry()

    @registry.register()
    def get_articles() -> str:
        return "[]"

    skill_body = "这是 skill 的业务规则，应该出现在 system prompt 中。"
    orchestrator = Orchestrator(
        llm_client=None,
        tool_registry=registry,
        skill={"body": skill_body},
        profile_text="profile",
        run_id="run-prompt-test",
        max_rounds=1,
    )

    prompt = orchestrator._build_system_prompt()

    # skill body 必须完整出现
    assert skill_body in prompt

    # 不应包含硬编码的 daily-briefing 专属规则
    assert "必须先调用 get_articles" not in prompt
    assert "get_event_clusters" not in prompt
    assert "publish_briefing 的输入必须是合法 JSON" not in prompt
    assert "urgent-scan 模式下" not in prompt


def test_system_prompt_sections_include_tool_listing_and_optional_phase_prompt():
    registry = ToolRegistry()

    @registry.register()
    def get_articles() -> str:
        return "[]"

    orchestrator = Orchestrator(
        llm_client=None,
        tool_registry=registry,
        skill={
            "body": "测试 skill",
            "tool_phases": [{"name": "research", "tools": ["get_articles"]}],
        },
        profile_text="profile",
        run_id="run-sections",
        max_rounds=1,
    )

    sections = orchestrator._build_system_prompt_sections()

    assert any("可用工具: get_articles" in section for section in sections)
    assert any("当前采用 staged workflow: research" in section for section in sections)


def test_orchestrator_stops_when_token_budget_is_exhausted_before_tool_execution():
    registry = ToolRegistry()
    executions = {"count": 0}

    @registry.register()
    def get_articles() -> str:
        executions["count"] += 1
        return "[]"

    response = _response_with_tool_call("get_articles", "{}")
    response.usage = SimpleNamespace(prompt_tokens=3, completion_tokens=3)
    orchestrator = Orchestrator(
        llm_client=FakeLlm([response]),
        tool_registry=registry,
        skill={"body": "测试 skill"},
        profile_text="profile",
        run_id="run-3",
        max_rounds=10,
        token_budget=5,
    )

    result = orchestrator.run("do it")

    assert "token 预算" in result["final_text"]
    assert result["status"] == "incomplete"
    assert result["stop_reason"] == "token_budget_exhausted"
    assert result["recovery_point"] == {
        "run_id": "run-3",
        "current_phase": "default",
        "next_round": 1,
        "tool_call_count": 0,
        "phase_success_counts": {},
        "stop_reason": "token_budget_exhausted",
    }
    assert result["continuation_entrypoint"] == {
        "run_id": "run-3",
        "current_phase": "default",
        "resume_from_message_index": 3,
        "pending_tool_call_ids": ["tool-1"],
        "pending_tool_contracts": {
            "tool-1": {
                "tool_name": "get_articles",
                "kind": "read",
                "continuation_mode": "replay_safe",
                "snapshot_fields_required": [],
            }
        },
        "stop_reason": "token_budget_exhausted",
    }
    assert executions["count"] == 0


def test_orchestrator_returns_recovery_point_when_max_rounds_exhausted():
    registry = ToolRegistry()

    @registry.register()
    def get_articles() -> str:
        return "[]"

    orchestrator = Orchestrator(
        llm_client=FakeLlm([
            _response_with_tool_call("get_articles", "{}"),
        ]),
        tool_registry=registry,
        skill={"body": "测试 skill"},
        profile_text="profile",
        run_id="run-max-rounds",
        max_rounds=1,
    )

    result = orchestrator.run("do it")

    assert "最大工具调用轮数" in result["final_text"]
    assert result["status"] == "incomplete"
    assert result["stop_reason"] == "max_rounds_exhausted"
    assert result["recovery_point"] == {
        "run_id": "run-max-rounds",
        "current_phase": "default",
        "next_round": 2,
        "tool_call_count": 1,
        "phase_success_counts": {},
        "stop_reason": "max_rounds_exhausted",
    }
    assert result["continuation_entrypoint"] == {
        "run_id": "run-max-rounds",
        "current_phase": "default",
        "resume_from_message_index": 4,
        "pending_tool_call_ids": [],
        "pending_tool_contracts": {},
        "stop_reason": "max_rounds_exhausted",
    }


def test_orchestrator_returns_tool_state_snapshot_for_snapshot_required_tools():
    registry = ToolRegistry()

    @registry.register(kind="write")
    def publish_briefing(payload: str) -> str:
        return f"published:{payload}"

    orchestrator = Orchestrator(
        llm_client=FakeLlm([
            _response_with_tool_call("publish_briefing", '{"payload": "hello"}'),
        ]),
        tool_registry=registry,
        skill={"body": "测试 skill"},
        profile_text="profile",
        run_id="run-snapshot",
        max_rounds=1,
    )

    result = orchestrator.run("do it")

    assert result["status"] == "incomplete"
    assert result["tool_calls"][0]["tool_call_id"] == "tool-1"
    assert result["tool_state_snapshot"] == {
        "version": 1,
        "tool_calls": {
            "tool-1": {
                "tool_name": "publish_briefing",
                "kind": "write",
                "continuation_mode": "snapshot_required",
                "snapshot_fields_required": ["args", "result", "round", "phase"],
                "args": {"payload": "hello"},
                "result": "published:hello",
                "error": None,
                "round": 1,
                "phase": "default",
            }
        },
    }


def test_orchestrator_continuation_contracts_include_snapshot_field_requirements():
    registry = ToolRegistry()

    @registry.register(kind="write")
    def publish_briefing(payload: str) -> str:
        return f"published:{payload}"

    response = _response_with_tool_call("publish_briefing", '{"payload": "hello"}')
    response.usage = SimpleNamespace(prompt_tokens=3, completion_tokens=3)
    orchestrator = Orchestrator(
        llm_client=FakeLlm([response]),
        tool_registry=registry,
        skill={"body": "测试 skill"},
        profile_text="profile",
        run_id="run-contract-fields",
        max_rounds=10,
        token_budget=5,
    )

    result = orchestrator.run("do it")

    assert result["continuation_entrypoint"]["pending_tool_contracts"] == {
        "tool-1": {
            "tool_name": "publish_briefing",
            "kind": "write",
            "continuation_mode": "snapshot_required",
            "snapshot_fields_required": ["args", "result", "round", "phase"],
        }
    }


def test_orchestrator_only_exposes_tools_required_by_skill():
    registry = ToolRegistry()

    @registry.register()
    def allowed_tool() -> str:
        return "ok"

    @registry.register()
    def hidden_tool() -> str:
        return "hidden"

    captured = {}

    class InspectingLlm:
        def complete(self, messages, tools):
            captured["tools"] = [tool["function"]["name"] for tool in tools]
            return _final_response("done")

    orchestrator = Orchestrator(
        llm_client=InspectingLlm(),
        tool_registry=registry,
        skill={"body": "测试 skill", "tools_required": ["allowed_tool"]},
        profile_text="profile",
        run_id="run-filtered-tools",
        max_rounds=1,
    )

    result = orchestrator.run("do it")

    assert result["final_text"] == "done"
    assert captured["tools"] == ["allowed_tool"]


def test_orchestrator_rejects_tool_calls_outside_skill_allowlist():
    registry = ToolRegistry()
    executions = {"allowed": 0, "hidden": 0}

    @registry.register()
    def allowed_tool() -> str:
        executions["allowed"] += 1
        return "ok"

    @registry.register()
    def hidden_tool() -> str:
        executions["hidden"] += 1
        return "hidden"

    orchestrator = Orchestrator(
        llm_client=FakeLlm([
            _response_with_tool_call("hidden_tool", "{}"),
            _final_response(),
        ]),
        tool_registry=registry,
        skill={"body": "测试 skill", "tools_required": ["allowed_tool"]},
        profile_text="profile",
        run_id="run-disallowed-tool",
        max_rounds=2,
    )

    result = orchestrator.run("do it")

    assert result["final_text"] == "done"
    assert executions["allowed"] == 0
    assert executions["hidden"] == 0
    assert result["tool_calls"][0]["error"] == "工具未在当前 skill 的 allowlist 中声明"


def test_orchestrator_advances_between_tool_phases():
    registry = ToolRegistry()

    @registry.register()
    def web_search(query: str) -> str:
        return f"public:{query}"

    @registry.register()
    def kb_search(query: str) -> str:
        return f"private:{query}"

    captured = {"tools_by_call": []}

    class InspectingLlm:
        def __init__(self):
            self.responses = [
                _response_with_tool_call("web_search", json.dumps({"query": "mcp"})),
                _final_response("public findings ready"),
                _response_with_tool_call("kb_search", json.dumps({"query": "mcp"})),
                _final_response("done"),
            ]

        def complete(self, messages, tools):
            captured["tools_by_call"].append([tool["function"]["name"] for tool in tools])
            return self.responses.pop(0)

    orchestrator = Orchestrator(
        llm_client=InspectingLlm(),
        tool_registry=registry,
        skill={
            "body": "测试 skill",
            "tools_required": ["web_search", "kb_search"],
            "tool_phases": [
                {"name": "public_research", "tools": ["web_search"]},
                {"name": "private_synthesis", "tools": ["kb_search"]},
            ],
        },
        profile_text="profile",
        run_id="run-tool-phases",
        max_rounds=4,
    )

    result = orchestrator.run("research it")

    assert result["final_text"] == "done"
    assert captured["tools_by_call"] == [
        ["web_search"],
        ["web_search"],
        ["kb_search"],
        ["kb_search"],
    ]
    assert result["tool_calls"][0]["phase"] == "public_research"
    assert result["tool_calls"][1] == {
        "type": "phase_transition",
        "from_phase": "public_research",
        "to_phase": "private_synthesis",
        "note": "public findings ready",
    }
    assert result["tool_calls"][2]["phase"] == "private_synthesis"


def test_orchestrator_rejects_tool_calls_outside_current_phase_allowlist():
    registry = ToolRegistry()
    executions = {"public": 0, "private": 0}

    @registry.register()
    def web_search(query: str = "") -> str:
        executions["public"] += 1
        return query

    @registry.register()
    def kb_search(query: str = "") -> str:
        executions["private"] += 1
        return query

    orchestrator = Orchestrator(
        llm_client=FakeLlm([
            _response_with_tool_call("kb_search", json.dumps({"query": "mcp"})),
            _final_response(),
        ]),
        tool_registry=registry,
        skill={
            "body": "测试 skill",
            "tools_required": ["web_search", "kb_search"],
            "tool_phases": [
                {"name": "public_research", "tools": ["web_search"]},
                {"name": "private_synthesis", "tools": ["kb_search"]},
            ],
        },
        profile_text="profile",
        run_id="run-out-of-phase-tool",
        max_rounds=2,
    )

    result = orchestrator.run("research it")

    assert result["final_text"] == "done"
    assert executions == {"public": 0, "private": 0}
    assert result["tool_calls"][0]["phase"] == "public_research"
    assert result["tool_calls"][0]["error"] == "工具未在当前阶段 public_research 的 allowlist 中声明"
