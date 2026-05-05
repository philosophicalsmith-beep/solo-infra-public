"""Core topic research orchestration."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from services.app.topic_research.adapters import build_engine_requests, run_engine_requests
from services.app.topic_research.kb_ingest import (
    build_topic_research_kb_candidates,
    build_topic_research_report_artifact,
    stage_topic_research_kb_candidates,
    stage_topic_research_report_artifact,
)
from services.app.topic_research.normalizer import build_report_json, normalize_engine_reports
from services.app.topic_research.publish import publish_topic_research_report as _publish_topic_research_report
from services.app.topic_research.report_synthesizer import synthesize_topic_research_report
from services.app.topic_research.schemas import ResearchBundle
from services.app.topic_research.storage import persist_research_bundle


def preview_topic_research(
    *,
    runtime_config: dict,
    topic: str,
    locale: str = "dual",
    window_days: int = 30,
    depth: str = "standard",
    delivery_mode: str = "kb_only",
    search_overrides: dict[str, list[str]] | None = None,
    run_id: str | None = None,
    run_type: str = "manual_topic_research",
    parent_run_id: str = "",
    watchlist_set: str = "",
) -> dict:
    normalized_topic = str(topic or "").strip()
    if not normalized_topic:
        return _invalid_preview_topic_response()
    bundle = _build_research_bundle(
        runtime_config=runtime_config,
        topic=normalized_topic,
        locale=locale,
        window_days=window_days,
        depth=depth,
        delivery_mode=delivery_mode,
        search_overrides=search_overrides,
        run_id=run_id,
        run_type=run_type,
        parent_run_id=parent_run_id,
        watchlist_set=watchlist_set,
    )
    report_artifact = _build_report_artifact(bundle)
    report_artifact_preview = {
        **report_artifact,
        "status": "preview_only",
        "would_stage": True,
        "persistence": {"write_count": 0, "db_write_count": 0, "artifact_write_count": 0},
    }
    return {
        "status": bundle.status,
        "mode": "preview",
        "run": bundle.to_run_record(),
        "findings": list(bundle.findings),
        "kb_candidates": list(bundle.kb_candidates),
        "report_artifact": report_artifact_preview,
        "would_write": {
            "topic_research_history": True,
            "research_findings": len(bundle.findings or []),
            "research_kb_candidates": len(bundle.kb_candidates or []),
            "durable_retrieval_artifact": _artifact_metadata(report_artifact),
            "publish_report": False,
        },
        "persistence": {
            "write_count": 0,
            "db_write_count": 0,
            "artifact_write_count": 0,
            "publish_side_effect_count": 0,
        },
        "db_write_count": 0,
    }


def execute_topic_research(
    *,
    runtime_config: dict,
    topic: str,
    locale: str = "dual",
    window_days: int = 30,
    depth: str = "standard",
    delivery_mode: str = "kb_only",
    search_overrides: dict[str, list[str]] | None = None,
    run_id: str | None = None,
    run_type: str = "manual_topic_research",
    parent_run_id: str = "",
    watchlist_set: str = "",
    stage_kb: bool = True,
    publish_report: bool = False,
) -> dict:
    bundle = _build_research_bundle(
        runtime_config=runtime_config,
        topic=topic,
        locale=locale,
        window_days=window_days,
        depth=depth,
        delivery_mode=delivery_mode,
        search_overrides=search_overrides,
        run_id=run_id,
        run_type=run_type,
        parent_run_id=parent_run_id,
        watchlist_set=watchlist_set,
    )
    report_artifact = _build_report_artifact(bundle)
    if stage_kb and bundle.kb_candidates:
        staged = stage_topic_research_kb_candidates(
            run_id=bundle.run_id,
            candidates=bundle.kb_candidates,
            staging_dir=_resolve_topic_research_staging_dir(runtime_config),
        )
        bundle.kb_candidates = staged
    if stage_kb:
        report_artifact = stage_topic_research_report_artifact(
            artifact=report_artifact,
            staging_dir=_resolve_topic_research_staging_dir(runtime_config),
        )
    bundle.report_json["durable_retrieval_artifact"] = _artifact_metadata(report_artifact)
    run_record = persist_research_bundle(
        _require_fact_db(runtime_config),
        {
            **bundle.to_run_record(),
            "findings": bundle.findings,
            "kb_candidates": bundle.kb_candidates,
        },
    )
    publish_result = None
    if publish_report or _should_publish(delivery_mode):
        telegram_config = dict((runtime_config or {}).get("telegram", {}) or {})
        publish_result = _publish_topic_research_report(
            bot_token=str(telegram_config.get("bot_token", "") or ""),
            chat_id=str(telegram_config.get("chat_id", "") or ""),
            run_detail={
                **run_record,
                "findings": bundle.findings,
            },
        )
        bundle.published_message_count = int(publish_result.get("message_count", 0) or 0)
        run_record["published_message_count"] = bundle.published_message_count
        run_record = persist_research_bundle(
            _require_fact_db(runtime_config),
            {
                **bundle.to_run_record(),
                "findings": bundle.findings,
                "kb_candidates": bundle.kb_candidates,
            },
        )
    return {
        "status": bundle.status,
        "mode": "execute",
        "run": run_record,
        "findings": list(bundle.findings),
        "kb_candidates": list(bundle.kb_candidates),
        "report_artifact": report_artifact,
        **({"publish_result": publish_result} if publish_result else {}),
    }


def _invalid_preview_topic_response() -> dict:
    return {
        "status": "invalid_input",
        "reason": "topic_required",
        "mode": "preview",
        "findings": [],
        "kb_candidates": [],
        "would_write": {
            "topic_research_history": False,
            "research_findings": 0,
            "research_kb_candidates": 0,
            "durable_retrieval_artifact": None,
            "publish_report": False,
        },
        "persistence": {
            "write_count": 0,
            "db_write_count": 0,
            "artifact_write_count": 0,
            "publish_side_effect_count": 0,
        },
        "db_write_count": 0,
    }


def _build_research_bundle(
    *,
    runtime_config: dict,
    topic: str,
    locale: str,
    window_days: int,
    depth: str,
    delivery_mode: str,
    search_overrides: dict[str, list[str]] | None,
    run_id: str | None,
    run_type: str,
    parent_run_id: str,
    watchlist_set: str,
) -> ResearchBundle:
    normalized_topic = str(topic or "").strip()
    if not normalized_topic:
        raise ValueError("topic 不能为空")
    effective_run_id = str(run_id or _build_run_id(prefix=run_type)).strip()
    engine_reports = run_engine_requests(
        build_engine_requests(
            topic=normalized_topic,
            locale=locale,
            depth=depth,
            window_days=window_days,
            search_overrides=search_overrides,
        )
    )
    normalized = normalize_engine_reports(
        run_id=effective_run_id,
        topic=normalized_topic,
        engine_reports=engine_reports,
    )
    findings = list(normalized["findings"])
    summary = dict(normalized["summary"])
    status = "ok"
    if summary.get("error_count") and findings:
        status = "partial"
    elif summary.get("error_count") and not findings:
        status = "error"
    report_json = build_report_json(
        topic=normalized_topic,
        locale=locale,
        run_type=run_type,
        window_days=window_days,
        depth=depth,
        delivery_mode=delivery_mode,
        engine_reports=engine_reports,
        findings=findings,
        summary=summary,
    )
    synthesized_report = synthesize_topic_research_report(
        runtime_config=runtime_config,
        topic=normalized_topic,
        locale=locale,
        run_type=run_type,
        window_days=window_days,
        depth=depth,
        summary=summary,
        findings=findings,
    )
    report_json["report_locale"] = synthesized_report["report_locale"]
    report_json["synthesis_mode"] = "llm"
    report_json["llm"] = dict(synthesized_report.get("llm") or {})
    report_json["citations"] = list(synthesized_report.get("citations") or [])
    report_markdown = str(synthesized_report.get("report_markdown", "") or "")
    kb_candidates = build_topic_research_kb_candidates(
        run_id=effective_run_id,
        topic=normalized_topic,
        locale=locale,
        findings=findings,
    )
    return ResearchBundle(
        run_id=effective_run_id,
        parent_run_id=str(parent_run_id or ""),
        topic=normalized_topic,
        locale=locale,
        run_type=run_type,
        watchlist_set=str(watchlist_set or ""),
        window_days=int(window_days or 30),
        depth=depth,
        delivery_mode=delivery_mode,
        status=status,
        engine_reports=engine_reports,
        findings=findings,
        summary=summary,
        report_json=report_json,
        report_markdown=report_markdown,
        kb_candidates=kb_candidates,
    )


def _build_run_id(*, prefix: str) -> str:
    timestamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    slug = str(prefix or "topic-research").strip().replace("_", "-")
    return f"{timestamp}-{slug}"


def _require_fact_db(runtime_config: dict) -> str:
    fact_db = str((((runtime_config or {}).get("state") or {}).get("fact_db", "") or "")).strip()
    if not fact_db:
        raise ValueError("state.fact_db 未配置，无法持久化 topic research")
    return fact_db


def _resolve_topic_research_staging_dir(runtime_config: dict) -> str:
    config = dict(runtime_config or {})
    explicit = str(((config.get("topic_research") or {}).get("staging_dir", "") or "")).strip()
    if explicit:
        return explicit
    archival_staging = str(((config.get("archival") or {}).get("staging_dir", "") or "")).strip()
    if archival_staging:
        return str(Path(archival_staging).expanduser().parent / "topic-research")
    return str(Path("~/.solo-infra/knowledge/staging/topic-research").expanduser())


def _should_publish(delivery_mode: str) -> bool:
    return str(delivery_mode or "").strip().lower() in {"telegram", "telegram_and_kb", "terminal_and_telegram"}


def _build_report_artifact(bundle: ResearchBundle) -> dict:
    return build_topic_research_report_artifact(
        run_id=bundle.run_id,
        topic=bundle.topic,
        locale=bundle.locale,
        run_type=bundle.run_type,
        report_markdown=bundle.report_markdown,
        report_json=bundle.report_json,
        watchlist_set=bundle.watchlist_set,
        source_run_ids=list(bundle.source_run_ids or []),
    )


def _artifact_metadata(artifact: dict) -> dict:
    return {
        key: value
        for key, value in dict(artifact or {}).items()
        if key not in {"report_markdown", "error_message"}
    }
