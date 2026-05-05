"""Telegram 导入模块：通过 Bot API 接收用户发送的链接并导入知识库"""

import hashlib
import re
from typing import Any

import httpx
import sqlite3

from knowledge_base.store import (
    get_telegram_state,
    set_telegram_state,
    document_exists,
    save_document,
)
from knowledge_base.extractor import extract_from_url
from knowledge_base.chunker import chunk_text
from knowledge_base.embedder import embed_texts, resolve_embedding_runtime_settings


# Telegram Bot API 地址
TELEGRAM_API_BASE = "https://api.telegram.org"


def poll_and_import(
    conn: sqlite3.Connection,
    collection: Any,
    config: dict,
) -> int:
    """
    轮询 Telegram Bot 新消息，提取 URL 并导入知识库。

    参数：
        conn: SQLite 连接
        collection: ChromaDB 集合
        config: 配置字典，需包含 telegram_bot_token, telegram_chat_id, embedding_api_key 或 siliconflow_api_key

    返回：
        成功导入的文档数量
    """
    bot_token = config["telegram_bot_token"]
    target_chat_id = str(config["telegram_chat_id"])

    # 读取游标
    last_update_id = get_telegram_state(conn, "last_update_id")
    offset = int(last_update_id) + 1 if last_update_id else None

    print(f"[Telegram] 开始轮询 | offset: {offset}")

    # 拉取增量消息
    updates = _call_get_updates(bot_token, offset)

    if not updates.get("ok") or not updates.get("result"):
        print("[Telegram] 没有新消息")
        return 0

    imported_count = 0
    max_update_id = int(last_update_id) if last_update_id else 0

    for update in updates["result"]:
        update_id = update.get("update_id", 0)
        max_update_id = max(max_update_id, update_id)

        message = update.get("message", {})
        chat_id = str(message.get("chat", {}).get("id", ""))
        text = message.get("text", "")

        # 安全过滤：只处理目标 chat 的消息
        if chat_id != target_chat_id:
            print(f"[Telegram] 忽略非目标 chat 消息 | chat_id: {chat_id}")
            continue

        # 提取 URL
        urls = extract_urls_from_message(text)
        if not urls:
            print("[Telegram] 消息中无 URL，跳过")
            continue

        # 逐个导入
        for url in urls:
            result = _import_url(url, conn, collection, config)
            if result:
                _send_reply(
                    bot_token, chat_id,
                    f"已导入：{result['title']}"
                )
                imported_count += 1
            else:
                _send_reply(
                    bot_token, chat_id,
                    f"已跳过（已存在或导入失败）：{url}"
                )

    # 更新游标
    if max_update_id > 0:
        set_telegram_state(conn, "last_update_id", str(max_update_id))

    print(f"[Telegram] 轮询完成 | 导入: {imported_count} 篇")
    return imported_count


def extract_urls_from_message(text: str) -> list[str]:
    """
    从消息文本中提取所有 URL。

    参数：
        text: 消息文本

    返回：
        URL 列表
    """
    pattern = r"https?://[^\s<>\"')\]]+"
    return re.findall(pattern, text)


def _import_url(
    url: str,
    conn: sqlite3.Connection,
    collection: Any,
    config: dict,
) -> dict | None:
    """
    导入单个 URL 到知识库。

    参数：
        url: 文章 URL
        conn: SQLite 连接
        collection: ChromaDB 集合
        config: 配置字典

    返回：
        成功时返回 {"title": str, "doc_id": str}，失败或重复时返回 None
    """
    # 去重检查
    if document_exists(conn, url=url):
        print(f"[Telegram] URL 已存在，跳过: {url}")
        return None

    try:
        # 提取内容
        extracted = extract_from_url(url)

        # 内容哈希去重
        content_hash = hashlib.sha256(extracted["text"].encode("utf-8")).hexdigest()
        if document_exists(conn, content_hash=content_hash):
            print(f"[Telegram] 内容已存在（哈希匹配），跳过: {url}")
            return None

        # 分块
        chunks = chunk_text(extracted["text"])
        if not chunks:
            print(f"[Telegram] 提取内容为空，跳过: {url}")
            return None

        # 向量化
        embedding_settings = resolve_embedding_runtime_settings(config)
        embeddings = embed_texts(
            chunks,
            api_key=embedding_settings["api_key"],
            model=embedding_settings["model"],
            base_url=embedding_settings["base_url"],
            provider=embedding_settings.get("provider"),
        )

        # 存储
        doc = {
            "title": extracted["title"],
            "url": url,
            "source_type": "telegram",
            "content_hash": content_hash,
            "tags": [],
        }
        doc_id = save_document(
            conn, collection, doc, chunks, embeddings,
            archive_path=config.get("archive_documents_path", ""),
            original_content=extracted["text"],
        )

        return {"title": extracted["title"], "doc_id": doc_id}

    except Exception as e:
        print(f"[Telegram] 导入失败: {url} - {e}")
        return None


def _call_get_updates(bot_token: str, offset: int | None = None) -> dict:
    """
    调用 Telegram Bot API 的 getUpdates。

    参数：
        bot_token: Bot Token
        offset: 游标偏移量（只获取此 ID 之后的更新）

    返回：
        API 响应字典
    """
    url = f"{TELEGRAM_API_BASE}/bot{bot_token}/getUpdates"
    params = {"timeout": 5}
    if offset is not None:
        params["offset"] = offset

    try:
        response = httpx.get(url, params=params, timeout=30.0)
        response.raise_for_status()
        return response.json()
    except Exception as e:
        print(f"[Telegram] getUpdates 请求失败: {e}")
        return {"ok": False, "result": []}


def _send_reply(bot_token: str, chat_id: str, text: str) -> None:
    """
    通过 Bot 发送回复消息。

    参数：
        bot_token: Bot Token
        chat_id: 目标 Chat ID
        text: 回复文本
    """
    url = f"{TELEGRAM_API_BASE}/bot{bot_token}/sendMessage"
    payload = {
        "chat_id": chat_id,
        "text": text,
    }

    try:
        response = httpx.post(url, json=payload, timeout=30.0)
        response.raise_for_status()
        print(f"[Telegram] 已回复: {text[:50]}...")
    except Exception as e:
        print(f"[Telegram] 回复发送失败: {e}")
