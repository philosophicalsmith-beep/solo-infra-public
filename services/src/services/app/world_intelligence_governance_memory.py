"""Governance ledger reading and distilled memory helpers for world intelligence."""

from __future__ import annotations

import json
from typing import Any, Callable

from services.app.intelligence.ingest import connect_world_intelligence_db, init_world_intelligence_tables
from services.app.world_intelligence_models import format_dt, stable_source_item_id


DistillRunner = Callable[[list[dict[str, Any]]], list[dict[str, Any]]]


def list_world_intel_manual_corrections(
    db_path: str,
    *,
    limit: int = 20,
    unsuperseded_only: bool = False,
) -> list[dict[str, Any]]:
    init_world_intelligence_tables(db_path)
    where_clause = "WHERE COALESCE(superseded_by_correction_id, '') = ''" if unsuperseded_only else ""
    with connect_world_intelligence_db(db_path, read_only=True) as conn:
        rows = conn.execute(
            f"""
            SELECT correction_id, operation_type, source_event_id, target_event_id,
                   source_title, target_title, source_story_key, target_story_key,
                   operator, reason, candidate_snapshot_json, before_state_json,
                   after_state_json, superseded_by_correction_id, idempotency_key, created_at
            FROM world_intel_manual_corrections
            {where_clause}
            ORDER BY created_at DESC
            LIMIT ?
            """,
            (max(int(limit or 0), 1),),
        ).fetchall()
    return [
        {
            "correction_id": str(row[0] or ""),
            "operation_type": str(row[1] or ""),
            "source_event_id": str(row[2] or ""),
            "target_event_id": str(row[3] or ""),
            "source_title": str(row[4] or ""),
            "target_title": str(row[5] or ""),
            "source_story_key": str(row[6] or ""),
            "target_story_key": str(row[7] or ""),
            "operator": str(row[8] or ""),
            "reason": str(row[9] or ""),
            "candidate_snapshot": _loads_json_object(row[10], fallback={}),
            "before_state": _loads_json_object(row[11], fallback={}),
            "after_state": _loads_json_object(row[12], fallback={}),
            "superseded_by_correction_id": str(row[13] or ""),
            "idempotency_key": str(row[14] or ""),
            "created_at": str(row[15] or ""),
        }
        for row in rows
    ]


def write_world_intel_governance_memories(
    db_path: str,
    *,
    memories: list[dict[str, Any]],
    now: str | None = None,
) -> dict[str, Any]:
    init_world_intelligence_tables(db_path)
    timestamp = format_dt(now)
    written = 0
    memory_ids: list[str] = []
    with connect_world_intelligence_db(db_path) as conn:
        for memory in list(memories or []):
            memory_kind = str(memory.get("memory_kind") or "").strip()
            scope_key = str(memory.get("scope_key") or "").strip()
            summary_text = str(memory.get("summary_text") or "").strip()
            if not memory_kind or not summary_text:
                continue
            source_correction_ids = [
                str(item or "").strip()
                for item in list(memory.get("source_correction_ids") or [])
                if str(item or "").strip()
            ]
            existing = conn.execute(
                """
                SELECT memory_id
                FROM world_intel_governance_memory
                WHERE memory_kind = ? AND scope_key = ?
                ORDER BY updated_at DESC, created_at DESC, memory_id DESC
                LIMIT 1
                """,
                (memory_kind, scope_key),
            ).fetchone()
            memory_id = str(
                memory.get("memory_id")
                or (existing[0] if existing is not None else "")
                or f"wgm_{stable_source_item_id('world-intel-governance-memory', scope_key, memory_kind, summary_text)}"
            ).strip()
            payload = (
                memory_id,
                memory_kind,
                scope_key,
                summary_text,
                json.dumps(source_correction_ids, ensure_ascii=False, sort_keys=True),
                str(memory.get("confidence") or "mid").strip() or "mid",
                str(memory.get("status") or "active").strip() or "active",
                timestamp,
                timestamp,
            )
            if existing is None:
                conn.execute(
                    """
                    INSERT INTO world_intel_governance_memory (
                        memory_id, memory_kind, scope_key, summary_text,
                        source_correction_ids_json, confidence, status,
                        created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    payload,
                )
            else:
                conn.execute(
                    """
                    UPDATE world_intel_governance_memory
                    SET memory_kind = ?,
                        scope_key = ?,
                        summary_text = ?,
                        source_correction_ids_json = ?,
                        confidence = ?,
                        status = ?,
                        updated_at = ?
                    WHERE memory_id = ?
                    """,
                    (
                        memory_kind,
                        scope_key,
                        summary_text,
                        json.dumps(source_correction_ids, ensure_ascii=False, sort_keys=True),
                        str(memory.get("confidence") or "mid").strip() or "mid",
                        str(memory.get("status") or "active").strip() or "active",
                        timestamp,
                        memory_id,
                    ),
                )
            written += 1
            memory_ids.append(memory_id)
        conn.commit()
    return {"memory_written": written, "memory_ids": memory_ids}


def list_active_world_intel_governance_memories(db_path: str, *, limit: int = 8) -> list[dict[str, Any]]:
    init_world_intelligence_tables(db_path)
    with connect_world_intelligence_db(db_path, read_only=True) as conn:
        rows = conn.execute(
            """
            SELECT memory_id, memory_kind, scope_key, summary_text,
                   source_correction_ids_json, confidence, status, created_at, updated_at
            FROM world_intel_governance_memory
            WHERE status = 'active'
            ORDER BY updated_at DESC, created_at DESC, memory_id DESC
            LIMIT ?
            """,
            (max(int(limit or 0), 1),),
        ).fetchall()
    return [
        {
            "memory_id": str(row[0] or ""),
            "memory_kind": str(row[1] or ""),
            "scope_key": str(row[2] or ""),
            "summary_text": str(row[3] or ""),
            "source_correction_ids": _loads_json_array(row[4]),
            "confidence": str(row[5] or "mid"),
            "status": str(row[6] or "active"),
            "created_at": str(row[7] or ""),
            "updated_at": str(row[8] or ""),
        }
        for row in rows
    ]


def load_world_intel_governance_memory_context(db_path: str, *, limit: int = 8) -> list[dict[str, Any]]:
    return list_active_world_intel_governance_memories(db_path, limit=limit)


def distill_world_intel_governance_memory(
    db_path: str,
    *,
    limit: int = 100,
    distill_runner: DistillRunner | None = None,
    now: str | None = None,
) -> dict[str, Any]:
    corrections = list_world_intel_manual_corrections(
        db_path,
        limit=max(int(limit or 0), 1),
        unsuperseded_only=True,
    )
    runner = distill_runner or default_world_intel_governance_memory_distill_runner
    memories = list(runner(corrections) or [])
    write_result = write_world_intel_governance_memories(db_path, memories=memories, now=now)
    return {
        "correction_count": len(corrections),
        "memory_written": int(write_result.get("memory_written") or 0),
        "memory_ids": list(write_result.get("memory_ids") or []),
    }


def default_world_intel_governance_memory_distill_runner(corrections: list[dict[str, Any]]) -> list[dict[str, Any]]:
    grouped: dict[tuple[str, str, str], list[dict[str, Any]]] = {}
    for correction in list(corrections or []):
        operation_type = str(correction.get("operation_type") or "").strip()
        reason = str(correction.get("reason") or "").strip()
        source_title = str(correction.get("source_title") or "").strip()
        target_title = str(correction.get("target_title") or "").strip()
        if not operation_type:
            continue
        if operation_type in {"merge", "relink"} and reason:
            scope_key = reason
        elif operation_type == "reclassify" and reason:
            scope_key = reason
        else:
            scope_key = "|".join(item for item in [source_title, target_title] if item)[:120]
        key = (operation_type, scope_key, reason)
        grouped.setdefault(key, []).append(dict(correction))

    memories: list[dict[str, Any]] = []
    for (operation_type, scope_key, reason), items in sorted(
        grouped.items(),
        key=lambda item: (-len(item[1]), item[0][0], item[0][1]),
    ):
        if len(items) < 2:
            continue
        source_ids = [str(item.get("correction_id") or "") for item in items if str(item.get("correction_id") or "")]
        summary_text = _build_memory_summary(
            operation_type=operation_type,
            scope_key=scope_key,
            reason=reason,
            samples=items[:2],
            sample_count=len(items),
        )
        if not summary_text:
            continue
        memories.append(
            {
                "memory_kind": f"{operation_type}_preference",
                "scope_key": scope_key or operation_type,
                "summary_text": summary_text,
                "source_correction_ids": source_ids,
                "confidence": "mid" if len(items) < 3 else "high",
                "status": "active",
            }
        )
        if len(memories) >= 8:
            break
    return memories


def _build_memory_summary(
    *,
    operation_type: str,
    scope_key: str,
    reason: str,
    samples: list[dict[str, Any]],
    sample_count: int,
) -> str:
    first = dict(samples[0] or {}) if samples else {}
    source_title = str(first.get("source_title") or "").strip()
    target_title = str(first.get("target_title") or "").strip()
    if operation_type == "merge":
        if reason:
            return f"人工多次按“{reason}”将相近线索并为同一事件；在线治理应优先参考这一口径。"
        if source_title and target_title:
            return f"人工多次将类似“{source_title} / {target_title}”的线索判为同一事件，应优先合并。"
    if operation_type == "relink":
        if reason:
            return f"人工多次按“{reason}”将线索改挂为旧事件增量；遇到相同口径时优先走增量关联。"
        if source_title and target_title:
            return f"人工多次将类似“{source_title}”判为“{target_title}”的增量进展。"
    if operation_type == "reclassify":
        if reason:
            return f"人工多次按“{reason}”进行重分类；后续分类应优先遵循这一偏好。"
        if target_title:
            return f"人工多次做出类似“{target_title}”的重分类调整，应优先遵循。"
    return f"人工在相同主题下已有 {sample_count} 次一致修正，应优先遵循该治理偏好。"


def _loads_json_object(raw_value: Any, *, fallback: dict[str, Any]) -> dict[str, Any]:
    try:
        parsed = json.loads(str(raw_value or "{}"))
    except (TypeError, ValueError, json.JSONDecodeError):
        return dict(fallback)
    return dict(parsed) if isinstance(parsed, dict) else dict(fallback)


def _loads_json_array(raw_value: Any) -> list[str]:
    try:
        parsed = json.loads(str(raw_value or "[]"))
    except (TypeError, ValueError, json.JSONDecodeError):
        return []
    if not isinstance(parsed, list):
        return []
    return [str(item or "").strip() for item in parsed if str(item or "").strip()]
