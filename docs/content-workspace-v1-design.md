# Content Workspace V1 Design Spec

## 1. 目标

Content Workspace V1 是 `示例账号` 长文渠道头条母稿的最小高质量生产链路。

它不追求大而全内容平台；它只解决一件事：

```text
从“最近有什么值得写”
到“有证据、有判断、有版本记录的长文渠道头条母稿”
```

V1 必须做到：

- **好用**：用户不用手动拼热点、情报、知识、历史记忆 JSON。
- **够用**：只覆盖单账号、单内容类型、单篇头条母稿。
- **高质量**：没有核心问题、目标读者、证据、反面风险时，不强行进入写稿。
- **真实感**：必须能消费 OpenChronicle 中的工作历程和鲜活案例，让文章不只像观点综述。

## 2. 非目标

V1 不做：

- 多账号抽象。
- 次条、三条。
- 小红书改版。
- 长文渠道 HTML 排版。
- 自动发布。
- 运营数据自动抓取。
- 复杂编辑台 UI。

这些可以后续接入，但不能污染 V1 的主链路。

## 3. 产品口径

不要把内容生产理解成一个 loose skill。

最优口径是：

> 内容生产是一个小而硬的创作工作区：系统负责选题、证据、状态、版本和审计；skill 负责写作判断、语言组织、账号风格和自审修订。

V1 的主流程：

```text
用户：最近有什么值得创作？
-> content_headline_candidates
-> 用户确认一个选题
-> content_headline_project_create
-> content_headline_draft_context
-> ai-butaidong-headline skill 生成母稿
-> content_headline_draft_record
```

V1 的正式输入源包括：

- 热点层：提供即时触发。
- 情报层：提供外部世界正在变化的事件和趋势。
- 知识层：提供稳定观点、背景、证据和反面论点。
- **OpenChronicle**：提供用户自己的工作历程、项目现场、决策过程、失败经验和鲜活案例。
- 内容历史：提供已写题目、旧稿风格、读者反馈和重复风险。

OpenChronicle 是一等输入源，不得被降级为普通 `external_memory`。它承担“真实感”和“个人经验”的主要来源。

### 3.1 OpenChronicle MCP 工作流

OpenChronicle 的主路径是 Hermes / skill 直接调用本地 OpenChronicle MCP，而不是 Content Workspace service 直接查 MCP 或要求 production-node fact db 同步 OpenChronicle 表。

Hermes 从 OpenChronicle MCP 取回案例后，应归一化为稳定案例合同：

```text
openchronicle_recent_work_cases
```

输入：

```text
limit
focus_hint
since_days
```

输出：

```text
entry_id
title
summary
project
timestamp
ref_url
case_type
writing_value
```

约束：

- OpenChronicle 是一等输入源，不是 `external_memory`。
- `writing_value` 必须说明这个案例能支撑什么观点。
- 没有外部 URL 时，`ref_url` 使用 `openchronicle://entry/<entry_id>`。
- Content Workspace service 不直接依赖 MCP；它只消费 Hermes 注入的 `chronicle_refs` / `fresh_cases`，或在缺案例时输出 `openchronicle_mcp_guidance` 提醒 Hermes 先查 MCP。
- SQLite `openchronicle_recent_work_cases` / 旧 OpenChronicle 表只作为 fallback、测试夹具或未来缓存，不是主路径。

## 4. V1 工具合同

### 4.1 `content_headline_candidates`

风险级别：L0，只读。

职责：

- 自动聚合热点、情报、知识、OpenChronicle 和内容历史。
- 返回 3-6 个真正可写的头条候选。
- 每个候选必须带证据、风险和推荐切口。

输入：

- `limit`，默认 5，范围 1-6。
- 可选 `focus_hint`，用于用户指定方向，例如“AI 工具”“普通上班族副业”。

输出候选字段：

```text
candidate_id
title
core_question
target_reader
reader_pain
core_judgement
why_now
writing_angle
evidence_refs
chronicle_refs
fresh_cases
counterpoints
duplicate_risk
quality_flags
score
```

质量要求：

- `evidence_refs` 至少 2 条，除非 `quality_flags` 明确标记 `needs_research`。
- `chronicle_refs` 应尽量包含 1 条以上 OpenChronicle 工作历程引用；如果没有，必须在 `quality_flags` 标记 `missing_chronicle_case`。
- `fresh_cases` 是可写进文章的真实场景或案例，优先来自 OpenChronicle。
- `counterpoints` 至少 1 条。
- `core_judgement` 必须是判断，不是标题复述。
- `duplicate_risk` 必须检查历史头条，不允许只做精确字符串相等。

### 4.2 `content_headline_project_create`

风险级别：L1，本地写入。

职责：

- 用户确认候选后创建一个头条内容项目。
- 固化当时的候选、证据、风险和质量状态。
- 返回下一步建议。

输入：

```text
request_id
candidate
created_by
reason
```

幂等规则：

- `request_id` 是幂等键。
- 同 request_id + 同 candidate fingerprint 返回原项目。
- 同 request_id + 不同 payload 返回 `request_id_conflict`，不写入。

输出：

```text
status
project_id
project_status
quality_state
next_actions
receipt
```

质量状态：

- `ready_to_draft`：证据和判断足够，可以生成写作上下文。
- `usable_with_limits`：核心材料足够，但缺少 OpenChronicle 一手案例；可以生成写作上下文，但必须明确限制真实感口径。
- `needs_research`：证据、反面风险或核心判断不足。

### 4.3 `content_headline_draft_context`

风险级别：L0，只读。

职责：

- 为 `ai-butaidong-headline` skill 生成唯一写作上下文。
- 不直接生成正文。
- 不接受散装材料替代项目 ID。

输入：

```text
project_id
```

输出：

```text
project
article_brief
material_brief
chronicle_brief
style_constraints
draft_workflow
self_review_checklist
must_not_do
quality_bar
```

阻断条件：

- 项目不存在：`not_found`。
- 项目状态不是 `ready_to_draft` 或 `drafted`：返回 `blocked`。
- 缺少核心问题、目标读者、证据或反面风险：返回 `blocked`，并列出缺口。
- 缺少 OpenChronicle 案例时不一定阻断，但必须降低真实感评级，并在 `quality_bar` 中要求正文避免伪造第一手经历。

### 4.4 `content_headline_draft_record`

风险级别：L1，本地写入。

职责：

- 保存 skill 生成的母稿版本。
- 保存自审结果和质量 flags。
- 将项目状态推进到 `drafted`。

输入：

```text
request_id
project_id
title
body
self_review
revision_notes
created_by
```

幂等规则：

- 同 request_id + 同 draft fingerprint 返回原 draft。
- 同 request_id + 不同 draft 返回 `request_id_conflict`，不写入。

输出：

```text
status
project_id
draft_id
version
receipt
```

## 5. 最小状态机

V1 状态机：

```text
candidate
-> selected
-> ready_to_draft
-> drafted
```

补充状态：

```text
needs_research
```

状态解释：

- `candidate`：系统认为可能值得写，但用户还没确认。
- `selected`：用户确认了选题，项目已创建。
- `needs_research`：确认了选题，但证据或判断不足，不能写稿。
- `ready_to_draft`：材料足够，允许生成写作上下文。
- `drafted`：至少保存过一个母稿版本。

V1 不引入 `reviewed / approved / published`，避免过早膨胀。

## 6. 最小数据模型

### 6.1 `content_headline_projects`

用途：一篇头条内容的主记录。

字段：

```text
project_id TEXT PRIMARY KEY
account_id TEXT NOT NULL
content_type TEXT NOT NULL
title TEXT NOT NULL
core_question TEXT NOT NULL
target_reader TEXT NOT NULL
reader_pain TEXT NOT NULL
core_judgement TEXT NOT NULL
writing_angle TEXT NOT NULL
status TEXT NOT NULL
quality_state TEXT NOT NULL
candidate_fingerprint TEXT NOT NULL
selected_from_signal_json TEXT NOT NULL
chronicle_refs_json TEXT NOT NULL
created_by TEXT NOT NULL
created_at TEXT NOT NULL
updated_at TEXT NOT NULL
```

约束：

- `account_id` V1 固定为 `ai-butaidong`。
- `content_type` V1 固定为 `wechat_headline_mother_draft`。
- `status` 只能是 V1 状态机允许值。

### 6.2 `content_headline_evidence`

用途：记录这篇内容用了哪些材料。

字段：

```text
evidence_id TEXT PRIMARY KEY
project_id TEXT NOT NULL
source_type TEXT NOT NULL
source_id TEXT NOT NULL
title TEXT NOT NULL
url TEXT NOT NULL
summary TEXT NOT NULL
evidence_role TEXT NOT NULL
confidence TEXT NOT NULL
created_at TEXT NOT NULL
```

OpenChronicle 记录如果没有外部 URL，`url` 应使用稳定本地引用，例如 `openchronicle://entry/<id>`。

`evidence_role` 允许值：

```text
trigger
support
counterpoint
example
```

`source_type` 允许值：

```text
hotlist
world_intelligence
knowledge
openchronicle
content_history
manual
```

OpenChronicle 相关 evidence 应优先使用 `evidence_role=example` 或 `support`，并保留足够上下文，供写作时转化为真实案例。

### 6.3 `content_headline_drafts`

用途：记录母稿版本。

字段：

```text
draft_id TEXT PRIMARY KEY
project_id TEXT NOT NULL
version INTEGER NOT NULL
title TEXT NOT NULL
body TEXT NOT NULL
self_review_json TEXT NOT NULL
revision_notes TEXT NOT NULL
draft_fingerprint TEXT NOT NULL
created_by TEXT NOT NULL
created_at TEXT NOT NULL
```

约束：

- 同一 `project_id` 的 `version` 单调递增。
- `body` 不能为空。
- `self_review_json` 必须包含质量检查项。

## 7. Skill 边界

重建后的 `skills/ai-butaidong-headline.md` 只消费 `content_headline_draft_context`。

它负责：

- 长文渠道头条结构。
- 账号风格。
- 判断句标题。
- 开头场景化。
- 正文写作。
- 自审和修订。

它不负责：

- 自己找热点。
- 自己拼知识材料。
- 判断历史重复。
- 写入项目状态。
- 保存草稿。
- 发布或排版。

skill 输出必须结构化：

```text
title
body
self_review
revision_notes
quality_flags
```

## 8. 质量门槛

进入写稿前必须满足：

- 有 `core_question`。
- 有 `target_reader`。
- 有 `reader_pain`。
- 有 `core_judgement`。
- 有至少 2 条 `evidence_refs`。
- 有至少 1 条 `counterpoint`。
- `duplicate_risk.level` 不是 `high`。

高质量成稿还应满足：

- 至少 1 条 `chronicle_refs` 或 `fresh_cases`，用于提供真实案例。
- 如果没有 OpenChronicle 案例，`content_headline_draft_context` 必须明确提示“本文只能写成观察/判断，不得冒充亲历案例”。

不满足时：

- `content_headline_project_create` 可以创建项目，但状态应为 `needs_research`。
- `content_headline_draft_context` 必须返回 `blocked`，不能生成写作上下文。
  - 例外：仅缺 OpenChronicle 案例时可返回 draft context，但 `quality_state` 不得高于 `usable_with_limits`。

## 9. 与当前实现的迁移关系

当前实现：

```text
content_headline_topic_candidates
content_headline_draft_pack
ai-butaidong-headline
```

V1 迁移后：

```text
content_headline_candidates
content_headline_project_create
content_headline_draft_context
content_headline_draft_record
ai-butaidong-headline
```

迁移策略：

- 不复用旧 `services.app.content_creation` 的实现细节。
- 不保留旧 `content_headline_topic_candidates` / `content_headline_draft_pack` 作为兼容别名。
- 删除旧 loose skill：`skills/ai-butaidong-headline.md` 先退役，再按 V1 的 `content_headline_draft_context` 输入重建。
- 删除或退役 `skills/content-mill.md` 及其 agent-facing loose tools；V1 如需访谈能力，后续以 `content_headline_project_interview` 形式并入 Content Workspace，而不是保留独立内容生产线。
- 新开发只暴露 V1 合同，避免为了短期兼容继续积累旧债。

第一阶段开发必须先做退役清理：

```text
删除旧 content creation read model / catalog / server tools / tests
删除旧 ai-butaidong-headline loose skill
删除旧 content-mill loose skill 和 agent-facing tools
再新增 Content Workspace V1 schema 与合同
```

## 10. 测试要求

V1 必须覆盖：

- 候选自动聚合热点、情报、知识、OpenChronicle 和历史记忆。
- 候选包含核心问题、目标读者、判断、证据、反面风险。
- 候选能把 OpenChronicle 工作历程转成 `fresh_cases`，并保留引用。
- 缺少 OpenChronicle 案例时，draft context 必须降级真实感评级，不得生成伪亲历指令。
- 历史近似重复能被标记为 `duplicate_risk=medium/high`。
- 证据不足的候选进入 `needs_research`，不能生成 draft context。
- `content_headline_project_create` 幂等。
- 同 request_id 不同 payload 被拒绝。
- `content_headline_draft_context` 不直接生成正文。
- `content_headline_draft_record` 保存版本并推进状态。
- Hermes / control-plane catalog 暴露 V1 工具和风险级别。
- SQLite schema guard 注册新增 schema root。
- 旧 `content_headline_topic_candidates`、`content_headline_draft_pack`、`content-mill`、`render_content_draft`、`suggest_content_tasks` 不再出现在 active catalog / skill loader 测试路径中。

## 11. 验收标准

V1 完成时，用户可以自然说：

```text
最近有什么值得创作？
```

系统应能：

1. 返回 3-6 个头条候选。
2. 说明每个候选为什么现在写、写给谁、核心判断是什么。
3. 明确列出证据和风险。
4. 明确列出来自 OpenChronicle 的真实案例或说明当前缺少一手案例。
5. 用户确认后创建内容项目。
6. 基于项目生成写作上下文。
7. skill 生成母稿。
8. 系统保存母稿版本。

如果材料不够，系统应明确说：

```text
这个题现在不够写，需要补哪类证据。
```

而不是硬写一篇看起来完整但没有质量保障的文章。
