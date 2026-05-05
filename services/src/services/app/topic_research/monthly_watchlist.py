"""Monthly watchlist landscape orchestration."""

from __future__ import annotations

from pathlib import Path

from services.app.topic_research.kb_ingest import (
    build_topic_research_kb_candidates,
    build_topic_research_report_artifact,
    stage_topic_research_kb_candidates,
    stage_topic_research_report_artifact,
)
from services.app.topic_research.publish import publish_topic_research_report as _publish_topic_research_report
from services.app.topic_research.runner import execute_topic_research, preview_topic_research
from services.app.topic_research.report_synthesizer import synthesize_topic_research_report
from services.app.topic_research.storage import (
    fetch_topic_watchlists,
    persist_research_bundle,
)


def preview_monthly_topic_landscape(
    *,
    runtime_config: dict,
    watchlist_set: str = "default",
    locale: str = "dual",
    window_days: int = 30,
    depth: str = "standard",
) -> dict:
    return _run_monthly_topic_landscape(
        runtime_config=runtime_config,
        watchlist_set=watchlist_set,
        locale=locale,
        window_days=window_days,
        depth=depth,
        persist=False,
    )


def execute_monthly_topic_landscape(
    *,
    runtime_config: dict,
    watchlist_set: str = "default",
    locale: str = "dual",
    window_days: int = 30,
    depth: str = "standard",
    delivery_mode: str = "kb_only",
    publish_report: bool = False,
) -> dict:
    return _run_monthly_topic_landscape(
        runtime_config=runtime_config,
        watchlist_set=watchlist_set,
        locale=locale,
        window_days=window_days,
        depth=depth,
        persist=True,
        delivery_mode=delivery_mode,
        publish_report=publish_report,
    )


def _run_monthly_topic_landscape(
    *,
    runtime_config: dict,
    watchlist_set: str,
    locale: str,
    window_days: int,
    depth: str,
    persist: bool,
    delivery_mode: str = "kb_only",
    publish_report: bool = False,
) -> dict:
    fact_db_path = str((((runtime_config or {}).get("state") or {}).get("fact_db", "") or "")).strip()
    watch_items = fetch_topic_watchlists(
        fact_db_path,
        watchlist_set=watchlist_set,
        enabled_only=True,
        limit=200,
    )
    if not watch_items:
        return {
            "status": "skipped",
            "reason": "empty_watchlist",
            "watchlist_set": watchlist_set,
            "topics": [],
        }

    child_runs: list[dict] = []
    child_findings: list[dict] = []
    child_errors: list[dict] = []
    parent_run_id = _monthly_parent_run_id(watchlist_set)
    for item in watch_items:
        topic = str(item.get("topic", "") or "").strip()
        if not topic:
            continue
        child_locale = locale if locale != "dual" else _select_watchlist_locale(item)
        if persist:
            child_result = execute_topic_research(
                runtime_config=runtime_config,
                topic=topic,
                locale=child_locale,
                window_days=window_days,
                depth=depth,
                delivery_mode="kb_only",
                run_type="monthly_watchlist_topic",
                watchlist_set=watchlist_set,
                stage_kb=False,
                publish_report=False,
            )
        else:
            child_result = preview_topic_research(
                runtime_config=runtime_config,
                topic=topic,
                locale=child_locale,
                window_days=window_days,
                depth=depth,
                delivery_mode="kb_only",
                run_type="monthly_watchlist_topic",
                watchlist_set=watchlist_set,
            )
        child_runs.append(dict(child_result.get("run") or {}))
        child_findings.extend(list(child_result.get("findings", []) or []))
        if child_result.get("status") == "error":
            child_errors.append(
                {
                    "topic": topic,
                    "locale": child_locale,
                    "status": "error",
                }
            )

    aggregate_topic = f"monthly-landscape:{watchlist_set}"
    summary = {
        "watchlist_set": watchlist_set,
        "topic_count": len(child_runs),
        "finding_count": len(child_findings),
        "error_count": len(child_errors),
        "topics": [item.get("topic", "") for item in child_runs],
        "top_findings": [
            {
                "topic": item.get("topic", ""),
                "platform": item.get("platform", ""),
                "title": item.get("title", ""),
                "score": int(item.get("score", 0) or 0),
            }
            for item in sorted(child_findings, key=lambda finding: -(int(finding.get("score", 0) or 0)))[:10]
        ],
        "child_runs": [
            {
                "run_id": item.get("run_id", ""),
                "topic": item.get("topic", ""),
                "locale": item.get("locale", ""),
                "status": item.get("status", ""),
                "finding_count": int(item.get("finding_count", 0) or 0),
            }
            for item in child_runs
        ],
    }
    synthesized_report = synthesize_topic_research_report(
        runtime_config=runtime_config,
        topic=aggregate_topic,
        locale=locale,
        run_type="monthly_topic_landscape",
        window_days=window_days,
        depth=depth,
        summary=summary,
        findings=child_findings,
    )
    aggregate_bundle = {
        "run_id": parent_run_id,
        "parent_run_id": "",
        "topic": aggregate_topic,
        "locale": locale,
        "run_type": "monthly_topic_landscape",
        "watchlist_set": watchlist_set,
        "window_days": int(window_days or 30),
        "depth": depth,
        "delivery_mode": delivery_mode,
        "status": "partial" if child_errors and child_findings else ("error" if child_errors else "ok"),
        "engine_reports": [],
        "summary": summary,
        "report_json": {
            "watchlist_set": watchlist_set,
            "child_runs": child_runs,
            "findings": child_findings,
            "summary": summary,
            "report_locale": synthesized_report["report_locale"],
            "synthesis_mode": "llm",
            "llm": dict(synthesized_report.get("llm") or {}),
            "citations": list(synthesized_report.get("citations") or []),
        },
        "report_markdown": str(synthesized_report.get("report_markdown", "") or ""),
        "finding_count": len(child_findings),
        "kb_candidates": build_topic_research_kb_candidates(
            run_id=parent_run_id,
            topic=aggregate_topic,
            locale=locale,
            findings=child_findings,
        ),
        "kb_candidate_count": 0,
        "published_message_count": 0,
        "source_run_ids": [item.get("run_id", "") for item in child_runs if item.get("run_id")],
    }
    report_artifact = build_topic_research_report_artifact(
        run_id=parent_run_id,
        topic=aggregate_topic,
        locale=locale,
        run_type="monthly_topic_landscape",
        report_markdown=str(aggregate_bundle.get("report_markdown", "") or ""),
        report_json=dict(aggregate_bundle.get("report_json", {}) or {}),
        watchlist_set=watchlist_set,
        source_run_ids=list(aggregate_bundle.get("source_run_ids", []) or []),
    )
    publish_result = None
    if persist:
        if aggregate_bundle["kb_candidates"]:
            aggregate_bundle["kb_candidates"] = stage_topic_research_kb_candidates(
                run_id=parent_run_id,
                candidates=list(aggregate_bundle.get("kb_candidates", []) or []),
                staging_dir=_resolve_topic_research_staging_dir(runtime_config),
            )
        report_artifact = stage_topic_research_report_artifact(
            artifact=report_artifact,
            staging_dir=_resolve_topic_research_staging_dir(runtime_config),
        )
        aggregate_bundle["report_json"]["durable_retrieval_artifact"] = _artifact_metadata(report_artifact)
        aggregate_bundle["kb_candidate_count"] = len(list(aggregate_bundle.get("kb_candidates", []) or []))
        run_record = persist_research_bundle(
            fact_db_path,
            {
                **aggregate_bundle,
                "findings": child_findings,
            },
        )
        if publish_report or _should_publish(delivery_mode):
            telegram_config = dict((runtime_config or {}).get("telegram", {}) or {})
            publish_result = _publish_topic_research_report(
                bot_token=str(telegram_config.get("bot_token", "") or ""),
                chat_id=str(telegram_config.get("chat_id", "") or ""),
                run_detail={
                    **run_record,
                    "findings": child_findings,
                },
            )
            aggregate_bundle["published_message_count"] = int(publish_result.get("message_count", 0) or 0)
            run_record = persist_research_bundle(
                fact_db_path,
                {
                    **aggregate_bundle,
                    "findings": child_findings,
                },
            )
        aggregate_bundle = {
            **run_record,
            "kb_candidates": list(aggregate_bundle.get("kb_candidates", []) or []),
            "source_run_ids": list(aggregate_bundle.get("source_run_ids", []) or []),
            "report_markdown": str(aggregate_bundle.get("report_markdown", "") or ""),
            "report_json": dict(aggregate_bundle.get("report_json", {}) or {}),
            "summary": dict(aggregate_bundle.get("summary", {}) or {}),
            "published_message_count": int(aggregate_bundle.get("published_message_count", 0) or 0),
        }
    else:
        aggregate_bundle["report_json"]["durable_retrieval_artifact"] = _artifact_metadata(report_artifact)
    return {
        "status": aggregate_bundle["status"],
        "mode": "execute" if persist else "preview",
        "run": aggregate_bundle,
        "findings": child_findings,
        "child_runs": child_runs,
        "kb_candidates": aggregate_bundle["kb_candidates"],
        "report_artifact": report_artifact,
        **({"publish_result": publish_result} if publish_result else {}),
    }


def _monthly_parent_run_id(watchlist_set: str) -> str:
    from datetime import datetime

    return f"{datetime.now().strftime('%Y%m%d-%H%M%S')}-monthly-topic-landscape-{watchlist_set}"


def _select_watchlist_locale(item: dict) -> str:
    locales = list(item.get("locales", []) or [])
    if "dual" in locales:
        return "dual"
    if "cn" in locales and "en" in locales:
        return "dual"
    if "cn" in locales:
        return "cn"
    if "en" in locales:
        return "en"
    return "dual"


def _should_publish(delivery_mode: str) -> bool:
    return str(delivery_mode or "").strip().lower() in {"telegram", "telegram_and_kb", "terminal_and_telegram"}


def _resolve_topic_research_staging_dir(runtime_config: dict) -> str:
    config = dict(runtime_config or {})
    explicit = str(((config.get("topic_research") or {}).get("staging_dir", "") or "")).strip()
    if explicit:
        return explicit
    archival_staging = str(((config.get("archival") or {}).get("staging_dir", "") or "")).strip()
    if archival_staging:
        return str(Path(archival_staging).expanduser().parent / "topic-research")
    return str(Path("~/.solo-infra/knowledge/staging/topic-research").expanduser())


def _artifact_metadata(artifact: dict) -> dict:
    return {
        key: value
        for key, value in dict(artifact or {}).items()
        if key not in {"report_markdown", "error_message"}
    }
