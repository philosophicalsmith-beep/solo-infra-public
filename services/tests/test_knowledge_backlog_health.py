from __future__ import annotations

from knowledge_base.store import enqueue_knowledge_inbox_item, init_db
from services.app.knowledge_backlog_health import build_knowledge_backlog_health


def test_knowledge_backlog_health_identifies_triage_bottleneck(tmp_path):
    db_path = str(tmp_path / "knowledge.db")
    conn = init_db(db_path)
    try:
        for index in range(4):
            item = enqueue_knowledge_inbox_item(
                conn,
                {
                    "source_type": "rss",
                    "source_item_id": f"item-{index}",
                    "title": f"材料 {index}",
                    "raw_content": "材料正文",
                    "created_at": f"2026-04-24T11:0{index}:00+00:00",
                    "updated_at": f"2026-04-24T11:0{index}:00+00:00",
                },
            )
            conn.execute(
                """
                UPDATE knowledge_inbox
                SET extract_status = 'done',
                    triage_status = 'pending',
                    write_status = 'pending'
                WHERE id = ?
                """,
                (item["inbox_id"],),
            )
        conn.execute(
            """
            UPDATE knowledge_inbox
            SET triage_status = 'done',
                route_decision = 'knowledge',
                write_status = 'pending',
                updated_at = '2026-04-24T11:58:00+00:00'
            WHERE id = (
                SELECT id FROM knowledge_inbox ORDER BY created_at LIMIT 1
            )
            """
        )
        conn.commit()
    finally:
        conn.close()

    health = build_knowledge_backlog_health(
        db_path,
        now="2026-04-24T12:00:00+00:00",
    )

    assert health["status"] == "attention"
    assert health["bottleneck_stage"] == "triage"
    assert health["queues"]["triage"]["pending_count"] == 3
    assert health["queues"]["triage"]["throughput_last_15m"] == 1


def test_knowledge_backlog_health_marks_dirty_index_as_bottleneck(tmp_path):
    db_path = str(tmp_path / "knowledge.db")
    conn = init_db(db_path)
    try:
        conn.execute(
            """
            INSERT INTO knowledge_index_dirty (object_id, dirty_since, mutation_type)
            VALUES ('obj-1', '2026-04-24T11:45:00+00:00', 'upsert')
            """
        )
        conn.commit()
    finally:
        conn.close()

    health = build_knowledge_backlog_health(
        db_path,
        now="2026-04-24T12:00:00+00:00",
    )

    assert health["status"] == "attention"
    assert health["bottleneck_stage"] == "index"
    assert health["queues"]["index"]["pending_count"] == 1


def test_knowledge_backlog_health_surfaces_stale_claims_and_recent_failures(tmp_path):
    db_path = str(tmp_path / "knowledge.db")
    conn = init_db(db_path)
    try:
        stale = enqueue_knowledge_inbox_item(
            conn,
            {
                "source_type": "rss",
                "source_item_id": "stale-extract",
                "title": "卡住的抽取任务",
                "url": "https://example.com/stale",
                "created_at": "2026-04-24T11:00:00+00:00",
                "updated_at": "2026-04-24T11:00:00+00:00",
            },
        )
        failed = enqueue_knowledge_inbox_item(
            conn,
            {
                "source_type": "rss",
                "source_item_id": "failed-extract",
                "title": "失败材料标题很长但应该被摘要展示",
                "url": "https://example.com/failed",
                "created_at": "2026-04-24T11:01:00+00:00",
                "updated_at": "2026-04-24T11:50:00+00:00",
            },
        )
        conn.execute(
            """
            UPDATE knowledge_inbox
            SET extract_status = 'processing',
                claimed_by = 'worker-a',
                claimed_at = '2026-04-24T11:20:00+00:00'
            WHERE id = ?
            """,
            (stale["inbox_id"],),
        )
        conn.execute(
            """
            UPDATE knowledge_inbox
            SET extract_status = 'failed',
                last_error = 'knowledge extract item timed out after 45s',
                updated_at = '2026-04-24T11:50:00+00:00'
            WHERE id = ?
            """,
            (failed["inbox_id"],),
        )
        conn.commit()
    finally:
        conn.close()

    health = build_knowledge_backlog_health(
        db_path,
        now="2026-04-24T12:00:00+00:00",
    )

    assert health["status"] == "attention"
    assert health["bottleneck_stage"] == "extract"
    assert health["summary"]["stale_claimed_count"] == 1
    assert health["queues"]["extract"]["pending_count"] == 0
    assert health["queues"]["extract"]["failed_count"] == 1
    assert health["queues"]["extract"]["retry_count"] == 1
    assert health["queues"]["extract"]["stale_claimed_count"] == 1
    assert health["recent_failures"][0]["stage"] == "extract"
    assert "timed out" in health["recent_failures"][0]["last_error"]


def test_knowledge_backlog_health_surfaces_failed_index_status(tmp_path):
    db_path = str(tmp_path / "knowledge.db")
    conn = init_db(db_path)
    try:
        conn.execute(
            """
            INSERT INTO knowledge_objects (
                id, object_type, title, canonical_text, authority_level, confidence,
                primary_topic, facets_json, source_refs_json, status, index_sync_status,
                created_at, updated_at
            ) VALUES (
                'ko-index-failed', 'claim', '索引失败对象', '正文', 'compiled', 'mid',
                'index', '{}', '[]', 'shadow', 'failed',
                '2026-04-24T11:20:00+00:00', '2026-04-24T11:30:00+00:00'
            )
            """
        )
        conn.commit()
    finally:
        conn.close()

    health = build_knowledge_backlog_health(
        db_path,
        now="2026-04-24T12:00:00+00:00",
    )

    assert health["status"] == "attention"
    assert health["bottleneck_stage"] == "index"
    assert health["queues"]["index"]["failed_count"] == 1
    assert health["queues"]["index"]["retry_count"] == 1
    assert health["summary"]["failed_count"] == 1
