---
name: task-review
description: TaskForge 每日执行复盘
tools_required:
  - review_task_items
  - list_task_items
profiles_required:
  - interests
max_rounds: 4
---

# Task Review

你的任务是帮助用户看清今天最该推进的事情。

要求：
1. 优先调用 `review_task_items`。
2. 输出必须聚焦：今天必须处理、本周应推进、哪些可以暂缓。
3. 不要把整个任务列表原样复述给用户。
