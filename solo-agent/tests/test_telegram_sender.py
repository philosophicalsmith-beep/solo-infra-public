"""Telegram sender tests."""

import httpx

from services.telegram import sender


def test_send_message_splits_long_messages(monkeypatch):
    chunks = []

    def fake_post(url, data, timeout):
        chunks.append(data["text"])
        return httpx.Response(200, request=httpx.Request("POST", url))

    monkeypatch.setattr(sender.httpx, "post", fake_post)

    text = ("A" * 2500) + "\n\n" + ("B" * 2500)
    sender.send_message("bot", "chat", text)

    assert len(chunks) == 2
    assert all(len(chunk) <= sender.MAX_MESSAGE_LENGTH for chunk in chunks)


def test_split_message_hard_splits_oversized_lines():
    parts = sender._split_message("X" * 9000, max_length=4000)

    assert [len(part) for part in parts] == [4000, 4000, 1000]
