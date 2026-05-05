"""Governance suggestion advisory layer (P3, suggestion-only).

铁律：
- 任何 suggestion 都只是 "建议"，不会自动执行 merge / dismiss / resolve / relink。
- LLM 在本模块只是 *可选* 的 callable，默认不接；接入也只产 suggestion。
- 所有写操作必须落 audit（generator / model_version / input_hash / output_hash）。
- 表 world_intel_governance_suggestions 在 (generator, subject_id, input_hash)
  上唯一，保证同输入幂等：重复跑 baseline 或 LLM 不会爆表。

LLM advisor 接入方式（重要）：
- 不新增独立 worker，不挂 systemd / cron。
- generate_llm_duplicate_suggestion(...) 是 *现有* world intelligence governance
  worker 或外部 shadow driver 的 advisory step，由它们决定何时调用、调用哪个
  candidate。本模块只负责落库 suggestion。
- LLM 故障 / 异常一律视作未生成（drop），绝不阻塞主链。
- 任何调用方都禁止把 suggestion.recommended_action 直接转换成 merge /
  dismiss / resolve / relink；那些动作必须人工通过 Agent 驾驶舱或 manual_ops CLI 执行。

subject_type / subject_id 设计：
- 第一版 subject_type = "duplicate_candidate"，subject_id = candidate_id。
- 后续可扩展到 "event"、"merge_pair" 等。

recommended_action 取值：merge | dismiss | relink | keep_observing | rewrite_summary
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from datetime import datetime
from typing import Any, Callable

from services.app.world_intelligence_duplicate_candidates import (
    list_world_intel_duplicate_candidates,
)
from services.app.world_intelligence_ingest import (
    connect_world_intelligence_db,
    init_world_intelligence_tables,
)

BASELINE_GENERATOR = "baseline_duplicate_rule_v1"
LLM_GENERATOR_DEFAULT = "llm_duplicate_advisor_v1"

# Statuses that must never be re-asked / overwritten by the LLM advisor.
LLM_ADVISOR_FROZEN_STATUSES = ("accepted", "rejected")

# Score thresholds for baseline rule.
_AUTO_MERGE_HINT_THRESHOLD = 0.85
_KEEP_OBSERVING_FLOOR = 0.72


def _now(now: datetime | None) -> datetime:
    return now or datetime.utcnow()


def _format_dt(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%S")


def _input_hash(payload: dict[str, Any]) -> str:
    blob = json.dumps(payload, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:32]


def _output_hash(reason: str, action: str, refs: list[dict[str, Any]]) -> str:
    blob = json.dumps({"reason": reason, "action": action, "refs": refs},
                      sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:32]


def record_governance_suggestion(
    db_path: str,
    *,
    subject_type: str,
    subject_id: str,
    recommended_action: str,
    reason: str,
    source_refs: list[dict[str, Any]] | None = None,
    generator: str,
    model_version: str = "",
    input_payload: dict[str, Any] | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """幂等地写入一条 suggestion；同 (generator, subject_id, input_hash) 复用既有行。"""
    init_world_intelligence_tables(db_path)
    refs = list(source_refs or [])
    in_hash = _input_hash(input_payload or {"subject_id": subject_id})
    out_hash = _output_hash(reason, recommended_action, refs)
    now_dt = _format_dt(_now(now))
    suggestion_id = f"{generator}:{subject_id}:{in_hash}"
    conn = connect_world_intelligence_db(db_path)
    try:
        conn.execute("BEGIN IMMEDIATE")
        try:
            conn.execute(
                """
                INSERT INTO world_intel_governance_suggestions
                  (suggestion_id, subject_type, subject_id, recommended_action,
                   reason, source_refs_json, status, generator, model_version,
                   input_hash, output_hash, created_at, updated_at, operator_action_json)
                VALUES (?, ?, ?, ?, ?, ?, 'suggested', ?, ?, ?, ?, ?, ?, '{}')
                ON CONFLICT(generator, subject_id, input_hash) DO UPDATE SET
                    recommended_action = CASE WHEN status IN ('accepted','rejected')
                        THEN recommended_action ELSE excluded.recommended_action END,
                    reason = CASE WHEN status IN ('accepted','rejected')
                        THEN reason ELSE excluded.reason END,
                    source_refs_json = CASE WHEN status IN ('accepted','rejected')
                        THEN source_refs_json ELSE excluded.source_refs_json END,
                    output_hash = CASE WHEN status IN ('accepted','rejected')
                        THEN output_hash ELSE excluded.output_hash END,
                    updated_at = CASE WHEN status IN ('accepted','rejected')
                        THEN updated_at ELSE excluded.updated_at END
                """,
                (suggestion_id, subject_type, subject_id, recommended_action,
                 reason, json.dumps(refs, ensure_ascii=False), generator,
                 model_version, in_hash, out_hash, now_dt, now_dt),
            )
            conn.commit()
            row = conn.execute(
                "SELECT suggestion_id, subject_type, subject_id, recommended_action, "
                "reason, source_refs_json, status, generator, model_version, "
                "input_hash, output_hash, created_at, updated_at "
                "FROM world_intel_governance_suggestions WHERE suggestion_id = ?",
                (suggestion_id,),
            ).fetchone()
        except Exception:
            conn.rollback()
            raise
    finally:
        conn.close()
    if row is None:
        # Should not happen — UPSERT guarantees presence — but defensive.
        return {
            "suggestion_id": suggestion_id,
            "subject_type": subject_type,
            "subject_id": subject_id,
            "recommended_action": recommended_action,
            "reason": reason,
            "source_refs": refs,
            "status": "suggested",
            "generator": generator,
            "model_version": model_version,
            "input_hash": in_hash,
            "output_hash": out_hash,
            "created_at": now_dt,
            "updated_at": now_dt,
        }
    try:
        stored_refs = json.loads(row[5] or "[]")
    except Exception:
        stored_refs = []
    return {
        "suggestion_id": row[0],
        "subject_type": row[1],
        "subject_id": row[2],
        "recommended_action": row[3],
        "reason": row[4],
        "source_refs": stored_refs,
        "status": row[6],
        "generator": row[7],
        "model_version": row[8],
        "input_hash": row[9],
        "output_hash": row[10],
        "created_at": row[11],
        "updated_at": row[12],
    }


def list_governance_suggestions(
    db_path: str,
    *,
    subject_type: str | None = None,
    subject_id: str | None = None,
    status: str | None = "suggested",
    limit: int = 50,
) -> list[dict[str, Any]]:
    init_world_intelligence_tables(db_path)
    sql = "SELECT * FROM world_intel_governance_suggestions WHERE 1=1"
    params: list[Any] = []
    if subject_type:
        sql += " AND subject_type = ?"
        params.append(subject_type)
    if subject_id:
        sql += " AND subject_id = ?"
        params.append(subject_id)
    if status:
        sql += " AND status = ?"
        params.append(status)
    sql += " ORDER BY updated_at DESC LIMIT ?"
    params.append(int(limit))
    conn = connect_world_intelligence_db(db_path)
    try:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(sql, params).fetchall()
    finally:
        conn.close()
    out = []
    for r in rows:
        d = dict(r)
        try:
            d["source_refs"] = json.loads(d.pop("source_refs_json") or "[]")
        except Exception:
            d["source_refs"] = []
        try:
            d["operator_action"] = json.loads(d.pop("operator_action_json") or "{}")
        except Exception:
            d["operator_action"] = {}
        out.append(d)
    return out


def _mark_status(
    db_path: str,
    suggestion_id: str,
    *,
    new_status: str,
    actor: str,
    note: str = "",
    now: datetime | None = None,
) -> dict[str, Any]:
    now_dt = _format_dt(_now(now))
    conn = connect_world_intelligence_db(db_path)
    try:
        conn.execute("BEGIN IMMEDIATE")
        try:
            row = conn.execute(
                "SELECT operator_action_json FROM world_intel_governance_suggestions "
                "WHERE suggestion_id = ?",
                (suggestion_id,),
            ).fetchone()
            if not row:
                conn.rollback()
                raise LookupError(f"suggestion {suggestion_id} not found")
            try:
                action_log = json.loads(row[0] or "{}")
            except Exception:
                action_log = {}
            history = list(action_log.get("history") or [])
            history.append({"action": new_status, "actor": actor, "note": note, "at": now_dt})
            action_log["history"] = history
            action_log["last_action"] = {"action": new_status, "actor": actor, "at": now_dt}
            conn.execute(
                "UPDATE world_intel_governance_suggestions "
                "SET status = ?, operator_action_json = ?, updated_at = ? "
                "WHERE suggestion_id = ?",
                (new_status, json.dumps(action_log, ensure_ascii=False), now_dt, suggestion_id),
            )
            conn.commit()
        except Exception:
            conn.rollback()
            raise
    finally:
        conn.close()
    return {"suggestion_id": suggestion_id, "status": new_status, "updated_at": now_dt}


def mark_suggestion_accepted(db_path: str, suggestion_id: str, *, actor: str,
                             note: str = "", now: datetime | None = None) -> dict[str, Any]:
    return _mark_status(db_path, suggestion_id, new_status="accepted",
                        actor=actor, note=note, now=now)


def mark_suggestion_rejected(db_path: str, suggestion_id: str, *, actor: str,
                             note: str = "", now: datetime | None = None) -> dict[str, Any]:
    return _mark_status(db_path, suggestion_id, new_status="rejected",
                        actor=actor, note=note, now=now)


def generate_baseline_duplicate_suggestions(
    db_path: str,
    *,
    limit: int = 100,
    now: datetime | None = None,
) -> dict[str, Any]:
    """根据 open duplicate candidates 用确定性规则生成建议。

    规则（V1）：
      - score >= 0.85 → recommend "merge"
      - 0.72 <= score < 0.85 → recommend "keep_observing"
      - score < 0.72 → 不建议（不应该出现，open 阈值已是 0.72）
    """
    candidates = list_world_intel_duplicate_candidates(db_path, status="open", limit=limit)
    written = 0
    skipped = 0
    for cand in candidates:
        score = float(cand.get("score") or 0.0)
        candidate_id = str(cand.get("candidate_id") or "")
        if not candidate_id:
            skipped += 1
            continue
        if score >= _AUTO_MERGE_HINT_THRESHOLD:
            action = "merge"
            reason = (
                f"deterministic baseline: score={score:.3f} 高度相似，"
                f"建议人工确认后合并到主线事件 {cand.get('target_event_id')}。"
            )
        elif score >= _KEEP_OBSERVING_FLOOR:
            action = "keep_observing"
            reason = (
                f"deterministic baseline: score={score:.3f} 中等相似，"
                "建议保持观察，等待更多来源或更新后再决定合并/解除。"
            )
        else:
            skipped += 1
            continue
        record_governance_suggestion(
            db_path,
            subject_type="duplicate_candidate",
            subject_id=candidate_id,
            recommended_action=action,
            reason=reason,
            source_refs=[
                {"kind": "event", "event_id": cand.get("source_event_id")},
                {"kind": "event", "event_id": cand.get("target_event_id")},
            ],
            generator=BASELINE_GENERATOR,
            model_version="v1",
            input_payload={
                "candidate_id": candidate_id,
                "score": round(score, 3),
                "source_event_id": cand.get("source_event_id"),
                "target_event_id": cand.get("target_event_id"),
            },
            now=now,
        )
        written += 1
    return {"written": written, "skipped": skipped, "considered": len(candidates)}


def generate_llm_duplicate_suggestion(
    db_path: str,
    candidate: dict[str, Any],
    *,
    llm_callable: Callable[[dict[str, Any]], dict[str, Any]] | None,
    generator: str = LLM_GENERATOR_DEFAULT,
    model_version: str = "",
    evidence_digest: str = "",
    allowed_source_refs: dict[str, Any] | None = None,
    now: datetime | None = None,
) -> dict[str, Any] | None:
    """LLM 注入点：传入 callable 即调用，未传则 no-op 返回 None。

    **不是独立 worker**：本函数应由现有的 world intelligence governance worker
    或外部 shadow driver 在已有调度节奏中调用，不要再新增 systemd unit / cron。
    callable 入参为 candidate payload，期望返回:
      {"recommended_action": str, "reason": str, "source_refs": [...]}
    任意异常一律视作未生成（不写入），避免 LLM 故障污染 advisory 层 / 阻塞主链。
    返回的 suggestion 仅作为 advisory 落库；调用方必须靠人类通过 Agent 驾驶舱 accept /
    reject，不允许把 recommended_action 当作可执行动作。

    Determinism 注意：
    - `evidence_digest` 必须由调用方在 LLM 调用之前 deterministic 计算，并与
      `compute_llm_advisor_input_hash(candidate, evidence_digest=...)` 使用同一个
      值，否则 pre-call dedup 与 record input_hash 会不一致。LLM 返回的
      `evidence_digest` 字段一律忽略（不能让 LLM 影响输入身份）。
    - `allowed_source_refs` 为白名单：仅保留含合法 event_id（限定为
      candidate.source_event_id / target_event_id）或 url（必须出现在白名单
      url 集合中）的 ref；不合法 ref 被丢弃，避免 LLM 编造来源落库。
    """
    if llm_callable is None:
        return None
    candidate_id = str(candidate.get("candidate_id") or "")
    if not candidate_id:
        return None
    try:
        result = llm_callable(dict(candidate))
    except Exception:
        return None
    if not isinstance(result, dict):
        return None
    action = str(result.get("recommended_action") or "").strip()
    if action not in {"merge", "dismiss", "relink", "keep_observing", "rewrite_summary"}:
        return None
    reason = str(result.get("reason") or "").strip()
    raw_refs = list(result.get("source_refs") or [])
    refs = _filter_advisor_source_refs(raw_refs, allowlist=allowed_source_refs or {})
    return record_governance_suggestion(
        db_path,
        subject_type="duplicate_candidate",
        subject_id=candidate_id,
        recommended_action=action,
        reason=reason,
        source_refs=refs,
        generator=generator,
        model_version=model_version,
        input_payload=build_llm_advisor_input_payload(
            candidate, evidence_digest=evidence_digest
        ),
        now=now,
    )


def _filter_advisor_source_refs(
    refs: list[Any],
    *,
    allowlist: dict[str, Any],
) -> list[dict[str, Any]]:
    """Field-level sanitize of LLM-returned source_refs against the allowlist.

    Allowlist shape:
      {"event_ids": {"<id>", ...}, "urls": {"<url>", ...}}

    Per-field rules:
      - `event_id`: kept iff in allowed_event_ids; otherwise the field is
        scrubbed (set to ""), but the ref survives if `url` is still legal.
      - `url`:      kept iff in allowed_urls; otherwise scrubbed (""), but
        the ref survives if `event_id` is still legal.
      - The whole ref is dropped only when both `event_id` and `url` are
        either missing or fail the allowlist (i.e. nothing verifiable left).
      - Non-dict refs are dropped (LLM is not allowed to invent free-form
        sources).
    Other fields (e.g. `note`, `kind`) are passed through on surviving refs.
    """
    allowed_event_ids = {str(item).strip() for item in allowlist.get("event_ids") or () if str(item).strip()}
    allowed_urls = {str(item).strip() for item in allowlist.get("urls") or () if str(item).strip()}
    kept: list[dict[str, Any]] = []
    for ref in refs:
        if not isinstance(ref, dict):
            continue
        sanitized = dict(ref)
        event_id = str(sanitized.get("event_id") or "").strip()
        url = str(sanitized.get("url") or "").strip()
        event_id_valid = bool(event_id) and event_id in allowed_event_ids
        url_valid = bool(url) and url in allowed_urls
        if not event_id_valid and not url_valid:
            continue
        if not event_id_valid and "event_id" in sanitized:
            sanitized["event_id"] = ""
        if not url_valid and "url" in sanitized:
            sanitized["url"] = ""
        kept.append(sanitized)
    return kept


def build_llm_advisor_input_payload(
    candidate: dict[str, Any],
    *,
    evidence_digest: str = "",
) -> dict[str, Any]:
    """Stable input payload used both for `record_governance_suggestion` and for
    pre-call dedup. Keep this in sync with the dict passed to `_input_hash` in
    `generate_llm_duplicate_suggestion`."""
    return {
        "candidate_id": str(candidate.get("candidate_id") or ""),
        "score": round(float(candidate.get("score") or 0.0), 3),
        "source_event_id": candidate.get("source_event_id"),
        "target_event_id": candidate.get("target_event_id"),
        "candidate_reason": candidate.get("reason") or candidate.get("reason_json"),
        "evidence_digest": evidence_digest,
    }


def compute_llm_advisor_input_hash(
    candidate: dict[str, Any],
    *,
    evidence_digest: str = "",
) -> str:
    """Pre-LLM input hash used by the worker advisor stage to skip wasted calls."""
    return _input_hash(
        build_llm_advisor_input_payload(candidate, evidence_digest=evidence_digest)
    )


def find_existing_advisor_suggestion(
    db_path: str,
    *,
    candidate_id: str,
    generator: str = LLM_GENERATOR_DEFAULT,
    input_hash: str | None = None,
) -> dict[str, Any] | None:
    """Return the most recently updated suggestion row for (generator, subject_id),
    optionally constrained to a specific input_hash. Used by the worker advisor
    stage to avoid wasted LLM calls and to honour accepted/rejected freeze."""
    init_world_intelligence_tables(db_path)
    sql = (
        "SELECT suggestion_id, status, input_hash, recommended_action, "
        "       generator, updated_at "
        "FROM world_intel_governance_suggestions "
        "WHERE generator = ? AND subject_id = ?"
    )
    params: list[Any] = [generator, candidate_id]
    if input_hash:
        sql += " AND input_hash = ?"
        params.append(input_hash)
    sql += " ORDER BY updated_at DESC LIMIT 1"
    conn = connect_world_intelligence_db(db_path, read_only=True)
    try:
        row = conn.execute(sql, params).fetchone()
    finally:
        conn.close()
    if row is None:
        return None
    return {
        "suggestion_id": row[0],
        "status": row[1],
        "input_hash": row[2],
        "recommended_action": row[3],
        "generator": row[4],
        "updated_at": row[5],
    }
