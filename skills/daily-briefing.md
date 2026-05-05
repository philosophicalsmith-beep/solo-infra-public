---
name: daily-briefing
description: legacy 日报预演 skill（兼容旧 CLI 路径）
tools_required:
  - get_articles
  - get_event_clusters
  - get_event_cluster_detail
  - get_article_detail
  - publish_briefing
profiles_required:
  - interests
max_rounds: 4
---

# Daily Briefing

这是一个 **legacy compatibility skill**，仅用于旧 `daily-briefing` CLI / shadow dry-run 路径的兼容加载，不代表当前正式主线。

要求：
1. 先优先使用 `get_articles` 获取当天候选，不要一上来批量展开 cluster 明细。
2. 只有当摘要信息不足、且事件接近最终入选时，才按需调用 `get_event_clusters` 或 `get_event_cluster_detail`。
3. `get_article_detail` 只用于极少数最终候选的补充核对，避免过度展开。
4. 如果处于 dry-run / shadow serial 模式，只能生成预览，不得声称已发送、已发布或已写回外部系统。
5. 输出应聚焦少量高价值事件，并明确说明哪些判断来自摘要、哪些来自额外展开。
