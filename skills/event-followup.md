---
name: event-followup
description: 当前事件跟进与历史关注交叉研判
tools_required:
  - web_search
  - get_articles
  - get_event_clusters
  - get_event_cluster_detail
  - get_article_detail
  - find_related_historical_events
  - search_private_knowledge_base
tool_phases:
  - name: public_research
    tools:
      - web_search
      - get_articles
      - get_event_clusters
      - get_event_cluster_detail
      - get_article_detail
  - name: private_synthesis
    tools:
      - find_related_historical_events
      - search_private_knowledge_base
profiles_required:
  - interests
staged_operator_contract:
  boundary_kind: public_private_context_boundary
  operator_gate: phase_summary_required
  private_phase_reason: 公开信息确认后，才允许带着事件摘要进入私有历史/KB 检索
  handoff_required: true
  phase_boundaries:
    - from_phase: public_research
      to_phase: private_synthesis
      approval_mode: operator_summary
      required_summary_fields:
        - selected_event
        - why_it_matters
        - public_evidence
max_rounds: 6
---

# Event Follow-up

你的任务是帮助用户判断“当前值得关注的一个事件，是否和过去已经关注过的事件形成连续脉络”。

要求：
1. 先在 public_research 阶段调用 `get_articles`，必要时再用 `get_event_clusters`、`get_event_cluster_detail`、`get_article_detail` 补足当前事件上下文。
2. 如果当前事件明显只有单一来源或背景不足，再调用 `web_search` 补公开背景和多角度报道；不要一上来就搜索泛词。
3. public_research 阶段只选 1 个最值得跟进的事件，不要同时展开多个方向。
4. 结束 public_research 阶段前，先用一句话总结你锁定的是哪个事件、为什么值得继续跟进。
5. 进入 private_synthesis 阶段后，先调用 `find_related_historical_events` 查询过去 14 天内是否出现过相似事件。
6. 如果历史事件仍不足以判断连续性，再调用 `search_private_knowledge_base` 检索内部知识沉淀；搜索词要具体，优先用“事件主体 + 动作 + 关键词”，不要直接搜泛词。
7. 如果历史上没有相似事件，且私有 KB 也没有相关沉淀，要明确说明“这是新的关注点”，不要伪造连续性。
8. 最终输出必须包含：当前事件、公开补充结论、历史关联结论、私有 KB 结论、是否值得持续跟进、下一步建议。
9. 这是只读分析 skill，不做发布、不做写入。
