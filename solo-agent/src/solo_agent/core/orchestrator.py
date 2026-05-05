"""Tool-calling orchestrator for the Phase 1 briefing flow.

This module remains in the legacy runtime freeze zone.
It may coordinate tool loops, but skill-specific business policy should not grow here.
"""

import json

from solo_agent.core.spine_quota import resolve_runtime_quota


class Orchestrator:
    """Run a bounded tool-calling loop with basic dead-loop protection."""

    # [KEEP-FROZEN] 初始化壳：只消费已经规范化好的 normalized skill contract。
    def __init__(
        self,
        llm_client,
        tool_registry,
        skill: dict,
        profile_text: str,
        run_id: str,
        max_rounds: int | None = None,
        token_budget: int | None = None,
        runtime_config: dict | None = None,
    ) -> None:
        orchestrator_quota = resolve_runtime_quota(
            "orchestrator",
            runtime_config=runtime_config,
            aliases=("daily_briefing_dry_run", "cli_shadow_serial") if runtime_config is not None else (),
            required_keys=("max_cumulative_tokens", "max_tool_calls"),
        )
        self.llm_client = llm_client
        self.tool_registry = tool_registry
        self.skill = skill
        self.profile_text = profile_text
        self.run_id = run_id
        resolved_max_rounds = max_rounds
        if resolved_max_rounds is None:
            resolved_max_rounds = orchestrator_quota.get("max_tool_calls")
        if resolved_max_rounds in (None, ""):
            resolved_max_rounds = 10
        self.max_rounds = max(1, int(resolved_max_rounds))

        resolved_token_budget = token_budget
        if resolved_token_budget is None:
            resolved_token_budget = orchestrator_quota.get("max_cumulative_tokens")
        self.token_budget = None if resolved_token_budget in (None, "") else int(resolved_token_budget)

        resolved_max_tool_calls = orchestrator_quota.get("max_tool_calls")
        if resolved_max_tool_calls in (None, ""):
            resolved_max_tool_calls = 1
        self.max_tool_calls = max(1, int(resolved_max_tool_calls))
        self.tool_phases = [
            {
                "name": str(phase["name"]),
                "tools": list(phase["tools"]),
            }
            for phase in list(skill.get("tool_phases") or [])
        ]
        self.current_phase_index = 0
        self.phase_success_counts = {
            phase["name"]: 0
            for phase in self.tool_phases
        }
        self.allowed_tools = list(skill.get("tools_required") or [])
        if not self.allowed_tools and self.tool_phases:
            self.allowed_tools = [
                tool_name
                for phase in self.tool_phases
                for tool_name in phase["tools"]
            ]
        if self.allowed_tools:
            missing_tools = [name for name in self.allowed_tools if not self.tool_registry.has_tool(name)]
            if missing_tools:
                missing_list = ", ".join(missing_tools)
                raise ValueError(f"skill 声明了未注册工具：{missing_list}")

    # [KEEP-FROZEN] Brain 框架入口：只负责把用户输入接入统一 tool loop。
    def run(self, user_input: str) -> dict:
        """Run the agent loop and return the final text plus trace data."""
        messages = [
            {"role": "system", "content": self._build_system_prompt()},
            {"role": "user", "content": user_input},
        ]
        return self._run_loop(messages)

    # [KEEP-FROZEN] Brain 框架入口：只负责 continuation transcript 前缀恢复与统一 loop 续跑。
    def resume(
        self,
        *,
        transcript: list[dict],
        recovery_point: dict | None = None,
        continuation_entrypoint: dict | None = None,
    ) -> dict:
        """Resume one incomplete run from a persisted transcript prefix."""
        recovery_point = dict(recovery_point or {})
        continuation_entrypoint = dict(continuation_entrypoint or {})
        self._restore_recovery_state(recovery_point, continuation_entrypoint)
        messages = self._build_resume_messages(transcript, continuation_entrypoint)
        pending_tool_calls = self._pending_tool_calls_for_resume(messages, continuation_entrypoint)
        return self._run_loop(messages, pending_tool_calls=pending_tool_calls)

    # [KEEP-FROZEN] Brain 主循环：负责 llm -> tool -> transcript 的统一迭代框架。
    # V4.5-DONE: consuming spine.quota_registry via dry-run aliases for token budget defaults and max tool call limits.
    def _run_loop(self, messages: list[dict], *, pending_tool_calls: list[dict] | None = None) -> dict:
        tool_calls_log: list[dict] = []
        token_input = 0
        token_output = 0
        repeated_error_count = 0
        last_error_signature: tuple[str, str] | None = None

        if pending_tool_calls:
            repeated_error_count, last_error_signature, early_result = self._execute_tool_calls(
                tool_calls=pending_tool_calls,
                messages=messages,
                tool_calls_log=tool_calls_log,
                round_number=1,
                repeated_error_count=repeated_error_count,
                last_error_signature=last_error_signature,
                token_input=token_input,
                token_output=token_output,
            )
            if early_result is not None:
                return early_result

        for round_index in range(self.max_rounds):
            if self._budget_exhausted(token_input, token_output):
                return self._build_result(
                    final_text="达到 token 预算，已终止本次执行。",
                    tool_calls=tool_calls_log,
                    transcript=messages,
                    token_input=token_input,
                    token_output=token_output,
                    status="incomplete",
                    stop_reason="token_budget_exhausted",
                    round_count=round_index,
                    next_round=round_index + 1,
                )

            response = self.llm_client.complete(
                messages=messages,
                tools=self.tool_registry.list_for_llm(allowed_tools=self._current_allowed_tools() or None),
            )
            if getattr(response, "usage", None):
                token_input += getattr(response.usage, "prompt_tokens", 0) or 0
                token_output += getattr(response.usage, "completion_tokens", 0) or 0

            message = response.choices[0].message
            if not getattr(message, "tool_calls", None):
                if self._advance_to_next_phase(message.content or "", messages, tool_calls_log):
                    continue
                messages.append({"role": "assistant", "content": message.content or ""})
                return self._build_result(
                    final_text=message.content or "",
                    tool_calls=tool_calls_log,
                    transcript=messages,
                    token_input=token_input,
                    token_output=token_output,
                    status="completed",
                    stop_reason="completed",
                    round_count=round_index + 1,
                )

            messages.append(self._build_assistant_tool_payload(message.tool_calls, message.content or ""))

            if self._budget_exhausted(token_input, token_output):
                return self._build_result(
                    final_text="达到 token 预算，已终止本次执行。",
                    tool_calls=tool_calls_log,
                    transcript=messages,
                    token_input=token_input,
                    token_output=token_output,
                    status="incomplete",
                    stop_reason="token_budget_exhausted",
                    round_count=round_index,
                    next_round=round_index + 1,
                )

            repeated_error_count, last_error_signature, early_result = self._execute_tool_calls(
                tool_calls=message.tool_calls,
                messages=messages,
                tool_calls_log=tool_calls_log,
                round_number=round_index + 1,
                repeated_error_count=repeated_error_count,
                last_error_signature=last_error_signature,
                token_input=token_input,
                token_output=token_output,
            )
            if early_result is not None:
                return early_result

        return self._build_result(
            final_text="达到最大工具调用轮数，已终止。",
            tool_calls=tool_calls_log,
            transcript=messages,
            token_input=token_input,
            token_output=token_output,
            status="incomplete",
            stop_reason="max_rounds_exhausted",
            round_count=self.max_rounds,
            next_round=self.max_rounds + 1,
        )

    # [KEEP-FROZEN] Brain 工具执行壳：负责统一 tool call 记录、死循环保护与 transcript 回填。
    # V4.5-DONE: consuming spine.quota_registry for per-round max tool call limits.
    # [KEEP-FROZEN] 这里只执行 normalized skill contract 的 allowlist，不再拥有 declaration 规范化逻辑。
    def _execute_tool_calls(
        self,
        *,
        tool_calls,
        messages: list[dict],
        tool_calls_log: list[dict],
        round_number: int,
        repeated_error_count: int,
        last_error_signature: tuple[str, str] | None,
        token_input: int,
        token_output: int,
    ) -> tuple[int, tuple[str, str] | None, dict | None]:
        write_tool_calls = 0
        for tool_call in tool_calls:
            tool_call_id = self._extract_tool_call_id(tool_call)
            tool_name = self._extract_tool_call_name(tool_call)
            current_phase = self._current_phase_name()
            error_text = None
            arguments = {}

            try:
                arguments = json.loads(self._extract_tool_call_arguments(tool_call) or "{}")
            except json.JSONDecodeError as exc:
                error_text = f"工具参数 JSON 无法解析: {exc.msg}"
                result = json.dumps({"ok": False, "error": error_text}, ensure_ascii=False)
            else:
                if self.allowed_tools and tool_name not in self.allowed_tools:
                    error_text = "工具未在当前 skill 的 allowlist 中声明"
                    result = json.dumps({"ok": False, "error": error_text}, ensure_ascii=False)
                elif self.tool_phases and tool_name not in self._current_allowed_tools():
                    error_text = f"工具未在当前阶段 {current_phase} 的 allowlist 中声明"
                    result = json.dumps({"ok": False, "error": error_text}, ensure_ascii=False)
                elif self.tool_registry.is_write_tool(tool_name):
                    if write_tool_calls >= self.max_tool_calls:
                        error_text = f"每轮最多只能调用 {self.max_tool_calls} 次 Write Tool"
                        result = json.dumps({"ok": False, "error": error_text}, ensure_ascii=False)
                    else:
                        write_tool_calls += 1
                        try:
                            result = self.tool_registry.call(tool_name, **arguments)
                        except Exception as exc:
                            error_text = str(exc)
                            result = json.dumps({"ok": False, "error": error_text}, ensure_ascii=False)
                else:
                    try:
                        result = self.tool_registry.call(tool_name, **arguments)
                    except Exception as exc:
                        error_text = str(exc)
                        result = json.dumps({"ok": False, "error": error_text}, ensure_ascii=False)

            tool_calls_log.append(
                {
                    "tool_call_id": tool_call_id,
                    "round": round_number,
                    "phase": current_phase,
                    "tool": tool_name,
                    "args": arguments,
                    "result": result,
                    "error": error_text,
                }
            )
            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": tool_call_id,
                    "content": result,
                }
            )

            if error_text:
                signature = (tool_name, error_text)
                if signature == last_error_signature:
                    repeated_error_count += 1
                else:
                    repeated_error_count = 1
                last_error_signature = signature

                if repeated_error_count >= 2:
                    messages.append(
                        {
                            "role": "system",
                            "content": "你已陷入重试死循环，请停止调用该工具并基于现有信息给出结论。",
                        }
                    )
                if repeated_error_count >= 3:
                    return repeated_error_count, last_error_signature, self._build_result(
                        final_text="工具调用连续失败，已提前终止循环。",
                        tool_calls=tool_calls_log,
                        transcript=messages,
                        token_input=token_input,
                        token_output=token_output,
                        status="failed",
                        stop_reason="repeated_tool_error",
                        round_count=round_number,
                    )
            else:
                repeated_error_count = 0
                last_error_signature = None
                if self.tool_phases:
                    self.phase_success_counts[current_phase] = self.phase_success_counts.get(current_phase, 0) + 1

        return repeated_error_count, last_error_signature, None

    # [KEEP-FROZEN] 纯 prompt façade：拼装统一 system prompt 文本，不承载业务裁决。
    def _build_system_prompt(self) -> str:
        return "".join(self._build_system_prompt_sections())

    # [KEEP-FROZEN] 纯 prompt façade：组织 system prompt 分段结构。
    def _build_system_prompt_sections(self) -> list[str]:
        sections = [
            "你是 solo-agent 的执行智能体。\n",
            "请严格遵循给定 skill 中的所有规则，优先使用工具，不要编造工具结果。\n\n",
            f"当前 run_id: {self.run_id}\n",
            f"可用工具: {self._build_tool_listing()}\n\n",
        ]
        phase_prompt = self._build_phase_prompt()
        if phase_prompt:
            sections.append(phase_prompt)
        sections.extend(
            [
                "用户画像（YAML）:\n",
                f"{self.profile_text}\n\n",
                "Skill:\n",
                f"{self.skill.get('body', '')}\n",
            ]
        )
        return sections

    # [KEEP-FROZEN] 纯 façade：把当前可见工具渲染成 prompt 文本。
    def _build_tool_listing(self) -> str:
        return ", ".join(
            tool["function"]["name"]
            for tool in self.tool_registry.list_for_llm(allowed_tools=self._current_allowed_tools() or None)
        )

    # [KEEP-FROZEN] Brain staged-workflow 提示壳：只把当前 phase 状态映射成 prompt 文本。
    def _build_phase_prompt(self) -> str:
        if not self.tool_phases:
            return ""
        phase_names = " -> ".join(phase["name"] for phase in self.tool_phases)
        return (
            f"当前采用 staged workflow: {phase_names}\n"
            f"当前阶段: {self._current_phase_name()}\n"
            "如果当前阶段已经完成，请先给出本阶段的简短总结，再进入下一阶段。\n\n"
        )

    # [KEEP-FROZEN] 预算判断已改为消费 Spine quota fallback 后的本地快照。
    # V4.5-DONE: consuming spine.quota_registry for token budget resolution.
    def _budget_exhausted(self, token_input: int, token_output: int) -> bool:
        if self.token_budget is None:
            return False
        return token_input + token_output >= self.token_budget

    # [KEEP-FROZEN] continuation façade：只裁切 transcript 前缀，不承载业务决策。
    def _build_resume_messages(self, transcript: list[dict], continuation_entrypoint: dict) -> list[dict]:
        if not isinstance(transcript, list) or not transcript:
            raise ValueError("resume transcript 缺失，无法 continuation")
        resume_from_message_index = continuation_entrypoint.get("resume_from_message_index")
        if isinstance(resume_from_message_index, int) and resume_from_message_index > 0:
            transcript = transcript[:resume_from_message_index]
        return [dict(message) for message in transcript]

    # [KEEP-FROZEN] continuation façade：从 recovery payload 恢复 phase 进度。
    def _restore_recovery_state(self, recovery_point: dict, continuation_entrypoint: dict) -> None:
        if not self.tool_phases:
            return

        restored_counts = dict(recovery_point.get("phase_success_counts") or {})
        for phase in self.tool_phases:
            phase_name = str(phase["name"])
            self.phase_success_counts[phase_name] = int(restored_counts.get(phase_name, 0) or 0)

        target_phase = str(
            continuation_entrypoint.get("current_phase")
            or recovery_point.get("current_phase")
            or self.tool_phases[0]["name"]
        )
        for index, phase in enumerate(self.tool_phases):
            if str(phase["name"]) == target_phase:
                self.current_phase_index = index
                break
        else:
            raise ValueError(f"未知 continuation phase: {target_phase}")

    # [KEEP-FROZEN] Brain façade：读取当前阶段允许的工具集合。
    def _current_allowed_tools(self) -> list[str]:
        if self.tool_phases:
            return list(self.tool_phases[self.current_phase_index]["tools"])
        return list(self.allowed_tools)

    # [KEEP-FROZEN] Brain façade：读取当前阶段名。
    def _current_phase_name(self) -> str:
        if not self.tool_phases:
            return "default"
        return str(self.tool_phases[self.current_phase_index]["name"])

    # [KEEP-FROZEN] Ledger payload façade：统一构造 run result / recovery / continuation payload。
    def _build_result(
        self,
        *,
        final_text: str,
        tool_calls: list[dict],
        transcript: list[dict],
        token_input: int,
        token_output: int,
        status: str,
        stop_reason: str,
        round_count: int,
        next_round: int | None = None,
    ) -> dict:
        recovery_point = {}
        continuation_entrypoint = {}
        tool_state_snapshot = self._build_tool_state_snapshot(tool_calls)
        if status == "incomplete":
            recovery_point = {
                "run_id": self.run_id,
                "current_phase": self._current_phase_name(),
                "next_round": next_round if next_round is not None else round_count + 1,
                "tool_call_count": len(tool_calls),
                "phase_success_counts": dict(self.phase_success_counts) if self.tool_phases else {},
                "stop_reason": stop_reason,
            }
            continuation_entrypoint = {
                "run_id": self.run_id,
                "current_phase": self._current_phase_name(),
                "resume_from_message_index": len(transcript),
                "pending_tool_call_ids": self._pending_tool_call_ids(transcript),
                "pending_tool_contracts": self._pending_tool_contracts(transcript),
                "stop_reason": stop_reason,
            }
        return {
            "final_text": final_text,
            "tool_calls": tool_calls,
            "transcript": [dict(message) for message in transcript],
            "token_input": token_input,
            "token_output": token_output,
            "status": status,
            "stop_reason": stop_reason,
            "recovery_point": recovery_point,
            "continuation_entrypoint": continuation_entrypoint,
            "tool_state_snapshot": tool_state_snapshot,
            "round_count": round_count,
            "current_phase": self._current_phase_name(),
        }

    # [KEEP-FROZEN] continuation façade：从 transcript 推导未完成 tool_call_id 列表。
    def _pending_tool_call_ids(self, transcript: list[dict]) -> list[str]:
        fulfilled_ids = {
            str(message.get("tool_call_id", "") or "")
            for message in transcript
            if message.get("role") == "tool"
        }
        pending_ids: list[str] = []
        for message in transcript:
            if message.get("role") != "assistant":
                continue
            for tool_call in list(message.get("tool_calls") or []):
                tool_call_id = str(tool_call.get("id", "") or "")
                if tool_call_id and tool_call_id not in fulfilled_ids and tool_call_id not in pending_ids:
                    pending_ids.append(tool_call_id)
        return pending_ids

    # [KEEP-FROZEN] continuation façade：从 transcript 读取 pending tool contract 快照。
    def _pending_tool_contracts(self, transcript: list[dict]) -> dict[str, dict]:
        pending_ids = set(self._pending_tool_call_ids(transcript))
        if not pending_ids:
            return {}
        contracts: dict[str, dict] = {}
        for message in transcript:
            if message.get("role") != "assistant":
                continue
            for tool_call in list(message.get("tool_calls") or []):
                tool_call_id = str(tool_call.get("id", "") or "")
                if not tool_call_id or tool_call_id not in pending_ids:
                    continue
                tool_name = str(((tool_call.get("function") or {}).get("name", "") or "")).strip()
                if not tool_name:
                    continue
                contracts[tool_call_id] = self.tool_registry.get_continuation_contract(tool_name)
        return contracts

    # [KEEP-FROZEN] Spine-ready ledger façade：把 snapshot_required 工具执行结果序列化成 continuation snapshot。
    def _build_tool_state_snapshot(self, tool_calls: list[dict]) -> dict:
        snapshot_entries: dict[str, dict] = {}
        for tool_call in tool_calls:
            tool_call_id = str(tool_call.get("tool_call_id", "") or "").strip()
            tool_name = str(tool_call.get("tool", "") or "").strip()
            if not tool_call_id or not tool_name or not self.tool_registry.has_tool(tool_name):
                continue
            contract = self.tool_registry.get_continuation_contract(tool_name)
            if contract.get("continuation_mode") != "snapshot_required":
                continue
            snapshot_entries[tool_call_id] = {
                **contract,
                "args": dict(tool_call.get("args") or {}),
                "result": tool_call.get("result"),
                "error": tool_call.get("error"),
                "round": tool_call.get("round"),
                "phase": tool_call.get("phase"),
            }
        if not snapshot_entries:
            return {}
        return {
            "version": 1,
            "tool_calls": snapshot_entries,
        }

    # [KEEP-FROZEN] Brain staged-workflow 框架：阶段推进本身属于通用 orchestration，而非业务语义。
    def _advance_to_next_phase(self, note: str, messages: list[dict], tool_calls_log: list[dict]) -> bool:
        if not self.tool_phases or self.current_phase_index >= len(self.tool_phases) - 1:
            return False
        current_phase = self.tool_phases[self.current_phase_index]
        if self.phase_success_counts.get(str(current_phase["name"]), 0) < 1:
            return False
        next_phase = self.tool_phases[self.current_phase_index + 1]
        if note:
            messages.append({"role": "assistant", "content": note})
        self.current_phase_index += 1
        tool_calls_log.append(
            {
                "type": "phase_transition",
                "from_phase": current_phase["name"],
                "to_phase": next_phase["name"],
                "note": note,
            }
        )
        next_tools = ", ".join(self._current_allowed_tools())
        messages.append(
            {
                "role": "system",
                "content": (
                    f"你已完成阶段 {current_phase['name']}。现在进入阶段 {next_phase['name']}。"
                    f"当前只允许使用这些工具：{next_tools}。请基于上一阶段摘要继续。"
                ),
            }
        )
        return True

    # [KEEP-FROZEN] continuation façade：从 transcript 中恢复待执行 tool call payload。
    def _pending_tool_calls_for_resume(self, messages: list[dict], continuation_entrypoint: dict) -> list[dict]:
        pending_tool_call_ids = [
            str(tool_call_id or "").strip()
            for tool_call_id in list(continuation_entrypoint.get("pending_tool_call_ids") or [])
            if str(tool_call_id or "").strip()
        ]
        if not pending_tool_call_ids:
            return []

        available_calls: dict[str, dict] = {}
        for message in messages:
            if message.get("role") != "assistant":
                continue
            for tool_call in list(message.get("tool_calls") or []):
                tool_call_id = self._extract_tool_call_id(tool_call)
                if tool_call_id:
                    available_calls[tool_call_id] = dict(tool_call)

        return [
            available_calls[tool_call_id]
            for tool_call_id in pending_tool_call_ids
            if tool_call_id in available_calls
        ]

    # [KEEP-FROZEN] transcript façade：把 LLM tool call 标准化成统一 assistant payload。
    def _build_assistant_tool_payload(self, tool_calls, content: str) -> dict:
        return {
            "role": "assistant",
            "content": content,
            "tool_calls": [
                {
                    "id": self._extract_tool_call_id(tool_call),
                    "type": "function",
                    "function": {
                        "name": self._extract_tool_call_name(tool_call),
                        "arguments": self._extract_tool_call_arguments(tool_call),
                    },
                }
                for tool_call in tool_calls
            ],
        }

    # [KEEP-FROZEN] 兼容提取 helper：只负责 tool call id 归一化。
    def _extract_tool_call_id(self, tool_call) -> str:
        if isinstance(tool_call, dict):
            return str(tool_call.get("id", "") or "")
        return str(getattr(tool_call, "id", "") or "")

    # [KEEP-FROZEN] 兼容提取 helper：只负责 tool call name 归一化。
    def _extract_tool_call_name(self, tool_call) -> str:
        if isinstance(tool_call, dict):
            function = dict(tool_call.get("function") or {})
            return str(function.get("name", "") or "")
        function = getattr(tool_call, "function", None)
        return str(getattr(function, "name", "") or "")

    # [KEEP-FROZEN] 兼容提取 helper：只负责 tool call arguments 归一化。
    def _extract_tool_call_arguments(self, tool_call) -> str:
        if isinstance(tool_call, dict):
            function = dict(tool_call.get("function") or {})
            return str(function.get("arguments", "{}") or "{}")
        function = getattr(tool_call, "function", None)
        return str(getattr(function, "arguments", "{}") or "{}")
