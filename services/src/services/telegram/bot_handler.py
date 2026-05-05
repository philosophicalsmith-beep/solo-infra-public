"""Telegram 双向消息处理器：长轮询监听 + 命令分发。

支持的命令：
- /task <文本>  — 快速录入任务（委托给 task_capture）
- /status      — 查看快速状态摘要
- /research <主题> [--locale cn|en|dual] [--days 30] [--depth standard|deep]
- /monthlyresearch [--watchlist default] [--locale cn|en|dual] [--days 30] [--depth standard|deep]
"""

from __future__ import annotations

import logging
import shlex
import threading
import time

import httpx

from services.app.topic_research import execute_monthly_topic_landscape, execute_topic_research, publish_topic_research_report
from services.app.task_capture import execute_capture
from services.runtime_config import load_runtime_config
from services.taskforge.store import summarize_tasks
from services.telegram.sender import send_message

logger = logging.getLogger(__name__)

# 长轮询超时秒数
POLL_TIMEOUT = 30


def run_bot_listener(
    *,
    bot_token: str,
    chat_id: str,
    db_path: str,
    runtime_config: dict | None = None,
    max_iterations: int = 0,
) -> None:
    """启动 Telegram bot 长轮询监听器。

    参数:
        bot_token: Telegram Bot API token
        chat_id: 只响应该 chat_id 的消息
        db_path: TaskForge 数据库路径
        max_iterations: 最大轮询次数，0 表示无限循环
    """
    offset = 0
    iteration = 0
    logger.info("Telegram bot 监听器启动，chat_id=%s", chat_id)
    while max_iterations == 0 or iteration < max_iterations:
        iteration += 1
        try:
            updates = _fetch_updates(bot_token, offset=offset)
            for update in updates:
                update_id = update.get("update_id", 0)
                offset = max(offset, update_id + 1)
                _handle_update(
                    update,
                    bot_token=bot_token,
                    chat_id=chat_id,
                    db_path=db_path,
                    runtime_config=runtime_config,
                )
        except Exception:
            logger.exception("Telegram 轮询异常，5秒后重试")
            time.sleep(5)


def _fetch_updates(bot_token: str, *, offset: int) -> list[dict]:
    """通过 getUpdates 长轮询获取消息。"""
    response = httpx.get(
        f"https://api.telegram.org/bot{bot_token}/getUpdates",
        params={"offset": offset, "timeout": POLL_TIMEOUT},
        timeout=POLL_TIMEOUT + 10,
    )
    response.raise_for_status()
    data = response.json()
    return data.get("result", [])


def _handle_update(
    update: dict,
    *,
    bot_token: str,
    chat_id: str,
    db_path: str,
    runtime_config: dict | None = None,
) -> None:
    """处理单条 Telegram update。"""
    message = update.get("message", {})
    text = str(message.get("text", "") or "").strip()
    from_chat_id = str(message.get("chat", {}).get("id", ""))

    # 安全检查：只响应配置的 chat_id
    if from_chat_id != str(chat_id):
        return

    if not text:
        return

    if text.startswith("/task "):
        _handle_task_command(
            text=text[6:].strip(),
            bot_token=bot_token,
            chat_id=chat_id,
            db_path=db_path,
        )
    elif text.startswith("/research"):
        _handle_research_command(
            text=text[len("/research"):].strip(),
            bot_token=bot_token,
            chat_id=chat_id,
            db_path=db_path,
            runtime_config=runtime_config,
        )
    elif text.startswith("/monthlyresearch"):
        _handle_monthly_research_command(
            text=text[len("/monthlyresearch"):].strip(),
            bot_token=bot_token,
            chat_id=chat_id,
            db_path=db_path,
            runtime_config=runtime_config,
        )
    elif text == "/status":
        _handle_status_command(
            bot_token=bot_token,
            chat_id=chat_id,
            db_path=db_path,
        )
    # 其他命令静默忽略


def _handle_task_command(
    *,
    text: str,
    bot_token: str,
    chat_id: str,
    db_path: str,
) -> None:
    """处理 /task 命令：快速录入。"""
    if not text:
        send_message(bot_token, chat_id, "请输入任务内容，例如：/task 买菜 P1 明天")
        return
    try:
        result = execute_capture(db_path, text=text)
        kind = result.get("kind", "task")
        # capture 返回的 key 映射：task→"task", inbox→"inbox_item", project→"project"
        kind_key_map = {"task": "task", "inbox": "inbox_item", "project": "project"}
        created = result.get(kind_key_map.get(kind, kind), {})
        title = created.get("title", created.get("name", text))
        priority = created.get("priority", "P2")
        tags = created.get("tags", "")
        reply = f"✅ 已录入 [{kind}]: {title} | {priority}"
        if tags:
            reply += f" | 标签: {tags}"
    except Exception as exc:
        logger.exception("快速录入失败")
        reply = f"❌ 录入失败: {exc}"
    send_message(bot_token, chat_id, reply)


def _handle_status_command(
    *,
    bot_token: str,
    chat_id: str,
    db_path: str,
) -> None:
    """处理 /status 命令：快速状态。"""
    try:
        summary = summarize_tasks(db_path)
        reply = (
            f"📊 TaskForge 状态\n"
            f"- 打开: {summary['open_count']} | 进行中: {summary['in_progress_count']}\n"
            f"- 逾期: {summary['overdue_count']} | 今日到期: {summary['due_today_count']}\n"
            f"- 高优先级: {summary['high_priority_open_count']}"
        )
    except Exception as exc:
        logger.exception("状态查询失败")
        reply = f"❌ 状态查询失败: {exc}"
    send_message(bot_token, chat_id, reply)


def _handle_research_command(
    *,
    text: str,
    bot_token: str,
    chat_id: str,
    db_path: str,
    runtime_config: dict | None,
) -> None:
    try:
        command = _parse_research_command(text)
    except ValueError as exc:
        send_message(bot_token, chat_id, f"❌ {exc}")
        return

    send_message(
        bot_token,
        chat_id,
        (
            "🧭 专题研究已受理\n"
            f"🏷️ 主题：{command['topic']}\n"
            f"🌐 范围：{_locale_label(command['locale'])}\n"
            f"🕒 窗口：近 {command['window_days']} 天 | 深度：{command['depth']}\n"
            "⏳ 已转后台执行，完成后会自动回推报告。"
        ),
    )
    _launch_background_job(
        _run_topic_research_job,
        bot_token=bot_token,
        chat_id=chat_id,
        db_path=db_path,
        runtime_config=runtime_config,
        command=command,
    )


def _handle_monthly_research_command(
    *,
    text: str,
    bot_token: str,
    chat_id: str,
    db_path: str,
    runtime_config: dict | None,
) -> None:
    try:
        command = _parse_monthly_research_command(text)
    except ValueError as exc:
        send_message(bot_token, chat_id, f"❌ {exc}")
        return

    send_message(
        bot_token,
        chat_id,
        (
            "🗓️ 月度主题研究已受理\n"
            f"📚 Watchlist：{command['watchlist_set']}\n"
            f"🌐 范围：{_locale_label(command['locale'])}\n"
            f"🕒 窗口：近 {command['window_days']} 天 | 深度：{command['depth']}\n"
            "⏳ 已转后台执行，完成后会自动回推月报。"
        ),
    )
    _launch_background_job(
        _run_monthly_topic_research_job,
        bot_token=bot_token,
        chat_id=chat_id,
        db_path=db_path,
        runtime_config=runtime_config,
        command=command,
    )


def _run_topic_research_job(
    *,
    bot_token: str,
    chat_id: str,
    db_path: str,
    runtime_config: dict | None,
    command: dict,
) -> None:
    try:
        config = _resolve_runtime_config(
            runtime_config=runtime_config,
            bot_token=bot_token,
            chat_id=chat_id,
            db_path=db_path,
        )
        result = execute_topic_research(
            runtime_config=config,
            topic=command["topic"],
            locale=command["locale"],
            window_days=command["window_days"],
            depth=command["depth"],
            delivery_mode="kb_only",
            publish_report=False,
        )
        publish_topic_research_report(
            bot_token=bot_token,
            chat_id=chat_id,
            run_detail={
                **dict(result.get("run") or {}),
                "findings": list(result.get("findings", []) or []),
            },
        )
    except Exception as exc:
        logger.exception("Telegram 专题研究执行失败")
        send_message(
            bot_token,
            chat_id,
            (
                "❌ 专题研究执行失败\n"
                f"🏷️ 主题：{command.get('topic', '')}\n"
                f"原因：{exc}"
            ),
        )


def _run_monthly_topic_research_job(
    *,
    bot_token: str,
    chat_id: str,
    db_path: str,
    runtime_config: dict | None,
    command: dict,
) -> None:
    try:
        config = _resolve_runtime_config(
            runtime_config=runtime_config,
            bot_token=bot_token,
            chat_id=chat_id,
            db_path=db_path,
        )
        result = execute_monthly_topic_landscape(
            runtime_config=config,
            watchlist_set=command["watchlist_set"],
            locale=command["locale"],
            window_days=command["window_days"],
            depth=command["depth"],
            delivery_mode="kb_only",
            publish_report=False,
        )
        if str(result.get("status", "") or "").strip() == "skipped":
            reason = str(result.get("reason", "") or "").strip()
            if reason == "empty_watchlist":
                send_message(
                    bot_token,
                    chat_id,
                    (
                        "ℹ️ 月度主题研究未执行\n"
                        f"📚 Watchlist：{command.get('watchlist_set', '')}\n"
                        "原因：当前 watchlist 为空，还没有可回顾的主题。\n"
                        "下一步：先在 control-plane 或 CLI 中用 upsert_topic_watchlist 补条目，再重新执行 /monthlyresearch。"
                    ),
                )
                return
        publish_topic_research_report(
            bot_token=bot_token,
            chat_id=chat_id,
            run_detail={
                **dict(result.get("run") or {}),
                "findings": list(result.get("findings", []) or []),
            },
        )
    except Exception as exc:
        logger.exception("Telegram 月度主题研究执行失败")
        send_message(
            bot_token,
            chat_id,
            (
                "❌ 月度主题研究执行失败\n"
                f"📚 Watchlist：{command.get('watchlist_set', '')}\n"
                f"原因：{exc}"
            ),
        )


def _launch_background_job(target, /, **kwargs) -> None:
    thread = threading.Thread(target=target, kwargs=kwargs, daemon=True)
    thread.start()


def _resolve_runtime_config(
    *,
    runtime_config: dict | None,
    bot_token: str,
    chat_id: str,
    db_path: str,
) -> dict:
    if runtime_config is None:
        resolved = dict(load_runtime_config() or {})
    else:
        resolved = dict(runtime_config or {})

    telegram = dict(resolved.get("telegram", {}) or {})
    telegram.setdefault("bot_token", bot_token)
    telegram.setdefault("chat_id", chat_id)
    resolved["telegram"] = telegram

    state = dict(resolved.get("state", {}) or {})
    state.setdefault("fact_db", db_path)
    resolved["state"] = state
    return resolved


def _parse_research_command(text: str) -> dict:
    usage = "用法：/research <主题> [--locale cn|en|dual] [--days 30] [--depth standard|deep]"
    tokens = shlex.split(str(text or "").strip())
    locale = "dual"
    window_days = 30
    depth = "standard"
    topic_parts: list[str] = []
    index = 0

    while index < len(tokens):
        token = tokens[index]
        if token in {"--locale", "-l"}:
            if index + 1 >= len(tokens):
                raise ValueError(usage)
            locale = tokens[index + 1].strip().lower() or "dual"
            index += 2
            continue
        if token in {"--days", "-d"}:
            if index + 1 >= len(tokens):
                raise ValueError(usage)
            window_days = int(tokens[index + 1])
            index += 2
            continue
        if token == "--depth":
            if index + 1 >= len(tokens):
                raise ValueError(usage)
            depth = tokens[index + 1].strip().lower() or "standard"
            index += 2
            continue
        topic_parts.append(token)
        index += 1

    topic = " ".join(topic_parts).strip()
    if not topic:
        raise ValueError(usage)
    if locale not in {"cn", "en", "dual"}:
        raise ValueError("locale 只支持 cn / en / dual")
    if depth not in {"standard", "deep"}:
        raise ValueError("depth 只支持 standard / deep")
    if window_days <= 0:
        raise ValueError("days 必须大于 0")
    return {
        "topic": topic,
        "locale": locale,
        "window_days": window_days,
        "depth": depth,
    }


def _parse_monthly_research_command(text: str) -> dict:
    usage = (
        "用法：/monthlyresearch [--watchlist default] "
        "[--locale cn|en|dual] [--days 30] [--depth standard|deep]"
    )
    tokens = shlex.split(str(text or "").strip())
    watchlist_set = "default"
    locale = "dual"
    window_days = 30
    depth = "standard"
    index = 0

    while index < len(tokens):
        token = tokens[index]
        if token == "--watchlist":
            if index + 1 >= len(tokens):
                raise ValueError(usage)
            watchlist_set = tokens[index + 1].strip() or "default"
            index += 2
            continue
        if token in {"--locale", "-l"}:
            if index + 1 >= len(tokens):
                raise ValueError(usage)
            locale = tokens[index + 1].strip().lower() or "dual"
            index += 2
            continue
        if token in {"--days", "-d"}:
            if index + 1 >= len(tokens):
                raise ValueError(usage)
            window_days = int(tokens[index + 1])
            index += 2
            continue
        if token == "--depth":
            if index + 1 >= len(tokens):
                raise ValueError(usage)
            depth = tokens[index + 1].strip().lower() or "standard"
            index += 2
            continue
        raise ValueError(usage)

    if locale not in {"cn", "en", "dual"}:
        raise ValueError("locale 只支持 cn / en / dual")
    if depth not in {"standard", "deep"}:
        raise ValueError("depth 只支持 standard / deep")
    if window_days <= 0:
        raise ValueError("days 必须大于 0")
    return {
        "watchlist_set": watchlist_set,
        "locale": locale,
        "window_days": window_days,
        "depth": depth,
    }


def _locale_label(locale: str) -> str:
    return {
        "cn": "中文互联网",
        "en": "英文互联网",
        "dual": "中英文双语",
    }.get(str(locale or "").strip(), str(locale or "").strip() or "未知")
