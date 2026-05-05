"""Read-only unified search for World Intelligence consumers."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from services.sqlite_runtime import connect_sqlite
from services.app.world_intelligence_manual_ops import _manual_ops_search_rank, _collapse_manual_ops_near_duplicates
from services.app.world_intelligence_models import extract_keywords
from services.app.world_intelligence_ingest import connect_world_intelligence_db


def search_world_intelligence_unified(
    *,
    fact_db_path: str,
    runtime_config: dict | None,
    query: str,
    limit: int = 20,
) -> dict[str, Any]:
    normalized_query = str(query or "").strip()
    normalized_limit = max(1, min(int(limit or 20), 100))
    if not normalized_query:
        return {"status": "invalid_input", "query": "", "events": [], "knowledge_objects": [], "documents": [], "errors": ["query_required"]}
    knowledge_config = dict((runtime_config or {}).get("knowledge_base", {}) or {})
    knowledge_db_path = str(knowledge_config.get("db_path", "") or "").strip()
    result = {
        "status": "ok",
        "query": normalized_query,
        "limit": normalized_limit,
        "events": _search_events_readonly(fact_db_path, query=normalized_query, limit=normalized_limit),
        "knowledge_objects": [],
        "documents": [],
        "errors": [],
    }
    knowledge_result = _search_knowledge_readonly(knowledge_db_path, query=normalized_query, limit=normalized_limit)
    result["knowledge_objects"] = list(knowledge_result.get("knowledge_objects") or [])
    result["documents"] = list(knowledge_result.get("documents") or [])
    result["errors"] = [*list(result.get("errors") or []), *list(knowledge_result.get("errors") or [])]
    _attach_search_diagnostics(result)
    if result["errors"]:
        result["status"] = "partial"
    return result


def _search_events_readonly(db_path: str, *, query: str, limit: int) -> list[dict[str, Any]]:
    if not str(db_path or "").strip() or not Path(str(db_path)).expanduser().exists():
        return []
    pattern = f"%{query}%"
    query_keywords = {token for token in extract_keywords(query, limit=6) if token != "misc"}
    candidate_limit = max(int(limit or 10) * 6, int(limit or 10), 10)
    try:
        with connect_world_intelligence_db(db_path, read_only=True) as conn:
            rows = conn.execute(
                """
                SELECT event_id, title_cn, title_original,
                       substr(summary_cn, 1, 160) AS summary_cn,
                       main_category, importance_judgement,
                       source_count, continuity_state,
                       COALESCE(event_version, 1) AS event_version,
                       COALESCE(NULLIF(last_material_update_at, ''), NULLIF(last_seen_at, ''), created_at, '') AS sort_time
                FROM world_intel_events
                WHERE active_in_window = 1
                  AND (title_cn LIKE ? OR title_original LIKE ? OR summary_cn LIKE ?)
                ORDER BY created_at DESC
                LIMIT ?
                """,
                (pattern, pattern, pattern, candidate_limit),
            ).fetchall()
    except Exception:
        return []
    ranked_candidates = sorted(
        (
            {
                "event_id": row[0],
                "title_cn": row[1],
                "title_original": row[2],
                "summary_cn": row[3],
                "main_category": row[4],
                "importance_judgement": row[5],
                "source_count": int(row[6] or 0),
                "continuity_state": row[7],
                "event_version": int(row[8] or 1),
                "sort_time": str(row[9] or ""),
                "search_mode": "sqlite_like_ranked",
            }
            for row in rows
        ),
        key=lambda item: _manual_ops_search_rank(item, query=query, query_keywords=query_keywords),
        reverse=True,
    )
    collapsed = _collapse_manual_ops_near_duplicates(ranked_candidates)[:limit]
    for item in collapsed:
        rank_score = _manual_ops_score(item, query=query, query_keywords=query_keywords)
        item["score"] = float(rank_score)
        item["scoring_reason"] = "manual_keyword_rank" if rank_score > 0 else "like_match_zero_rank"
        item["relevance_label"] = "low" if rank_score <= 0 else "normal"
    return collapsed


def _manual_ops_score(item: dict[str, Any], *, query: str, query_keywords: set[str]) -> int:
    rank = _manual_ops_search_rank(item, query=query, query_keywords=query_keywords)
    return int(rank[0]) * 1000 + int(rank[1]) * 100 + int(rank[2]) * 10 + int(rank[3])


def _search_knowledge_readonly(db_path: str, *, query: str, limit: int) -> dict[str, Any]:
    if not str(db_path or "").strip() or not Path(str(db_path)).expanduser().exists():
        return {"knowledge_objects": [], "documents": [], "errors": ["knowledge_base_not_initialized"]}
    try:
        from knowledge_base.fts_index import (
            fts_search_readonly,
            search_knowledge_object_fts_readonly,
        )
    except Exception as exc:
        return {"knowledge_objects": [], "documents": [], "errors": [f"import:{exc}"]}
    errors: list[str] = []
    knowledge_objects: list[dict[str, Any]] = []
    documents: list[dict[str, Any]] = []
    try:
        with connect_sqlite(
            db_path,
            row_factory=True,
            readonly=True,
            busy_timeout_ms=5000,
        ) as conn:
            try:
                knowledge_objects = list(search_knowledge_object_fts_readonly(conn, query, limit=limit))
            except Exception as exc:
                errors.append(f"ko_fts:{exc}")
            try:
                documents = list(fts_search_readonly(conn, query, limit=limit))
            except Exception as exc:
                errors.append(f"documents_fts:{exc}")
    except Exception as exc:
        errors.append(f"open_db:{exc}")
    return {"knowledge_objects": knowledge_objects, "documents": documents, "errors": errors}


def _attach_search_diagnostics(result: dict[str, Any]) -> None:
    sections = ("events", "knowledge_objects", "documents")
    zero_score_count = 0
    for section in sections:
        enriched_items = []
        for item in list(result.get(section) or []):
            enriched = dict(item)
            score = float(enriched.get("score", 0) or 0)
            zero_score_count += 1 if score <= 0 else 0
            enriched.setdefault("search_mode", "fts_readonly" if section != "events" else "sqlite_like_ranked")
            enriched.setdefault(
                "scoring_reason",
                "fts_backend_score" if score > 0 else "fallback_zero_score_low_relevance",
            )
            enriched.setdefault("relevance_label", "low" if score <= 0 else "normal")
            enriched_items.append(enriched)
        result[section] = enriched_items
    result["diagnostics"] = {
        "search_mode": "events_sqlite_like_plus_knowledge_fts",
        "zero_score_count": zero_score_count,
        "scoring_note": "score=0 means fallback/FTS backend did not provide a strong relevance score; treat as low confidence.",
    }
