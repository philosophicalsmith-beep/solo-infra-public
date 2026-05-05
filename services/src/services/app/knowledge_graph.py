"""Lightweight SQLite knowledge graph for intelligence and CKR objects."""

from __future__ import annotations

from collections import deque
from datetime import datetime, timezone
import hashlib
import json
import sqlite3
from typing import Any, Callable

from services.sqlite_schema import assert_supported_schema_version, ensure_schema_versions_table, record_schema_version
from services.sqlite_runtime import connect_sqlite


CommunitySummarizer = Callable[[dict[str, Any]], str]
KNOWLEDGE_GRAPH_SCHEMA_NAME = "services.app.knowledge_graph"
KNOWLEDGE_GRAPH_SCHEMA_VERSION = 1


def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def init_knowledge_graph_tables(db_path: str) -> None:
    with connect_sqlite(db_path, wal=True) as conn:
        ensure_schema_versions_table(conn)
        assert_supported_schema_version(conn, KNOWLEDGE_GRAPH_SCHEMA_NAME, KNOWLEDGE_GRAPH_SCHEMA_VERSION)
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS knowledge_graph_nodes (
                node_id TEXT PRIMARY KEY,
                node_type TEXT NOT NULL,
                label TEXT NOT NULL,
                canonical_key TEXT NOT NULL DEFAULT '',
                payload_json TEXT NOT NULL DEFAULT '{}',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_knowledge_graph_nodes_type_key
            ON knowledge_graph_nodes(node_type, canonical_key)
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS knowledge_graph_edges (
                edge_id TEXT PRIMARY KEY,
                source_node_id TEXT NOT NULL,
                target_node_id TEXT NOT NULL,
                edge_type TEXT NOT NULL,
                weight REAL NOT NULL DEFAULT 1.0,
                evidence_json TEXT NOT NULL DEFAULT '{}',
                created_at TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_knowledge_graph_edges_source
            ON knowledge_graph_edges(source_node_id, edge_type)
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_knowledge_graph_edges_target
            ON knowledge_graph_edges(target_node_id, edge_type)
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS knowledge_graph_communities (
                community_id TEXT PRIMARY KEY,
                scope_key TEXT NOT NULL,
                node_ids_json TEXT NOT NULL DEFAULT '[]',
                summary_text TEXT NOT NULL,
                source_edge_ids_json TEXT NOT NULL DEFAULT '[]',
                updated_at TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_knowledge_graph_communities_scope
            ON knowledge_graph_communities(scope_key, updated_at)
            """
        )
        record_schema_version(conn, KNOWLEDGE_GRAPH_SCHEMA_NAME, KNOWLEDGE_GRAPH_SCHEMA_VERSION)
        conn.commit()


def sync_world_intel_event_to_knowledge_graph(db_path: str, *, event_id: str, now: str | None = None) -> dict[str, Any]:
    init_knowledge_graph_tables(db_path)
    timestamp = str(now or _now_iso())
    normalized_event_id = str(event_id or "").strip()
    with connect_sqlite(db_path, row_factory=True, wal=True) as conn:
        event = conn.execute(
            """
            SELECT event_id, title_cn, title_original, summary_cn, main_category,
                   topic_tags_json, primary_geo, importance_judgement, last_seen_at
            FROM world_intel_events
            WHERE event_id = ?
            LIMIT 1
            """,
            (normalized_event_id,),
        ).fetchone()
        if event is None:
            return {"status": "missing", "event_id": normalized_event_id}
        event_node_id = _upsert_node(
            conn,
            node_type="event",
            canonical_key=f"world_intel:{normalized_event_id}",
            label=str(event["title_cn"] or event["title_original"] or normalized_event_id),
            payload={
                "source_system": "world_intelligence",
                "event_id": normalized_event_id,
                "summary_cn": str(event["summary_cn"] or ""),
                "main_category": str(event["main_category"] or ""),
                "topic_tags": _loads_json_array(event["topic_tags_json"]),
                "primary_geo": str(event["primary_geo"] or ""),
                "importance_judgement": str(event["importance_judgement"] or ""),
            },
            now=timestamp,
        )
        category = str(event["main_category"] or "").strip()
        if category:
            topic_node_id = _upsert_node(
                conn,
                node_type="topic",
                canonical_key=category,
                label=category,
                payload={"source_system": "world_intelligence", "topic_key": category},
                now=timestamp,
            )
            _upsert_edge(
                conn,
                source_node_id=event_node_id,
                target_node_id=topic_node_id,
                edge_type="belongs_to",
                evidence={"event_id": normalized_event_id, "field": "main_category"},
                now=timestamp,
            )
        _sync_world_event_sources(conn, event_node_id=event_node_id, event_id=normalized_event_id, now=timestamp)
        _sync_world_event_entities(conn, event_node_id=event_node_id, event_id=normalized_event_id, now=timestamp)
        conn.commit()
    return {"status": "ok", "event_id": normalized_event_id, "event_node_id": event_node_id}


def sync_ckr_object_to_knowledge_graph(db_path: str, *, knowledge_id: str, now: str | None = None) -> dict[str, Any]:
    init_knowledge_graph_tables(db_path)
    timestamp = str(now or _now_iso())
    normalized_id = str(knowledge_id or "").strip()
    with connect_sqlite(db_path, row_factory=True, wal=True) as conn:
        row = conn.execute(
            """
            SELECT id, object_type, title, canonical_text, authority_level,
                   confidence, primary_topic, source_refs_json, status, updated_at
            FROM knowledge_objects
            WHERE id = ?
            LIMIT 1
            """,
            (normalized_id,),
        ).fetchone()
        if row is None:
            return {"status": "missing", "knowledge_id": normalized_id}
        node_id = _sync_ckr_row(conn, row=row, now=timestamp)
        relation_rows = conn.execute(
            """
            SELECT r.id, r.subject_id, r.relation_type, r.object_id,
                   s.id AS subject_row_id, s.object_type AS subject_type, s.title AS subject_title,
                   s.canonical_text AS subject_text, s.authority_level AS subject_authority,
                   s.confidence AS subject_confidence, s.primary_topic AS subject_topic,
                   s.source_refs_json AS subject_refs, s.status AS subject_status,
                   o.id AS object_row_id, o.object_type AS object_type, o.title AS object_title,
                   o.canonical_text AS object_text, o.authority_level AS object_authority,
                   o.confidence AS object_confidence, o.primary_topic AS object_topic,
                   o.source_refs_json AS object_refs, o.status AS object_status
            FROM knowledge_relations AS r
            JOIN knowledge_objects AS s ON s.id = r.subject_id
            JOIN knowledge_objects AS o ON o.id = r.object_id
            WHERE r.subject_id = ? OR r.object_id = ?
            ORDER BY r.created_at ASC, r.id ASC
            """,
            (normalized_id, normalized_id),
        ).fetchall()
        for relation in relation_rows:
            subject_node_id = _sync_ckr_relation_side(conn, relation, prefix="subject", now=timestamp)
            object_node_id = _sync_ckr_relation_side(conn, relation, prefix="object", now=timestamp)
            _upsert_edge(
                conn,
                source_node_id=subject_node_id,
                target_node_id=object_node_id,
                edge_type=str(relation["relation_type"] or "related_to"),
                evidence={"relation_id": str(relation["id"] or ""), "source_system": "ckr"},
                now=timestamp,
            )
        conn.commit()
    return {"status": "ok", "knowledge_id": normalized_id, "node_id": node_id}


def build_knowledge_graph_neighborhood(db_path: str, *, node_id: str, depth: int = 1, limit: int = 50) -> dict[str, Any]:
    init_knowledge_graph_tables(db_path)
    start = str(node_id or "").strip()
    max_depth = max(int(depth or 0), 0)
    max_nodes = max(int(limit or 0), 1)
    with connect_sqlite(db_path, row_factory=True, readonly=True) as conn:
        seen: set[str] = set()
        queue: deque[tuple[str, int]] = deque([(start, 0)])
        edge_by_id: dict[str, sqlite3.Row] = {}
        while queue and len(seen) < max_nodes:
            current, current_depth = queue.popleft()
            if not current or current in seen:
                continue
            seen.add(current)
            if current_depth >= max_depth:
                continue
            rows = conn.execute(
                """
                SELECT edge_id, source_node_id, target_node_id, edge_type, weight, evidence_json, created_at
                FROM knowledge_graph_edges
                WHERE source_node_id = ? OR target_node_id = ?
                ORDER BY created_at ASC, edge_id ASC
                """,
                (current, current),
            ).fetchall()
            for edge in rows:
                edge_by_id[str(edge["edge_id"] or "")] = edge
                other = str(edge["target_node_id"] if edge["source_node_id"] == current else edge["source_node_id"])
                if other not in seen and len(seen) + len(queue) < max_nodes:
                    queue.append((other, current_depth + 1))
        nodes = _load_nodes(conn, node_ids=sorted(seen))
    return {
        "status": "ok" if nodes else "missing",
        "center_node_id": start,
        "nodes": nodes,
        "edges": [_edge_to_dict(edge) for edge in edge_by_id.values()],
    }


def summarize_knowledge_graph_community(
    db_path: str,
    *,
    scope_key: str,
    summarizer: CommunitySummarizer | None = None,
    now: str | None = None,
) -> dict[str, Any]:
    init_knowledge_graph_tables(db_path)
    timestamp = str(now or _now_iso())
    normalized_scope = str(scope_key or "").strip()
    with connect_sqlite(db_path, row_factory=True, wal=True) as conn:
        node_rows = conn.execute(
            """
            SELECT node_id, node_type, label, canonical_key, payload_json, created_at, updated_at
            FROM knowledge_graph_nodes
            WHERE canonical_key = ?
               OR payload_json LIKE ?
            ORDER BY updated_at DESC, node_id ASC
            LIMIT 50
            """,
            (normalized_scope, f"%{normalized_scope}%"),
        ).fetchall()
        if not node_rows:
            node_rows = conn.execute(
                """
                SELECT node_id, node_type, label, canonical_key, payload_json, created_at, updated_at
                FROM knowledge_graph_nodes
                ORDER BY updated_at DESC, node_id ASC
                LIMIT 50
                """
            ).fetchall()
        node_ids = [str(row["node_id"] or "") for row in node_rows if str(row["node_id"] or "")]
        edge_rows = []
        if node_ids:
            placeholders = ",".join("?" for _ in node_ids)
            edge_rows = conn.execute(
                f"""
                SELECT edge_id, source_node_id, target_node_id, edge_type, weight, evidence_json, created_at
                FROM knowledge_graph_edges
                WHERE source_node_id IN ({placeholders})
                   OR target_node_id IN ({placeholders})
                ORDER BY created_at ASC, edge_id ASC
                """,
                tuple(node_ids + node_ids),
            ).fetchall()
        nodes = [_node_to_dict(row) for row in node_rows]
        edges = [_edge_to_dict(row) for row in edge_rows]
        source_edge_ids = [edge["edge_id"] for edge in edges if edge["edge_id"]]
        summary_input = {"scope_key": normalized_scope, "nodes": nodes, "edges": edges}
        summary_text = summarizer(summary_input) if summarizer is not None else _default_community_summary(summary_input)
        community_id = "kgc_" + _stable_id("knowledge-graph-community", normalized_scope)
        conn.execute(
            """
            INSERT INTO knowledge_graph_communities (
                community_id, scope_key, node_ids_json, summary_text,
                source_edge_ids_json, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(community_id) DO UPDATE SET
                node_ids_json = excluded.node_ids_json,
                summary_text = excluded.summary_text,
                source_edge_ids_json = excluded.source_edge_ids_json,
                updated_at = excluded.updated_at
            """,
            (
                community_id,
                normalized_scope,
                json.dumps(node_ids, ensure_ascii=False, sort_keys=True),
                str(summary_text or "").strip(),
                json.dumps(source_edge_ids, ensure_ascii=False, sort_keys=True),
                timestamp,
            ),
        )
        conn.commit()
    return {
        "status": "ok",
        "community_id": community_id,
        "scope_key": normalized_scope,
        "summary_text": str(summary_text or "").strip(),
        "node_ids": node_ids,
        "source_edge_ids": source_edge_ids,
    }


def _sync_world_event_sources(conn: sqlite3.Connection, *, event_node_id: str, event_id: str, now: str) -> None:
    rows = conn.execute(
        """
        SELECT publisher, url, source_type, published_at, title_original
        FROM world_intel_event_sources
        WHERE event_id = ?
        ORDER BY published_at DESC, url ASC
        """,
        (event_id,),
    ).fetchall()
    for row in rows:
        publisher = str(row["publisher"] or "").strip()
        url = str(row["url"] or "").strip()
        label = publisher or url
        if not label:
            continue
        source_node_id = _upsert_node(
            conn,
            node_type="source",
            canonical_key=url or publisher,
            label=label,
            payload={
                "publisher": publisher,
                "url": url,
                "source_type": str(row["source_type"] or ""),
                "published_at": str(row["published_at"] or ""),
                "title_original": str(row["title_original"] or ""),
            },
            now=now,
        )
        _upsert_edge(
            conn,
            source_node_id=event_node_id,
            target_node_id=source_node_id,
            edge_type="published_by",
            evidence={"event_id": event_id, "url": url, "publisher": publisher},
            now=now,
        )


def _sync_world_event_entities(conn: sqlite3.Connection, *, event_node_id: str, event_id: str, now: str) -> None:
    table_exists = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name='world_intel_entity_links'"
    ).fetchone()
    if table_exists is None:
        return
    rows = conn.execute(
        """
        SELECT e.entity_id, e.name_canonical, e.entity_type, el.mention_role
        FROM world_intel_entity_links AS el
        JOIN world_intel_entities AS e ON e.entity_id = el.entity_id
        WHERE el.event_id = ?
        ORDER BY e.name_canonical ASC
        """,
        (event_id,),
    ).fetchall()
    for row in rows:
        entity_node_id = _upsert_node(
            conn,
            node_type="entity",
            canonical_key=str(row["name_canonical"] or ""),
            label=str(row["name_canonical"] or row["entity_id"] or ""),
            payload={
                "entity_id": str(row["entity_id"] or ""),
                "entity_type": str(row["entity_type"] or ""),
                "mention_role": str(row["mention_role"] or ""),
            },
            now=now,
        )
        _upsert_edge(
            conn,
            source_node_id=event_node_id,
            target_node_id=entity_node_id,
            edge_type="mentions",
            evidence={"event_id": event_id, "entity_id": str(row["entity_id"] or "")},
            now=now,
        )


def _sync_ckr_row(conn: sqlite3.Connection, *, row: sqlite3.Row, now: str) -> str:
    object_id = str(row["id"] or "")
    object_type = str(row["object_type"] or "knowledge")
    node_id = _upsert_node(
        conn,
        node_type=object_type,
        canonical_key=f"ckr:{object_id}",
        label=str(row["title"] or object_id),
        payload={
            "source_system": "ckr",
            "knowledge_id": object_id,
            "canonical_text": str(row["canonical_text"] or ""),
            "authority_level": str(row["authority_level"] or ""),
            "confidence": str(row["confidence"] or ""),
            "primary_topic": str(row["primary_topic"] or ""),
            "source_refs": _loads_json_array(row["source_refs_json"]),
            "status": str(row["status"] or ""),
        },
        now=now,
    )
    primary_topic = str(row["primary_topic"] or "").strip()
    if primary_topic and object_type != "topic":
        topic_node_id = _upsert_node(
            conn,
            node_type="topic",
            canonical_key=primary_topic,
            label=primary_topic,
            payload={"source_system": "ckr", "topic_key": primary_topic},
            now=now,
        )
        _upsert_edge(
            conn,
            source_node_id=node_id,
            target_node_id=topic_node_id,
            edge_type="belongs_to",
            evidence={"knowledge_id": object_id, "field": "primary_topic"},
            now=now,
        )
    return node_id


def _sync_ckr_relation_side(conn: sqlite3.Connection, relation: sqlite3.Row, *, prefix: str, now: str) -> str:
    payload = {
        "id": relation[f"{prefix}_row_id"],
        "object_type": relation[f"{prefix}_type"],
        "title": relation[f"{prefix}_title"],
        "canonical_text": relation[f"{prefix}_text"],
        "authority_level": relation[f"{prefix}_authority"],
        "confidence": relation[f"{prefix}_confidence"],
        "primary_topic": relation[f"{prefix}_topic"],
        "source_refs_json": relation[f"{prefix}_refs"],
        "status": relation[f"{prefix}_status"],
    }
    return _sync_ckr_row(conn, row=_MappingRow(payload), now=now)


def _upsert_node(
    conn: sqlite3.Connection,
    *,
    node_type: str,
    canonical_key: str,
    label: str,
    payload: dict[str, Any],
    now: str,
) -> str:
    normalized_type = str(node_type or "unknown").strip()
    normalized_key = str(canonical_key or label or "").strip()
    node_id = "kgn_" + _stable_id("knowledge-graph-node", normalized_type, normalized_key)
    conn.execute(
        """
        INSERT INTO knowledge_graph_nodes (
            node_id, node_type, label, canonical_key, payload_json, created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(node_id) DO UPDATE SET
            node_type = excluded.node_type,
            label = excluded.label,
            canonical_key = excluded.canonical_key,
            payload_json = excluded.payload_json,
            updated_at = excluded.updated_at
        """,
        (
            node_id,
            normalized_type,
            str(label or normalized_key).strip(),
            normalized_key,
            json.dumps(dict(payload or {}), ensure_ascii=False, sort_keys=True),
            now,
            now,
        ),
    )
    return node_id


def _upsert_edge(
    conn: sqlite3.Connection,
    *,
    source_node_id: str,
    target_node_id: str,
    edge_type: str,
    evidence: dict[str, Any],
    now: str,
    weight: float = 1.0,
) -> str:
    normalized_type = str(edge_type or "related_to").strip()
    edge_id = "kge_" + _stable_id("knowledge-graph-edge", source_node_id, target_node_id, normalized_type)
    conn.execute(
        """
        INSERT INTO knowledge_graph_edges (
            edge_id, source_node_id, target_node_id, edge_type, weight, evidence_json, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(edge_id) DO UPDATE SET
            weight = excluded.weight,
            evidence_json = excluded.evidence_json
        """,
        (
            edge_id,
            str(source_node_id or "").strip(),
            str(target_node_id or "").strip(),
            normalized_type,
            float(weight or 1.0),
            json.dumps(dict(evidence or {}), ensure_ascii=False, sort_keys=True),
            now,
        ),
    )
    return edge_id


def _load_nodes(conn: sqlite3.Connection, *, node_ids: list[str]) -> list[dict[str, Any]]:
    if not node_ids:
        return []
    placeholders = ",".join("?" for _ in node_ids)
    rows = conn.execute(
        f"""
        SELECT node_id, node_type, label, canonical_key, payload_json, created_at, updated_at
        FROM knowledge_graph_nodes
        WHERE node_id IN ({placeholders})
        ORDER BY node_type ASC, label ASC
        """,
        tuple(node_ids),
    ).fetchall()
    return [_node_to_dict(row) for row in rows]


def _node_to_dict(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "node_id": str(row["node_id"] or ""),
        "node_type": str(row["node_type"] or ""),
        "label": str(row["label"] or ""),
        "canonical_key": str(row["canonical_key"] or ""),
        "payload": _loads_json_object(row["payload_json"]),
        "created_at": str(row["created_at"] or ""),
        "updated_at": str(row["updated_at"] or ""),
    }


def _edge_to_dict(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "edge_id": str(row["edge_id"] or ""),
        "source_node_id": str(row["source_node_id"] or ""),
        "target_node_id": str(row["target_node_id"] or ""),
        "edge_type": str(row["edge_type"] or ""),
        "weight": float(row["weight"] or 0),
        "evidence": _loads_json_object(row["evidence_json"]),
        "created_at": str(row["created_at"] or ""),
    }


def _default_community_summary(payload: dict[str, Any]) -> str:
    scope_key = str(payload.get("scope_key") or "global")
    nodes = list(payload.get("nodes") or [])
    edges = list(payload.get("edges") or [])
    labels = [str(node.get("label") or "") for node in nodes[:5] if str(node.get("label") or "")]
    label_text = "、".join(labels) if labels else "暂无节点"
    return f"{scope_key} 社区包含 {len(nodes)} 个节点、{len(edges)} 条证据边；核心节点：{label_text}。"


def _loads_json_object(value: Any) -> dict[str, Any]:
    try:
        payload = json.loads(value or "{}")
    except (TypeError, json.JSONDecodeError):
        return {}
    return dict(payload or {}) if isinstance(payload, dict) else {}


def _stable_id(*parts: Any) -> str:
    payload = "\x1f".join(str(part or "").strip() for part in parts)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


def _loads_json_array(value: Any) -> list[Any]:
    try:
        payload = json.loads(value or "[]")
    except (TypeError, json.JSONDecodeError):
        return []
    return list(payload or []) if isinstance(payload, list) else []


class _MappingRow:
    def __init__(self, payload: dict[str, Any]):
        self._payload = dict(payload)

    def __getitem__(self, key: str) -> Any:
        return self._payload.get(key)
