"""Registry builder for runtime-bound briefing tools."""

import json
from pathlib import Path

from solo_agent.tools.registry import ToolRegistry


def build_registry(runtime, *, handlers: dict[str, object]) -> ToolRegistry:
    """Build a ToolRegistry using injected runtime handlers."""
    registry = ToolRegistry()

    def _lookup_web_search(query: str, *, max_results: int = 5) -> dict:
        search_handler = handlers.get("search_web")
        if search_handler is None:
            from services.app.web_search import search_web as search_handler

        web_search_config = dict(getattr(runtime, "config", {}).get("web_search", {}) or {})
        return search_handler(
            query,
            api_key=str(web_search_config.get("api_key", "") or ""),
            provider=str(web_search_config.get("provider", "tavily") or "tavily"),
            base_url=str(web_search_config.get("base_url", "") or ""),
            max_results=max_results,
            search_depth=str(web_search_config.get("search_depth", "basic") or "basic"),
            timeout_seconds=float(web_search_config.get("timeout_seconds", 20.0) or 20.0),
            include_domains=list(web_search_config.get("include_domains", []) or []),
        )

    def _lookup_related_history(event_titles: list[str], *, lookback_days: int = 14) -> dict[str, list[dict]]:
        history_lookup = handlers.get("find_related_historical_events")
        if history_lookup is None:
            from services.app.event_history import find_related_historical_events as history_lookup

        return history_lookup(
            runtime.fact_db_path,
            event_titles,
            runtime.run_id,
            lookback_days=lookback_days,
        )

    def _lookup_private_knowledge_base(query: str, *, max_results: int = 5) -> dict:
        kb_search_handler = handlers.get("search_private_knowledge_base")
        if kb_search_handler is None:
            from services.app.knowledge_base_search import search_private_knowledge_base as kb_search_handler

        embedding_config = dict(getattr(runtime, "config", {}).get("embedding", {}) or {})
        knowledge_base_config = dict(getattr(runtime, "config", {}).get("knowledge_base", {}) or {})
        return kb_search_handler(
            query,
            db_path=str(knowledge_base_config.get("db_path", "~/.solo-infra/knowledge_base.db") or "~/.solo-infra/knowledge_base.db"),
            vector_store_path=str(
                knowledge_base_config.get("vector_store_path", "~/.solo-infra/knowledge/vectors")
                or "~/.solo-infra/knowledge/vectors"
            ),
            embedding_api_key=str(embedding_config.get("api_key", "") or ""),
            embedding_model=str(embedding_config.get("model", "Pro/BAAI/bge-m3") or "Pro/BAAI/bge-m3"),
            embedding_base_url=str(
                embedding_config.get("base_url", "https://api.siliconflow.cn/v1")
                or "https://api.siliconflow.cn/v1"
            ),
            top_k=max_results,
            filters=dict(knowledge_base_config.get("filters", {}) or {}) or None,
        )

    publish_description = "发布结构化简报到 Telegram 并回写已读"
    if runtime.dry_run:
        publish_description = "仅生成结构化简报预览，不发送 Telegram、不回写已读"
    articles_description = "获取待评估的简报文章列表"
    if runtime.precomputed_daily_plan and runtime.skill_name == "daily-briefing" and runtime.dry_run:
        articles_description = "获取当前 shadow batch 的事件代表项与精简事件摘要，通常无需再调用 get_event_clusters"
    event_cluster_detail_description = "按事件 ID 展开当前候选事件簇的成员明细"
    if runtime.precomputed_daily_plan and runtime.skill_name == "daily-briefing" and runtime.dry_run:
        event_cluster_detail_description = (
            "高成本工具：按事件 ID 展开当前候选事件簇的成员明细。"
            f"shadow serial 模式下尽量不要批量遍历，建议整批最多调用 {handlers['serial_shadow_event_detail_limit']} 次。"
        )
    article_detail_description = "按文章 ID 获取完整正文和字幕详情"
    if runtime.precomputed_daily_plan and runtime.skill_name == "daily-briefing" and runtime.dry_run:
        article_detail_description = (
            "高成本工具：按文章 ID 获取完整正文和字幕详情。"
            f"shadow serial 模式下建议整批最多调用 {handlers['serial_shadow_article_detail_limit']} 次。"
        )

    @registry.register(description=articles_description, kind="read")
    def get_articles(hours: int = 24, limit: int = 250) -> str:
        effective_hours = 2 if runtime.skill_name == "urgent-scan" and hours == 24 else hours
        if runtime.skill_name == "daily-briefing":
            return handlers["get_daily_shadow_articles"](
                runtime,
                hours=effective_hours,
                limit=limit,
                handlers=handlers["daily_shadow_handlers"],
            )
        return handlers["get_non_daily_articles"](
            runtime,
            hours=hours,
            limit=limit,
            handlers=handlers["non_daily_handlers"],
        )

    @registry.register(description="查看当前候选文章的影子事件簇，辅助按事件筛选", kind="read")
    def get_event_clusters() -> str:
        return handlers["get_event_clusters"](
            runtime,
            handlers={
                "serialize_event_cluster_summaries": handlers["serialize_event_cluster_summaries"],
            },
        )

    @registry.register(description=event_cluster_detail_description, kind="read")
    def get_event_cluster_detail(event_id: str) -> str:
        return handlers["get_event_cluster_detail"](
            runtime,
            event_id=event_id,
            handlers={
                "event_detail_limit": handlers["serial_shadow_event_detail_limit"],
                "serialize_event_cluster_detail": handlers["serialize_event_cluster_detail"],
            },
        )

    @registry.register(description=article_detail_description, kind="read")
    def get_article_detail(article_id: str) -> str:
        return handlers["get_article_detail"](
            runtime,
            article_id=article_id,
            handlers={
                "article_detail_limit": handlers["serial_shadow_article_detail_limit"],
                "serialize_article_detail": handlers["serialize_article_detail"],
            },
        )

    web_search_config = dict(getattr(runtime, "config", {}).get("web_search", {}) or {})

    @registry.register(description="执行公网搜索，补充当前事件的公开背景和多角度报道。每次 briefing 最多调用 3 次。", kind="read")
    def web_search(query: str, max_results: int = 5) -> str:
        import json as _json

        if not str(web_search_config.get("api_key", "") or "").strip():
            return _json.dumps(
                {
                    "status": "unavailable",
                    "reason": "web_search_not_configured",
                    "query": query,
                    "result_count": 0,
                    "results": [],
                },
                ensure_ascii=False,
            )

        return _json.dumps(
            _lookup_web_search(query, max_results=min(max_results, 3)),
            ensure_ascii=False,
        )

    kb_config = dict(getattr(runtime, "config", {}).get("knowledge_base", {}) or {})
    if kb_config.get("db_path", "") or kb_config.get("vector_store_path", ""):
        @registry.register(description="查询私有知识库，补充历史沉淀和内部上下文", kind="read")
        def search_private_knowledge_base(query: str, max_results: int = 5) -> str:
            import json as _json

            return _json.dumps(
                _lookup_private_knowledge_base(query, max_results=max_results),
                ensure_ascii=False,
            )

    @registry.register(name="get_command_center_bundle", description="查看 Wave 4 Command Center 前台聚合面", kind="read")
    def get_command_center_bundle(limit: int = 5, max_gap_hours: int = 28) -> str:
        from solo_agent.control_plane.command_center_bundle import build_command_center_bundle

        principal_id = str(getattr(runtime, "principal_id", "") or "").strip() or "hermes-bot"
        capability_profile = str(getattr(runtime, "capability_profile", "") or "").strip() or "hermes_operator"
        cockpit_name = str(getattr(runtime, "cockpit_name", "") or "").strip() or "hermes_operator"
        session_id = str(getattr(runtime, "session_id", "") or "").strip()

        return json.dumps(
            build_command_center_bundle(
                runtime_config=getattr(runtime, "config", {}),
                principal_id=principal_id,
                capability_profile=capability_profile,
                cockpit_name=cockpit_name,
                session_id=session_id,
                limit=limit,
                max_gap_hours=max_gap_hours,
            ),
            ensure_ascii=False,
        )

    @registry.register(name="get_survival_pack_status_bundle", description="查看 Wave 5A 生存包状态聚合面", kind="read")
    def get_survival_pack_status_bundle() -> str:
        from solo_agent.control_plane.survival_pack_bundle import build_survival_pack_bundle

        return json.dumps(
            build_survival_pack_bundle(
                repo_root=str(Path.cwd()),
                runtime_config=getattr(runtime, "config", {}) or {},
            ),
            ensure_ascii=False,
        )

    @registry.register(name="get_mail_triage_status_bundle", description="查看 Wave 5B 邮件分诊 preview 聚合面", kind="read")
    def get_mail_triage_status_bundle() -> str:
        from solo_agent.control_plane.mail_triage_bundle import build_mail_triage_bundle

        return json.dumps(
            build_mail_triage_bundle(
                runtime_config=getattr(runtime, "config", {}) or {},
            ),
            ensure_ascii=False,
        )

    @registry.register(name="get_calendar_time_status_bundle", description="查看 Wave 5C 日历 / free-busy / time-blocking 聚合面", kind="read")
    def get_calendar_time_status_bundle() -> str:
        from solo_agent.control_plane.calendar_time_bundle import build_calendar_time_bundle

        return json.dumps(
            build_calendar_time_bundle(
                runtime_config=getattr(runtime, "config", {}) or {},
            ),
            ensure_ascii=False,
        )

    @registry.register(name="get_lifelog_skill_status_bundle", description="查看 Wave 5D LifeLog skill / blocker 聚合面", kind="read")
    def get_lifelog_skill_status_bundle() -> str:
        from solo_agent.control_plane.lifelog_skill_bundle import build_lifelog_skill_bundle

        return json.dumps(
            build_lifelog_skill_bundle(
                runtime_config=getattr(runtime, "config", {}) or {},
            ),
            ensure_ascii=False,
        )

    @registry.register(description="折叠语义重复文章，返回合并后的候选列表", kind="read")
    def merge_similar_articles(article_ids: str) -> str:
        return handlers["merge_similar_articles"](
            runtime,
            article_ids=article_ids,
            handlers={
                "parse_article_ids": handlers["parse_article_ids"],
                "merge_articles": handlers["merge_articles"],
                "serialize_article_summaries": handlers["serialize_article_summaries"],
            },
        )

    @registry.register(description=publish_description, kind="write")
    def publish_briefing(scored_articles_json: str, run_id: str) -> str:
        import json as _json

        # 事件追踪：在渲染前注入历史事件回顾
        try:
            raw_articles = _json.loads(scored_articles_json)
            raw_titles = [
                a.get("event_title", a.get("title", a.get("summary", ""))) for a in raw_articles
            ]
            if raw_titles:
                historical_map = _lookup_related_history(raw_titles, lookback_days=14)
                for article in raw_articles:
                    title = article.get("event_title", article.get("title", article.get("summary", "")))
                    related = historical_map.get(title, [])
                    if related:
                        article["related_historical_events"] = related
            scored_articles_json = _json.dumps(raw_articles, ensure_ascii=False)
        except Exception:
            # 历史事件查找失败不阻断发布
            pass

        return handlers["publish_scored_articles"](
            runtime,
            scored_articles_json=scored_articles_json,
            requested_run_id=run_id,
            handlers={
                "has_published_run": handlers["has_published_run"],
                "parse_scored_articles": handlers["parse_scored_articles"],
                "render_briefing": handlers["render_briefing"],
                "get_auth_token": handlers["get_auth_token"],
                "publish_briefing_message": handlers["publish_briefing_message"],
                "record_publication": handlers["record_publication"],
                "mark_event_clusters_pushed": handlers["mark_event_clusters_pushed"],
                "mark_articles_alerted": handlers["mark_articles_alerted"],
                "mark_event_clusters_alerted": handlers["mark_event_clusters_alerted"],
                "apply_daily_publish_side_effects": handlers["apply_daily_publish_side_effects"],
                "find_related_historical_events": handlers["find_related_historical_events"],
            },
        )

    # --- 周报工具（weekly-digest skill 专用，靠 skill allowlist 隔离） ---

    @registry.register(description="获取过去 7 天的 InfoStream 运行统计数据", kind="read")
    def get_weekly_stats(days: int = 7) -> str:
        import json as _json

        stats = handlers["get_weekly_stats"](runtime.fact_db_path, days=days)
        return _json.dumps(stats, ensure_ascii=False)

    @registry.register(description="发送周报到 Telegram", kind="write")
    def publish_weekly_digest(digest_text: str) -> str:
        import json as _json

        if handlers["has_published_run"](runtime.fact_db_path, runtime.run_id):
            return _json.dumps(
                {"status": "skipped", "reason": "duplicate_run", "run_id": runtime.run_id},
                ensure_ascii=False,
            )
        if not digest_text or not digest_text.strip():
            return _json.dumps(
                {"status": "skipped", "reason": "empty_digest", "run_id": runtime.run_id},
                ensure_ascii=False,
            )
        if runtime.dry_run:
            return _json.dumps(
                {"status": "dry_run", "run_id": runtime.run_id, "preview": digest_text},
                ensure_ascii=False,
            )
        handlers["send_message"](
            runtime.config["telegram"]["bot_token"],
            runtime.config["telegram"]["chat_id"],
            digest_text,
        )
        handlers["record_publication"](
            runtime.fact_db_path,
            runtime.run_id,
            runtime.skill_name,
            [],
        )
        return _json.dumps(
            {"status": "published", "run_id": runtime.run_id},
            ensure_ascii=False,
        )

    @registry.register(description="查询过去一段时间内是否出现过相似历史事件", kind="read")
    def find_related_historical_events(event_title: str, lookback_days: int = 14) -> str:
        import json as _json

        normalized_title = str(event_title or "").strip()
        if not normalized_title:
            return _json.dumps([], ensure_ascii=False)
        historical_map = _lookup_related_history([normalized_title], lookback_days=lookback_days)
        return _json.dumps(historical_map.get(normalized_title, []), ensure_ascii=False)

    return registry
