"""Entity graph for World Intelligence.

Provides named entity extraction, normalization, and cross-event linking.
Entities (people, organizations, places) are extracted from event titles and
summaries, then stored in dedicated tables for cross-event querying.

Design: rules handle schema + lookup; LLM handles NER extraction.
"""

from __future__ import annotations

import json
import re
import uuid
from datetime import datetime, timezone
from typing import Any

from services.app.world_intelligence_ingest import (
    connect_world_intelligence_db,
    init_world_intelligence_tables,
)


# ---------------------------------------------------------------------------
# Schema
# ---------------------------------------------------------------------------

_ENTITY_TABLES_CREATED: set[str] = set()


def init_entity_tables(db_path: str, *, force: bool = False) -> None:
    """Create entity tables if they don't exist."""
    resolved = str(db_path)
    if not force and resolved in _ENTITY_TABLES_CREATED:
        return
    init_world_intelligence_tables(db_path)
    with connect_world_intelligence_db(db_path) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS world_intel_entities (
                entity_id TEXT PRIMARY KEY,
                name_canonical TEXT NOT NULL,
                entity_type TEXT NOT NULL DEFAULT 'unknown',
                aliases_json TEXT DEFAULT '[]',
                first_seen_at TEXT DEFAULT '',
                last_seen_at TEXT DEFAULT '',
                mention_count INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_world_intel_entities_name
            ON world_intel_entities(name_canonical)
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS world_intel_entity_links (
                entity_id TEXT NOT NULL,
                event_id TEXT NOT NULL,
                mention_role TEXT NOT NULL DEFAULT 'mention',
                created_at TEXT NOT NULL,
                PRIMARY KEY (entity_id, event_id)
            )
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_world_intel_entity_links_event
            ON world_intel_entity_links(event_id)
            """
        )
        conn.commit()
    _ENTITY_TABLES_CREATED.add(resolved)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _gen_entity_id() -> str:
    return "ent_" + uuid.uuid4().hex[:12]


# ---------------------------------------------------------------------------
# Entity normalization (rules-based)
# ---------------------------------------------------------------------------

_NORMALIZE_MAP: dict[str, str] = {
    "trump": "特朗普",
    "donald trump": "特朗普",
    "donald j. trump": "特朗普",
    "biden": "拜登",
    "joe biden": "拜登",
    "putin": "普京",
    "vladimir putin": "普京",
    "xi jinping": "习近平",
    "xi": "习近平",
    "zelensky": "泽连斯基",
    "iran": "伊朗",
    "china": "中国",
    "russia": "俄罗斯",
    "ukraine": "乌克兰",
    "united states": "美国",
    "us": "美国",
    "usa": "美国",
    "eu": "欧盟",
    "european union": "欧盟",
    "nato": "北约",
    "un": "联合国",
    "united nations": "联合国",
    "openai": "OpenAI",
    "google": "谷歌",
    "apple": "苹果",
    "microsoft": "微软",
}


def normalize_entity_name(name: str) -> str:
    """Normalize an entity name to canonical form."""
    stripped = name.strip()
    lower = stripped.lower()
    return _NORMALIZE_MAP.get(lower, stripped)


# ---------------------------------------------------------------------------
# Entity storage (upsert + link)
# ---------------------------------------------------------------------------

def upsert_entity(
    db_path: str,
    *,
    name: str,
    entity_type: str = "unknown",
    now: str | None = None,
) -> str:
    """Ensure entity exists, return entity_id. Creates if new."""
    now = now or _now_iso()
    canonical = normalize_entity_name(name)
    init_entity_tables(db_path)
    with connect_world_intelligence_db(db_path) as conn:
        row = conn.execute(
            "SELECT entity_id FROM world_intel_entities WHERE name_canonical = ?",
            (canonical,),
        ).fetchone()
        if row:
            conn.execute(
                "UPDATE world_intel_entities SET last_seen_at = ? WHERE entity_id = ?",
                (now, row[0]),
            )
            return str(row[0])
        entity_id = _gen_entity_id()
        aliases = json.dumps([name] if name != canonical else [], ensure_ascii=False)
        conn.execute(
            """
            INSERT INTO world_intel_entities
                (entity_id, name_canonical, entity_type, aliases_json, first_seen_at, last_seen_at, mention_count, created_at)
            VALUES (?, ?, ?, ?, ?, ?, 0, ?)
            """,
            (entity_id, canonical, entity_type, aliases, now, now, now),
        )
        return entity_id


def link_entity_to_event(
    db_path: str,
    *,
    entity_id: str,
    event_id: str,
    mention_role: str = "mention",
    now: str | None = None,
) -> None:
    """Link an entity to an event."""
    now = now or _now_iso()
    init_entity_tables(db_path)
    with connect_world_intelligence_db(db_path) as conn:
        conn.execute(
            """
            INSERT OR IGNORE INTO world_intel_entity_links
                (entity_id, event_id, mention_role, created_at)
            VALUES (?, ?, ?, ?)
            """,
            (entity_id, event_id, mention_role, now),
        )
        if conn.execute("SELECT changes()").fetchone()[0] > 0:
            conn.execute(
                "UPDATE world_intel_entities SET mention_count = mention_count + 1 WHERE entity_id = ?",
                (entity_id,),
            )


# ---------------------------------------------------------------------------
# NER extraction (dictionary-first for high precision)
# ---------------------------------------------------------------------------

_KNOWN_PERSON_NAMES = {
    "特朗普", "拜登", "普京", "泽连斯基", "习近平", "马克龙",
    "莫迪", "内塔尼亚胡", "奥尔特曼", "马斯克", "岸田",
    "石破茂", "金正恩", "尹锡悦", "朔尔茨", "冯德莱恩",
    "哈梅内伊", "拉夫罗夫", "布林肯", "苏纳克", "斯塔默",
}

_CJK_KNOWN_PERSON_PATTERN = re.compile(
    r"(" + "|".join(re.escape(n) for n in sorted(_KNOWN_PERSON_NAMES, key=len, reverse=True)) + r")"
)

_KNOWN_PLACE_NAMES = {
    "霍尔木兹海峡", "台湾海峡", "南海", "东海", "黑海", "红海",
    "乌克兰", "以色列", "巴勒斯坦", "加沙", "叙利亚", "伊拉克",
    "朝鲜半岛", "克里米亚", "台湾", "香港", "新疆", "西藏",
    "北京", "上海", "华盛顿", "莫斯科", "东京", "首尔",
    "平壤", "德黑兰", "利雅得", "基辅", "布鲁塞尔",
    "无锡", "南京", "苏州", "杭州", "广州", "深圳",
}

_CJK_KNOWN_PLACE_PATTERN = re.compile(
    r"(" + "|".join(re.escape(n) for n in sorted(_KNOWN_PLACE_NAMES, key=len, reverse=True)) + r")"
)

_CJK_ORG_KNOWN = {
    "联合国", "联合国安理会", "欧盟", "北约", "世卫组织",
    "国际原子能机构", "国际货币基金组织",
    "OpenAI", "谷歌", "微软", "苹果", "特斯拉", "台积电",
    "G7", "G20", "金砖国家", "上合组织", "东盟",
}

_CJK_KNOWN_ORG_PATTERN = re.compile(
    r"(" + "|".join(re.escape(n) for n in sorted(_CJK_ORG_KNOWN, key=len, reverse=True)) + r")"
)

# Suffix pattern: require 2-5 CJK chars + unambiguous org suffix
# Excluded: 会(ambiguous verb), 社/报/台(too short context)
_CJK_ORG_SUFFIX_PATTERN = re.compile(
    r"([\u4e00-\u9fff]{2,5}(?:部|局|委|院|署|军|党|公司|集团|银行|基金|联盟|组织|协会))"
)


def extract_entities_rules(text: str) -> list[dict[str, str]]:
    """Extract named entities from Chinese text using rules."""
    results: list[dict[str, str]] = []
    seen_names: set[str] = set()
    # Track matched character spans to prevent overlapping extractions
    claimed_spans: list[tuple[int, int]] = []

    def _overlaps(start: int, end: int) -> bool:
        for cs, ce in claimed_spans:
            if start < ce and end > cs:
                return True
        return False

    def _add(name: str, etype: str, start: int, end: int) -> None:
        if not name or name in seen_names:
            return
        if _overlaps(start, end):
            return
        results.append({"name": name, "type": etype})
        seen_names.add(name)
        claimed_spans.append((start, end))

    # Pass 1: Known dictionaries (highest confidence)
    for m in _CJK_KNOWN_PERSON_PATTERN.finditer(text):
        _add(m.group(1).strip(), "person", m.start(), m.end())
    for m in _CJK_KNOWN_ORG_PATTERN.finditer(text):
        _add(m.group(1).strip(), "organization", m.start(), m.end())
    for m in _CJK_KNOWN_PLACE_PATTERN.finditer(text):
        _add(m.group(1).strip(), "place", m.start(), m.end())
    # Pass 2: Suffix patterns (lower confidence, skip overlaps)
    for m in _CJK_ORG_SUFFIX_PATTERN.finditer(text):
        _add(m.group(1).strip(), "organization", m.start(), m.end())
    return results


def _remove_entity_links_for_event(db_path: str, event_id: str) -> None:
    """Remove all entity links for an event and decrement mention_count."""
    init_entity_tables(db_path)
    with connect_world_intelligence_db(db_path) as conn:
        old_links = conn.execute(
            "SELECT entity_id FROM world_intel_entity_links WHERE event_id = ?",
            (event_id,),
        ).fetchall()
        if not old_links:
            return
        conn.execute(
            "DELETE FROM world_intel_entity_links WHERE event_id = ?",
            (event_id,),
        )
        for row in old_links:
            conn.execute(
                "UPDATE world_intel_entities SET mention_count = MAX(mention_count - 1, 0) WHERE entity_id = ?",
                (row[0],),
            )


def extract_and_link_entities(
    db_path: str,
    *,
    event_id: str,
    title_cn: str,
    summary_cn: str = "",
    now: str | None = None,
) -> list[dict[str, str]]:
    """Extract entities from event text and link them to the event.

    Replaces any existing entity links for the event (idempotent on re-extract).
    Returns list of {entity_id, name, type} for extracted entities.
    """
    now = now or _now_iso()
    # Clear stale links before re-extraction
    _remove_entity_links_for_event(db_path, event_id)
    text = f"{title_cn} {summary_cn}".strip()
    raw_entities = extract_entities_rules(text)
    linked: list[dict[str, str]] = []
    for ent in raw_entities:
        entity_id = upsert_entity(
            db_path,
            name=ent["name"],
            entity_type=ent["type"],
            now=now,
        )
        link_entity_to_event(
            db_path,
            entity_id=entity_id,
            event_id=event_id,
            mention_role="subject" if ent == raw_entities[0] else "mention",
            now=now,
        )
        linked.append({
            "entity_id": entity_id,
            "name": normalize_entity_name(ent["name"]),
            "type": ent["type"],
        })
    return linked


# ---------------------------------------------------------------------------
# Batch backfill (process existing events without entity links)
# ---------------------------------------------------------------------------

def backfill_entities(
    db_path: str,
    *,
    limit: int = 500,
    now: str | None = None,
) -> dict[str, Any]:
    """Backfill entity extraction for events without entity links.

    Returns {processed: int, entities_created: int, links_created: int}.
    """
    now = now or _now_iso()
    init_entity_tables(db_path)
    with connect_world_intelligence_db(db_path) as conn:
        rows = conn.execute(
            """
            SELECT e.event_id, e.title_cn, e.summary_cn
            FROM world_intel_events e
            WHERE e.active_in_window = 1
              AND NOT EXISTS (
                  SELECT 1 FROM world_intel_entity_links el
                  WHERE el.event_id = e.event_id
              )
            ORDER BY e.last_seen_at DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()

    processed = 0
    total_links = 0
    entity_ids_seen: set[str] = set()
    for row in rows:
        event_id, title_cn, summary_cn = row[0], row[1], row[2] or ""
        linked = extract_and_link_entities(
            db_path,
            event_id=event_id,
            title_cn=title_cn,
            summary_cn=summary_cn,
            now=now,
        )
        total_links += len(linked)
        for ent in linked:
            entity_ids_seen.add(ent["entity_id"])
        processed += 1

    return {
        "processed": processed,
        "entities_created": len(entity_ids_seen),
        "links_created": total_links,
    }


# ---------------------------------------------------------------------------
# LLM-assisted NER
# ---------------------------------------------------------------------------

_NER_SYSTEM_PROMPT = """你是一个命名实体识别系统。从给定的新闻标题和摘要中提取所有命名实体。

返回 JSON 数组，每个元素: {"name": "实体名", "type": "person|organization|place"}

规则：
- person: 人名（政治人物、企业家、公众人物等）
- organization: 组织/机构/公司（政府部门、企业、国际组织等）
- place: 地名（国家、城市、地区等）
- 只提取明确的命名实体，不提取泛指词（如"政府"、"专家"）
- 用原文中出现的名称，不翻译
- 若无实体返回空数组 []"""


def extract_entities_llm(
    text: str,
    *,
    llm_fn: Any = None,
) -> list[dict[str, str]]:
    """Extract entities using LLM. llm_fn(system_prompt, user_text) -> dict with 'entities' key."""
    if not llm_fn or not text.strip():
        return []
    try:
        result = llm_fn(_NER_SYSTEM_PROMPT, text)
        entities_raw = result if isinstance(result, list) else (result.get("entities") or result.get("result") or [])
        seen: set[str] = set()
        entities: list[dict[str, str]] = []
        for ent in entities_raw:
            if not isinstance(ent, dict):
                continue
            name = str(ent.get("name") or "").strip()
            etype = str(ent.get("type") or "unknown").strip().lower()
            if not name or len(name) < 2 or name in seen:
                continue
            if etype not in ("person", "organization", "place"):
                etype = "unknown"
            seen.add(name)
            entities.append({"name": name, "type": etype})
        return entities
    except Exception:
        return []


def backfill_entities_with_llm(
    db_path: str,
    *,
    llm_fn: Any = None,
    limit: int = 200,
    now: str | None = None,
) -> dict[str, Any]:
    """Backfill entities using LLM for events with 0 dictionary-extracted entities.

    llm_fn(system_prompt: str, user_text: str) -> dict | list
    """
    now = now or _now_iso()
    if not llm_fn:
        return {"processed": 0, "llm_extracted": 0, "links_created": 0, "error": "no llm_fn provided"}
    init_entity_tables(db_path)
    with connect_world_intelligence_db(db_path) as conn:
        rows = conn.execute(
            """
            SELECT e.event_id, e.title_cn, e.summary_cn
            FROM world_intel_events e
            WHERE e.active_in_window = 1
              AND NOT EXISTS (
                  SELECT 1 FROM world_intel_entity_links el
                  WHERE el.event_id = e.event_id
              )
            ORDER BY e.last_seen_at DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()

    processed = 0
    llm_extracted = 0
    total_links = 0
    for row in rows:
        event_id, title_cn, summary_cn = row[0], row[1] or "", row[2] or ""
        text = f"{title_cn} {summary_cn}".strip()
        llm_entities = extract_entities_llm(text, llm_fn=llm_fn)
        for ent in llm_entities:
            entity_id = upsert_entity(
                db_path, name=ent["name"], entity_type=ent["type"], now=now,
            )
            link_entity_to_event(
                db_path, entity_id=entity_id, event_id=event_id,
                mention_role="subject" if ent == llm_entities[0] else "mention",
                now=now,
            )
            total_links += 1
        if llm_entities:
            llm_extracted += 1
        processed += 1

    return {
        "processed": processed,
        "llm_extracted": llm_extracted,
        "links_created": total_links,
    }


# ---------------------------------------------------------------------------
# Query: search events by entity
# ---------------------------------------------------------------------------

def search_events_by_entity(
    db_path: str,
    *,
    entity_name: str,
    limit: int = 20,
) -> dict[str, Any]:
    """Search events linked to a named entity.

    Returns {status, entity_name, entity_id, entity_type, events: [...]}.
    """
    canonical = normalize_entity_name(entity_name)
    init_entity_tables(db_path)
    with connect_world_intelligence_db(db_path) as conn:
        ent_row = conn.execute(
            "SELECT entity_id, name_canonical, entity_type, mention_count FROM world_intel_entities WHERE name_canonical = ?",
            (canonical,),
        ).fetchone()
        if not ent_row:
            return {
                "status": "not_found",
                "entity_name": canonical,
                "query_type": "entity_registry_lookup",
                "guidance": "这是实体 registry 查询，不是自由文本搜索；自由文本请用 world_intelligence_unified_search。",
                "entity_id": None,
                "entity_type": None,
                "events": [],
            }
        entity_id, name_canonical, entity_type, mention_count = ent_row
        events = conn.execute(
            """
            SELECT e.event_id, e.title_cn, e.main_category,
                   e.importance_judgement, e.first_seen_at, e.last_seen_at,
                   e.primary_geo, el.mention_role
            FROM world_intel_entity_links el
            JOIN world_intel_events e ON el.event_id = e.event_id
            WHERE el.entity_id = ? AND e.active_in_window = 1
            ORDER BY e.last_seen_at DESC
            LIMIT ?
            """,
            (entity_id, limit),
        ).fetchall()
    return {
        "status": "ok",
        "entity_name": name_canonical,
        "entity_id": entity_id,
        "entity_type": entity_type,
        "mention_count": mention_count,
        "events": [
            {
                "event_id": r[0],
                "title_cn": r[1],
                "main_category": r[2],
                "importance": r[3],
                "first_seen_at": r[4],
                "last_seen_at": r[5],
                "primary_geo": r[6],
                "mention_role": r[7],
            }
            for r in events
        ],
    }


# ---------------------------------------------------------------------------
# Query: list top entities
# ---------------------------------------------------------------------------

def list_top_entities(
    db_path: str,
    *,
    entity_type: str | None = None,
    limit: int = 30,
) -> list[dict[str, Any]]:
    """List entities ordered by mention count."""
    init_entity_tables(db_path)
    with connect_world_intelligence_db(db_path) as conn:
        if entity_type:
            rows = conn.execute(
                """
                SELECT entity_id, name_canonical, entity_type, mention_count,
                       first_seen_at, last_seen_at
                FROM world_intel_entities
                WHERE entity_type = ?
                ORDER BY mention_count DESC
                LIMIT ?
                """,
                (entity_type, limit),
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT entity_id, name_canonical, entity_type, mention_count,
                       first_seen_at, last_seen_at
                FROM world_intel_entities
                ORDER BY mention_count DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
    return [
        {
            "entity_id": r[0],
            "name": r[1],
            "type": r[2],
            "mention_count": r[3],
            "first_seen_at": r[4],
            "last_seen_at": r[5],
        }
        for r in rows
    ]
