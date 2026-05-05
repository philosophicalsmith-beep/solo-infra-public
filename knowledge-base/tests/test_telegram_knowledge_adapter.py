"""Tests for knowledge_base.telegram_knowledge_adapter.

Covers three input types (URL, long text, notes) and edge cases.
"""

from __future__ import annotations

import sqlite3
from unittest.mock import patch

import pytest

from knowledge_base.store import init_db
from knowledge_base.telegram_knowledge_adapter import (
    LONG_TEXT_MIN_CHARS,
    poll_telegram_knowledge,
    _classify_and_normalize,
    _stable_id,
)


@pytest.fixture()
def kb_conn(tmp_path):
    db_path = str(tmp_path / "test_kb.db")
    conn = init_db(db_path)
    return conn


def _fake_updates(*messages: dict, chat_id: str = "12345") -> dict:
    """Build a Telegram getUpdates response."""
    results = []
    for i, msg in enumerate(messages):
        message_payload = {
            "chat": {"id": int(chat_id)},
            "date": 1700000000 + i,
            "message_id": int(msg.get("message_id", 9000 + i)),
        }
        for key in ("text", "caption", "photo", "document"):
            if key in msg:
                message_payload[key] = msg[key]
        results.append({
            "update_id": 1000 + i,
            "message": message_payload,
        })
    return {"ok": True, "result": results}


def _base_report() -> dict[str, int]:
    return {
        "url_items": 0,
        "text_items": 0,
        "attachment_items": 0,
        "image_items": 0,
        "longtext_items": 0,
        "note_items": 0,
        "extract_errors": 0,
    }


# ---- Classification tests ----

class TestClassification:
    def test_url_message(self):
        report = _base_report()
        items = _classify_and_normalize(
            text="看这个 https://example.com/article",
            msg_date=1700000000,
            update_id=100,
            report=report,
        )
        assert len(items) >= 1
        url_items = [i for i in items if i["source_type"] == "telegram_url"]
        assert len(url_items) == 1
        assert url_items[0]["title"] == "example.com"
        assert url_items[0]["url"] == "https://example.com/article"
        assert "看这个" in url_items[0]["content"]
        assert url_items[0]["source_item_id"] == "tg:100:url:0"
        assert url_items[0]["provenance"]["url"] == "https://example.com/article"
        assert report["url_items"] == 1

    def test_url_message_still_records_without_inline_extract(self):
        report = _base_report()
        items = _classify_and_normalize(
            text="https://fail.example.com/broken",
            msg_date=1700000000,
            update_id=100,
            report=report,
        )
        assert len(items) >= 1
        assert items[0]["source_type"] == "telegram_url"
        assert items[0]["url"] == "https://fail.example.com/broken"
        assert items[0]["provenance"]["capture_mode"] == "deferred_extract"
        assert report["url_items"] == 1

    def test_longtext_message(self):
        long_text = "这是一篇很长的文章内容。" * 30  # > 200 chars
        assert len(long_text) >= LONG_TEXT_MIN_CHARS
        report = _base_report()
        items = _classify_and_normalize(
            text=long_text,
            msg_date=1700000000,
            update_id=100,
            chat_id="12345",
            message_id=99,
            report=report,
        )
        assert len(items) == 1
        assert items[0]["source_type"] == "telegram_longtext"
        assert items[0]["content"] == long_text
        assert items[0]["provenance"]["capture_mode"] == "manual_paste"
        assert items[0]["provenance"]["telegram_chat_id"] == "12345"
        assert items[0]["provenance"]["telegram_message_id"] == "99"
        assert items[0]["provenance"]["embedded_urls"] == []
        assert report["text_items"] == 1
        assert report["longtext_items"] == 1

    def test_note_message(self):
        short = "灵感：可以试试用 CKR 做时间线"
        assert len(short) < LONG_TEXT_MIN_CHARS
        report = _base_report()
        items = _classify_and_normalize(
            text=short,
            msg_date=1700000000,
            update_id=100,
            chat_id="12345",
            message_id=1001,
            report=report,
        )
        assert len(items) == 1
        assert items[0]["source_type"] == "telegram_note"
        assert items[0]["content"] == short
        assert items[0]["provenance"]["capture_mode"] == "quick_note"
        assert items[0]["provenance"]["telegram_chat_id"] == "12345"
        assert items[0]["provenance"]["telegram_message_id"] == "1001"
        assert items[0]["provenance"]["embedded_urls"] == []
        assert report["text_items"] == 1
        assert report["note_items"] == 1

    def test_mixed_url_plus_context(self):
        """URL + context text → primary text item + URL child items."""
        text = "推荐这篇文章，写得很好 https://example.com/good-read https://example.com/second"
        report = _base_report()
        items = _classify_and_normalize(
            text=text,
            msg_date=1700000000,
            update_id=100,
            chat_id="12345",
            message_id=2002,
            report=report,
        )
        text_items = [i for i in items if i["source_type"] in {"telegram_note", "telegram_longtext", "telegram_text"}]
        url_items = [i for i in items if i["source_type"] == "telegram_url"]
        assert len(text_items) == 1
        assert len(url_items) == 2
        assert text_items[0]["content"] == "推荐这篇文章，写得很好"
        assert text_items[0]["provenance"]["message_kind"] == "mixed_text"
        assert text_items[0]["provenance"]["embedded_urls"] == [
            "https://example.com/good-read",
            "https://example.com/second",
        ]
        assert url_items[0]["provenance"]["context_text"] == "推荐这篇文章，写得很好"
        assert url_items[0]["provenance"]["parent_source_item_id"] == text_items[0]["source_item_id"]
        assert url_items[1]["provenance"]["parent_source_item_id"] == text_items[0]["source_item_id"]
        assert report["text_items"] == 1
        assert report["url_items"] == 2

    def test_empty_message_ignored(self):
        report = _base_report()
        items = _classify_and_normalize(
            text="",
            msg_date=1700000000,
            update_id=100,
            report=report,
        )
        assert len(items) == 0

    def test_image_only_message(self):
        report = _base_report()
        items = _classify_and_normalize(
            text="",
            msg_date=1700000000,
            update_id=100,
            chat_id="12345",
            message_id=2003,
            attachments=[
                {
                    "telegram_file_id": "photo-file-id",
                    "telegram_file_unique_id": "photo-unique-id",
                    "telegram_file_size": 2048,
                    "width": 1280,
                    "height": 720,
                }
            ],
            report=report,
        )
        assert len(items) == 1
        item = items[0]
        assert item["source_type"] == "telegram_image"
        assert item["content"] == ""
        assert item["source_item_id"] == "tg:2003:image:photo-unique-id"
        assert item["provenance"]["telegram_chat_id"] == "12345"
        assert item["provenance"]["telegram_message_id"] == "2003"
        assert item["provenance"]["telegram_file_id"] == "photo-file-id"
        assert item["provenance"]["telegram_file_unique_id"] == "photo-unique-id"
        assert item["provenance"]["telegram_file_size"] == 2048
        assert item["provenance"]["attachment_kind"] == "image"
        assert item["provenance"]["vision_extract_status"] == "pending"
        assert report["image_items"] == 1
        assert report["attachment_items"] == 1
        assert report["text_items"] == 0

    def test_image_with_caption_creates_text_parent_and_image_child(self):
        report = _base_report()
        items = _classify_and_normalize(
            text="这张截图记录了今天要补的知识入口行为。",
            msg_date=1700000000,
            update_id=100,
            chat_id="12345",
            message_id=2004,
            attachments=[
                {
                    "telegram_file_id": "photo-file-id",
                    "telegram_file_unique_id": "photo-unique-id",
                    "telegram_file_size": 4096,
                }
            ],
            report=report,
        )
        assert len(items) == 2
        text_item = next(item for item in items if item["source_type"] in {"telegram_note", "telegram_longtext"})
        image_item = next(item for item in items if item["source_type"] == "telegram_image")
        assert image_item["provenance"]["parent_source_item_id"] == text_item["source_item_id"]
        assert image_item["provenance"]["caption"] == "这张截图记录了今天要补的知识入口行为。"
        assert text_item["provenance"]["embedded_attachments"] == [
            {
                "source_item_id": image_item["source_item_id"],
                "attachment_kind": "image",
                "title": image_item["title"],
                "telegram_file_id": "photo-file-id",
                "telegram_file_unique_id": "photo-unique-id",
                "telegram_file_size": 4096,
            }
        ]
        assert report["text_items"] == 1
        assert report["image_items"] == 1

    def test_image_document_attachment_is_recognized(self, kb_conn):
        updates = _fake_updates(
            {
                "caption": "PNG 资料截图",
                "document": {
                    "file_id": "doc-file-id",
                    "file_unique_id": "doc-unique-id",
                    "file_size": 5120,
                    "mime_type": "image/png",
                    "file_name": "slide.png",
                },
            },
            chat_id="12345",
        )
        with patch(
            "knowledge_base.telegram_knowledge_adapter._call_get_updates",
            return_value=updates,
        ):
            items, report = poll_telegram_knowledge(
                conn=kb_conn,
                bot_token="test_token",
                chat_id="12345",
            )
        image_item = next(item for item in items if item["source_type"] == "telegram_image")
        assert image_item["provenance"]["telegram_file_id"] == "doc-file-id"
        assert image_item["provenance"]["telegram_file_unique_id"] == "doc-unique-id"
        assert image_item["provenance"]["mime_type"] == "image/png"
        assert image_item["provenance"]["telegram_file_name"] == "slide.png"
        assert report["image_items"] == 1
        assert report["attachment_items"] == 1


# ---- Integration tests (poll_telegram_knowledge) ----

class TestPollIntegration:
    def test_missing_config(self, kb_conn):
        items, report = poll_telegram_knowledge(
            conn=kb_conn,
            bot_token="",
            chat_id="12345",
        )
        assert items == []
        assert report["status"] == "missing_config"

    def test_no_new_messages(self, kb_conn):
        with patch(
            "knowledge_base.telegram_knowledge_adapter._call_get_updates",
            return_value={"ok": True, "result": []},
        ):
            items, report = poll_telegram_knowledge(
                conn=kb_conn,
                bot_token="test_token",
                chat_id="12345",
            )
        assert items == []
        assert report["status"] == "no_new_messages"

    def test_url_message_through_pipeline(self, kb_conn):
        updates = _fake_updates({"text": "https://example.com/test"}, chat_id="12345")
        with patch(
            "knowledge_base.telegram_knowledge_adapter._call_get_updates",
            return_value=updates,
        ):
            items, report = poll_telegram_knowledge(
                conn=kb_conn,
                bot_token="test_token",
                chat_id="12345",
            )
        assert len(items) == 1
        assert items[0]["source_type"] == "telegram_url"
        assert items[0]["url"] == "https://example.com/test"
        assert report["url_items"] == 1

    def test_image_only_message_through_pipeline(self, kb_conn):
        updates = _fake_updates(
            {
                "photo": [
                    {"file_id": "photo-small", "file_unique_id": "photo-uniq-small", "file_size": 256, "width": 320, "height": 180},
                    {"file_id": "photo-large", "file_unique_id": "photo-uniq-large", "file_size": 1024, "width": 1280, "height": 720},
                ],
            },
            chat_id="12345",
        )
        with patch(
            "knowledge_base.telegram_knowledge_adapter._call_get_updates",
            return_value=updates,
        ):
            items, report = poll_telegram_knowledge(
                conn=kb_conn,
                bot_token="test_token",
                chat_id="12345",
            )
        assert len(items) == 1
        assert items[0]["source_type"] == "telegram_image"
        assert items[0]["source_item_id"] == "tg:9000:image:photo-uniq-large"
        assert items[0]["provenance"]["telegram_file_id"] == "photo-large"
        assert items[0]["provenance"]["telegram_photo_variant_count"] == 2
        assert report["image_items"] == 1
        assert report["attachment_items"] == 1

    def test_image_with_caption_through_pipeline(self, kb_conn):
        updates = _fake_updates(
            {
                "caption": "截图里是课程提纲和关键结论",
                "photo": [
                    {"file_id": "photo-small", "file_unique_id": "photo-uniq-small", "file_size": 256},
                    {"file_id": "photo-large", "file_unique_id": "photo-uniq-large", "file_size": 1024},
                ],
            },
            chat_id="12345",
        )
        with patch(
            "knowledge_base.telegram_knowledge_adapter._call_get_updates",
            return_value=updates,
        ):
            items, report = poll_telegram_knowledge(
                conn=kb_conn,
                bot_token="test_token",
                chat_id="12345",
            )
        assert len(items) == 2
        text_item = next(item for item in items if item["source_type"] != "telegram_image")
        image_item = next(item for item in items if item["source_type"] == "telegram_image")
        assert image_item["provenance"]["parent_source_item_id"] == text_item["source_item_id"]
        assert text_item["provenance"]["embedded_attachments"][0]["source_item_id"] == image_item["source_item_id"]
        assert report["text_items"] == 1
        assert report["image_items"] == 1

    def test_longtext_through_pipeline(self, kb_conn):
        long_text = "知识管理的核心在于" * 40
        updates = _fake_updates({"text": long_text}, chat_id="12345")
        with patch(
            "knowledge_base.telegram_knowledge_adapter._call_get_updates",
            return_value=updates,
        ):
            items, report = poll_telegram_knowledge(
                conn=kb_conn,
                bot_token="test_token",
                chat_id="12345",
            )
        assert len(items) == 1
        assert items[0]["source_type"] == "telegram_longtext"
        assert report["longtext_items"] == 1

    def test_note_through_pipeline(self, kb_conn):
        updates = _fake_updates({"text": "碎片想法：试试新方法"}, chat_id="12345")
        with patch(
            "knowledge_base.telegram_knowledge_adapter._call_get_updates",
            return_value=updates,
        ):
            items, report = poll_telegram_knowledge(
                conn=kb_conn,
                bot_token="test_token",
                chat_id="12345",
            )
        assert len(items) == 1
        assert items[0]["source_type"] == "telegram_note"
        assert report["note_items"] == 1

    def test_cursor_advances(self, kb_conn):
        updates = _fake_updates(
            {"text": "msg 1"},
            {"text": "msg 2"},
            chat_id="12345",
        )
        with patch(
            "knowledge_base.telegram_knowledge_adapter._call_get_updates",
            return_value=updates,
        ):
            _, _ = poll_telegram_knowledge(
                conn=kb_conn,
                bot_token="test_token",
                chat_id="12345",
            )
        # Cursor should have advanced
        from knowledge_base.store import get_telegram_state
        state = get_telegram_state(kb_conn, "last_update_id")
        assert state == "1001"  # max of 1000, 1001

    def test_wrong_chat_id_ignored(self, kb_conn):
        updates = _fake_updates({"text": "should be ignored"}, chat_id="99999")
        with patch(
            "knowledge_base.telegram_knowledge_adapter._call_get_updates",
            return_value=updates,
        ):
            items, report = poll_telegram_knowledge(
                conn=kb_conn,
                bot_token="test_token",
                chat_id="12345",  # only accept this
            )
        assert len(items) == 0
        assert report["messages_received"] == 0

    def test_normalized_items_have_required_fields(self, kb_conn):
        """Verify all output items comply with the unified contract."""
        long_text = "A" * 300
        updates = _fake_updates(
            {"text": "https://example.com/a"},
            {"text": long_text},
            {"text": "quick note"},
            chat_id="12345",
        )
        with patch(
            "knowledge_base.telegram_knowledge_adapter._call_get_updates",
            return_value=updates,
        ):
            items, _ = poll_telegram_knowledge(
                conn=kb_conn,
                bot_token="test_token",
                chat_id="12345",
            )
        assert len(items) == 3
        for item in items:
            assert "title" in item
            assert "content" in item
            assert "source_type" in item
            assert "status" in item
            assert item["status"] == "imported"
            assert "document_id" in item
            assert "source_item_id" in item
            assert "provenance" in item


# ---- Stable ID tests ----

class TestStableId:
    def test_deterministic(self):
        id1 = _stable_id("telegram_url", "https://example.com")
        id2 = _stable_id("telegram_url", "https://example.com")
        assert id1 == id2

    def test_different_prefix(self):
        id1 = _stable_id("telegram_url", "content")
        id2 = _stable_id("telegram_note", "content")
        assert id1 != id2
