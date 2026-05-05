"""Deterministic duplicate candidate queue for world intelligence trust read model.

第一版只做规则化、可重放的相似度评分，不依赖 LLM。
- refresh: 在最近窗口内对活跃事件两两打分，命中阈值即写入 open candidate
- list / mark_resolved / mark_dismissed: 给前台和治理面提供读写接口
- 评分严格依赖 (main_category, primary_geo, title_cn 相似度, 时间窗, 来源 url 重叠) 等可计算输入
"""

from __future__ import annotations

from datetime import datetime, timedelta
from difflib import SequenceMatcher
import hashlib
import json
import sqlite3
from typing import Any
from urllib.parse import urlparse

from services.app.intelligence.ingest import (
    connect_world_intelligence_db,
    init_world_intelligence_tables,
)
from services.app.world_intelligence_models import (
    extract_keywords,
    format_dt,
    normalize_text,
    parse_dt,
    utc_now,
)


# 阈值与权重 — V2 增强：加入实体/关键词/锚点重叠，覆盖中文改写召回不足
DUPLICATE_OPEN_THRESHOLD: float = 0.72
DUPLICATE_DEBUG_THRESHOLD: float = 0.60

_TITLE_WEIGHT = 0.40
_CATEGORY_WEIGHT = 0.18
_GEO_WEIGHT = 0.14
_TIME_NEAR_WEIGHT = 0.12
_TIME_SAME_DAY_WEIGHT = 0.06
_URL_OVERLAP_WEIGHT = 0.14
_LOW_SOURCE_HIGH_TITLE_BONUS = 0.06
_ENTITY_WEIGHT = 0.12
_KEYWORD_WEIGHT = 0.10
_ANCHOR_WEIGHT = 0.08

# 同义锚点归一化：将中文改写/简称映射到统一 anchor
_ANCHOR_SYNONYM_MAP: dict[str, str] = {
    "伊朗战争": "伊朗冲突",
    "伊朗核问题": "伊朗冲突",
    "伊朗核协议": "伊朗冲突",
    "伊朗制裁": "伊朗冲突",
    "霍尔木兹": "霍尔木兹海峡",
    "海峡封锁": "霍尔木兹海峡",
    "波斯湾": "波斯湾地区",
    "阿联酋": "阿联酋/OPEC",
    "OPEC": "阿联酋/OPEC",
    "欧佩克": "阿联酋/OPEC",
    "原油": "原油/能源",
    "能源出口": "原油/能源",
    "原油出口": "原油/能源",
    "物流走廊": "物流走廊/供应链",
    "供应链": "物流走廊/供应链",
    "访华": "访华行程",
    "访华行程": "访华行程",
    "推迟访华": "访华行程",
    "取消访华": "访华行程",
    "确认访问": "访华行程",
}

_RECALL_KEYWORD_LIMIT = 10


def _ensure_duplicate_candidate_table(db_path: str) -> None:
    """虽然 init_world_intelligence_tables 已经覆盖该表，这里保留独立调用以确保幂等。"""
    init_world_intelligence_tables(db_path)


def _stable_pair(event_a: str, event_b: str) -> tuple[str, str] | None:
    a = str(event_a or "").strip()
    b = str(event_b or "").strip()
    if not a or not b or a == b:
        return None
    if a < b:
        return (a, b)
    return (b, a)


def _candidate_id(source_event_id: str, target_event_id: str) -> str:
    seed = f"{source_event_id}|{target_event_id}"
    return "wid_" + hashlib.sha1(seed.encode("utf-8")).hexdigest()[:14]


def _normalize_url(url: str | None) -> str:
    raw = str(url or "").strip()
    if not raw:
        return ""
    parsed = urlparse(raw)
    netloc = (parsed.netloc or "").lower().removeprefix("www.")
    path = (parsed.path or "/").rstrip("/") or "/"
    return f"{netloc}{path}"


def _title_similarity(left: str, right: str) -> float:
    a = normalize_text(left)
    b = normalize_text(right)
    if not a or not b:
        return 0.0
    return SequenceMatcher(None, a, b).ratio()


def _safe_parse_dt(value: str | None) -> datetime | None:
    text = str(value or "").strip()
    if not text:
        return None
    try:
        return parse_dt(text)
    except Exception:
        return None


def _score_pair(
    *,
    event_a: dict[str, Any],
    event_b: dict[str, Any],
    sources_a: list[dict[str, Any]],
    sources_b: list[dict[str, Any]],
    entities_a: set[str] | None = None,
    entities_b: set[str] | None = None,
    keywords_a: set[str] | None = None,
    keywords_b: set[str] | None = None,
    anchors_a: set[str] | None = None,
    anchors_b: set[str] | None = None,
) -> tuple[float, dict[str, Any]]:
    title_sim = _title_similarity(
        str(event_a.get("title_cn") or event_a.get("title_original") or ""),
        str(event_b.get("title_cn") or event_b.get("title_original") or ""),
    )
    title_score = title_sim * _TITLE_WEIGHT

    category_match = (
        str(event_a.get("main_category") or "").strip()
        and str(event_a.get("main_category") or "").strip()
        == str(event_b.get("main_category") or "").strip()
    )
    geo_match = (
        str(event_a.get("primary_geo") or "").strip()
        and str(event_a.get("primary_geo") or "").strip()
        == str(event_b.get("primary_geo") or "").strip()
    )
    category_score = _CATEGORY_WEIGHT if category_match else 0.0
    geo_score = _GEO_WEIGHT if geo_match else 0.0

    time_score = 0.0
    time_delta_hours: float | None = None
    dt_a = _safe_parse_dt(
        event_a.get("last_material_update_at") or event_a.get("last_seen_at") or event_a.get("first_seen_at")
    )
    dt_b = _safe_parse_dt(
        event_b.get("last_material_update_at") or event_b.get("last_seen_at") or event_b.get("first_seen_at")
    )
    if dt_a is not None and dt_b is not None:
        time_delta_hours = abs((dt_a - dt_b).total_seconds()) / 3600.0
        if time_delta_hours <= 6:
            time_score = _TIME_NEAR_WEIGHT
        elif time_delta_hours <= 24:
            time_score = _TIME_SAME_DAY_WEIGHT

    urls_a = {_normalize_url(s.get("url")) for s in sources_a}
    urls_b = {_normalize_url(s.get("url")) for s in sources_b}
    urls_a.discard("")
    urls_b.discard("")
    url_overlap_count = len(urls_a & urls_b)
    url_score = _URL_OVERLAP_WEIGHT if url_overlap_count > 0 else 0.0

    sc_a = int(event_a.get("source_count") or 0)
    sc_b = int(event_b.get("source_count") or 0)
    low_source_bonus = 0.0
    if title_sim >= 0.85 and sc_a <= 1 and sc_b <= 1:
        low_source_bonus = _LOW_SOURCE_HIGH_TITLE_BONUS

    entity_overlap_count = 0
    entity_score = 0.0
    if entities_a is not None and entities_b is not None:
        shared_entities = entities_a & entities_b
        entity_overlap_count = len(shared_entities)
        if entity_overlap_count > 0:
            entity_score = min(_ENTITY_WEIGHT, _ENTITY_WEIGHT * entity_overlap_count / 2.0)

    keyword_overlap_count = 0
    keyword_score = 0.0
    if keywords_a is not None and keywords_b is not None:
        shared_keywords = keywords_a & keywords_b
        keyword_overlap_count = len(shared_keywords)
        if keyword_overlap_count > 0:
            keyword_score = min(_KEYWORD_WEIGHT, _KEYWORD_WEIGHT * keyword_overlap_count / 3.0)

    anchor_overlap_count = 0
    anchor_score = 0.0
    if anchors_a is not None and anchors_b is not None:
        shared_anchors = anchors_a & anchors_b
        anchor_overlap_count = len(shared_anchors)
        if anchor_overlap_count > 0:
            anchor_score = min(_ANCHOR_WEIGHT, _ANCHOR_WEIGHT * anchor_overlap_count / 2.0)

    score = round(
        title_score
        + category_score
        + geo_score
        + time_score
        + url_score
        + low_source_bonus
        + entity_score
        + keyword_score
        + anchor_score,
        4,
    )
    reason = {
        "title_similarity": round(title_sim, 4),
        "category_match": bool(category_match),
        "geo_match": bool(geo_match),
        "time_delta_hours": round(time_delta_hours, 2) if time_delta_hours is not None else None,
        "url_overlap_count": int(url_overlap_count),
        "low_source_high_title_bonus": low_source_bonus > 0,
        "entity_overlap": entity_overlap_count,
        "keyword_overlap": keyword_overlap_count,
        "anchor_overlap": anchor_overlap_count,
        "components": {
            "title": round(title_score, 4),
            "category": round(category_score, 4),
            "geo": round(geo_score, 4),
            "time": round(time_score, 4),
            "url_overlap": round(url_score, 4),
            "low_source_bonus": round(low_source_bonus, 4),
            "entity": round(entity_score, 4),
            "keyword": round(keyword_score, 4),
            "anchor": round(anchor_score, 4),
        },
    }
    return score, reason


def refresh_world_intel_duplicate_candidates(
    db_path: str,
    *,
    lookback_hours: int = 48,
    limit: int = 500,
    now: datetime | str | None = None,
) -> dict[str, Any]:
    """扫描最近窗口内的活跃事件两两评分，命中阈值的写入 open queue。

    - 已经标 dismissed / resolved 的 candidate 不会被重复打回 open
    - merged 事件如果已经指向对方，不会再产生 open candidate
    - 同 pair 重复出现时仅更新 score / reason / updated_at
    返回：抓到的事件数 / 评估对数 / 写入或更新的 candidate 数 / debug 列表
    """
    _ensure_duplicate_candidate_table(db_path)
    now_dt = utc_now(now)
    window_start = format_dt(now_dt - timedelta(hours=max(1, int(lookback_hours))))
    now_text = format_dt(now_dt)

    with connect_world_intelligence_db(db_path) as conn:
        events = _load_recent_events(conn, window_start=window_start, limit=limit)
        event_ids = [str(e["event_id"]) for e in events]
        sources_by_event = _load_sources_for_events(conn, event_ids)
        entities_by_event = _load_entities_for_events(conn, event_ids)
        keywords_by_event: dict[str, set[str]] = {}
        anchors_by_event: dict[str, set[str]] = {}
        evaluated_pairs = 0
        opened_or_updated = 0
        debug_pairs: list[dict[str, Any]] = []
        skipped_already_merged = 0
        existing_candidates = _load_existing_candidate_status(
            conn, event_ids
        )
        for e in events:
            eid = str(e["event_id"])
            if eid not in keywords_by_event:
                keywords_by_event[eid] = _extract_keywords_for_event(e)
            if eid not in anchors_by_event:
                anchors_by_event[eid] = _extract_normalized_anchors(e)

        for i in range(len(events)):
            for j in range(i + 1, len(events)):
                event_a = events[i]
                event_b = events[j]
                pair = _stable_pair(str(event_a["event_id"]), str(event_b["event_id"]))
                if pair is None:
                    continue
                if _already_merged_pair(event_a, event_b):
                    skipped_already_merged += 1
                    continue
                evaluated_pairs += 1
                eid_a = str(event_a["event_id"])
                eid_b = str(event_b["event_id"])
                score, reason = _score_pair(
                    event_a=event_a,
                    event_b=event_b,
                    sources_a=sources_by_event.get(eid_a, []),
                    sources_b=sources_by_event.get(eid_b, []),
                    entities_a=entities_by_event.get(eid_a),
                    entities_b=entities_by_event.get(eid_b),
                    keywords_a=keywords_by_event.get(eid_a),
                    keywords_b=keywords_by_event.get(eid_b),
                    anchors_a=anchors_by_event.get(eid_a),
                    anchors_b=anchors_by_event.get(eid_b),
                )
                source_id, target_id = pair
                candidate_id = _candidate_id(source_id, target_id)
                existing_status = existing_candidates.get(candidate_id)
                if score >= DUPLICATE_OPEN_THRESHOLD:
                    if existing_status in {"dismissed", "resolved"}:
                        # 历史已经处理过，不再回退到 open
                        continue
                    _upsert_candidate(
                        conn,
                        candidate_id=candidate_id,
                        source_event_id=source_id,
                        target_event_id=target_id,
                        score=score,
                        reason=reason,
                        now_text=now_text,
                    )
                    opened_or_updated += 1
                elif score >= DUPLICATE_DEBUG_THRESHOLD:
                    debug_pairs.append(
                        {
                            "source_event_id": source_id,
                            "target_event_id": target_id,
                            "score": score,
                            "reason": reason,
                        }
                    )
        conn.commit()

    return {
        "event_count": len(events),
        "evaluated_pairs": evaluated_pairs,
        "opened_or_updated": opened_or_updated,
        "skipped_already_merged": skipped_already_merged,
        "debug_pairs": debug_pairs,
        "open_threshold": DUPLICATE_OPEN_THRESHOLD,
        "debug_threshold": DUPLICATE_DEBUG_THRESHOLD,
        "window_start": window_start,
        "refreshed_at": now_text,
    }


def list_world_intel_duplicate_candidates(
    db_path: str,
    *,
    status: str = "open",
    event_id: str | None = None,
    limit: int = 50,
    exclude_zombies: bool = False,
    zombie_filter: str = "include",
) -> list[dict[str, Any]]:
    _ensure_duplicate_candidate_table(db_path)
    normalized_status = str(status or "").strip()
    normalized_zombie_filter = _normalize_zombie_filter(zombie_filter)
    if exclude_zombies:
        normalized_zombie_filter = "exclude"
    with connect_world_intelligence_db(db_path, read_only=True) as conn:
        clauses: list[str] = []
        params: list[Any] = []
        if normalized_status:
            clauses.append("status = ?")
            params.append(normalized_status)
        if event_id:
            clauses.append("(source_event_id = ? OR target_event_id = ?)")
            params.extend([str(event_id), str(event_id)])
        where_sql = ("WHERE " + " AND ".join(clauses)) if clauses else ""
        filter_zombies_after_load = normalized_status == "open" and normalized_zombie_filter in {"exclude", "only"}
        limit_sql = "" if filter_zombies_after_load else "LIMIT ?"
        limit_params: tuple[Any, ...] = () if not limit_sql else (max(1, int(limit)),)
        rows = conn.execute(
            f"""
            SELECT
                c.candidate_id, c.source_event_id, c.target_event_id, c.score,
                c.reason_json, c.status, c.created_at, c.updated_at,
                COALESCE(source_event.merged_into_event_id, '') AS source_merged_into,
                COALESCE(target_event.merged_into_event_id, '') AS target_merged_into
            FROM world_intel_duplicate_candidates
            c
            LEFT JOIN world_intel_events source_event ON source_event.event_id = c.source_event_id
            LEFT JOIN world_intel_events target_event ON target_event.event_id = c.target_event_id
            {where_sql}
            ORDER BY c.score DESC, c.updated_at DESC
            {limit_sql}
            """,
            (*params, *limit_params),
        ).fetchall()
        filtered = [
            _build_duplicate_candidate_payload(
                conn,
                candidate_id=str(row[0] or ""),
                source_event_id=str(row[1] or ""),
                target_event_id=str(row[2] or ""),
                score=float(row[3] or 0.0),
                reason_json=str(row[4] or "{}"),
                status=str(row[5] or ""),
                created_at=str(row[6] or ""),
                updated_at=str(row[7] or ""),
                source_merged_into=str(row[8] or ""),
                target_merged_into=str(row[9] or ""),
            )
            for row in rows
        ]
    if filter_zombies_after_load:
        filtered = [
            item
            for item in filtered
            if bool(item.get("is_zombie_candidate")) == (normalized_zombie_filter == "only")
        ]
        return filtered[: max(1, int(limit))]
    return filtered


def count_open_duplicate_candidates_by_event(
    db_path: str,
    event_ids: list[str] | None = None,
    *,
    exclude_zombies: bool = True,
) -> dict[str, int]:
    _ensure_duplicate_candidate_table(db_path)
    normalized_ids = [str(item or "").strip() for item in list(event_ids or []) if str(item or "").strip()]
    with connect_world_intelligence_db(db_path, read_only=True) as conn:
        zombie_candidate_ids: set[str] = set()
        if exclude_zombies:
            zombie_candidate_ids = set(
                _find_open_duplicate_zombie_candidate_ids_conn(
                    conn,
                    event_ids=normalized_ids or None,
                )
            )
        if not normalized_ids:
            rows = conn.execute(
                """
                SELECT candidate_id, source_event_id, target_event_id
                FROM world_intel_duplicate_candidates
                WHERE status = 'open'
                """
            ).fetchall()
            counts: dict[str, int] = {}
            for row in rows:
                if str(row[0] or "") in zombie_candidate_ids:
                    continue
                for event_id_value in (str(row[1] or ""), str(row[2] or "")):
                    if event_id_value:
                        counts[event_id_value] = counts.get(event_id_value, 0) + 1
            return counts
        placeholders = ",".join("?" for _ in normalized_ids)
        rows = conn.execute(
            f"""
            SELECT candidate_id, source_event_id, target_event_id
            FROM world_intel_duplicate_candidates
            WHERE status = 'open'
              AND (source_event_id IN ({placeholders}) OR target_event_id IN ({placeholders}))
            """,
            tuple(normalized_ids) + tuple(normalized_ids),
        ).fetchall()
    counts = {str(eid): 0 for eid in normalized_ids}
    for row in rows:
        if str(row[0] or "") in zombie_candidate_ids:
            continue
        for event_id_value in (str(row[1] or ""), str(row[2] or "")):
            if event_id_value in counts:
                counts[event_id_value] += 1
    return counts


def mark_world_intel_duplicate_candidate_resolved(
    db_path: str,
    candidate_id: str,
    *,
    actor: str = "",
    note: str = "",
    now: datetime | str | None = None,
) -> bool:
    return _update_status(db_path, candidate_id, "resolved", now, actor=actor, note=note)


def mark_world_intel_duplicate_candidate_dismissed(
    db_path: str,
    candidate_id: str,
    *,
    actor: str = "",
    note: str = "",
    now: datetime | str | None = None,
) -> bool:
    return _update_status(db_path, candidate_id, "dismissed", now, actor=actor, note=note)


def inspect_world_intel_duplicate_candidate_reconciliation(db_path: str) -> dict[str, Any]:
    """Read-only duplicate candidate zombie summary.

    A zombie candidate is still open even though both endpoints already resolve
    to the same final canonical event root.
    """
    _ensure_duplicate_candidate_table(db_path)
    with connect_world_intelligence_db(db_path, read_only=True) as conn:
        open_candidate_ids = _load_open_duplicate_candidate_ids_conn(conn)
        zombie_candidate_ids = _find_open_duplicate_zombie_candidate_ids_conn(conn)
        zombie_samples = _load_duplicate_candidate_payloads_by_ids_conn(
            conn,
            candidate_ids=zombie_candidate_ids,
            limit=10,
        )
    zombie_set = set(zombie_candidate_ids)
    active_open_ids = [cid for cid in open_candidate_ids if cid not in zombie_set]
    return {
        "status": "ok",
        "open_duplicate_count": len(open_candidate_ids),
        "active_open_duplicate_count": len(active_open_ids),
        "zombie_duplicate_count": len(zombie_candidate_ids),
        "open_candidate_ids": open_candidate_ids,
        "active_open_candidate_ids": active_open_ids,
        "zombie_candidate_ids": zombie_candidate_ids,
        "zombie_samples": zombie_samples,
    }


def reconcile_world_intel_duplicate_candidates_resolved_by_merge(
    db_path: str,
    *,
    actor: str = "merge_reconciliation",
    now: datetime | str | None = None,
) -> dict[str, Any]:
    """Resolve open duplicate candidates whose endpoints share a canonical root.

    This is safe to replay: only rows still in ``open`` state are updated.
    """
    _ensure_duplicate_candidate_table(db_path)
    now_text = format_dt(utc_now(now))
    with connect_world_intelligence_db(db_path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        try:
            candidate_ids = _find_open_duplicate_zombie_candidate_ids_conn(conn)
            resolved_ids = _resolve_duplicate_candidates_conn(
                conn,
                candidate_ids=candidate_ids,
                now_text=now_text,
                action="resolved_by_merge_reconciliation",
                actor=actor,
                note="source and target resolve to the same canonical root",
            )
            conn.commit()
        except Exception:
            conn.execute("ROLLBACK")
            raise
    return {
        "status": "ok",
        "resolved_duplicate_candidate_count": len(resolved_ids),
        "resolved_duplicate_candidate_ids": resolved_ids,
    }


def resolve_world_intel_duplicate_candidates_after_merge_conn(
    conn: sqlite3.Connection,
    *,
    source_event_id: str,
    target_event_id: str,
    actor: str = "merge",
    now_text: str,
) -> dict[str, Any]:
    """Resolve duplicate candidates made obsolete by a successful merge.

    The function runs inside the caller's transaction and only mutates open
    candidates whose endpoints now share the same canonical event root.
    """
    merge_event_ids = [
        str(source_event_id or "").strip(),
        str(target_event_id or "").strip(),
    ]
    candidate_ids = _find_open_duplicate_zombie_candidate_ids_conn(
        conn,
        event_ids=merge_event_ids,
    )
    resolved_ids = _resolve_duplicate_candidates_conn(
        conn,
        candidate_ids=candidate_ids,
        now_text=now_text,
        action="resolved_by_merge",
        actor=actor,
        note=f"merge completed: {source_event_id} -> {target_event_id}",
    )
    return {
        "resolved_duplicate_candidate_count": len(resolved_ids),
        "resolved_duplicate_candidate_ids": resolved_ids,
    }


def _update_status(
    db_path: str,
    candidate_id: str,
    new_status: str,
    now: datetime | str | None,
    *,
    actor: str = "",
    note: str = "",
) -> bool:
    _ensure_duplicate_candidate_table(db_path)
    cid = str(candidate_id or "").strip()
    if not cid:
        return False
    now_text = format_dt(utc_now(now))
    actor_text = str(actor or "").strip()
    note_text = str(note or "").strip()
    with connect_world_intelligence_db(db_path) as conn:
        # 用 BEGIN IMMEDIATE 立即取写锁，确保 SELECT-modify-UPDATE 三步原子，
        # 防止两个并发 resolve/dismiss 互相覆盖 operator_actions。
        conn.execute("BEGIN IMMEDIATE")
        try:
            existing = conn.execute(
                "SELECT reason_json FROM world_intel_duplicate_candidates WHERE candidate_id = ?",
                (cid,),
            ).fetchone()
            if existing is None:
                conn.execute("ROLLBACK")
                return False
            try:
                reason_payload = json.loads(existing[0] or "{}")
                if not isinstance(reason_payload, dict):
                    reason_payload = {"_raw": reason_payload}
            except (TypeError, ValueError):
                reason_payload = {}
            actions = list(reason_payload.get("operator_actions") or [])
            actions.append(
                {
                    "action": new_status,
                    "actor": actor_text,
                    "note": note_text,
                    "at": now_text,
                }
            )
            reason_payload["operator_actions"] = actions
            cursor = conn.execute(
                """
                UPDATE world_intel_duplicate_candidates
                SET status = ?, updated_at = ?, reason_json = ?
                WHERE candidate_id = ?
                """,
                (new_status, now_text, json.dumps(reason_payload, ensure_ascii=False, sort_keys=True), cid),
            )
            conn.commit()
            return cursor.rowcount > 0
        except Exception:
            conn.execute("ROLLBACK")
            raise


def _load_open_duplicate_candidate_ids_conn(conn: sqlite3.Connection) -> list[str]:
    rows = conn.execute(
        """
        SELECT candidate_id
        FROM world_intel_duplicate_candidates
        WHERE status = 'open'
        ORDER BY updated_at DESC, candidate_id ASC
        """
    ).fetchall()
    return [str(row[0] or "") for row in rows if str(row[0] or "")]


def _normalize_zombie_filter(value: str) -> str:
    normalized = str(value or "include").strip().lower()
    if normalized in {"only", "zombie_only", "zombies_only"}:
        return "only"
    if normalized in {"exclude", "active", "non_zombie", "non_zombies"}:
        return "exclude"
    return "include"


def _build_duplicate_candidate_payload(
    conn: sqlite3.Connection,
    *,
    candidate_id: str,
    source_event_id: str,
    target_event_id: str,
    score: float,
    reason_json: str,
    status: str,
    created_at: str,
    updated_at: str,
    source_merged_into: str,
    target_merged_into: str,
) -> dict[str, Any]:
    source_canonical = _resolve_canonical_root_conn(conn, source_event_id)
    target_canonical = _resolve_canonical_root_conn(conn, target_event_id)
    is_zombie, zombie_reason = _duplicate_candidate_zombie_state(
        source_event_id=source_event_id,
        target_event_id=target_event_id,
        source_merged_into=source_merged_into,
        target_merged_into=target_merged_into,
        source_canonical=source_canonical,
        target_canonical=target_canonical,
    )
    return {
        "candidate_id": candidate_id,
        "source_event_id": source_event_id,
        "target_event_id": target_event_id,
        "score": score,
        "reason": json.loads(reason_json or "{}"),
        "status": status,
        "created_at": created_at,
        "updated_at": updated_at,
        # Compatibility fields kept for existing callers.
        "source_merged_into": source_merged_into,
        "target_merged_into": target_merged_into,
        # Clearer cockpit-facing fields.
        "source_merged_into_event_id": source_merged_into,
        "target_merged_into_event_id": target_merged_into,
        "source_canonical_event_id": source_canonical,
        "target_canonical_event_id": target_canonical,
        "is_zombie_candidate": is_zombie,
        "zombie_reason": zombie_reason,
    }


def _duplicate_candidate_zombie_state(
    *,
    source_event_id: str,
    target_event_id: str,
    source_merged_into: str,
    target_merged_into: str,
    source_canonical: str,
    target_canonical: str,
) -> tuple[bool, str]:
    if source_canonical and target_canonical and source_canonical == target_canonical:
        return True, "endpoints_share_canonical_root"
    source_merged = bool(source_merged_into)
    target_merged = bool(target_merged_into)
    if source_merged and target_merged:
        return True, "both_endpoints_merged"
    if source_merged:
        reason = "source_merged_into_target" if source_merged_into == target_event_id else "source_endpoint_merged"
        return True, reason
    if target_merged:
        reason = "target_merged_into_source" if target_merged_into == source_event_id else "target_endpoint_merged"
        return True, reason
    return False, ""


def _load_duplicate_candidate_payloads_by_ids_conn(
    conn: sqlite3.Connection,
    *,
    candidate_ids: list[str],
    limit: int,
) -> list[dict[str, Any]]:
    normalized_ids = [str(item or "").strip() for item in list(candidate_ids or []) if str(item or "").strip()]
    if not normalized_ids:
        return []
    selected_ids = normalized_ids[: max(int(limit or 10), 1)]
    placeholders = ",".join("?" for _ in selected_ids)
    rows = conn.execute(
        f"""
        SELECT
            c.candidate_id, c.source_event_id, c.target_event_id, c.score,
            c.reason_json, c.status, c.created_at, c.updated_at,
            COALESCE(source_event.merged_into_event_id, '') AS source_merged_into,
            COALESCE(target_event.merged_into_event_id, '') AS target_merged_into
        FROM world_intel_duplicate_candidates c
        LEFT JOIN world_intel_events source_event ON source_event.event_id = c.source_event_id
        LEFT JOIN world_intel_events target_event ON target_event.event_id = c.target_event_id
        WHERE c.candidate_id IN ({placeholders})
        ORDER BY c.updated_at DESC, c.candidate_id ASC
        """,
        tuple(selected_ids),
    ).fetchall()
    return [
        _build_duplicate_candidate_payload(
            conn,
            candidate_id=str(row[0] or ""),
            source_event_id=str(row[1] or ""),
            target_event_id=str(row[2] or ""),
            score=float(row[3] or 0.0),
            reason_json=str(row[4] or "{}"),
            status=str(row[5] or ""),
            created_at=str(row[6] or ""),
            updated_at=str(row[7] or ""),
            source_merged_into=str(row[8] or ""),
            target_merged_into=str(row[9] or ""),
        )
        for row in rows
    ]


def _find_open_duplicate_zombie_candidate_ids_conn(
    conn: sqlite3.Connection,
    *,
    event_ids: list[str] | None = None,
) -> list[str]:
    normalized_event_ids = [
        str(item or "").strip()
        for item in list(event_ids or [])
        if str(item or "").strip()
    ]
    where_sql = "WHERE status = 'open'"
    params: tuple[Any, ...] = ()
    if normalized_event_ids:
        placeholders = ",".join("?" for _ in normalized_event_ids)
        where_sql += (
            f" AND (source_event_id IN ({placeholders}) "
            f"OR target_event_id IN ({placeholders}))"
        )
        params = tuple(normalized_event_ids) + tuple(normalized_event_ids)
    rows = conn.execute(
        f"""
        SELECT
            c.candidate_id,
            c.source_event_id,
            c.target_event_id,
            COALESCE(source_event.merged_into_event_id, '') AS source_merged_into,
            COALESCE(target_event.merged_into_event_id, '') AS target_merged_into
        FROM world_intel_duplicate_candidates c
        LEFT JOIN world_intel_events source_event ON source_event.event_id = c.source_event_id
        LEFT JOIN world_intel_events target_event ON target_event.event_id = c.target_event_id
        {where_sql}
          AND (
              COALESCE(source_event.merged_into_event_id, '') <> ''
              OR COALESCE(target_event.merged_into_event_id, '') <> ''
          )
        ORDER BY c.updated_at DESC, c.candidate_id ASC
        """,
        params,
    ).fetchall()
    zombie_ids: list[str] = []
    for row in rows:
        source_event_id = str(row[1] or "")
        target_event_id = str(row[2] or "")
        source_merged_into = str(row[3] or "")
        target_merged_into = str(row[4] or "")
        source_canonical = _resolve_canonical_root_conn(conn, source_event_id)
        target_canonical = _resolve_canonical_root_conn(conn, target_event_id)
        is_zombie, _reason = _duplicate_candidate_zombie_state(
            source_event_id=source_event_id,
            target_event_id=target_event_id,
            source_merged_into=source_merged_into,
            target_merged_into=target_merged_into,
            source_canonical=source_canonical,
            target_canonical=target_canonical,
        )
        if is_zombie and str(row[0] or ""):
            zombie_ids.append(str(row[0] or ""))
    return zombie_ids


def _resolve_canonical_root_conn(conn: sqlite3.Connection, event_id: str, *, max_hops: int = 16) -> str:
    current = str(event_id or "").strip()
    if not current:
        return ""
    seen: set[str] = set()
    for _hop in range(max(int(max_hops or 1), 1)):
        if current in seen:
            return ""
        seen.add(current)
        row = conn.execute(
            """
            SELECT COALESCE(governance_state, ''), COALESCE(merged_into_event_id, '')
            FROM world_intel_events
            WHERE event_id = ?
            """,
            (current,),
        ).fetchone()
        if row is None:
            return current
        merged_into = str(row[1] or "").strip()
        if str(row[0] or "").strip() == "merged" and merged_into:
            current = merged_into
            continue
        return current
    return ""


def _resolve_duplicate_candidates_conn(
    conn: sqlite3.Connection,
    *,
    candidate_ids: list[str],
    now_text: str,
    action: str,
    actor: str,
    note: str,
) -> list[str]:
    resolved_ids: list[str] = []
    for candidate_id in [str(item or "").strip() for item in candidate_ids if str(item or "").strip()]:
        row = conn.execute(
            """
            SELECT reason_json
            FROM world_intel_duplicate_candidates
            WHERE candidate_id = ? AND status = 'open'
            """,
            (candidate_id,),
        ).fetchone()
        if row is None:
            continue
        try:
            reason_payload = json.loads(row[0] or "{}")
            if not isinstance(reason_payload, dict):
                reason_payload = {"_raw": reason_payload}
        except (TypeError, ValueError):
            reason_payload = {}
        actions = list(reason_payload.get("operator_actions") or [])
        actions.append(
            {
                "action": action,
                "actor": str(actor or "").strip(),
                "note": str(note or "").strip(),
                "at": now_text,
            }
        )
        reason_payload["operator_actions"] = actions
        cursor = conn.execute(
            """
            UPDATE world_intel_duplicate_candidates
            SET status = 'resolved', updated_at = ?, reason_json = ?
            WHERE candidate_id = ? AND status = 'open'
            """,
            (
                now_text,
                json.dumps(reason_payload, ensure_ascii=False, sort_keys=True),
                candidate_id,
            ),
        )
        if cursor.rowcount > 0:
            resolved_ids.append(candidate_id)
    return resolved_ids


def _load_recent_events(
    conn: sqlite3.Connection,
    *,
    window_start: str,
    limit: int,
) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT
            event_id, story_key, title_cn, title_original, summary_cn,
            main_category, COALESCE(primary_geo, '') AS primary_geo,
            source_count, first_seen_at, last_seen_at,
            COALESCE(last_material_update_at, '') AS last_material_update_at,
            COALESCE(governance_state, 'stable') AS governance_state,
            COALESCE(merged_into_event_id, '') AS merged_into_event_id,
            COALESCE(topic_tags_json, '[]') AS topic_tags_json
        FROM world_intel_events
        WHERE active_in_window = 1
          AND COALESCE(NULLIF(last_seen_at, ''), first_seen_at) >= ?
        ORDER BY COALESCE(NULLIF(last_seen_at, ''), first_seen_at) DESC
        LIMIT ?
        """,
        (window_start, max(2, int(limit))),
    ).fetchall()
    return [
        {
            "event_id": row[0],
            "story_key": row[1],
            "title_cn": row[2],
            "title_original": row[3],
            "summary_cn": row[4],
            "main_category": row[5],
            "primary_geo": row[6],
            "source_count": int(row[7] or 0),
            "first_seen_at": row[8],
            "last_seen_at": row[9],
            "last_material_update_at": row[10],
            "governance_state": row[11],
            "merged_into_event_id": row[12],
            "topic_tags_json": row[13] or "[]",
        }
        for row in rows
    ]


def _load_sources_for_events(
    conn: sqlite3.Connection,
    event_ids: list[str],
) -> dict[str, list[dict[str, Any]]]:
    if not event_ids:
        return {}
    placeholders = ",".join("?" for _ in event_ids)
    rows = conn.execute(
        f"""
        SELECT event_id, publisher, url, title_original, published_at
        FROM world_intel_event_sources
        WHERE event_id IN ({placeholders})
        """,
        tuple(event_ids),
    ).fetchall()
    grouped: dict[str, list[dict[str, Any]]] = {eid: [] for eid in event_ids}
    for row in rows:
        eid = str(row[0] or "")
        if eid not in grouped:
            grouped[eid] = []
        grouped[eid].append(
            {
                "publisher": row[1],
                "url": row[2],
                "title_original": row[3],
                "published_at": row[4],
            }
        )
    return grouped


def _load_entities_for_events(
    conn: sqlite3.Connection,
    event_ids: list[str],
) -> dict[str, set[str]]:
    """预加载事件关联的实体 ID 集合，按 event_id 分组。"""
    if not event_ids:
        return {}
    placeholders = ",".join("?" for _ in event_ids)
    rows = conn.execute(
        f"""
        SELECT event_id, entity_id
        FROM world_intel_entity_links
        WHERE event_id IN ({placeholders})
        """,
        tuple(event_ids),
    ).fetchall()
    grouped: dict[str, set[str]] = {eid: set() for eid in event_ids}
    for row in rows:
        eid = str(row[0] or "")
        entity_id = str(row[1] or "").strip()
        if eid in grouped and entity_id:
            grouped[eid].add(entity_id)
    return grouped


def _extract_keywords_for_event(event: dict[str, Any]) -> set[str]:
    """从事件标题+摘要中提取 CJK 关键词集合。"""
    text_parts = [
        str(event.get("title_cn") or ""),
        str(event.get("title_original") or ""),
        str(event.get("summary_cn") or ""),
    ]
    combined = " ".join(part for part in text_parts if part.strip())
    if not combined.strip():
        return set()
    return set(extract_keywords(combined, limit=_RECALL_KEYWORD_LIMIT))


def _extract_normalized_anchors(event: dict[str, Any]) -> set[str]:
    """从事件 topic_tags 和标题中提取归一化后的锚点集合。"""
    import json as _json
    anchors: set[str] = set()
    tags_raw = str(event.get("topic_tags_json") or "[]")
    try:
        topic_tags = _json.loads(tags_raw)
    except Exception:
        topic_tags = event.get("topic_tags") or []
    for tag in (topic_tags if isinstance(topic_tags, list) else []):
        tag_str = str(tag).strip()
        if tag_str:
            anchors.add(_ANCHOR_SYNONYM_MAP.get(tag_str, tag_str))
    title = str(event.get("title_cn") or event.get("title_original") or "")
    for src, target in _ANCHOR_SYNONYM_MAP.items():
        if src in title:
            anchors.add(target)
    return anchors


def _already_merged_pair(event_a: dict[str, Any], event_b: dict[str, Any]) -> bool:
    merged_a = str(event_a.get("merged_into_event_id") or "").strip()
    merged_b = str(event_b.get("merged_into_event_id") or "").strip()
    id_a = str(event_a.get("event_id") or "").strip()
    id_b = str(event_b.get("event_id") or "").strip()
    if merged_a and merged_a == id_b:
        return True
    if merged_b and merged_b == id_a:
        return True
    if merged_a and merged_b and merged_a == merged_b:
        return True
    return False


def _load_existing_candidate_status(
    conn: sqlite3.Connection,
    event_ids: list[str],
) -> dict[str, str]:
    if not event_ids:
        return {}
    rows = conn.execute(
        "SELECT candidate_id, status FROM world_intel_duplicate_candidates"
    ).fetchall()
    return {str(row[0] or ""): str(row[1] or "") for row in rows}


def _upsert_candidate(
    conn: sqlite3.Connection,
    *,
    candidate_id: str,
    source_event_id: str,
    target_event_id: str,
    score: float,
    reason: dict[str, Any],
    now_text: str,
) -> None:
    reason_json = json.dumps(reason, ensure_ascii=False, sort_keys=True)
    conn.execute(
        """
        INSERT INTO world_intel_duplicate_candidates
            (candidate_id, source_event_id, target_event_id, score, reason_json,
             status, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, 'open', ?, ?)
        ON CONFLICT(candidate_id) DO UPDATE SET
            score = excluded.score,
            updated_at = excluded.updated_at,
            status = CASE
                WHEN world_intel_duplicate_candidates.status IN ('dismissed', 'resolved')
                THEN world_intel_duplicate_candidates.status
                ELSE 'open'
            END,
            reason_json = CASE
                WHEN world_intel_duplicate_candidates.status IN ('dismissed', 'resolved')
                THEN world_intel_duplicate_candidates.reason_json
                ELSE excluded.reason_json
            END
        """,
        (
            candidate_id,
            source_event_id,
            target_event_id,
            float(score),
            reason_json,
            now_text,
            now_text,
        ),
    )
