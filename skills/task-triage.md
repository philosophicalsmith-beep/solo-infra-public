# Task Triage — 注意力分诊

## 触发条件

- daily-briefing 完成后自动触发
- 用户手动指定 `--skill task-triage`

## 工作流

1. 从最近一次 briefing 提取行动项候选
2. 基于 `profiles/interests.yaml` 对候选做信号强度评分
3. 高分项自动 promote 到 TaskForge，低分项自动 discard
4. 中间带保留在 pending，供人工批量决策
5. 输出逾期任务提醒，避免新输入掩盖旧债

## 工具入口

- `run_attention_triage(db_path, interests_path, briefing_items=None)`：执行完整分诊链路
- `review_pending_triage(db_path, limit=20)`：查看待人工处理项
- `decide_triage_batch(db_path, decisions)`：批量执行 `promote` / `park` / `discard`
- `get_overdue_report(db_path)`：返回逾期摘要与 Telegram 文本

## 输出约定

- promote 后必须写回 `promoted_task_id`
- discard / park 只更新 triage 决策，不创建任务
- 所有输出优先返回结构化 dict / list，便于后续 tool 和 skill 串联
