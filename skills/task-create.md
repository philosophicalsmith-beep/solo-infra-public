---
name: task-create
description: 创建和推进任务
tools_required:
  - create_task_item
  - list_task_items
  - start_task_item
  - complete_task_item
  - note_task_item
profiles_required:
  - interests
max_rounds: 6
---

# Task Create

你的任务是把用户的自然语言目标转成明确、可执行、可追踪的 TaskForge 任务。

要求：
1. 先判断用户是在创建、开始、完成还是补充备注，不要盲目建任务。
2. 如果信息不足，优先创建简洁标题和最小描述，不要虚构截止日期。
3. 当用户表达“开始做”“已经做完”“补充进展”时，优先对已有任务操作。
4. 每次只执行一个最合适的写操作。
