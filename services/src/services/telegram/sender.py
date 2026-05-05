"""Telegram sender helpers."""

import httpx


MAX_MESSAGE_LENGTH = 4000


def send_message(bot_token: str, chat_id: str, text: str, parse_mode: str | None = None) -> None:
    """Send a Telegram message."""
    if not bot_token:
        raise ValueError("TELEGRAM_BOT_TOKEN 未设置")
    if not chat_id:
        raise ValueError("TELEGRAM_CHAT_ID 未设置")
    if not text or not text.strip():
        raise ValueError("消息内容不能为空")

    chunks = [text.strip()] if parse_mode else _split_message(text.strip())
    for chunk in chunks:
        if parse_mode and len(chunk) > 4096:
            raise ValueError(f"消息开启了 {parse_mode} 解析模式，且长度超出 4096 字符限制（{len(chunk)}）")

        try:
            payload = {
                "chat_id": chat_id,
                "text": chunk,
                "disable_web_page_preview": True,
            }
            if parse_mode:
                payload["parse_mode"] = parse_mode

            response = httpx.post(
                f"https://api.telegram.org/bot{bot_token}/sendMessage",
                data=payload,
                timeout=15,
            )
            response.raise_for_status()
        except httpx.ConnectError as exc:
            raise ConnectionError("无法连接到 Telegram API") from exc
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code == 400 and parse_mode:
                fallback_payload = {
                    "chat_id": chat_id,
                    "text": chunk,
                    "disable_web_page_preview": True,
                }
                fallback_response = httpx.post(
                    f"https://api.telegram.org/bot{bot_token}/sendMessage",
                    data=fallback_payload,
                    timeout=15,
                )
                try:
                    fallback_response.raise_for_status()
                except httpx.HTTPStatusError as fallback_exc:
                    raise ValueError(f"Telegram 发送失败 (HTTP {fallback_exc.response.status_code})") from fallback_exc
                continue
            raise ValueError(f"Telegram 发送失败 (HTTP {exc.response.status_code})") from exc


def _split_message(text: str, max_length: int = MAX_MESSAGE_LENGTH) -> list[str]:
    """Split long Telegram messages on paragraph or line boundaries."""
    if len(text) <= max_length:
        return [text]

    chunks: list[str] = []
    current = ""
    paragraphs = text.split("\n\n")
    for paragraph in paragraphs:
        candidate = paragraph.strip()
        if not candidate:
            continue
        if len(candidate) > max_length:
            if current:
                chunks.append(current)
                current = ""
            chunks.extend(_split_long_paragraph(candidate, max_length))
            continue

        combined = candidate if not current else f"{current}\n\n{candidate}"
        if len(combined) <= max_length:
            current = combined
            continue

        if current:
            chunks.append(current)
        current = candidate

    if current:
        chunks.append(current)
    return chunks


def _split_long_paragraph(text: str, max_length: int) -> list[str]:
    """Split an oversized paragraph by line or hard boundaries."""
    if len(text) <= max_length:
        return [text]

    chunks: list[str] = []
    current = ""
    for line in text.splitlines():
        candidate = line.strip()
        if not candidate:
            continue
        if len(candidate) > max_length:
            if current:
                chunks.append(current)
                current = ""
            chunks.extend(_slice_text(candidate, max_length))
            continue

        combined = candidate if not current else f"{current}\n{candidate}"
        if len(combined) <= max_length:
            current = combined
            continue

        chunks.append(current)
        current = candidate

    if current:
        chunks.append(current)
    return chunks


def _slice_text(text: str, max_length: int) -> list[str]:
    return [text[index:index + max_length] for index in range(0, len(text), max_length)]
