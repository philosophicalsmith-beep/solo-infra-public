"""NetWeave 关系维护盘点读模型。

职责非常克制：
1. 读取联系人总量
2. 拉出需要维护的关系
3. 给出人类可读的下一步建议

这里不写数据库，不发通知，不做自动跟进。
"""

from __future__ import annotations

from datetime import datetime

from services.netweave.store import list_contacts, summarize_maintenance_due


def execute(
    db_path: str,
    *,
    limit: int = 10,
    due_within_days: int = 7,
    now: datetime | None = None,
) -> dict:
    """返回 NetWeave 的只读维护盘点。"""
    current = (now or datetime.now()).replace(microsecond=0)
    maintenance = summarize_maintenance_due(
        db_path,
        now=current,
        due_within_days=due_within_days,
        limit=limit,
    )
    contacts = list_contacts(db_path, status="all", limit=max(int(limit or 10) * 10, 50))

    items = []
    for item in maintenance["items"]:
        enriched = dict(item)
        enriched["suggested_action"] = _build_suggested_action(item)
        items.append(enriched)

    message = render_netweave_review(
        generated_at=current.isoformat(),
        total_contacts=len(contacts),
        due_count=int(maintenance["summary"]["due_count"] or 0),
        overdue_count=int(maintenance["summary"]["overdue_count"] or 0),
        items=items,
    )
    return {
        "generated_at": current.isoformat(),
        "summary": {
            "total_contacts": len(contacts),
            "due_count": int(maintenance["summary"]["due_count"] or 0),
            "overdue_count": int(maintenance["summary"]["overdue_count"] or 0),
        },
        "items": items,
        "message": message,
    }


def render_netweave_review(*, generated_at: str, total_contacts: int, due_count: int, overdue_count: int, items: list[dict]) -> str:
    """渲染一份人类可读的关系维护盘点。"""
    lines = [
        "# NetWeave 关系维护盘点",
        "",
        f"- 生成时间：{generated_at}",
        f"- 联系人总数：{total_contacts}",
        f"- 需要维护：{due_count} | 已逾期：{overdue_count}",
    ]
    if not items:
        lines.extend(["", "- 当前没有需要维护的关系。"])
        return "\n".join(lines).strip()

    lines.extend(["", "## 建议优先跟进", ""])
    for item in items:
        lines.append(
            f"- [{item['maintenance_status']}] {item['full_name']} | 渠道: {item['primary_channel'] or '待补充'} | 到期: {item['due_date']} | 建议: {item['suggested_action']}"
        )
    return "\n".join(lines).strip()


def _build_suggested_action(item: dict) -> str:
    """给出最小但可执行的下一步建议。"""
    channel = str(item.get("primary_channel", "") or "").strip()
    goal = str(item.get("relationship_goal", "") or "").strip()
    status = str(item.get("maintenance_status", "") or "")
    days_until_due = int(item.get("days_until_due", 0) or 0)

    if status == "overdue":
        prefix = "今天就发一条"
    elif days_until_due <= 1:
        prefix = "尽快安排一条"
    else:
        prefix = "本周补一条"

    if channel:
        action = f"{prefix}{channel}消息重新建立连接"
    else:
        action = f"{prefix}轻量问候，确认下次沟通方式"
    if goal:
        action += f"，围绕“{goal}”推进"
    return action