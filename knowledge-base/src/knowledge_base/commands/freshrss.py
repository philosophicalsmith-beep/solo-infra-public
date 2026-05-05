"""FreshRSS command handlers."""

from knowledge_base.store import init_db  # noqa: F401
from services.app.knowledge_freshrss_readback import retry_failed_knowledge_freshrss_readback
from services.knowledge.pipeline_api import enqueue_normalized_items_to_inbox


def handle_knowledge_freshrss_poll(conn, config: dict) -> dict:
    del config
    from services.knowledge.freshrss_api import (
        fetch_freshrss_knowledge_items,
        resolve_knowledge_freshrss_config,
    )

    fr_cfg = resolve_knowledge_freshrss_config()
    readback_retry_report = retry_failed_knowledge_freshrss_readback(conn=conn, limit=50)
    fr_items, fr_report = fetch_freshrss_knowledge_items(
        base_url=fr_cfg["base_url"],
        user=fr_cfg["user"],
        password=fr_cfg["password"],
        category_label=fr_cfg.get("category_label", "知识源"),
        cursor_item_id="",
    )
    ingress_report = enqueue_normalized_items_to_inbox(
        conn=conn,
        normalized_items=fr_items,
        source_name="freshrss",
    )
    return {
        "status": "ok",
        "normalized_items": fr_items,
        "freshrss_report": fr_report,
        "readback_retry_report": readback_retry_report,
        "ingress_report": ingress_report,
    }


def register_parsers(subparsers) -> None:
    subparsers.add_parser("knowledge-freshrss-poll", help="拉取 FreshRSS 知识源分类并写入 knowledge_inbox")


def run_cli(args, *, handlers, conn, collection, config, build_filters) -> bool:
    del collection, build_filters
    if args.command != "knowledge-freshrss-poll":
        return False

    result = handlers.handle_knowledge_freshrss_poll(conn=conn, config=config)
    items = list(result.get("normalized_items") or [])
    fr_report = dict(result.get("freshrss_report") or {})
    ingress_report = dict(result.get("ingress_report") or {})
    print(
        f"[Knowledge FreshRSS] 抓取完成 | "
        f"items: {len(items)} | status: {fr_report.get('status', 'unknown')}"
    )
    print(
        f"[Knowledge Inbox] 收件完成 | "
        f"received: {ingress_report.get('received', 0)} | "
        f"duplicate: {ingress_report.get('duplicate', 0)} | "
        f"errors: {len(ingress_report.get('errors', []))}"
    )
    return True
