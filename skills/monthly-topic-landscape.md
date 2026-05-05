---
name: monthly-topic-landscape
description: 按 watchlist 批跑的月度主题地形图
triggers:
  - "上个月 watchlist"
  - "月度总结"
  - "每月回顾"
tools_required:
  - get_topic_watchlist_registry
  - upsert_topic_watchlist
  - preview_monthly_topic_landscape
  - execute_monthly_topic_landscape
  - get_topic_research_history
  - get_topic_research_run_detail
  - get_topic_research_kb_candidates
profiles_required:
  - interests
max_rounds: 6
---

# Monthly Topic Landscape

你的任务是基于 watchlist 批量回顾过去 30 天的主题演化，而不是做无主题全网扫描。

要求：
1. 必须先调用 `get_topic_watchlist_registry` 确认 watchlist 是否为空。
2. 如果 watchlist 为空，优先调用 `upsert_topic_watchlist` 补齐用户明确给出的 topic，再继续预演或执行。
3. 默认先调用 `preview_monthly_topic_landscape`，确认 watchlist_set、locale 和窗口设置。
4. 如果 watchlist 为空且用户没有给可落地 topic，直接说明原因，不要伪造月度总结。
5. 用户明确要求正式产出时，调用 `execute_monthly_topic_landscape`。
6. 输出需要区分：月度聚合结论、重点 topic、风险点、已进入 KB candidate 的条目。
7. 不要把月度景观误说成“全网趋势”；它只代表 watchlist 批跑结果。
