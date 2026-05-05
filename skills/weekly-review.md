# Weekly Review

## 触发条件

- 用户要求“周回顾”“weekly review”“本周复盘”
- 需要把 WR-01 聚合结果转成可读 Markdown

## 工作流

1. 调用 `build_weekly_review_report(db_path, week_start, week_end)` 生成结构化周回顾
2. 先阅读 `markdown` 顶部概览，确认 InfoStream / TaskForge / Attention Triage / LifeLog 四个面是否都有数据
3. 如果 `TaskForge` 出现 blockers 或 overdue，优先在结论里提醒用户先处理存量问题
4. 如果 `Attention Triage` 的 `promote_rate` 很高，提醒用户把高信号事项收敛成少量明确执行项
5. 输出给用户时优先保留 Markdown 结构，不要改写成冗长散文

## 输出约定

- 报告标题固定为 `Weekly Review · <ISO 周>`
- 必须包含 `本周概览`、`InfoStream`、`TaskForge`、`Attention Triage`、`LifeLog`、`下周建议`
- 如果某一部分没有数据，保留该 section，并用空态文案说明
