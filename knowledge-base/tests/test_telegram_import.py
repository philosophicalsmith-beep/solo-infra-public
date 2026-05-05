"""Telegram 导入模块测试"""

import pytest
from unittest.mock import patch, MagicMock


class TestExtractUrlsFromMessage:
    """测试从消息文本中提取 URL"""

    def test_提取单个url(self):
        """消息中包含一个 URL 时应正确提取"""
        from knowledge_base.telegram_import import extract_urls_from_message

        urls = extract_urls_from_message("看看这篇文章 https://example.com/article 写得不错")
        assert urls == ["https://example.com/article"]

    def test_提取多个url(self):
        """消息中包含多个 URL 时应全部提取"""
        from knowledge_base.telegram_import import extract_urls_from_message

        text = "https://example.com/a 和 https://example.com/b"
        urls = extract_urls_from_message(text)
        assert len(urls) == 2

    def test_无url时返回空列表(self):
        """消息中没有 URL 时应返回空列表"""
        from knowledge_base.telegram_import import extract_urls_from_message

        urls = extract_urls_from_message("这条消息没有链接")
        assert urls == []

    def test_提取http和https(self):
        """应同时支持 http 和 https"""
        from knowledge_base.telegram_import import extract_urls_from_message

        text = "http://example.com 和 https://secure.example.com"
        urls = extract_urls_from_message(text)
        assert len(urls) == 2


class TestPollAndImport:
    """测试 Telegram 轮询导入"""

    def test_成功导入后回复确认(self):
        """导入成功后，应通过 Bot 回复确认消息"""
        from knowledge_base.telegram_import import poll_and_import

        # mock getUpdates 返回包含 URL 的消息
        mock_updates = {
            "ok": True,
            "result": [
                {
                    "update_id": 100,
                    "message": {
                        "chat": {"id": 12345},
                        "text": "https://example.com/good-article",
                    },
                }
            ],
        }

        mock_conn = MagicMock()
        mock_collection = MagicMock()

        # mock store.get_telegram_state 返回 None（首次轮询）
        with patch("knowledge_base.telegram_import.get_telegram_state", return_value=None):
            with patch("knowledge_base.telegram_import.set_telegram_state"):
                with patch("knowledge_base.telegram_import._call_get_updates", return_value=mock_updates):
                    with patch("knowledge_base.telegram_import._import_url", return_value={"title": "好文章", "doc_id": "d1"}):
                        with patch("knowledge_base.telegram_import._send_reply") as mock_reply:
                            count = poll_and_import(
                                conn=mock_conn,
                                collection=mock_collection,
                                config={
                                    "telegram_bot_token": "bot-token",
                                    "telegram_chat_id": "12345",
                                    "siliconflow_api_key": "sk-test",
                                },
                            )

        assert count == 1
        mock_reply.assert_called_once()

    def test_非目标chat消息忽略(self):
        """来自其他 chat_id 的消息应被忽略"""
        from knowledge_base.telegram_import import poll_and_import

        mock_updates = {
            "ok": True,
            "result": [
                {
                    "update_id": 101,
                    "message": {
                        "chat": {"id": 99999},  # 非目标 chat_id
                        "text": "https://example.com/spam",
                    },
                }
            ],
        }

        mock_conn = MagicMock()
        mock_collection = MagicMock()

        with patch("knowledge_base.telegram_import.get_telegram_state", return_value=None):
            with patch("knowledge_base.telegram_import.set_telegram_state"):
                with patch("knowledge_base.telegram_import._call_get_updates", return_value=mock_updates):
                    with patch("knowledge_base.telegram_import._import_url") as mock_import:
                        count = poll_and_import(
                            conn=mock_conn,
                            collection=mock_collection,
                            config={
                                "telegram_bot_token": "bot-token",
                                "telegram_chat_id": "12345",
                                "siliconflow_api_key": "sk-test",
                            },
                        )

        assert count == 0
        mock_import.assert_not_called()

    def test_重复内容回复已存在(self):
        """URL 已存在时，应回复已存在提示"""
        from knowledge_base.telegram_import import poll_and_import

        mock_updates = {
            "ok": True,
            "result": [
                {
                    "update_id": 102,
                    "message": {
                        "chat": {"id": 12345},
                        "text": "https://example.com/dup",
                    },
                }
            ],
        }

        mock_conn = MagicMock()
        mock_collection = MagicMock()

        with patch("knowledge_base.telegram_import.get_telegram_state", return_value=None):
            with patch("knowledge_base.telegram_import.set_telegram_state"):
                with patch("knowledge_base.telegram_import._call_get_updates", return_value=mock_updates):
                    with patch("knowledge_base.telegram_import._import_url", return_value=None):
                        with patch("knowledge_base.telegram_import._send_reply") as mock_reply:
                            count = poll_and_import(
                                conn=mock_conn,
                                collection=mock_collection,
                                config={
                                    "telegram_bot_token": "bot-token",
                                    "telegram_chat_id": "12345",
                                    "siliconflow_api_key": "sk-test",
                                },
                            )

        assert count == 0
        # 应回复已存在或跳过的提示
        mock_reply.assert_called_once()

    def test_游标正确更新(self):
        """处理完消息后，应更新 last_update_id"""
        from knowledge_base.telegram_import import poll_and_import

        mock_updates = {
            "ok": True,
            "result": [
                {
                    "update_id": 200,
                    "message": {
                        "chat": {"id": 12345},
                        "text": "https://example.com/article",
                    },
                }
            ],
        }

        mock_conn = MagicMock()
        mock_collection = MagicMock()

        with patch("knowledge_base.telegram_import.get_telegram_state", return_value="100"):
            with patch("knowledge_base.telegram_import.set_telegram_state") as mock_set_state:
                with patch("knowledge_base.telegram_import._call_get_updates", return_value=mock_updates):
                    with patch("knowledge_base.telegram_import._import_url", return_value={"title": "文章", "doc_id": "d1"}):
                        with patch("knowledge_base.telegram_import._send_reply"):
                            poll_and_import(
                                conn=mock_conn,
                                collection=mock_collection,
                                config={
                                    "telegram_bot_token": "bot-token",
                                    "telegram_chat_id": "12345",
                                    "siliconflow_api_key": "sk-test",
                                },
                            )

        # 应将 last_update_id 更新为 200
        mock_set_state.assert_called_with(mock_conn, "last_update_id", "200")
