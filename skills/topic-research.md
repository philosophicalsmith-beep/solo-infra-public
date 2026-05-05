---
name: topic-research
description: 过去 30 天主题深度研究
triggers:
  - "近30天研究"
  - "过去30天"
  - "主题研究"
tools_required:
  - get_topic_watchlist_registry
  - upsert_topic_watchlist
  - preview_topic_research
  - execute_topic_research
  - get_topic_research_history
  - get_topic_research_run_detail
  - get_topic_research_findings
  - get_topic_research_kb_candidates
  - publish_topic_research_report
profiles_required:
  - interests
max_rounds: 6
---

# Topic Research

你的任务是围绕用户明确给出的主题，调用外挂研究引擎完成过去 30 天的深度研究，并把结果落入我们自己的内核。

要求：
1. 如果用户主题不明确，先从用户输入中提炼一个最小可执行主题，不要泛化成“大而空”的方向。
2. 默认先调用 `preview_topic_research`，确认 locale / depth / window_days 是否合理，再决定是否执行。
3. 如果用户明确要求落库、沉淀、可复盘，必须调用 `execute_topic_research`，而不是只做 preview。
4. 执行后优先查看 `get_topic_research_run_detail` 与 `get_topic_research_findings`，不要只复述 preview。
5. 如果用户提到“上个月 watchlist”或“每月自动回顾”，应提示切换到 `monthly-topic-landscape` skill。
6. 如果执行结果已经落库，且用户要求发到 Telegram，再调用 `publish_topic_research_report`。
7. 输出必须明确说明：研究主题、覆盖语言域、主要发现、局限性、是否已落库、是否已进入 KB candidate。
