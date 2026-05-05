"""Tests for Telegram bot command routing."""

from services.telegram import bot_handler


def test_handle_update_dispatches_research_command_and_publishes_report(monkeypatch):
    sent: list[str] = []

    monkeypatch.setattr(bot_handler, "send_message", lambda _bot, _chat, text: sent.append(text))
    monkeypatch.setattr(bot_handler, "_launch_background_job", lambda target, /, **kwargs: target(**kwargs))
    monkeypatch.setattr(
        bot_handler,
        "execute_topic_research",
        lambda **kwargs: {
            "status": "ok",
            "run": {"run_id": "run-1", "topic": kwargs["topic"], "locale": kwargs["locale"]},
            "findings": [{"finding_id": "f1"}],
        },
    )
    monkeypatch.setattr(
        bot_handler,
        "publish_topic_research_report",
        lambda **kwargs: sent.append(f"PUBLISHED:{kwargs['run_detail']['topic']}") or {"status": "published"},
    )

    bot_handler._handle_update(
        {
            "message": {
                "text": "/research --locale en --days 14 AI coding agents",
                "chat": {"id": "chat-1"},
            }
        },
        bot_token="bot",
        chat_id="chat-1",
        db_path="/tmp/fact.db",
        runtime_config={"state": {"fact_db": "/tmp/fact.db"}, "telegram": {"bot_token": "bot", "chat_id": "chat-1"}},
    )

    assert sent[0].startswith("🧭 专题研究已受理")
    assert "AI coding agents" in sent[0]
    assert sent[1] == "PUBLISHED:AI coding agents"


def test_handle_update_dispatches_monthlyresearch_command(monkeypatch):
    sent: list[str] = []

    monkeypatch.setattr(bot_handler, "send_message", lambda _bot, _chat, text: sent.append(text))
    monkeypatch.setattr(bot_handler, "_launch_background_job", lambda target, /, **kwargs: target(**kwargs))
    monkeypatch.setattr(
        bot_handler,
        "execute_monthly_topic_landscape",
        lambda **kwargs: {
            "status": "ok",
            "run": {"run_id": "run-monthly", "topic": "monthly-landscape:default"},
            "findings": [{"finding_id": "f1"}],
        },
    )
    monkeypatch.setattr(
        bot_handler,
        "publish_topic_research_report",
        lambda **kwargs: sent.append(f"MONTHLY:{kwargs['run_detail']['run_id']}") or {"status": "published"},
    )

    bot_handler._handle_update(
        {
            "message": {
                "text": "/monthlyresearch --watchlist default --locale dual",
                "chat": {"id": "chat-1"},
            }
        },
        bot_token="bot",
        chat_id="chat-1",
        db_path="/tmp/fact.db",
        runtime_config={"state": {"fact_db": "/tmp/fact.db"}, "telegram": {"bot_token": "bot", "chat_id": "chat-1"}},
    )

    assert sent[0].startswith("🗓️ 月度主题研究已受理")
    assert sent[1] == "MONTHLY:run-monthly"


def test_handle_update_monthlyresearch_reports_empty_watchlist_without_publish(monkeypatch):
    sent: list[str] = []

    monkeypatch.setattr(bot_handler, "send_message", lambda _bot, _chat, text: sent.append(text))
    monkeypatch.setattr(bot_handler, "_launch_background_job", lambda target, /, **kwargs: target(**kwargs))
    monkeypatch.setattr(
        bot_handler,
        "execute_monthly_topic_landscape",
        lambda **kwargs: {
            "status": "skipped",
            "reason": "empty_watchlist",
            "watchlist_set": "default",
            "topics": [],
        },
    )
    monkeypatch.setattr(
        bot_handler,
        "publish_topic_research_report",
        lambda **kwargs: (_ for _ in ()).throw(AssertionError("publish_topic_research_report should not be called")),
    )

    bot_handler._handle_update(
        {
            "message": {
                "text": "/monthlyresearch --watchlist default --locale dual",
                "chat": {"id": "chat-1"},
            }
        },
        bot_token="bot",
        chat_id="chat-1",
        db_path="/tmp/fact.db",
        runtime_config={"state": {"fact_db": "/tmp/fact.db"}, "telegram": {"bot_token": "bot", "chat_id": "chat-1"}},
    )

    assert sent[0].startswith("🗓️ 月度主题研究已受理")
    assert sent[1].startswith("ℹ️ 月度主题研究未执行")
    assert "watchlist 为空" in sent[1]


def test_handle_update_rejects_invalid_research_usage(monkeypatch):
    sent: list[str] = []

    monkeypatch.setattr(bot_handler, "send_message", lambda _bot, _chat, text: sent.append(text))

    bot_handler._handle_update(
        {
            "message": {
                "text": "/research --locale en",
                "chat": {"id": "chat-1"},
            }
        },
        bot_token="bot",
        chat_id="chat-1",
        db_path="/tmp/fact.db",
        runtime_config={"state": {"fact_db": "/tmp/fact.db"}, "telegram": {"bot_token": "bot", "chat_id": "chat-1"}},
    )

    assert sent
    assert sent[0].startswith("❌ 用法：/research")
