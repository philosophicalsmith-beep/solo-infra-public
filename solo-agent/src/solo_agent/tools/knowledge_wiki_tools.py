"""Agent-facing knowledge wiki runtime."""

from __future__ import annotations

import json

from services.app.knowledge_wiki_compile import execute, lint_workspace, preview_sources
from solo_agent.tools.registry import ToolRegistry


def build_registry(runtime) -> ToolRegistry:
    registry = ToolRegistry()

    def _parse_source_types(raw_value: str) -> list[str] | None:
        normalized = [item.strip() for item in str(raw_value or "").split(",") if item.strip()]
        return normalized or None

    @registry.register(description="预览本次 knowledge wiki 编译将读取哪些来源材料", kind="read")
    def preview_knowledge_wiki_sources(window_days: int = 7, limit: int = 12, source_types: str = "") -> str:
        return json.dumps(
            preview_sources(
                runtime.config,
                human_notes_path=runtime.config.get("state", {}).get("human_notes", "~/.solo-infra/human/notes"),
                window_days=window_days,
                limit=limit,
                source_types=_parse_source_types(source_types),
            ),
            ensure_ascii=False,
        )

    @registry.register(description="执行一次 knowledge wiki 编译，把来源材料整理成主题页与 INDEX", kind="write")
    def execute_knowledge_wiki_compile(
        window_days: int = 7,
        limit: int = 12,
        topic_limit: int = 6,
        source_types: str = "",
    ) -> str:
        return json.dumps(
            execute(
                runtime.config,
                human_notes_path=runtime.config.get("state", {}).get("human_notes", "~/.solo-infra/human/notes"),
                window_days=window_days,
                limit=limit,
                topic_limit=topic_limit,
                source_types=_parse_source_types(source_types),
                dry_run=runtime.dry_run,
            ),
            ensure_ascii=False,
        )

    @registry.register(description="检查 knowledge wiki 页面结构、孤儿页与坏链接", kind="read")
    def lint_knowledge_wiki() -> str:
        return json.dumps(
            lint_workspace(
                human_notes_path=runtime.config.get("state", {}).get("human_notes", "~/.solo-infra/human/notes"),
                runtime_config=runtime.config,
            ),
            ensure_ascii=False,
        )

    return registry
