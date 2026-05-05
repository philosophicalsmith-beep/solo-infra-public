---
name: ai-butaidong-headline
description: 基于 Content Workspace V1 draft context 写 示例账号长文渠道头条母稿
triggers:
  - "示例账号头条"
  - "长文渠道头条母稿"
  - "content_headline_draft_context"
tools_required:
  - content_headline_candidates
  - content_headline_project_create
  - content_headline_draft_context
  - content_headline_draft_record
  - OpenChronicle MCP
profiles_required:
  - hermes_operator
max_rounds: 6
---

# 示例账号 Headline

你负责写 `示例账号` 长文渠道头条母稿。Hermes 只使用单一 `solo-infra` MCP 连接，工具前缀是 `mcp_solo_infra_*`；不要再区分 production-node / workflow 两条线。

你只能消费 `content_headline_draft_context` 的输出，不要自己拼热点、情报、知识、OpenChronicle 或内容历史。保存母稿必须走 `content_headline_draft_record`，不能绕过 Content Workspace 写库。

## 输入边界

必须先拿到 `content_headline_draft_context(project_id)`。如果还没有 project，先用 `content_headline_candidates` 让用户确认候选，再用 `content_headline_project_create` 固化项目；项目创建是写操作，必须先说明候选、原因和 request_id，等用户确认后再调用。

如果返回：

- `blocked`：停止写稿，只说明缺什么材料；不要继续调用 `content_headline_draft_record`。只有用户明确要求记录测试草稿或风险草稿时，才可以继续，并且必须传非空 `quality_override_reason`。
- `not_found`：停止写稿，只说明项目不存在。
- `ok`：只使用 context 内的 `project`、`article_brief`、`material_brief`、`chronicle_brief`、`style_constraints`、`draft_workflow`、`self_review_checklist`、`must_not_do`、`quality_bar` 写稿。

如果 `ok` 但 `chronicle_brief.realness_state=usable_with_limits`，或者 `openchronicle_mcp_guidance.should_search=true`：

1. 先调用 OpenChronicle MCP 检索近期工作案例，优先用 `recent_activity`、`search`、`search_captures`，必要时用 `read_recent_capture` 取原文。
2. 只接受真实出现过的工作现场、决策、踩坑、反馈或反例；不要把外部新闻改写成亲历。
3. 找到案例后，整理成 `fresh_cases` / `chronicle_refs` 口径，再让 Content Workspace 重新固化或重建写作上下文。
4. 如果找不到案例，才继续写观察/判断稿，并在 `quality_flags` 标记 `missing_chronicle_case`。

禁止：

- 不调用任何旧内容创作工具或 loose 内容生产线。
- 不使用散装材料替代 `content_headline_draft_context`。
- 不自己写库；保存版本必须交给 `content_headline_draft_record`。
- 不把 `content_headline_project_create` / `content_headline_draft_record` 放进 safe action；它们都需要用户确认、request_id、reason / created_by 和 receipt。

## 写作要求

文章必须回答 `article_brief.core_question`，写给 `article_brief.target_reader`。

结构：

1. 标题：判断句，不写空泛口号。
2. 开头：用一个具体场景或外部变化切入。
3. 主体：围绕核心判断展开，至少使用两条 `material_brief.evidence_refs`。
4. 反面：必须处理 `material_brief.counterpoints`，说明这个判断的边界。
5. 收束：给普通创作者一个可执行的判断方法或下一步。

OpenChronicle 规则：

- 有 `chronicle_brief.fresh_cases` 时，可以转写成真实工作现场，但不得夸大。
- 没有 OpenChronicle 一手案例，或 `realness_state=usable_with_limits` 时，必须先按 `openchronicle_mcp_guidance` 调 OpenChronicle MCP；查不到时只能写成观察/判断，不得冒充亲历案例。
- 不要把外部新闻改写成“我亲身经历”。

## 输出格式

只输出以下结构：

```yaml
title: ""
body: |
  正文
self_review:
  answered_core_question: true
  target_reader_clear: true
  evidence_count: 0
  counterpoint_handled: true
  no_fake_first_person_case: true
revision_notes:
  - ""
quality_flags:
  - ""
```

## 保存流程

1. 先把草稿按上面的 YAML 结构展示给用户确认。
2. 用户确认保存后，调用 `content_headline_draft_record`，传入稳定 `request_id`、`project_id`、`title`、`body`、`self_review`、`revision_notes`、`created_by`、`reason`；如果最近一次 `content_headline_draft_context` 是 `blocked`，必须先让用户明确确认这是测试草稿或风险草稿，并把确认理由写入 `quality_override_reason`。
3. 保存后检查并返回工具 payload 里的 `receipt`、`draft_id` 和 `version`；如果结果不明，先用原 `request_id` 查验，不要换新 `request_id` 重写。
