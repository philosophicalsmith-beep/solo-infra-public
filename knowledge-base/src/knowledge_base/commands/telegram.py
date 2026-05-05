"""Telegram command handlers."""

from knowledge_base.config import validate_telegram_config
from knowledge_base.store import init_db  # noqa: F401
from services.knowledge.pipeline_api import enqueue_normalized_items_to_inbox


def _poll_knowledge_telegram_items(*, conn, config: dict) -> tuple[list[dict], dict]:
    from knowledge_base.telegram_knowledge_adapter import poll_telegram_knowledge

    validate_telegram_config(config)
    return poll_telegram_knowledge(
        conn=conn,
        bot_token=config["telegram_bot_token"],
        chat_id=config["telegram_chat_id"],
    )


def handle_knowledge_telegram_poll(conn, config: dict) -> dict:
    tg_items, tg_report = _poll_knowledge_telegram_items(conn=conn, config=config)
    ingress_report = enqueue_normalized_items_to_inbox(
        conn=conn,
        normalized_items=tg_items,
        source_name="telegram",
    )
    return {
        "status": "ok",
        "normalized_items": tg_items,
        "telegram_report": tg_report,
        "ingress_report": ingress_report,
    }


def _print_knowledge_pipeline_report(proc_report: dict) -> None:
    print(
        f"[Knowledge Pipeline] 处理完成 | "
        f"total: {proc_report['total_items']} | "
        f"processed: {proc_report['processed']} | "
        f"skipped: {proc_report['skipped']} | "
        f"objects: {proc_report['objects_written']} | "
        f"relations: {proc_report['relations_written']} | "
        f"index_dirty: {proc_report.get('index_report', {}).get('dirty_count', 0)} | "
        f"fts_synced: {proc_report.get('index_report', {}).get('fts_synced', 0)} | "
        f"vector_synced: {proc_report.get('index_report', {}).get('vector_synced', 0)}"
    )
    if proc_report.get("errors"):
        for err in proc_report["errors"][:5]:
            print(f"  [!] {err}")


def register_parsers(subparsers) -> None:
    subparsers.add_parser("telegram-poll", help="旧 Telegram 导入命令的兼容别名；现统一转到 knowledge-telegram-poll")
    subparsers.add_parser("knowledge-telegram-poll", help="拉取 Telegram 新消息并写入 knowledge_inbox")


def run_cli(args, *, handlers, conn, collection, config, build_filters) -> bool:
    del collection, build_filters
    if args.command == "telegram-poll":
        print("[Telegram] `telegram-poll` 已弃用；本次改走统一知识入口 `knowledge-telegram-poll`。")
        result = handlers.handle_knowledge_telegram_poll(conn=conn, config=config)
        tg_report = result["telegram_report"]
        print(
            f"[Knowledge Telegram] 轮询完成 | "
            f"msgs: {tg_report.get('messages_received', 0)} | "
            f"url: {tg_report.get('url_items', 0)} | "
            f"长文: {tg_report.get('longtext_items', 0)} | "
            f"随笔: {tg_report.get('note_items', 0)} | "
            f"status: {tg_report.get('status', '?')}"
        )
        if result.get("proc_report"):
            _print_knowledge_pipeline_report(result["proc_report"])
        return True

    if args.command == "knowledge-telegram-poll":
        result = handlers.handle_knowledge_telegram_poll(conn=conn, config=config)
        tg_report = result["telegram_report"]
        ingress_report = dict(result.get("ingress_report") or {})
        print(
            f"[Knowledge Telegram] 轮询完成 | "
            f"msgs: {tg_report.get('messages_received', 0)} | "
            f"url: {tg_report.get('url_items', 0)} | "
            f"长文: {tg_report.get('longtext_items', 0)} | "
            f"随笔: {tg_report.get('note_items', 0)} | "
            f"status: {tg_report.get('status', '?')}"
        )
        print(
            f"[Knowledge Inbox] 收件完成 | "
            f"received: {ingress_report.get('received', 0)} | "
            f"duplicate: {ingress_report.get('duplicate', 0)} | "
            f"errors: {len(ingress_report.get('errors', []))}"
        )
        return True

    return False
