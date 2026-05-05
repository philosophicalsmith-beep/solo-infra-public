import sqlite3
from datetime import datetime, timezone

from knowledge_base.store import claim_knowledge_inbox_items, enqueue_knowledge_inbox_item, get_knowledge_inbox_item, init_db
from knowledge_base.telegram_knowledge_adapter import _classify_and_normalize
from services.app.knowledge_freshrss_adapter import _normalize_to_ckr_items
from services.app.knowledge_pipeline.inbox_ingest import enqueue_normalized_items_to_inbox


def test_freshrss_ingress_enqueues_without_ckr_write(tmp_path):
    conn = init_db(str(tmp_path / "knowledge.db"))
    items = _normalize_to_ckr_items(
        [
            {
                "id": "entry-1",
                "title": "全球芯片供应链观察",
                "content": "正文内容",
                "url": "https://example.com/chips",
                "source": "深度周刊",
                "category": "知识源",
                "published": int(datetime(2026, 4, 19, 8, 0, tzinfo=timezone.utc).timestamp()),
            }
        ],
        now=datetime(2026, 4, 19, 9, 0, tzinfo=timezone.utc),
    )

    report = enqueue_normalized_items_to_inbox(
        conn=conn,
        normalized_items=items,
        source_name="freshrss",
    )

    assert report["received"] == 1
    inbox_row = conn.execute(
        "SELECT id FROM knowledge_inbox WHERE source_type = 'freshrss_knowledge'"
    ).fetchone()
    assert inbox_row is not None
    inbox_item = get_knowledge_inbox_item(conn, inbox_row["id"])
    assert inbox_item is not None
    assert inbox_item["source_channel"] == "freshrss"
    assert inbox_item["url"] == "https://example.com/chips"
    assert inbox_item["provenance"]["publisher"] == "深度周刊"
    assert inbox_item["document_id"] == ""
    assert inbox_item["extract_status"] == "pending"
    assert inbox_item["raw_payload"]["legacy_document_id"] != ""
    assert conn.execute("SELECT COUNT(*) FROM knowledge_objects").fetchone()[0] == 0
    conn.close()


def test_ingress_only_preserves_document_id_when_extract_already_done(tmp_path):
    conn = init_db(str(tmp_path / "knowledge.db"))

    report = enqueue_normalized_items_to_inbox(
        conn=conn,
        normalized_items=[
            {
                "source_type": "telegram_note",
                "title": "已归档材料",
                "content": "正文",
                "document_id": "doc-existing",
                "extract_status": "done",
            }
        ],
        source_name="telegram",
    )

    assert report["received"] == 1
    row = conn.execute("SELECT id FROM knowledge_inbox").fetchone()
    inbox_item = get_knowledge_inbox_item(conn, row["id"])
    assert inbox_item is not None
    assert inbox_item["document_id"] == "doc-existing"
    assert inbox_item["extract_status"] == "done"
    assert inbox_item["raw_payload"]["legacy_document_id"] == "doc-existing"
    conn.close()


def test_telegram_ingress_enqueues_message_variants(tmp_path):
    conn = init_db(str(tmp_path / "knowledge.db"))
    long_text = "知识管理系统需要把材料层和对象层彻底拆开。" * 20
    items = []
    items.extend(
        _classify_and_normalize(
            text="补一条链接上下文 https://example.com/briefing",
            msg_date=1700000000,
            update_id=101,
            chat_id="12345",
            message_id=9001,
            report={"url_items": 0, "text_items": 0, "longtext_items": 0, "note_items": 0, "extract_errors": 0},
        )
    )
    items.extend(
        _classify_and_normalize(
            text=long_text,
            msg_date=1700000001,
            update_id=102,
            chat_id="12345",
            message_id=9002,
            report={"url_items": 0, "text_items": 0, "longtext_items": 0, "note_items": 0, "extract_errors": 0},
        )
    )
    items.extend(
        _classify_and_normalize(
            text="灵感：把 triage 和 write 解耦",
            msg_date=1700000002,
            update_id=103,
            chat_id="12345",
            message_id=9003,
            report={"url_items": 0, "text_items": 0, "longtext_items": 0, "note_items": 0, "extract_errors": 0},
        )
    )

    report = enqueue_normalized_items_to_inbox(
        conn=conn,
        normalized_items=items,
        source_name="telegram",
    )

    assert report["received"] == 4
    rows = conn.execute(
        """
        SELECT id, source_type
        FROM knowledge_inbox
        WHERE source_channel = 'telegram'
        ORDER BY created_at ASC
        """
    ).fetchall()
    assert [row["source_type"] for row in rows] == [
        "telegram_note",
        "telegram_url",
        "telegram_longtext",
        "telegram_note",
    ]

    first_item = get_knowledge_inbox_item(conn, rows[0]["id"])
    assert first_item is not None
    assert first_item["provenance"]["telegram_update_id"] == 101
    assert first_item["provenance"]["capture_mode"] == "quick_note"
    assert first_item["provenance"]["embedded_urls"] == ["https://example.com/briefing"]
    assert first_item["provenance"]["telegram_chat_id"] == "12345"
    assert first_item["provenance"]["telegram_message_id"] == "9001"
    assert first_item["source_item_id"] == "tg:101:note"

    second_item = get_knowledge_inbox_item(conn, rows[1]["id"])
    assert second_item is not None
    assert second_item["provenance"]["parent_source_item_id"] == first_item["source_item_id"]
    assert second_item["source_item_id"] == "tg:101:url:0"
    conn.close()


def test_knowledge_inbox_assigns_default_lane_from_source_type(tmp_path):
    conn = init_db(str(tmp_path / "knowledge.db"))

    tg = enqueue_knowledge_inbox_item(
        conn,
        {
            "source_type": "telegram_url",
            "source_channel": "telegram",
            "source_item_id": "tg-1",
            "title": "人工提交链接",
            "url": "https://example.com/manual",
            "content_hash": "hash-tg-1",
        },
        now="2026-04-25T10:00:00+00:00",
    )
    rss = enqueue_knowledge_inbox_item(
        conn,
        {
            "source_type": "freshrss_knowledge",
            "source_channel": "freshrss",
            "source_item_id": "rss-1",
            "title": "自动订阅材料",
            "url": "https://example.com/feed",
            "content_hash": "hash-rss-1",
        },
        now="2026-04-25T10:01:00+00:00",
    )

    tg_item = get_knowledge_inbox_item(conn, tg["inbox_id"])
    rss_item = get_knowledge_inbox_item(conn, rss["inbox_id"])

    assert tg_item["lane"] == "interactive"
    assert tg_item["priority"] == 10
    assert rss_item["lane"] == "routine"
    assert rss_item["priority"] == 100
    conn.close()


def test_telegram_youtube_url_enters_longform_video_lane(tmp_path):
    conn = init_db(str(tmp_path / "knowledge.db"))
    items = _classify_and_normalize(
        text="晚上看这个 https://www.youtube.com/watch?v=abc",
        msg_date=1700000100,
        update_id=104,
        report={"url_items": 0, "text_items": 0, "longtext_items": 0, "note_items": 0, "extract_errors": 0},
    )

    report = enqueue_normalized_items_to_inbox(
        conn=conn,
        normalized_items=items,
        source_name="telegram",
    )

    assert report["received"] == 2
    rows = conn.execute(
        """
        SELECT id, source_type
        FROM knowledge_inbox
        WHERE source_channel = 'telegram'
        ORDER BY created_at ASC
        """
    ).fetchall()
    assert [row["source_type"] for row in rows] == ["telegram_note", "youtube_url"]
    video_item = get_knowledge_inbox_item(conn, rows[1]["id"])
    assert video_item is not None
    assert video_item["lane"] == "longform_video"
    assert video_item["priority"] == 20
    assert video_item["provenance"]["capture_mode"] == "deferred_longform_extract"
    assert video_item["provenance"]["parent_source_item_id"] == "tg:104:note"
    conn.close()


def test_youtube_staging_brief_enters_knowledge_inbox(tmp_path):
    conn = init_db(str(tmp_path / "knowledge.db"))

    report = enqueue_normalized_items_to_inbox(
        conn=conn,
        normalized_items=[
            {
                "source_type": "youtube_video_brief",
                "title": "Agent 工作流方法",
                "content": "这是一条来自 YouTube staging 的摘要材料。",
                "url": "https://www.youtube.com/watch?v=abc123",
                "document_id": "doc-youtube-brief-1",
                "source_item_id": "youtube:abc123",
                "provenance": {
                    "capture_mode": "youtube_staging",
                    "video_id": "abc123",
                    "source_skill": "youtube-knowledge-intake",
                },
            }
        ],
        source_name="youtube_staging",
    )

    assert report["received"] == 1
    row = conn.execute(
        """
        SELECT source_type, source_channel, document_id, ingest_status, extract_status
        FROM knowledge_inbox
        ORDER BY created_at DESC
        LIMIT 1
        """
    ).fetchone()
    assert row is not None
    assert row["source_type"] == "youtube_video_brief"
    assert row["source_channel"] == "youtube_staging"
    assert row["document_id"] == ""
    assert row["ingest_status"] == "received"
    assert row["extract_status"] == "pending"
    inbox_item = get_knowledge_inbox_item(
        conn,
        conn.execute("SELECT id FROM knowledge_inbox ORDER BY created_at DESC LIMIT 1").fetchone()["id"],
    )
    assert inbox_item is not None
    assert inbox_item["raw_payload"]["legacy_document_id"] == "doc-youtube-brief-1"
    assert conn.execute("SELECT COUNT(*) FROM knowledge_objects").fetchone()[0] == 0
    conn.close()


def test_manual_youtube_url_enters_longform_video_lane(tmp_path):
    conn = init_db(str(tmp_path / "knowledge.db"))
    result = enqueue_knowledge_inbox_item(
        conn,
        {
            "source_type": "webui_url",
            "source_channel": "webui",
            "source_item_id": "webui-yt-1",
            "title": "手动保存的视频链接",
            "url": "https://www.youtube.com/watch?v=webui-video",
            "content_hash": "hash-webui-yt-1",
        },
    )

    item = get_knowledge_inbox_item(conn, result["inbox_id"])
    assert item is not None
    assert item["lane"] == "longform_video"
    assert item["priority"] == 20
    conn.close()


def test_init_db_backfills_legacy_telegram_urls_to_interactive_and_youtube_to_longform(tmp_path):
    db_path = tmp_path / "knowledge-legacy.db"
    conn = sqlite3.connect(db_path)
    conn.execute(
        """
        CREATE TABLE knowledge_inbox (
            id TEXT PRIMARY KEY,
            source_type TEXT NOT NULL,
            source_channel TEXT DEFAULT '',
            source_item_id TEXT DEFAULT '',
            title TEXT NOT NULL,
            url TEXT DEFAULT '',
            content_hash TEXT DEFAULT '',
            raw_content TEXT DEFAULT '',
            raw_payload_json TEXT DEFAULT '{}',
            provenance_json TEXT DEFAULT '{}',
            document_id TEXT DEFAULT '',
            route_hint TEXT DEFAULT '',
            route_decision TEXT DEFAULT '',
            triage_payload_json TEXT DEFAULT '{}',
            priority INTEGER NOT NULL DEFAULT 100,
            ingest_status TEXT NOT NULL DEFAULT 'received',
            extract_status TEXT NOT NULL DEFAULT 'pending',
            triage_status TEXT NOT NULL DEFAULT 'pending',
            write_status TEXT NOT NULL DEFAULT 'pending',
            attempt_count INTEGER NOT NULL DEFAULT 0,
            next_retry_at TEXT DEFAULT '',
            claimed_by TEXT DEFAULT '',
            claimed_at TEXT DEFAULT '',
            last_error TEXT DEFAULT '',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """
    )
    conn.execute(
        """
        INSERT INTO knowledge_inbox (
            id, source_type, source_channel, source_item_id, title, url, content_hash, created_at, updated_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            "legacy-tg-url",
            "telegram_url",
            "telegram",
            "tg-old-1",
            "普通人工链接",
            "https://example.com/a",
            "hash-legacy-tg-url",
            "2026-04-25T10:00:00+00:00",
            "2026-04-25T10:00:00+00:00",
        ),
    )
    conn.execute(
        """
        INSERT INTO knowledge_inbox (
            id, source_type, source_channel, source_item_id, title, url, content_hash, created_at, updated_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            "legacy-yt-url",
            "telegram_url",
            "telegram",
            "tg-old-2",
            "YouTube 链接",
            "https://www.youtube.com/watch?v=abc",
            "hash-legacy-yt-url",
            "2026-04-25T10:01:00+00:00",
            "2026-04-25T10:01:00+00:00",
        ),
    )
    conn.commit()
    conn.close()

    migrated = init_db(str(db_path))
    rows = migrated.execute(
        "SELECT id, lane FROM knowledge_inbox ORDER BY created_at ASC"
    ).fetchall()

    assert [(row["id"], row["lane"]) for row in rows] == [
        ("legacy-tg-url", "interactive"),
        ("legacy-yt-url", "longform_video"),
    ]
    migrated.close()


def test_claim_extract_prefers_interactive_lane_over_older_routine_feed(tmp_path):
    conn = init_db(str(tmp_path / "knowledge.db"))
    enqueue_knowledge_inbox_item(
        conn,
        {
            "source_type": "freshrss_knowledge",
            "source_channel": "freshrss",
            "source_item_id": "rss-old",
            "title": "更早的自动材料",
            "raw_content": "自动订阅正文",
            "content_hash": "hash-rss-old",
        },
        now="2026-04-25T09:00:00+00:00",
    )
    enqueue_knowledge_inbox_item(
        conn,
        {
            "source_type": "telegram_url",
            "source_channel": "telegram",
            "source_item_id": "tg-new",
            "title": "较晚的人工材料",
            "raw_content": "人工提交正文",
            "content_hash": "hash-tg-new",
        },
        now="2026-04-25T10:00:00+00:00",
    )

    claimed = claim_knowledge_inbox_items(
        conn,
        stage="extract",
        worker_name="extract-worker",
        limit=1,
        now="2026-04-25T10:01:00+00:00",
    )

    assert len(claimed) == 1
    assert claimed[0]["source_type"] == "telegram_url"
    assert claimed[0]["lane"] == "interactive"
    conn.close()


def test_claim_extract_prefers_wiki_bridge_even_if_existing_priority_is_worse(tmp_path):
    conn = init_db(str(tmp_path / "knowledge.db"))
    enqueue_knowledge_inbox_item(
        conn,
        {
            "source_type": "freshrss_knowledge",
            "source_channel": "freshrss",
            "source_item_id": "entry-freshrss",
            "title": "知识源洪峰",
            "raw_content": "这是一条 freshrss 材料。",
            "content_hash": "hash-freshrss",
        },
        now="2026-04-23T12:00:00+00:00",
    )
    enqueue_knowledge_inbox_item(
        conn,
        {
            "source_type": "wiki_bridge",
            "source_channel": "wiki",
            "source_item_id": "wiki-weekly-1",
            "title": "周桥接样本",
            "raw_content": "这是一条 wiki bridge 材料。",
            "content_hash": "hash-wiki-bridge",
            "priority": 100,
        },
        now="2026-04-23T12:01:00+00:00",
    )

    claimed = claim_knowledge_inbox_items(
        conn,
        stage="extract",
        worker_name="extract-worker",
        limit=1,
        now="2026-04-23T12:02:00+00:00",
    )

    assert len(claimed) == 1
    assert claimed[0]["source_type"] == "wiki_bridge"
    conn.close()


# ---------------------------------------------------------------------------
# Goal B: URL child duplicate provenance write-back
# ---------------------------------------------------------------------------

def test_duplicate_url_child_refs_written_back_to_parent_provenance(tmp_path):
    """When a URL child is deduped, the parent inbox row must record deduped_embedded_url_refs."""
    conn = init_db(str(tmp_path / "knowledge.db"))

    # Pre-existing telegram_url entry for the same URL
    existing = enqueue_knowledge_inbox_item(
        conn,
        {
            "source_type": "telegram_url",
            "source_channel": "telegram",
            "source_item_id": "tg:999:url:0",
            "title": "example.com",
            "url": "https://example.com/shared",
            "content_hash": "hash-existing-url",
        },
        now="2026-04-25T09:00:00+00:00",
    )
    assert existing["status"] == "received"
    existing_inbox_id = existing["inbox_id"]
    existing_item = get_knowledge_inbox_item(conn, existing_inbox_id)
    existing_source_item_id = existing_item["source_item_id"]

    # Mixed Telegram message: parent text + child URL (same URL = will be duplicate)
    items = _classify_and_normalize(
        text="这条正文是主材料 https://example.com/shared",
        msg_date=1700001000,
        update_id=500,
        chat_id="12345",
        message_id=8001,
        report={"url_items": 0, "text_items": 0, "longtext_items": 0, "note_items": 0, "extract_errors": 0},
    )

    report = enqueue_normalized_items_to_inbox(
        conn=conn,
        normalized_items=items,
        source_name="telegram",
    )

    # Identify parent (text item) and child (url item) results
    parent_results = [r for r in report["results"] if r.get("status") == "received"]
    duplicate_results = [r for r in report["results"] if r.get("status") == "duplicate"]
    assert len(parent_results) == 1, "parent text item should be received"
    assert len(duplicate_results) == 1, "url child should be duplicate"

    # Overall report must not be error
    assert report["status"] == "ok"
    assert report["received"] == 1
    assert report["duplicate"] == 1

    # Parent provenance must contain deduped_embedded_url_refs
    parent_inbox_id = parent_results[0]["inbox_id"]
    parent_item = get_knowledge_inbox_item(conn, parent_inbox_id)
    assert parent_item is not None
    assert "embedded_urls" in parent_item["provenance"]
    assert "deduped_embedded_url_refs" in parent_item["provenance"], (
        "parent provenance must carry deduped_embedded_url_refs after URL child duplicate"
    )

    refs = parent_item["provenance"]["deduped_embedded_url_refs"]
    assert len(refs) == 1
    ref = refs[0]
    assert ref["url"] == "https://example.com/shared"
    assert ref["duplicate_of_inbox_id"] == existing_inbox_id
    assert ref["existing_source_item_id"] == existing_source_item_id
    assert ref["parent_source_item_id"] == parent_item["source_item_id"]

    conn.close()


def test_url_only_duplicate_does_not_create_parent_or_report_error(tmp_path):
    """URL-only duplicates should not create a parent row and should not set report status to error."""
    conn = init_db(str(tmp_path / "knowledge.db"))

    # Pre-existing entry
    enqueue_knowledge_inbox_item(
        conn,
        {
            "source_type": "telegram_url",
            "source_channel": "telegram",
            "source_item_id": "tg:888:url:0",
            "title": "existing",
            "url": "https://example.com/url-only-dup",
            "content_hash": "hash-url-only-dup",
        },
    )

    # URL-only message (no text, no parent)
    items = _classify_and_normalize(
        text="https://example.com/url-only-dup",
        msg_date=1700002000,
        update_id=501,
        chat_id="12345",
        message_id=8002,
        report={"url_items": 0, "text_items": 0, "longtext_items": 0, "note_items": 0, "extract_errors": 0},
    )
    assert len(items) == 1
    assert items[0]["source_type"] == "telegram_url"

    report = enqueue_normalized_items_to_inbox(
        conn=conn,
        normalized_items=items,
        source_name="telegram",
    )

    assert report["status"] == "ok"
    assert report["received"] == 0
    assert report["duplicate"] == 1
    # No second inbox row created
    count = conn.execute("SELECT COUNT(*) FROM knowledge_inbox").fetchone()[0]
    assert count == 1

    conn.close()
