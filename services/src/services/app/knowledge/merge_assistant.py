"""CKR merge assistant for operator health checks and approval-gated merges."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from difflib import SequenceMatcher
import hashlib
import json
import logging
import uuid
import os
from pathlib import Path
import random
import re
import sqlite3
import time
from typing import Any, Callable, Literal, cast

from openai import OpenAI
from pydantic import BaseModel, ValidationError

from services.app.llm_runtime_config import resolve_llm_runtime
from services.app.openai_compat import build_openai_chat_kwargs, normalize_optional_bool
from services.knowledge.config_api import load_config as load_knowledge_config
from services.knowledge.runtime import open_existing_knowledge_db
from services.sqlite_runtime import classify_sqlite_error, connect_sqlite, observe_sqlite_operation
from services.knowledge.store_api import (
    get_knowledge_object,
)


logger = logging.getLogger(__name__)
_MERGEABLE_OBJECT_TYPES = frozenset({"topic", "event", "claim", "procedure"})


class MergeJudgment(BaseModel):
    verdict: Literal["merge", "review_manually", "keep_separate"]
    confidence: Literal["low", "mid", "high"]
    rationale: str


def _load_knowledge_base_config() -> dict[str, Any]:
    return load_knowledge_config()


def _open_read_db(db_path: str) -> sqlite3.Connection:
    return open_existing_knowledge_db(db_path)


def _open_write_db(db_path: str) -> sqlite3.Connection:
    return connect_sqlite(db_path, row_factory=True, wal=True)


def run_merge_health_check(
    db_path: str,
    *,
    runtime_config: dict[str, Any] | None = None,
    limit: int = 10,
    lookback_days: int = 10,
    llm_runner: Callable[[dict[str, Any]], MergeJudgment] | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Generate CKR merge suggestions with heuristic prefilter + optional LLM judgement."""
    current = (now or datetime.now(UTC)).astimezone().replace(microsecond=0)
    normalized_db_path = str(Path(str(db_path or "")).expanduser())
    if not normalized_db_path or not Path(normalized_db_path).exists():
        return {
            "status": "unavailable",
            "generated_at": current.isoformat(),
            "reason": "knowledge_base_not_initialized",
            "summary": {
                "candidate_pair_count": 0,
                "suggestion_count": 0,
                "merge_count": 0,
                "manual_review_count": 0,
                "lookback_days": max(int(lookback_days or 10), 1),
            },
            "items": [],
            "diagnostics": {
                "candidate_pair_count": 0,
                "cross_topic_candidate_count": 0,
                "near_miss_count": 0,
            },
        }

    candidates: list[dict[str, Any]]
    diagnostics: dict[str, Any]
    try:
        with _open_read_db(normalized_db_path) as conn:
            candidates, diagnostics = _list_candidate_pairs(
                conn,
                lookback_days=max(int(lookback_days or 10), 1),
                limit=max(int(limit or 10), 1) * 4,
                now=current,
            )
    except sqlite3.OperationalError as exc:
        if "no such table" not in str(exc):
            raise
        return {
            "status": "degraded",
            "generated_at": current.isoformat(),
            "reason": "knowledge_schema_not_ready",
            "summary": {
                "candidate_pair_count": 0,
                "suggestion_count": 0,
                "merge_count": 0,
                "manual_review_count": 0,
                "lookback_days": max(int(lookback_days or 10), 1),
            },
            "items": [],
            "diagnostics": {
                "candidate_pair_count": 0,
                "cross_topic_candidate_count": 0,
                "near_miss_count": 0,
            },
        }

    runner = llm_runner or build_merge_judgment_runner(runtime_config)
    used_llm = runner is not None
    suggestions: list[dict[str, Any]] = []
    for candidate in candidates:
        judgment = _judge_candidate(candidate, runner=runner)
        if judgment.verdict == "keep_separate":
            continue
        is_cross_topic = bool(candidate.get("cross_topic"))
        # Cross-topic pairs are always review_manually regardless of heuristic/LLM
        suggested_action = (
            "review_manually"
            if is_cross_topic
            else ("merge" if judgment.verdict == "merge" else "review_manually")
        )
        source = dict(candidate["source"])
        target = dict(candidate["target"])
        suggestions.append(
            {
                "source_id": str(source.get("id", "") or ""),
                "target_id": str(target.get("id", "") or ""),
                "object_type": str(target.get("object_type", "") or ""),
                "source_title": str(source.get("title", "") or ""),
                "target_title": str(target.get("title", "") or ""),
                "source_primary_topic": str(source.get("primary_topic", "") or ""),
                "target_primary_topic": str(target.get("primary_topic", "") or ""),
                "source_authority_level": str(source.get("authority_level", "") or ""),
                "target_authority_level": str(target.get("authority_level", "") or ""),
                "source_status": str(source.get("status", "") or ""),
                "target_status": str(target.get("status", "") or ""),
                "heuristic_score": round(float(candidate["heuristic_score"]), 3),
                "title_similarity": round(float(candidate["title_similarity"]), 3),
                "text_similarity": round(float(candidate["text_similarity"]), 3),
                "exact_title_match": bool(candidate.get("exact_title_match")),
                "shared_title_tokens": int(candidate.get("shared_title_token_count") or 0),
                "shared_source_refs": list(candidate["shared_source_refs"]),
                "cross_topic": is_cross_topic,
                "suggested_action": suggested_action,
                "confidence": judgment.confidence,
                "reason": judgment.rationale,
            }
        )
        if len(suggestions) >= max(int(limit or 10), 1):
            break

    status = "ok" if used_llm else "degraded"
    reason = "" if used_llm else "llm_runner_missing_using_heuristics"
    cross_topic_count = sum(1 for item in suggestions if item.get("cross_topic"))
    return {
        "status": status,
        "generated_at": current.isoformat(),
        "reason": reason,
        "summary": {
            "candidate_pair_count": len(candidates),
            "suggestion_count": len(suggestions),
            "merge_count": sum(1 for item in suggestions if item["suggested_action"] == "merge"),
            "manual_review_count": sum(
                1 for item in suggestions if item["suggested_action"] == "review_manually"
            ),
            "lookback_days": max(int(lookback_days or 10), 1),
            "llm_used": used_llm,
        },
        "items": suggestions,
        "diagnostics": {
            "candidate_pair_count": diagnostics.get("candidate_pair_count", len(candidates)),
            "cross_topic_candidate_count": diagnostics.get("cross_topic_candidate_count", cross_topic_count),
            "near_miss_count": diagnostics.get("near_miss_count", 0),
        },
    }


def _apply_merge_on_conn(
    conn: sqlite3.Connection,
    *,
    source_id: str,
    target_id: str,
    merged_by: str,
    merge_note: str = "",
    now: datetime,
) -> dict[str, Any]:
    """Execute merge SQL on an open connection. Caller manages transaction (BEGIN/COMMIT)."""
    source = get_knowledge_object(conn, source_id)
    target = get_knowledge_object(conn, target_id)
    if source is None or target is None:
        return {
            "status": "invalid_input",
            "merged_at": now.isoformat(),
            "reason": "knowledge_object_not_found",
            "source_exists": source is not None,
            "target_exists": target is not None,
        }
    if str(source.get("object_type", "") or "") != str(target.get("object_type", "") or ""):
        return {
            "status": "invalid_input",
            "merged_at": now.isoformat(),
            "reason": "object_type_mismatch",
            "source_object_type": str(source.get("object_type", "") or ""),
            "target_object_type": str(target.get("object_type", "") or ""),
        }

    merged_target = _build_merged_target(source=source, target=target, merged_at=now)
    now_str = now.isoformat()
    conn.execute(
        """
        INSERT INTO knowledge_objects (
            id, object_type, title, canonical_text, authority_level,
            confidence, primary_topic, facets_json, source_refs_json,
            status, processing_status, governance_status, index_sync_status,
            created_at, updated_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET
            object_type = excluded.object_type,
            title = excluded.title,
            canonical_text = excluded.canonical_text,
            authority_level = excluded.authority_level,
            confidence = excluded.confidence,
            primary_topic = excluded.primary_topic,
            facets_json = excluded.facets_json,
            source_refs_json = excluded.source_refs_json,
            status = excluded.status,
            updated_at = excluded.updated_at
        """,
        (
            str(target["id"]),
            str(merged_target["object_type"]),
            str(merged_target["title"]),
            str(merged_target["canonical_text"]),
            str(merged_target["authority_level"]) or "compiled",
            str(merged_target["confidence"]) or "mid",
            str(merged_target["primary_topic"]),
            json.dumps(dict(merged_target["facets"]), ensure_ascii=False, sort_keys=True),
            json.dumps(list(merged_target["source_refs"]), ensure_ascii=False, sort_keys=True),
            str(merged_target["status"]),
            "written",
            "",
            "pending",
            now_str,
            now_str,
        ),
    )
    conn.execute(
        "UPDATE knowledge_feedback SET knowledge_id = ? WHERE knowledge_id = ?",
        (target_id, source_id),
    )
    conn.execute(
        "UPDATE knowledge_relations SET subject_id = ? WHERE subject_id = ?",
        (target_id, source_id),
    )
    conn.execute(
        "UPDATE knowledge_relations SET object_id = ? WHERE object_id = ?",
        (target_id, source_id),
    )
    conn.execute(
        "DELETE FROM knowledge_relations WHERE subject_id = object_id"
    )
    conn.execute(
        """
        DELETE FROM knowledge_relations
        WHERE rowid NOT IN (
            SELECT MIN(rowid)
            FROM knowledge_relations
            GROUP BY subject_id, relation_type, object_id
        )
        """
    )
    conn.execute("DELETE FROM knowledge_objects WHERE id = ?", (source_id,))
    conn.execute(
        """
        INSERT INTO knowledge_feedback (
            id, knowledge_id, feedback_type, feedback_text,
            source_run_id, created_by, created_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (
            str(uuid.uuid4()),
            target_id,
            "merge_applied",
            _build_merge_feedback_text(
                source=source,
                target=target,
                merge_note=str(merge_note or "").strip(),
            ),
            "ckr_merge_assistant",
            merged_by,
            now.isoformat(),
        ),
    )
    from services.app.knowledge_index_sync import mark_index_dirty

    mark_index_dirty(conn, object_ids=[target_id], mutation_type="merge")
    mark_index_dirty(conn, object_ids=[source_id], mutation_type="delete")

    updated_target = get_knowledge_object(conn, target_id)
    return {
        "status": "ok",
        "merged_at": now.isoformat(),
        "source_id": source_id,
        "target_id": target_id,
        "merged_by": merged_by,
        "target": updated_target,
    }


def apply_merge(
    db_path: str,
    *,
    source_id: str,
    target_id: str,
    merged_by: str,
    merge_note: str = "",
    now: datetime | None = None,
) -> dict[str, Any]:
    """Apply an approval-gated CKR merge by absorbing source into target."""
    current = (now or datetime.now(UTC)).astimezone().replace(microsecond=0)
    normalized_db_path = str(Path(str(db_path or "")).expanduser())
    if not normalized_db_path or not Path(normalized_db_path).exists():
        return {
            "status": "unavailable",
            "merged_at": current.isoformat(),
            "reason": "knowledge_base_not_initialized",
        }
    normalized_source_id = str(source_id or "").strip()
    normalized_target_id = str(target_id or "").strip()
    normalized_merged_by = str(merged_by or "").strip()
    if not normalized_source_id or not normalized_target_id:
        return {
            "status": "invalid_input",
            "merged_at": current.isoformat(),
            "reason": "source_id_and_target_id_required",
        }
    if normalized_source_id == normalized_target_id:
        return {
            "status": "invalid_input",
            "merged_at": current.isoformat(),
            "reason": "source_and_target_must_differ",
        }
    if not normalized_merged_by:
        return {
            "status": "invalid_input",
            "merged_at": current.isoformat(),
            "reason": "merged_by_required",
        }

    with _open_write_db(normalized_db_path) as conn:
        try:
            conn.execute("BEGIN")
            result = _apply_merge_on_conn(
                conn,
                source_id=normalized_source_id,
                target_id=normalized_target_id,
                merged_by=normalized_merged_by,
                merge_note=str(merge_note or "").strip(),
                now=current,
            )
            if result.get("status") == "ok":
                conn.commit()
            else:
                conn.rollback()
            return result
        except Exception:
            conn.rollback()
            raise


def build_merge_judgment_runner(
    runtime_config: dict[str, Any] | None,
) -> Callable[[dict[str, Any]], MergeJudgment] | None:
    config = _resolve_runtime_config(runtime_config)
    resolved = resolve_llm_runtime("knowledge_merge_assistant", runtime_config=config)
    api_key = str(resolved.get("api_key") or "").strip()
    if not api_key:
        return None

    runtime = {
        "base_url": str(resolved.get("base_url") or "").strip() or None,
        "api_key": api_key,
        "model": str(resolved.get("model") or "").strip() or "qwen3-max-2026-01-23",
        "timeout_seconds": float(resolved.get("timeout_seconds") or 60.0),
        "enable_thinking": normalize_optional_bool(
            resolved.get("enable_thinking", config.get("qwen_enable_thinking", os.getenv("QWEN_ENABLE_THINKING")))
        ),
    }

    def _runner(candidate: dict[str, Any]) -> MergeJudgment:
        messages = _build_merge_messages(candidate)
        client = OpenAI(
            base_url=runtime["base_url"],
            api_key=runtime["api_key"],
            timeout=float(runtime["timeout_seconds"]),
        )
        typed_messages = cast(Any, messages)
        try:
            response = client.beta.chat.completions.parse(**build_openai_chat_kwargs(
                base_url=runtime["base_url"],
                model=str(runtime["model"]),
                messages=typed_messages,
                response_format=MergeJudgment,
                temperature=0,
                enable_thinking=runtime.get("enable_thinking"),
            ))
            message = response.choices[0].message if response.choices else None
            parsed = getattr(message, "parsed", None)
            if isinstance(parsed, MergeJudgment):
                return parsed
            if parsed is not None:
                return MergeJudgment.model_validate(parsed)
            content = getattr(message, "content", None) or "{}"
            return MergeJudgment.model_validate(json.loads(content))
        except Exception as exc:
            logger.warning("merge assistant parse fallback triggered: %s", exc)
            fallback = client.chat.completions.create(**build_openai_chat_kwargs(
                base_url=runtime["base_url"],
                model=str(runtime["model"]),
                messages=typed_messages,
                response_format={
                    "type": "json_schema",
                    "json_schema": {
                        "name": "ckr_merge_judgment",
                        "schema": MergeJudgment.model_json_schema(),
                        "strict": True,
                    },
                },
                temperature=0,
                enable_thinking=runtime.get("enable_thinking"),
            ))
            message = fallback.choices[0].message if fallback.choices else None
            content = getattr(message, "content", None) or "{}"
            return MergeJudgment.model_validate(json.loads(content))

    return _runner


def _resolve_runtime_config(runtime_config: dict[str, Any] | None) -> dict[str, Any]:
    config = dict(runtime_config or {})
    if str(config.get("qwen_api_key", "") or "").strip():
        return config
    try:
        return _load_knowledge_base_config()
    except Exception:
        logger.debug("knowledge merge assistant could not load knowledge-base config", exc_info=True)
        return config


def _build_merge_messages(candidate: dict[str, Any]) -> list[dict[str, str]]:
    source = dict(candidate["source"])
    target = dict(candidate["target"])
    shared_refs = list(candidate.get("shared_source_refs") or [])
    return [
        {
            "role": "system",
            "content": (
                "你是 Solo-Infra 的 CKR 健康检查助手。"
                "你的任务是判断两条 CKR 对象是否应该合并。"
                "只有在它们明显描述同一主题/事件/结论/步骤时，才返回 merge。"
                "如果很像但仍有歧义，返回 review_manually。"
                "如果明显不是一回事，返回 keep_separate。"
                "输出必须严格符合 JSON schema，不要额外解释。"
            ),
        },
        {
            "role": "user",
            "content": json.dumps(
                {
                    "object_type": str(target.get("object_type", "") or ""),
                    "heuristic_score": candidate.get("heuristic_score", 0),
                    "title_similarity": candidate.get("title_similarity", 0),
                    "text_similarity": candidate.get("text_similarity", 0),
                    "shared_source_refs": shared_refs,
                    "source": {
                        "id": str(source.get("id", "") or ""),
                        "title": str(source.get("title", "") or ""),
                        "primary_topic": str(source.get("primary_topic", "") or ""),
                        "authority_level": str(source.get("authority_level", "") or ""),
                        "canonical_text": str(source.get("canonical_text", "") or "")[:1200],
                    },
                    "target": {
                        "id": str(target.get("id", "") or ""),
                        "title": str(target.get("title", "") or ""),
                        "primary_topic": str(target.get("primary_topic", "") or ""),
                        "authority_level": str(target.get("authority_level", "") or ""),
                        "canonical_text": str(target.get("canonical_text", "") or "")[:1200],
                    },
                },
                ensure_ascii=False,
                sort_keys=True,
            ),
        },
    ]


def _judge_candidate(
    candidate: dict[str, Any],
    *,
    runner: Callable[[dict[str, Any]], MergeJudgment] | None,
) -> MergeJudgment:
    if runner is None:
        heuristic_score = float(candidate.get("heuristic_score", 0.0) or 0.0)
        if heuristic_score >= 0.92:
            return MergeJudgment(
                verdict="merge",
                confidence="mid",
                rationale="启发式高度重合：标题、主题或来源引用接近重叠，建议人工确认后合并。",
            )
        return MergeJudgment(
            verdict="review_manually",
            confidence="low",
            rationale="启发式检测到相似性，但当前没有可用 LLM runner，建议人工再看一眼。",
        )
    try:
        return runner(candidate)
    except ValidationError as exc:
        logger.warning("merge assistant invalid structured payload: %s", exc)
    except Exception as exc:
        logger.warning("merge assistant runner failed: %s", exc)
    heuristic_score = float(candidate.get("heuristic_score", 0.0) or 0.0)
    return MergeJudgment(
        verdict="review_manually" if heuristic_score >= 0.75 else "keep_separate",
        confidence="low",
        rationale="LLM 判断失败，已退回启发式保守建议。",
    )


def _list_candidate_pairs(
    conn: sqlite3.Connection,
    *,
    lookback_days: int,
    limit: int,
    now: datetime,
) -> list[dict[str, Any]]:
    threshold = (now - timedelta(days=max(int(lookback_days or 10), 1))).isoformat()
    rows = conn.execute(
        """
        SELECT id, object_type, title, canonical_text, authority_level, confidence,
               primary_topic, source_refs_json, status, updated_at
        FROM knowledge_objects
        WHERE status != 'rejected'
          AND object_type IN ('topic', 'event', 'claim', 'procedure')
          AND updated_at >= ?
        ORDER BY updated_at DESC
        LIMIT ?
        """,
        (threshold, max(int(limit or 10), 1) * 8),
    ).fetchall()
    items = [_row_to_item(row) for row in rows]
    candidates: list[dict[str, Any]] = []
    seen_pairs: set[tuple[str, str]] = set()
    near_miss_count = 0
    for index, left in enumerate(items):
        for right in items[index + 1 :]:
            if left["object_type"] != right["object_type"]:
                continue
            candidate = _build_candidate_pair(left=left, right=right)
            if candidate is None:
                # Track near-misses: pairs with some signal but below threshold
                left_title = _normalize_similarity_text(str(left.get("title", "") or ""))
                right_title = _normalize_similarity_text(str(right.get("title", "") or ""))
                if left_title and right_title:
                    title_sim = SequenceMatcher(None, left_title, right_title).ratio()
                    if title_sim >= 0.6:
                        near_miss_count += 1
                        continue
                    left_tokens = _similarity_tokens(str(left.get("title", "") or ""))
                    right_tokens = _similarity_tokens(str(right.get("title", "") or ""))
                    shared = len(left_tokens.intersection(right_tokens))
                    min_tokens = max(min(len(left_tokens), len(right_tokens)), 1)
                    if left_tokens and right_tokens and shared / min_tokens >= 0.5:
                        near_miss_count += 1
                continue
            pair_key = (
                str(candidate["source"]["id"]),
                str(candidate["target"]["id"]),
            )
            if pair_key in seen_pairs:
                continue
            seen_pairs.add(pair_key)
            candidates.append(candidate)
    candidates.sort(
        key=lambda item: (
            -float(item["heuristic_score"]),
            -_authority_rank(str(item["target"].get("authority_level", "") or "")),
            str(item["target"].get("updated_at", "") or ""),
        )
    )
    return candidates[: max(int(limit or 10), 1) * 4], {
        "candidate_pair_count": len(candidates),
        "cross_topic_candidate_count": sum(1 for c in candidates if c.get("cross_topic")),
        "near_miss_count": near_miss_count,
    }


def _build_candidate_pair(left: dict[str, Any], right: dict[str, Any]) -> dict[str, Any] | None:
    left_title = _normalize_similarity_text(str(left.get("title", "") or ""))
    right_title = _normalize_similarity_text(str(right.get("title", "") or ""))
    if not left_title or not right_title:
        return None
    title_similarity = SequenceMatcher(None, left_title, right_title).ratio()
    left_text = _normalize_similarity_text(str(left.get("canonical_text", "") or ""))[:500]
    right_text = _normalize_similarity_text(str(right.get("canonical_text", "") or ""))[:500]
    text_similarity = SequenceMatcher(None, left_text, right_text).ratio() if left_text and right_text else 0.0
    left_tokens = _similarity_tokens(str(left.get("title", "") or ""))
    right_tokens = _similarity_tokens(str(right.get("title", "") or ""))
    shared_title_token_count = len(left_tokens.intersection(right_tokens))
    title_token_overlap = (
        shared_title_token_count / max(min(len(left_tokens), len(right_tokens)), 1)
        if left_tokens and right_tokens
        else 0.0
    )
    same_topic = (
        bool(str(left.get("primary_topic", "") or "").strip())
        and str(left.get("primary_topic", "") or "").strip() == str(right.get("primary_topic", "") or "").strip()
    )
    shared_source_refs = sorted(
        set(_source_ref_doc_ids(left)).intersection(_source_ref_doc_ids(right))
    )

    heuristic_score = 0.0
    cross_topic = not same_topic and bool(str(left.get("primary_topic", "") or "").strip()) and bool(str(right.get("primary_topic", "") or "").strip())
    if left_title == right_title:
        heuristic_score = 0.98
    elif same_topic and title_token_overlap >= 0.72 and shared_title_token_count >= 3:
        heuristic_score = 0.9 if text_similarity >= 0.5 else 0.84
    elif same_topic and title_similarity >= 0.7:
        heuristic_score = 0.88
    elif shared_source_refs and title_similarity >= 0.6:
        heuristic_score = 0.86
    elif left.get("object_type") == "topic" and title_similarity >= 0.84:
        heuristic_score = 0.84
    elif title_token_overlap >= 0.8 and shared_title_token_count >= 4 and text_similarity >= 0.45:
        heuristic_score = 0.82
    elif title_similarity >= 0.72 and text_similarity >= 0.8:
        heuristic_score = 0.82
    elif title_similarity >= 0.88:
        heuristic_score = 0.78

    # Cross-topic candidate discovery: same title/claim across different primary_topic
    if cross_topic:
        if shared_source_refs and title_similarity >= 0.5:
            heuristic_score = max(heuristic_score, 0.80)
        elif title_token_overlap >= 0.6 and shared_title_token_count >= 3:
            heuristic_score = max(heuristic_score, 0.72)
        elif title_similarity >= 0.7 and text_similarity >= 0.5:
            heuristic_score = max(heuristic_score, 0.78)

    min_score = 0.72 if cross_topic else 0.76
    if heuristic_score < min_score:
        return None

    source, target = _choose_merge_direction(left=left, right=right)
    return {
        "source": source,
        "target": target,
        "heuristic_score": heuristic_score,
        "exact_title_match": left_title == right_title,
        "title_similarity": title_similarity,
        "text_similarity": text_similarity,
        "shared_title_token_count": shared_title_token_count,
        "shared_source_refs": shared_source_refs,
        "cross_topic": cross_topic,
    }


def _choose_merge_direction(*, left: dict[str, Any], right: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    left_rank = _authority_rank(str(left.get("authority_level", "") or ""))
    right_rank = _authority_rank(str(right.get("authority_level", "") or ""))
    if left_rank != right_rank:
        return (right, left) if left_rank > right_rank else (left, right)
    left_source_count = len(_source_ref_doc_ids(left))
    right_source_count = len(_source_ref_doc_ids(right))
    if left_source_count != right_source_count:
        return (right, left) if left_source_count > right_source_count else (left, right)
    left_updated = str(left.get("updated_at", "") or "")
    right_updated = str(right.get("updated_at", "") or "")
    if left_updated != right_updated:
        return (right, left) if left_updated > right_updated else (left, right)
    return (left, right) if str(left.get("id", "") or "") > str(right.get("id", "") or "") else (right, left)


def _row_to_item(row: sqlite3.Row | tuple[Any, ...]) -> dict[str, Any]:
    if isinstance(row, sqlite3.Row):
        raw_refs = row["source_refs_json"]
        item = {
            "id": str(row["id"] or ""),
            "object_type": str(row["object_type"] or ""),
            "title": str(row["title"] or ""),
            "canonical_text": str(row["canonical_text"] or ""),
            "authority_level": str(row["authority_level"] or ""),
            "confidence": str(row["confidence"] or ""),
            "primary_topic": str(row["primary_topic"] or ""),
            "status": str(row["status"] or ""),
            "updated_at": str(row["updated_at"] or ""),
        }
    else:
        raw_refs = row[7]
        item = {
            "id": str(row[0] or ""),
            "object_type": str(row[1] or ""),
            "title": str(row[2] or ""),
            "canonical_text": str(row[3] or ""),
            "authority_level": str(row[4] or ""),
            "confidence": str(row[5] or ""),
            "primary_topic": str(row[6] or ""),
            "status": str(row[8] or ""),
            "updated_at": str(row[9] or ""),
        }
    try:
        refs = json.loads(str(raw_refs or "[]"))
    except Exception:
        refs = []
    item["source_refs"] = refs if isinstance(refs, list) else []
    return item


def _source_ref_doc_ids(item: dict[str, Any]) -> set[str]:
    return {
        str(ref.get("document_id") or "").strip()
        for ref in list(item.get("source_refs") or [])
        if isinstance(ref, dict) and str(ref.get("document_id") or "").strip()
    }


def _normalize_similarity_text(value: str) -> str:
    normalized = re.sub(r"\s+", " ", str(value or "").strip().lower())
    return re.sub(r"[^0-9a-z\u4e00-\u9fff ]+", "", normalized)


def _similarity_tokens(value: str) -> set[str]:
    normalized = _normalize_similarity_text(value)
    if not normalized:
        return set()
    tokens: set[str] = {
        token
        for token in normalized.split(" ")
        if len(token) >= 2
    }
    for chunk in re.findall(r"[\u4e00-\u9fff]+", normalized):
        if len(chunk) <= 4:
            tokens.add(chunk)
            continue
        for index in range(0, len(chunk) - 1):
            tokens.add(chunk[index : index + 2])
    return tokens


def _authority_rank(authority_level: str) -> int:
    return {
        "raw": 0,
        "compiled": 1,
        "formal": 2,
        "promoted": 3,
    }.get(str(authority_level or "").strip(), 0)


def _confidence_rank(confidence: str) -> int:
    return {
        "low": 0,
        "mid": 1,
        "high": 2,
    }.get(str(confidence or "").strip(), 0)


def _merge_list_values(left: Any, right: Any) -> list[Any]:
    merged: list[Any] = []
    for item in list(left or []) + list(right or []):
        if item in merged:
            continue
        merged.append(item)
    return merged


def _merge_facets(source: dict[str, Any], target: dict[str, Any]) -> dict[str, Any]:
    merged = dict(target.get("facets") or {})
    for key, value in dict(source.get("facets") or {}).items():
        existing = merged.get(key)
        if isinstance(existing, list) or isinstance(value, list):
            merged[key] = _merge_list_values(existing if isinstance(existing, list) else [existing] if existing not in (None, "") else [], value if isinstance(value, list) else [value] if value not in (None, "") else [])
            continue
        if existing in (None, "", {}):
            merged[key] = value
    alias_titles = _merge_list_values(merged.get("alias_titles") or [], [str(source.get("title", "") or "").strip()])
    merged["alias_titles"] = [item for item in alias_titles if str(item or "").strip()]
    merged_from_ids = _merge_list_values(merged.get("merged_from_ids") or [], [str(source.get("id", "") or "").strip()])
    merged["merged_from_ids"] = [item for item in merged_from_ids if str(item or "").strip()]
    return merged


def _merge_source_refs(source: dict[str, Any], target: dict[str, Any]) -> list[dict[str, Any]]:
    merged: list[dict[str, Any]] = []
    seen: set[str] = set()
    for ref in list(target.get("source_refs") or []) + list(source.get("source_refs") or []):
        if not isinstance(ref, dict):
            continue
        key = json.dumps(ref, ensure_ascii=False, sort_keys=True)
        if key in seen:
            continue
        seen.add(key)
        merged.append(dict(ref))
    return merged


def _merge_canonical_text(source_text: str, target_text: str) -> str:
    normalized_source = str(source_text or "").strip()
    normalized_target = str(target_text or "").strip()
    if not normalized_source:
        return normalized_target
    if not normalized_target:
        return normalized_source
    if normalized_source in normalized_target:
        return normalized_target
    if normalized_target in normalized_source:
        return normalized_source
    return f"{normalized_target}\n\n---\nMerged context:\n{normalized_source}"


def _build_merged_target(
    *,
    source: dict[str, Any],
    target: dict[str, Any],
    merged_at: datetime,
) -> dict[str, Any]:
    target_authority = str(target.get("authority_level", "") or "")
    source_authority = str(source.get("authority_level", "") or "")
    authority_level = (
        target_authority
        if _authority_rank(target_authority) >= _authority_rank(source_authority)
        else source_authority
    ) or "compiled"
    target_confidence = str(target.get("confidence", "") or "")
    source_confidence = str(source.get("confidence", "") or "")
    confidence = (
        target_confidence
        if _confidence_rank(target_confidence) >= _confidence_rank(source_confidence)
        else source_confidence
    ) or "mid"
    status = str(target.get("status", "") or "").strip() or "shadow"
    if status == "rejected":
        status = str(source.get("status", "") or "").strip() or "shadow"
    return {
        "id": str(target.get("id", "") or ""),
        "object_type": str(target.get("object_type", "") or ""),
        "title": str(target.get("title", "") or "") or str(source.get("title", "") or ""),
        "canonical_text": _merge_canonical_text(
            str(source.get("canonical_text", "") or ""),
            str(target.get("canonical_text", "") or ""),
        ),
        "authority_level": authority_level,
        "confidence": confidence,
        "primary_topic": str(target.get("primary_topic", "") or "") or str(source.get("primary_topic", "") or ""),
        "facets": _merge_facets(source, target),
        "source_refs": _merge_source_refs(source, target),
        "status": status,
        "updated_at": merged_at.isoformat(),
    }


def _build_merge_feedback_text(*, source: dict[str, Any], target: dict[str, Any], merge_note: str) -> str:
    base = (
        f"merge_applied: {source.get('id', '')}《{source.get('title', '')}》"
        f" -> {target.get('id', '')}《{target.get('title', '')}》"
    )
    normalized_note = str(merge_note or "").strip()
    if normalized_note:
        return f"{base} | note={normalized_note}"
    return base


# ── merge governance pipeline ──────────────────────────────────────────


def _compute_merge_decision_fingerprint(
    *,
    actions: list[dict[str, Any]],
    reason: str,
    reviewed_by: str,
) -> str:
    source_target_pairs = sorted(
        (
            str(a.get("source_id", "") or "").strip(),
            str(a.get("target_id", "") or "").strip(),
        )
        for a in actions
    )
    material = {
        "source_target_pairs": source_target_pairs,
        "actions": sorted(
            [dict(a) for a in actions],
            key=lambda a: json.dumps(a, ensure_ascii=False, sort_keys=True),
        ),
        "reason": str(reason or "").strip(),
        "reviewed_by": str(reviewed_by or "").strip(),
    }
    return hashlib.sha256(
        json.dumps(material, ensure_ascii=False, sort_keys=True).encode("utf-8")
    ).hexdigest()


def _store_merge_receipt(
    conn: sqlite3.Connection,
    *,
    receipt_id: str,
    request_id: str,
    reviewed_by: str,
    reason: str,
    applied_at: str,
    status: str,
    payload: dict[str, Any],
    decision_fingerprint: str = "",
    requested_source_target_pairs: list[tuple[str, str]] | None = None,
) -> None:
    pairs = list(requested_source_target_pairs or [])
    conn.execute(
        """
        INSERT INTO knowledge_governance_receipts (
            receipt_id, request_id, reviewed_by, reason, status,
            decision_count, success_count, failed_count, created_at, payload_json,
            decision_fingerprint, requested_knowledge_ids
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            receipt_id,
            request_id,
            reviewed_by,
            reason,
            status,
            int((payload.get("summary") or {}).get("action_count") or 0),
            int((payload.get("summary") or {}).get("success_count") or 0),
            int((payload.get("summary") or {}).get("failed_count") or 0),
            applied_at,
            json.dumps(payload, ensure_ascii=False, sort_keys=True),
            str(decision_fingerprint or ""),
            json.dumps(
                [list(pair) for pair in pairs], ensure_ascii=False, sort_keys=True
            ),
        ),
    )


def _load_merge_receipt(db_path: str, *, request_id: str) -> dict[str, Any] | None:
    try:
        with _open_read_db(db_path) as conn:
            row = conn.execute(
                """
                SELECT payload_json
                FROM knowledge_governance_receipts
                WHERE request_id = ?
                LIMIT 1
                """,
                (request_id,),
            ).fetchone()
    except sqlite3.OperationalError as exc:
        if "no such table" not in str(exc):
            raise
        return None
    if row is None:
        return None
    payload = json.loads(str(row[0] or "{}") or "{}")
    return dict(payload) if isinstance(payload, dict) else {}


def _retry_on_database_locked(
    db_path: str,
    *,
    operation: Callable[[], dict[str, Any]],
    max_retries: int = 3,
    worker: str = "merge_assistant",
    stage: str = "apply_merge",
) -> dict[str, Any]:
    for attempt in range(1, max_retries + 1):
        try:
            with observe_sqlite_operation(
                worker=worker,
                stage=stage,
                db_path=db_path,
                attempt=attempt,
                logger=logger,
            ):
                return operation()
        except sqlite3.OperationalError as exc:
            error_kind = classify_sqlite_error(exc)
            if error_kind == "database_locked" and attempt < max_retries:
                backoff = 0.1 * (2 ** (attempt - 1)) + random.uniform(0, 0.05)
                logger.info(
                    "merge retry %d/%d after %.3fs (database_locked)",
                    attempt,
                    max_retries,
                    backoff,
                )
                time.sleep(backoff)
                continue
            return {
                "status": "database_locked" if error_kind == "database_locked" else "retry_aborted",
                "retries_exhausted": max_retries if attempt >= max_retries else attempt,
                "attempts": attempt,
                "error_kind": error_kind,
                "error": str(exc),
            }
    return {
        "status": "database_locked",
        "retries_exhausted": max_retries,
        "attempts": max_retries,
        "error_kind": "database_locked",
    }


def preview_knowledge_merge_actions(
    db_path: str,
    *,
    actions: list[dict[str, Any]],
    now: datetime | None = None,
) -> dict[str, Any]:
    """Preview CKR merge actions before execution. Read-only, no DB writes."""
    current = (now or datetime.now(UTC)).astimezone().replace(microsecond=0)
    normalized_db_path = str(Path(str(db_path or "")).expanduser())
    normalized_actions = [
        dict(item) for item in list(actions or []) if isinstance(item, dict)
    ]
    if not normalized_actions:
        return {
            "status": "invalid_input",
            "mode": "preview",
            "generated_at": current.isoformat(),
            "reason": "actions_required",
            "summary": {
                "action_count": 0,
                "ready_count": 0,
                "blocked_count": 0,
                "db_write_count": 0,
            },
            "items": [],
        }
    if not normalized_db_path or not Path(normalized_db_path).exists():
        return {
            "status": "unavailable",
            "mode": "preview",
            "generated_at": current.isoformat(),
            "reason": "knowledge_base_not_initialized",
            "summary": {
                "action_count": len(normalized_actions),
                "ready_count": 0,
                "blocked_count": len(normalized_actions),
                "db_write_count": 0,
            },
            "items": [
                _blocked_merge_preview(
                    index=i,
                    action_type=str(a.get("action_type", "") or ""),
                    reason="knowledge_base_not_initialized",
                )
                for i, a in enumerate(normalized_actions)
            ],
        }

    try:
        with _open_read_db(normalized_db_path) as conn:
            items = [
                _preview_merge_action(conn, action=action, index=index)
                for index, action in enumerate(normalized_actions)
            ]
    except sqlite3.OperationalError as exc:
        if "no such table" not in str(exc):
            raise
        return {
            "status": "degraded",
            "mode": "preview",
            "generated_at": current.isoformat(),
            "reason": "knowledge_schema_not_ready",
            "summary": {
                "action_count": len(normalized_actions),
                "ready_count": 0,
                "blocked_count": len(normalized_actions),
                "db_write_count": 0,
            },
            "items": [],
        }

    ready_count = sum(1 for item in items if item["status"] == "ready")
    blocked_count = len(items) - ready_count
    return {
        "status": "ok",
        "mode": "preview",
        "generated_at": current.isoformat(),
        "summary": {
            "action_count": len(items),
            "ready_count": ready_count,
            "blocked_count": blocked_count,
            "db_write_count": 0,
        },
        "items": items,
    }


def _preview_merge_action(
    conn: sqlite3.Connection,
    *,
    action: dict[str, Any],
    index: int,
) -> dict[str, Any]:
    action_type = str(action.get("action_type", "") or "").strip()
    if action_type != "merge":
        return _blocked_merge_preview(
            index=index,
            action_type=action_type,
            reason="unsupported_action_type",
        )
    normalized_source_id = str(action.get("source_id", "") or "").strip()
    normalized_target_id = str(action.get("target_id", "") or "").strip()
    if not normalized_source_id or not normalized_target_id:
        return _blocked_merge_preview(
            index=index,
            action_type=action_type,
            reason="source_id_or_target_id_required",
        )
    if normalized_source_id == normalized_target_id:
        return _blocked_merge_preview(
            index=index,
            action_type=action_type,
            reason="source_and_target_must_differ",
        )
    source = get_knowledge_object(conn, normalized_source_id)
    target = get_knowledge_object(conn, normalized_target_id)
    if source is None or target is None:
        return _blocked_merge_preview(
            index=index,
            action_type=action_type,
            reason="knowledge_object_not_found",
            source_exists=source is not None,
            target_exists=target is not None,
        )
    source_type = str(source.get("object_type", "") or "")
    target_type = str(target.get("object_type", "") or "")
    if source_type != target_type:
        return _blocked_merge_preview(
            index=index,
            action_type=action_type,
            reason="object_type_mismatch",
            source_object_type=source_type,
            target_object_type=target_type,
        )
    if source_type not in _MERGEABLE_OBJECT_TYPES:
        return _blocked_merge_preview(
            index=index,
            action_type=action_type,
            reason="object_type_not_mergeable",
            object_type=source_type,
        )
    source_refs = list(source.get("source_refs") or [])
    target_refs = list(target.get("source_refs") or [])
    return {
        "index": index,
        "action_type": action_type,
        "status": "ready",
        "source": {
            "knowledge_id": normalized_source_id,
            "title": str(source.get("title", "") or ""),
            "object_type": source_type,
            "authority_level": str(source.get("authority_level", "") or ""),
            "primary_topic": str(source.get("primary_topic", "") or ""),
            "governance_status": str(source.get("governance_status", "") or str(source.get("status", "") or "")),
            "source_ref_count": len(source_refs),
        },
        "target": {
            "knowledge_id": normalized_target_id,
            "title": str(target.get("title", "") or ""),
            "object_type": target_type,
            "authority_level": str(target.get("authority_level", "") or ""),
            "primary_topic": str(target.get("primary_topic", "") or ""),
            "governance_status": str(target.get("governance_status", "") or str(target.get("status", "") or "")),
            "source_ref_count": len(target_refs),
        },
        "expected_impact": {
            "source_will_be_deleted": True,
            "target_will_be_updated": True,
            "relations_remapped": True,
            "feedback_reassigned": True,
            "index_dirty_marked": True,
            "target_source_refs_will_absorb_source": True,
            "source_will_not_appear_as_standalone": True,
        },
    }


def _blocked_merge_preview(
    *,
    index: int,
    action_type: str,
    reason: str,
    **extra: Any,
) -> dict[str, Any]:
    result: dict[str, Any] = {
        "index": index,
        "action_type": action_type,
        "status": "blocked",
        "reason": reason,
    }
    result.update({k: v for k, v in extra.items() if v is not None})
    return result


def execute_approved_knowledge_merge_actions(
    db_path: str,
    *,
    request_id: str,
    reviewed_by: str,
    reason: str,
    actions: list[dict[str, Any]],
    max_retries: int = 3,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Execute approved CKR merge actions with receipt and idempotency."""
    current = (now or datetime.now(UTC)).astimezone().replace(microsecond=0)
    normalized_db_path = str(Path(str(db_path or "")).expanduser())
    normalized_request_id = str(request_id or "").strip()
    normalized_reviewed_by = str(reviewed_by or "").strip()
    normalized_reason = str(reason or "").strip()
    normalized_actions = [
        dict(item) for item in list(actions or []) if isinstance(item, dict)
    ]
    if not normalized_request_id:
        return {
            "status": "invalid_input",
            "mode": "execute",
            "applied_at": current.isoformat(),
            "reason": "request_id_required",
            "summary": {"action_count": 0, "success_count": 0, "failed_count": 0},
            "items": [],
        }
    if not normalized_reviewed_by:
        return {
            "status": "invalid_input",
            "mode": "execute",
            "applied_at": current.isoformat(),
            "reason": "reviewed_by_required",
            "summary": {"action_count": 0, "success_count": 0, "failed_count": 0},
            "items": [],
        }
    if not normalized_reason:
        return {
            "status": "invalid_input",
            "mode": "execute",
            "applied_at": current.isoformat(),
            "reason": "reason_required",
            "summary": {"action_count": 0, "success_count": 0, "failed_count": 0},
            "items": [],
        }
    if not normalized_actions:
        return {
            "status": "invalid_input",
            "mode": "execute",
            "applied_at": current.isoformat(),
            "reason": "actions_required",
            "summary": {"action_count": 0, "success_count": 0, "failed_count": 0},
            "items": [],
        }
    if not normalized_db_path or not Path(normalized_db_path).exists():
        return {
            "status": "unavailable",
            "mode": "execute",
            "applied_at": current.isoformat(),
            "reason": "knowledge_base_not_initialized",
            "summary": {"action_count": 0, "success_count": 0, "failed_count": 0},
            "items": [],
        }

    decision_fingerprint = _compute_merge_decision_fingerprint(
        actions=normalized_actions,
        reason=normalized_reason,
        reviewed_by=normalized_reviewed_by,
    )
    source_target_pairs: list[tuple[str, str]] = sorted(
        (
            str(a.get("source_id", "") or "").strip(),
            str(a.get("target_id", "") or "").strip(),
        )
        for a in normalized_actions
    )

    existing = _load_merge_receipt(normalized_db_path, request_id=normalized_request_id)
    if existing is not None:
        stored_fingerprint = str(
            (existing.get("receipt") or {}).get("decision_fingerprint") or ""
        )
        if stored_fingerprint and stored_fingerprint == decision_fingerprint:
            return {
                **existing,
                "idempotent_replay": True,
                "diagnostics": {
                    "normalized_request_id": normalized_request_id,
                    "decision_fingerprint": decision_fingerprint,
                },
            }
        return {
            "status": "request_id_conflict",
            "mode": "execute",
            "request_id": normalized_request_id,
            "reason": "request_fingerprint_mismatch",
            "detail": (
                "同一 request_id 但 actions/reason/reviewed_by 与已存储 receipt 不匹配。"
                "请使用新 request_id 或先确认已存储 action 的内容。"
            ),
            "diagnostics": {
                "normalized_request_id": normalized_request_id,
                "decision_fingerprint": decision_fingerprint,
                "stored_fingerprint": stored_fingerprint,
            },
            "stored_receipt": existing,
        }

    preview = preview_knowledge_merge_actions(
        normalized_db_path,
        actions=normalized_actions,
        now=current,
    )
    if str(preview.get("status") or "") != "ok":
        return preview

    receipt_id = f"knowledge-merge:{normalized_request_id}"
    results: list[dict[str, Any]] = []
    success_count = 0
    failed_count = 0

    with _open_write_db(normalized_db_path) as conn:
        def _execute_transaction() -> dict[str, Any]:
            nonlocal success_count, failed_count, results
            results = []
            success_count = 0
            failed_count = 0

            def _build_rolled_back_payload(*, failed_index: int) -> dict[str, Any]:
                rolled_back_items: list[dict[str, Any]] = []
                for index, action in enumerate(normalized_actions):
                    if index < len(results):
                        item = dict(results[index])
                        if str(item.get("status") or "") == "applied":
                            item["status"] = "rolled_back"
                            item["reason"] = "transaction_rolled_back"
                        rolled_back_items.append(item)
                        continue
                    rolled_back_items.append(
                        {
                            "index": index,
                            "action_type": str(action.get("action_type", "") or ""),
                            "status": "not_applied_due_to_transaction_rollback",
                            "source_id": str(action.get("source_id", "") or "").strip(),
                            "target_id": str(action.get("target_id", "") or "").strip(),
                            "reason": "transaction_rolled_back",
                        }
                    )
                return {
                    "status": "failed",
                    "mode": "execute",
                    "request_id": normalized_request_id,
                    "reviewed_by": normalized_reviewed_by,
                    "reason": normalized_reason,
                    "applied_at": current.isoformat(),
                    "summary": {
                        "action_count": len(normalized_actions),
                        "success_count": 0,
                        "failed_count": len(rolled_back_items),
                    },
                    "items": rolled_back_items,
                    "diagnostics": {
                        "normalized_request_id": normalized_request_id,
                        "decision_fingerprint": decision_fingerprint,
                        "receipt_stored": False,
                        "transaction_rolled_back": True,
                        "failed_action_index": failed_index,
                    },
                }

            conn.execute("BEGIN")
            try:
                for index, preview_item in enumerate(list(preview.get("items") or [])):
                    action = normalized_actions[index]
                    if preview_item["status"] != "ready":
                        failed_count += 1
                        results.append(
                            {
                                "index": index,
                                "action_type": str(action.get("action_type", "") or ""),
                                "status": "failed",
                                "reason": str(preview_item.get("reason") or "preview_blocked"),
                            }
                        )
                        continue

                    source_id = str(action.get("source_id", "") or "").strip()
                    target_id = str(action.get("target_id", "") or "").strip()
                    merge_note = str(action.get("operator_note", "") or "").strip()

                    applied = _apply_merge_on_conn(
                        conn,
                        source_id=source_id,
                        target_id=target_id,
                        merged_by=normalized_reviewed_by,
                        merge_note=merge_note,
                        now=current,
                    )

                    if str(applied.get("status") or "") in ("ok",):
                        success_count += 1
                        results.append(
                            {
                                "index": index,
                                "action_type": "merge",
                                "status": "applied",
                                "source_id": source_id,
                                "target_id": target_id,
                                "result": applied,
                            }
                        )
                    else:
                        failed_count += 1
                        results.append(
                            {
                                "index": index,
                                "action_type": "merge",
                                "status": "failed",
                                "source_id": source_id,
                                "target_id": target_id,
                                "reason": str(applied.get("reason") or applied.get("status") or "merge_failed"),
                                "result": applied,
                            }
                        )
                        conn.rollback()
                        return _build_rolled_back_payload(failed_index=index)

                txn_status = "ok" if failed_count == 0 else "partial"
                payload = {
                    "status": txn_status,
                    "mode": "execute",
                    "request_id": normalized_request_id,
                    "reviewed_by": normalized_reviewed_by,
                    "reason": normalized_reason,
                    "applied_at": current.isoformat(),
                    "summary": {
                        "action_count": len(normalized_actions),
                        "success_count": success_count,
                        "failed_count": failed_count,
                    },
                    "receipt": {
                        "receipt_id": receipt_id,
                        "request_id": normalized_request_id,
                        "reviewed_by": normalized_reviewed_by,
                        "reason": normalized_reason,
                        "applied_at": current.isoformat(),
                        "status": txn_status,
                        "decision_fingerprint": decision_fingerprint,
                        "requested_source_target_pairs": [list(pair) for pair in source_target_pairs],
                    },
                    "items": list(results),
                    "diagnostics": {
                        "normalized_request_id": normalized_request_id,
                        "decision_fingerprint": decision_fingerprint,
                        "receipt_stored": False,
                        "transaction_rolled_back": False,
                    },
                }
                _store_merge_receipt(
                    conn,
                    receipt_id=receipt_id,
                    request_id=normalized_request_id,
                    reviewed_by=normalized_reviewed_by,
                    reason=normalized_reason,
                    applied_at=current.isoformat(),
                    status=txn_status,
                    payload=payload,
                    decision_fingerprint=decision_fingerprint,
                    requested_source_target_pairs=source_target_pairs,
                )
                payload["diagnostics"]["receipt_stored"] = True
                conn.commit()
                return payload
            except Exception:
                conn.rollback()
                raise

        if max_retries > 1:
            return _retry_on_database_locked(
                normalized_db_path,
                operation=_execute_transaction,
                max_retries=max_retries,
                worker="merge_assistant",
                stage="execute_approved_merge",
            )
        else:
            return _execute_transaction()


def inspect_knowledge_merge_action_receipts(
    db_path: str,
    *,
    request_id: str = "",
    limit: int = 20,
) -> dict[str, Any]:
    """Read CKR merge action receipts from knowledge_governance_receipts."""
    normalized_db_path = str(Path(str(db_path or "")).expanduser())
    if not normalized_db_path or not Path(normalized_db_path).exists():
        return {
            "status": "unavailable",
            "reason": "knowledge_base_not_initialized",
            "count": 0,
            "items": [],
        }
    normalized_request_id = str(request_id or "").strip()
    normalized_limit = max(int(limit or 20), 1)
    try:
        with _open_read_db(normalized_db_path) as conn:
            if normalized_request_id:
                row = conn.execute(
                    """
                    SELECT payload_json
                    FROM knowledge_governance_receipts
                    WHERE receipt_id LIKE 'knowledge-merge:%'
                      AND request_id = ?
                    LIMIT 1
                    """,
                    (normalized_request_id,),
                ).fetchone()
                items: list[dict[str, Any]] = []
                if row is not None:
                    raw = json.loads(str(row[0] or "{}") or "{}")
                    items = [dict(raw) if isinstance(raw, dict) else {}]
                return {"status": "ok", "count": len(items), "items": items}
            rows = conn.execute(
                """
                SELECT payload_json
                FROM knowledge_governance_receipts
                WHERE receipt_id LIKE 'knowledge-merge:%'
                ORDER BY created_at DESC, receipt_id DESC
                LIMIT ?
                """,
                (normalized_limit,),
            ).fetchall()
    except sqlite3.OperationalError as exc:
        if "no such table" not in str(exc):
            raise
        return {
            "status": "degraded",
            "reason": "knowledge_governance_receipts_not_ready",
            "count": 0,
            "items": [],
        }
    parsed: list[dict[str, Any]] = []
    for row in rows:
        raw = json.loads(str(row[0] or "{}") or "{}")
        parsed.append(dict(raw) if isinstance(raw, dict) else {})
    return {"status": "ok", "count": len(parsed), "items": parsed}
