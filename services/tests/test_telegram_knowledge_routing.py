import json

from knowledge_base.store import get_knowledge_inbox_item, init_db
from knowledge_base.telegram_knowledge_adapter import _classify_and_normalize
from services.app.knowledge_pipeline.inbox_extract import run_inbox_extract_worker
from services.app.knowledge_pipeline.inbox_ingest import enqueue_normalized_items_to_inbox
from services.app.knowledge_pipeline.inbox_triage import run_inbox_triage_worker
from services.app.knowledge_pipeline.inbox_write import run_inbox_write_worker


def _tg_report() -> dict[str, int]:
    return {
        "url_items": 0,
        "text_items": 0,
        "attachment_items": 0,
        "image_items": 0,
        "longtext_items": 0,
        "note_items": 0,
        "extract_errors": 0,
    }


def _find_object_source_ref(conn, *, inbox_id: str) -> dict:
    rows = conn.execute("SELECT source_refs_json FROM knowledge_objects ORDER BY updated_at ASC").fetchall()
    for row in rows:
        for source_ref in json.loads(row["source_refs_json"]):
            if source_ref.get("inbox_id") == inbox_id:
                return source_ref
    raise AssertionError(f"missing knowledge object source_ref for inbox_id={inbox_id}")


def test_telegram_pure_text_message_routes_as_knowledge_material(tmp_path):
    conn = init_db(str(tmp_path / "knowledge.db"))
    items = _classify_and_normalize(
        text="灵感：Telegram 知识入口的短文本也应该进入 candidate 治理，而不是直接丢出 pipeline。",
        msg_date=1700000000,
        update_id=301,
        chat_id="12345",
        message_id=7001,
        report=_tg_report(),
    )

    enqueue_report = enqueue_normalized_items_to_inbox(
        conn=conn,
        normalized_items=items,
        source_name="telegram",
    )
    inbox_id = enqueue_report["results"][0]["inbox_id"]

    extract_report = run_inbox_extract_worker(
        conn=conn,
        runtime_config={"archive_documents_path": str(tmp_path / "archive")},
        limit=10,
    )
    triage_report = run_inbox_triage_worker(conn=conn, limit=10)
    write_report = run_inbox_write_worker(conn=conn, limit=10)

    inbox_item = get_knowledge_inbox_item(conn, inbox_id)
    assert extract_report["done"] == 1
    assert triage_report["done"] == 1
    assert write_report["done"] == 1
    assert inbox_item is not None
    assert inbox_item["source_type"] == "telegram_note"
    assert inbox_item["document_id"] != ""
    assert inbox_item["route_decision"] in {"knowledge", "review"}
    assert inbox_item["route_decision"] != "outbox"
    assert conn.execute("SELECT COUNT(*) FROM documents").fetchone()[0] == 1
    assert conn.execute("SELECT COUNT(*) FROM knowledge_objects").fetchone()[0] >= 1

    source_ref = _find_object_source_ref(conn, inbox_id=inbox_id)
    assert source_ref["document_id"] == inbox_item["document_id"]
    assert source_ref["provenance"]["telegram_chat_id"] == "12345"
    assert source_ref["provenance"]["telegram_message_id"] == "7001"
    conn.close()


def test_telegram_image_only_message_enters_inbox_and_dead_letters_without_vision(tmp_path):
    conn = init_db(str(tmp_path / "knowledge.db"))
    items = _classify_and_normalize(
        text="",
        msg_date=1700000000,
        update_id=304,
        chat_id="12345",
        message_id=7004,
        attachments=[
            {
                "telegram_file_id": "photo-file-id",
                "telegram_file_unique_id": "photo-unique-id",
                "telegram_file_size": 4096,
                "width": 1280,
                "height": 720,
            }
        ],
        report=_tg_report(),
    )

    assert len(items) == 1
    assert items[0]["source_type"] == "telegram_image"

    enqueue_report = enqueue_normalized_items_to_inbox(
        conn=conn,
        normalized_items=items,
        source_name="telegram",
    )
    inbox_id = enqueue_report["results"][0]["inbox_id"]
    extract_report = run_inbox_extract_worker(
        conn=conn,
        runtime_config={"archive_documents_path": str(tmp_path / "archive")},
        limit=10,
    )

    inbox_item = get_knowledge_inbox_item(conn, inbox_id)
    assert extract_report["dead_letter"] == 1
    assert extract_report["results"][0]["error_kind"] == "unsupported_vision_extract"
    assert inbox_item is not None
    assert inbox_item["source_type"] == "telegram_image"
    assert inbox_item["lane"] == "interactive"
    assert inbox_item["extract_status"] == "dead_letter"
    assert inbox_item["triage_status"] == "pending"
    assert inbox_item["write_status"] == "pending"
    assert inbox_item["document_id"] == ""
    assert inbox_item["last_error"].startswith("unsupported_vision_extract:")
    assert inbox_item["provenance"]["telegram_file_id"] == "photo-file-id"
    assert inbox_item["provenance"]["telegram_file_unique_id"] == "photo-unique-id"
    assert inbox_item["provenance"]["telegram_message_id"] == "7004"
    assert inbox_item["provenance"]["telegram_chat_id"] == "12345"
    assert inbox_item["provenance"]["attachment_kind"] == "image"
    assert inbox_item["provenance"]["vision_extract_status"] == "unsupported"
    assert conn.execute("SELECT COUNT(*) FROM documents").fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM knowledge_objects").fetchone()[0] == 0
    conn.close()


def test_telegram_image_with_caption_keeps_text_primary_and_image_child(tmp_path):
    conn = init_db(str(tmp_path / "knowledge.db"))
    items = _classify_and_normalize(
        text="这张截图是网页摘要，先把正文结论记下来。",
        msg_date=1700000000,
        update_id=305,
        chat_id="12345",
        message_id=7005,
        attachments=[
            {
                "telegram_file_id": "photo-file-id",
                "telegram_file_unique_id": "photo-unique-id",
                "telegram_file_size": 8192,
            }
        ],
        report=_tg_report(),
    )

    enqueue_normalized_items_to_inbox(
        conn=conn,
        normalized_items=items,
        source_name="telegram",
    )
    extract_report = run_inbox_extract_worker(
        conn=conn,
        runtime_config={"archive_documents_path": str(tmp_path / "archive")},
        limit=10,
    )
    triage_report = run_inbox_triage_worker(conn=conn, limit=10)
    write_report = run_inbox_write_worker(conn=conn, limit=10)

    inbox_rows = conn.execute(
        """
        SELECT id, source_type
        FROM knowledge_inbox
        WHERE source_channel = 'telegram'
        ORDER BY created_at ASC
        """
    ).fetchall()
    text_row = next(row for row in inbox_rows if row["source_type"] != "telegram_image")
    image_row = next(row for row in inbox_rows if row["source_type"] == "telegram_image")
    text_item = get_knowledge_inbox_item(conn, text_row["id"])
    image_item = get_knowledge_inbox_item(conn, image_row["id"])

    assert extract_report["done"] == 1
    assert extract_report["dead_letter"] == 1
    assert triage_report["done"] == 1
    assert write_report["done"] == 1
    assert text_item is not None
    assert image_item is not None
    assert text_item["route_decision"] in {"knowledge", "review"}
    assert text_item["route_decision"] != "outbox"
    assert image_item["provenance"]["parent_source_item_id"] == text_item["source_item_id"]
    assert text_item["provenance"]["embedded_attachments"][0]["source_item_id"] == image_item["source_item_id"]
    assert image_item["extract_status"] == "dead_letter"
    assert image_item["last_error"].startswith("unsupported_vision_extract:")
    conn.close()


def test_telegram_mixed_text_and_urls_keeps_text_as_primary_material(tmp_path, monkeypatch):
    conn = init_db(str(tmp_path / "knowledge.db"))
    calls: list[str] = []

    def _fake_extract(url: str) -> dict[str, str]:
        calls.append(url)
        return {
            "title": f"抓取 {url.rsplit('/', 1)[-1]}",
            "text": f"这是 {url} 的抓取正文。",
            "url": url,
            "extraction_method": "stub",
        }

    monkeypatch.setattr("services.app.knowledge_pipeline.inbox_extract.extract_from_url", _fake_extract)

    items = _classify_and_normalize(
        text=(
            "这条正文是主材料，先保留方法论，再附两个来源链接 "
            "https://example.com/a https://example.com/b"
        ),
        msg_date=1700000000,
        update_id=302,
        chat_id="12345",
        message_id=7002,
        report=_tg_report(),
    )

    primary_item = next(item for item in items if item["source_type"] != "telegram_url")
    url_items = [item for item in items if item["source_type"] == "telegram_url"]
    assert len(url_items) == 2

    enqueue_normalized_items_to_inbox(
        conn=conn,
        normalized_items=items,
        source_name="telegram",
    )
    run_inbox_extract_worker(
        conn=conn,
        runtime_config={"archive_documents_path": str(tmp_path / "archive")},
        limit=10,
    )
    run_inbox_triage_worker(conn=conn, limit=10)
    run_inbox_write_worker(conn=conn, limit=10)

    inbox_rows = conn.execute(
        """
        SELECT id, source_type, route_decision, provenance_json
        FROM knowledge_inbox
        WHERE source_channel = 'telegram'
        ORDER BY created_at ASC
        """
    ).fetchall()
    primary_row = next(row for row in inbox_rows if row["source_type"] != "telegram_url")
    child_rows = [row for row in inbox_rows if row["source_type"] == "telegram_url"]

    assert primary_row["source_type"] == primary_item["source_type"]
    assert primary_row["route_decision"] in {"knowledge", "review"}
    assert primary_row["route_decision"] != "outbox"
    assert len(child_rows) == 2
    assert calls == ["https://example.com/a", "https://example.com/b"]

    source_ref = _find_object_source_ref(conn, inbox_id=primary_row["id"])
    assert source_ref["provenance"]["embedded_urls"] == [
        "https://example.com/a",
        "https://example.com/b",
    ]
    assert source_ref["provenance"]["telegram_chat_id"] == "12345"
    assert source_ref["provenance"]["telegram_message_id"] == "7002"
    assert {row["source_type"] for row in child_rows} == {"telegram_url"}
    assert {item["url"] for item in url_items} == {"https://example.com/a", "https://example.com/b"}
    conn.close()


def test_telegram_url_only_message_stays_link_material(tmp_path, monkeypatch):
    conn = init_db(str(tmp_path / "knowledge.db"))
    calls: list[str] = []

    monkeypatch.setattr(
        "services.app.knowledge_pipeline.inbox_extract.extract_from_url",
        lambda url: calls.append(url) or {
            "title": "URL-only 抓取结果",
            "text": "这是 URL-only 材料的正文。",
            "url": url,
            "extraction_method": "stub",
        },
    )

    items = _classify_and_normalize(
        text="https://example.com/url-only",
        msg_date=1700000000,
        update_id=303,
        chat_id="12345",
        message_id=7003,
        report=_tg_report(),
    )

    assert len(items) == 1
    assert items[0]["source_type"] == "telegram_url"

    enqueue_report = enqueue_normalized_items_to_inbox(
        conn=conn,
        normalized_items=items,
        source_name="telegram",
    )
    inbox_id = enqueue_report["results"][0]["inbox_id"]
    extract_report = run_inbox_extract_worker(
        conn=conn,
        runtime_config={"archive_documents_path": str(tmp_path / "archive")},
        limit=10,
    )

    inbox_item = get_knowledge_inbox_item(conn, inbox_id)
    assert extract_report["done"] == 1
    assert calls == ["https://example.com/url-only"]
    assert inbox_item is not None
    assert inbox_item["source_type"] == "telegram_url"
    assert inbox_item["provenance"]["telegram_message_id"] == "7003"
    assert inbox_item["provenance"]["embedded_urls"] == ["https://example.com/url-only"]
    conn.close()
