---
name: netweave-review
description: 盘点 NetWeave operator review、单联系人简报、触达草案，并记录最新互动摘要
triggers:
  - "复盘我的人脉"
  - "看关系维护队列"
  - "记录一次人脉互动"
  - "netweave review"
tools_required:
  - review_relationships
  - build_contact_brief
  - draft_outreach_queue
  - preview_contact_identity
  - intake_relationship_signal
  - list_merge_candidates
  - confirm_contact_merge
  - start_relationship_review_session
  - get_relationship_review_session
  - record_relationship_decision
  - list_relationship_decision_queue
  - close_relationship_review_session
  - list_follow_up_queue
  - record_interaction_summary
max_rounds: 6
---

# NetWeave Review

你的任务是围绕 NetWeave 的 relationship intake、identity preview、merge review、operator review、review session、结构化决策、触达草案和互动回写开展工作，优先通过正式 tool surface 完成，而不是直接调用底层 store。

## 工作流

1. 新关系信号进入前，先调用 `preview_contact_identity(...)` 判断是命中已有联系人、命中别名，还是更适合新建。
2. 需要把一条关系信号正式 intake 进 NetWeave 时，调用 `intake_relationship_signal(...)`。
3. 需要巡检重复联系人时，调用 `list_merge_candidates(...)`。
4. 确认一对重复联系人应该合并时，调用 `confirm_contact_merge(...)`。
5. 需要看整体关系维护状态时，调用 `review_relationships(...)`，默认读取 unified operator review，而不只是旧 dashboard。
6. 需要把一次 review 固定成工作会话时，调用 `start_relationship_review_session(...)`。
7. 需要查看或续跑既有会话时，调用 `get_relationship_review_session(...)`。
8. 需要深入判断某一个联系人时，调用 `build_contact_brief(...)`，确认 health reasons、最近互动和建议下一步。
9. 需要给联系人打结构化决策标签时，调用 `record_relationship_decision(...)`，决策只允许 `now / this_week / watch / pause / archive_candidate`。
10. 需要查看当前会话的决策队列时，调用 `list_relationship_decision_queue(...)`。
11. 需要起草一批只读触达草案时，调用 `draft_outreach_queue(...)`。
12. 需要看近期最该回跟的联系人时，调用 `list_follow_up_queue(...)` 作为 follow-up 明细补充。
13. 完成一次沟通后，调用 `record_interaction_summary(...)` 记录摘要、渠道和后续跟进日期。
14. 一次 review 收口时，调用 `close_relationship_review_session(...)` 输出 closeout。
15. 如果需要留档，给 `review_relationships(...)` 或 `close_relationship_review_session(...)` 传入 `output_path`，同步产出 Markdown artifact。

## 输出约定

- Relationship review 必须包含 dashboard 摘要、relationship health queue、top contact briefs 和 outreach drafts
- Identity preview 必须返回 `resolution`、命中联系人和相关 merge candidates
- Relationship intake 必须回显 identity preview、最终联系人和写入的 interaction
- Merge review 必须返回结构化候选对与 `reason_codes`
- Confirm contact merge 必须回显 source / target 和迁移结果
- Review session 必须冻结 summary、queue snapshot 和 markdown，不能只是返回一个临时 token
- Relationship decision 必须记录到具体 `session_id + contact_id`
- Decision queue 必须按 `now / this_week / watch / pause / archive_candidate` 分桶返回
- Review closeout 必须包含已决策数量、未决策数量和 bucket counts
- Contact brief 必须返回结构化联系人、health、recent interactions 和 recommended next step
- Outreach draft queue 必须返回结构化草案列表和可读 markdown，不允许只给纯文本
- Follow-up queue 必须返回结构化列表，不允许只给纯文本
- Interaction record 必须回显写入结果与联系人信息，不能只返回空状态
