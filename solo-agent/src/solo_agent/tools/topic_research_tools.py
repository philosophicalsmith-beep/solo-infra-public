"""Agent-facing topic research runtime."""

from __future__ import annotations

import json

from services.app.topic_research import (
    build_topic_research_closeout_bundle,
    execute_monthly_topic_landscape,
    execute_topic_research,
    get_topic_research_run_detail,
    list_topic_research_findings,
    list_topic_research_kb_candidates,
    list_topic_research_runs,
    list_topic_watchlist,
    preview_monthly_topic_landscape,
    preview_topic_research,
    publish_topic_research_report,
    upsert_topic_watchlist,
)
from solo_agent.tools.registry import ToolRegistry


def build_registry(runtime) -> ToolRegistry:
    registry = ToolRegistry()

    @registry.register(description="查看 topic research watchlist registry", kind="read")
    def get_topic_watchlist_registry(watchlist_set: str = "default", enabled_only: bool = True, limit: int = 20) -> str:
        return json.dumps(
            {
                "status": "ok",
                "watchlist_set": watchlist_set,
                "items": list_topic_watchlist(
                    runtime.fact_db_path,
                    watchlist_set=watchlist_set,
                    enabled_only=enabled_only,
                    limit=limit,
                ),
            },
            ensure_ascii=False,
        )

    @registry.register(name="upsert_topic_watchlist", description="新增或更新 topic research watchlist 条目", kind="write")
    def upsert_topic_watchlist_tool(
        topic: str,
        watchlist_set: str = "default",
        locales: list[str] | None = None,
        notes: str = "",
        enabled: bool = True,
    ) -> str:
        item = upsert_topic_watchlist(
            runtime.fact_db_path,
            watchlist_set=watchlist_set,
            topic=topic,
            locales=locales,
            notes=notes,
            enabled=enabled,
        )
        return json.dumps(
            {
                "status": "ok",
                "watchlist_set": watchlist_set,
                "item": item,
            },
            ensure_ascii=False,
        )

    @registry.register(name="preview_topic_research", description="预演一次 topic research，不写入 fact store", kind="read")
    def preview_topic_research_tool(
        topic: str,
        locale: str = "dual",
        window_days: int = 30,
        depth: str = "standard",
        delivery_mode: str = "kb_only",
    ) -> str:
        return json.dumps(
            preview_topic_research(
                runtime_config=runtime.config,
                topic=topic,
                locale=locale,
                window_days=window_days,
                depth=depth,
                delivery_mode=delivery_mode,
            ),
            ensure_ascii=False,
        )

    @registry.register(name="execute_topic_research", description="执行一次 topic research 并落库", kind="write")
    def execute_topic_research_tool(
        topic: str,
        locale: str = "dual",
        window_days: int = 30,
        depth: str = "standard",
        delivery_mode: str = "kb_only",
    ) -> str:
        return json.dumps(
            execute_topic_research(
                runtime_config=runtime.config,
                topic=topic,
                locale=locale,
                window_days=window_days,
                depth=depth,
                delivery_mode=delivery_mode,
            ),
            ensure_ascii=False,
        )

    @registry.register(description="查看最近 topic research runs", kind="read")
    def get_topic_research_history(limit: int = 10, run_type: str = "", locale: str = "") -> str:
        items = list_topic_research_runs(
            runtime.fact_db_path,
            limit=limit,
            run_type=run_type,
            locale=locale,
        )
        return json.dumps(
            {
                "status": "ok",
                "count": len(items),
                "items": items,
            },
            ensure_ascii=False,
        )

    @registry.register(name="get_topic_research_closeout_bundle", description="查看 Wave 3 Second Brain closeout 聚合面", kind="read")
    def get_topic_research_closeout_bundle(
        run_id: str = "",
        watchlist_set: str = "default",
        min_task_score: int = 80,
        preview_limit: int = 5,
        history_limit: int = 5,
    ) -> str:
        return json.dumps(
            build_topic_research_closeout_bundle(
                runtime.fact_db_path,
                run_id=run_id,
                watchlist_set=watchlist_set,
                min_task_score=min_task_score,
                preview_limit=preview_limit,
                history_limit=history_limit,
            ),
            ensure_ascii=False,
        )

    @registry.register(name="get_topic_research_run_detail", description="查看单次 topic research run 的详情", kind="read")
    def get_topic_research_run_detail_tool(run_id: str) -> str:
        detail = get_topic_research_run_detail(runtime.fact_db_path, run_id)
        if not detail:
            return json.dumps({"status": "not_found", "run_id": run_id}, ensure_ascii=False)
        detail["findings"] = list_topic_research_findings(runtime.fact_db_path, run_id=run_id, limit=100)
        detail["kb_candidates"] = list_topic_research_kb_candidates(runtime.fact_db_path, run_id=run_id, limit=100)
        return json.dumps(detail, ensure_ascii=False)

    @registry.register(description="查询 topic research findings", kind="read")
    def get_topic_research_findings(
        run_id: str = "",
        topic: str = "",
        locale: str = "",
        limit: int = 20,
    ) -> str:
        findings = list_topic_research_findings(
            runtime.fact_db_path,
            run_id=run_id,
            topic=topic,
            locale=locale,
            limit=limit,
        )
        return json.dumps(
            {
                "status": "ok",
                "count": len(findings),
                "items": findings,
            },
            ensure_ascii=False,
        )

    @registry.register(name="preview_monthly_topic_landscape", description="预演一次 monthly topic landscape，不写入 fact store", kind="read")
    def preview_monthly_topic_landscape_tool(
        watchlist_set: str = "default",
        locale: str = "dual",
        window_days: int = 30,
        depth: str = "standard",
    ) -> str:
        return json.dumps(
            preview_monthly_topic_landscape(
                runtime_config=runtime.config,
                watchlist_set=watchlist_set,
                locale=locale,
                window_days=window_days,
                depth=depth,
            ),
            ensure_ascii=False,
        )

    @registry.register(name="execute_monthly_topic_landscape", description="执行 watchlist 月度 topic landscape 并落库", kind="write")
    def execute_monthly_topic_landscape_tool(
        watchlist_set: str = "default",
        locale: str = "dual",
        window_days: int = 30,
        depth: str = "standard",
    ) -> str:
        return json.dumps(
            execute_monthly_topic_landscape(
                runtime_config=runtime.config,
                watchlist_set=watchlist_set,
                locale=locale,
                window_days=window_days,
                depth=depth,
            ),
            ensure_ascii=False,
        )

    @registry.register(description="查看 topic research KB candidates", kind="read")
    def get_topic_research_kb_candidates(run_id: str = "", status: str = "", limit: int = 20) -> str:
        items = list_topic_research_kb_candidates(
            runtime.fact_db_path,
            run_id=run_id,
            status=status,
            limit=limit,
        )
        return json.dumps(
            {
                "status": "ok",
                "count": len(items),
                "items": items,
            },
            ensure_ascii=False,
        )

    @registry.register(name="publish_topic_research_report", description="把已落库的 topic research report 发送到 Telegram", kind="write")
    def publish_topic_research_report_tool(run_id: str) -> str:
        detail = get_topic_research_run_detail(runtime.fact_db_path, run_id)
        if not detail:
            return json.dumps({"status": "not_found", "run_id": run_id}, ensure_ascii=False)
        detail["findings"] = list_topic_research_findings(runtime.fact_db_path, run_id=run_id, limit=100)
        result = publish_topic_research_report(
            bot_token=str(runtime.config["telegram"].get("bot_token", "") or ""),
            chat_id=str(runtime.config["telegram"].get("chat_id", "") or ""),
            run_detail=detail,
        )
        return json.dumps(result, ensure_ascii=False)

    return registry
