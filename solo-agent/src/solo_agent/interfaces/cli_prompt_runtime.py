"""Prompt assembly helpers for CLI agent execution.

`daily-briefing` 相关提示词约束仅面向 legacy compatibility runtime。
"""


def build_agent_user_input(
    *,
    skill_name: str,
    prompt: str | None,
    dry_run: bool = False,
    daily_batch_index: int | None = None,
    precomputed_daily_plan: dict | None = None,
) -> str:
    """Build final user input for agent execution, including dry-run guardrails."""
    user_input = prompt or f"请执行 skill：{skill_name}"
    if not dry_run:
        return user_input

    batch_note = ""
    if skill_name == "daily-briefing" and daily_batch_index:
        batch_note = f"，当前仅预演 shadow batch {daily_batch_index}"

    serial_note = ""
    if precomputed_daily_plan and skill_name == "daily-briefing":
        serial_note = (
            " 当前批次的 get_articles 已包含精简事件摘要，通常无需再调用 get_event_clusters；"
            "如需成员明细，再按需调用 get_event_cluster_detail。"
            "如果用户输入里附带前序批次交接摘要，应优先避免重复输出同一事件。"
            "本模式下严禁为遍历候选而批量展开事件成员；只有极少数拟入选事件允许查看成员明细。"
            "正文详情查看预算同样有限，只允许对极少数最终候选做按需展开。"
            "若工具返回 budget_exhausted，你必须立即停止继续查看 detail，并在现有信息上直接调用 publish_briefing，或明确本批无输出。"
        )
        if (daily_batch_index or 1) > 1:
            serial_note += (
                " 你当前处理的是后续批次，不需要重建全天总览；"
                "你的职责是基于本批事件摘要补齐高价值事件，默认不要调用 detail 工具。"
                "只有当某个事件已经接近最终入选、且摘要存在明确冲突或缺口时，才允许极少量展开明细。"
                "在 shadow batch 中，默认应优先收敛并输出少量高价值候选，而不是穷举检查。"
            )

    return (
        f"{user_input}\n"
        f"当前运行模式为 dry-run{batch_note}。"
        "严禁声称已发送 Telegram、已推送晨报或已回写 FreshRSS 已读；"
        "如果调用 publish_briefing，只能描述为生成预览。"
        f"{serial_note}"
    )
