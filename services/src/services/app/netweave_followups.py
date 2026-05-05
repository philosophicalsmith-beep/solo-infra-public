"""NetWeave follow-up queue 读模型。"""

from __future__ import annotations

from datetime import datetime

from services.netweave.store import list_follow_up_queue


def execute(
    db_path: str,
    *,
    due_within_days: int = 7,
    limit: int = 10,
    now: datetime | None = None,
) -> dict:
    """返回 NetWeave 待跟进队列。"""
    current = (now or datetime.now()).replace(microsecond=0)
    items = list_follow_up_queue(
        db_path,
        now=current,
        due_within_days=due_within_days,
        limit=limit,
    )
    enriched_items = []
    for item in items:
        enriched = dict(item)
        enriched["suggested_action"] = _build_suggested_action(item)
        enriched_items.append(enriched)
    return {
        "generated_at": current.isoformat(),
        "summary": {
            "queue_count": len(enriched_items),
            "overdue_count": sum(1 for item in enriched_items if item["follow_up_status"] == "overdue"),
        },
        "items": enriched_items,
        "message": render_netweave_followups(
            generated_at=current.isoformat(),
            items=enriched_items,
        ),
    }


def render_netweave_followups(*, generated_at: str, items: list[dict]) -> str:
    """渲染可读的 follow-up queue。"""
    lines = [
        "# NetWeave Follow-up Queue",
        "",
        f"- 生成时间：{generated_at}",
        f"- 待跟进项：{len(items)}",
    ]
    if not items:
        lines.extend(["", "- 当前没有待跟进项。"])
        return "\n".join(lines).strip()
    lines.extend(["", "## 待处理", ""])
    for item in items:
        lines.append(
            f"- [{item['follow_up_status']}] {item['full_name']} | 截止: {item['follow_up_date']} | 渠道: {item['channel'] or item['primary_channel'] or '待补充'} | 建议: {item['suggested_action']}"
        )
    return "\n".join(lines).strip()


def _build_suggested_action(item: dict) -> str:
    """根据到期状态生成最小建议。"""
    channel = str(item.get("channel", "") or item.get("primary_channel", "") or "").strip()
    summary = str(item.get("summary", "") or "").strip()
    if str(item.get("follow_up_status", "") or "") == "overdue":
        prefix = "今天补发"
    else:
        prefix = "按期发送"
    if channel:
        action = f"{prefix}{channel}跟进消息"
    else:
        action = f"{prefix}一条简短跟进"
    if summary:
        action += f"，围绕“{summary}”推进"
    return action