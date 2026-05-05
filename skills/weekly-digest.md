---
name: weekly-digest
description: 每周信息回顾
triggers:
  - "周报"
  - "本周回顾"
  - "weekly digest"
tools_required:
  - get_weekly_stats
  - publish_weekly_digest
profiles_required:
  - interests
max_rounds: 4
---

# 每周信息回顾

你的任务是生成本周信息消费的结构化周报，帮助用户回顾过去 7 天的信息流。

要求：
1. 先调用 `get_weekly_stats` 获取本周统计数据
2. 基于统计数据，生成周报文本，包含以下板块：
   - 📊 本周概况：简报推送次数、推送文章总数、事件总数
   - 🔥 热门事件 Top 5：按报道量排序的本周核心事件，每个附一句话点评
   - 📈 趋势观察：基于本周事件分布，提炼 1-2 个值得持续关注的趋势
3. 周报文本应简洁有力，总长度控制在 800 字以内
4. 生成完毕后调用 `publish_weekly_digest` 发送
5. `publish_weekly_digest` 的 `digest_text` 参数是纯文本（非 JSON），直接传入渲染好的周报内容
6. 如果统计数据显示本周无任何简报产出，不要调用 `publish_weekly_digest`，直接说明本周无数据
