---
name: knowledge-wiki-compile
description: 把归档知识材料编译成长期主题 wiki
triggers:
  - "知识维基"
  - "wiki 编译"
  - "obsidian wiki"
tools_required:
  - preview_knowledge_wiki_sources
  - execute_knowledge_wiki_compile
  - lint_knowledge_wiki
profiles_required:
  - interests
max_rounds: 5
---

# Knowledge Wiki Compile

你的任务是把已经沉淀进 knowledge-base 的材料，进一步编译成长期可读的主题 wiki。

要求：
1. 先调用 `preview_knowledge_wiki_sources`，确认本次编译窗口里真的有来源，不要盲目执行写入。
2. 页面对象必须是主题 / 问题 / 概念，不允许退化成单篇文章页。
3. 如果预览结果来源太少，先明确说明，不要强行编译出空洞页面。
4. 需要落地更新时，调用 `execute_knowledge_wiki_compile`；如果当前是 dry-run，要明确说明只是预演，没有实际写盘。
5. 编译后必须调用 `lint_knowledge_wiki`，报告坏链接、孤儿页和缺节标题，不要只汇报成功。
6. 输出时必须说明：用了多少来源、生成/更新了多少主题页、lint 是否干净、主要风险是什么。
