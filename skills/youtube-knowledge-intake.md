---
name: youtube-knowledge-intake
description: 运行、复盘和巡检 YouTube knowledge intake
triggers:
  - "复盘 YouTube intake"
  - "看 YouTube intake 状态"
  - "检查 fallback / retry"
  - "执行 YouTube intake"
tools_required:
  - run_youtube_intake
  - review_youtube_intake
  - review_youtube_retry_queue
max_rounds: 6
---

# YouTube Knowledge Intake

你的任务是围绕 YouTube knowledge intake 的运行、复盘和 fallback 巡检，优先通过正式 tool surface 完成，而不是直接调用底层脚本或 app service。

## 工作流

1. 需要执行 intake 时，调用 `run_youtube_intake(...)`。
2. 需要复盘最近 intake run、staging 结果或失败样本时，调用 `review_youtube_intake(...)`。
3. 需要检查 fallback / retry 压力、retry reason 分布和候选样本时，调用 `review_youtube_retry_queue(...)`。
4. 如果需要把审计结果留档，给 review tool 传入 `output_path`，让它同时输出 Markdown artifact。
5. 如果 `review_youtube_intake(...).review.summary.retry_recommended_videos > 0`，优先继续看 `review_youtube_retry_queue(...)`，不要只停留在总览。

## 输出约定

- Intake 审计必须包含 `Summary`、`Latest Runs`、`Recent Video Outcomes`
- Retry 审计必须突出 `Retry Pressure`、retry reason 分布、候选样本
- 如果没有数据，也要输出空态，不要返回空字符串
