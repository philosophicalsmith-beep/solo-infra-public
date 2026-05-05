# Solo-Infra Implementation Map

> 用途：这是工程索引，不是顶层架构约束。顶层设计看仓库根目录 `ARCHITECTURE.md`；`docs/current-state.md`、`docs/private-plans/`、`docs/private-runbooks/` 属于本地运行或计划口径，当前不作为 Git 跟踪面的默认权威入口。重要结论应提炼回本文件或 `ARCHITECTURE.md`。

## 1. 认知创作系统

当前工程实现围绕三层认知底座展开：

- 热点层：热榜采集、归一化、投影和显式保存。
- 情报层：RSS 情报源、raw queue、事件处理、治理、frontdoor。
- 知识层：knowledge inbox、extract、triage、write、index、view / wiki。

## 2. 热点层代码入口

- `services/src/services/app/world_intelligence_cn_hotlist.py`
- `services/src/services/app/world_intelligence_hotlist_projection.py`
- `solo-agent/src/solo_agent/control_plane/catalog_world_intelligence.py`
- `solo-agent/src/solo_agent/control_plane/read_models.py`
- `solo-agent/src/solo_agent/interfaces/world_intelligence_hotlist_collect.py`
- `scripts/run_world_intelligence_hotlist_poller.sh`

当前口径：

- 普通热点采集写入热点 frontdoor 表。
- 显式保存后，热点才作为 `cn_hotlist_saved` 进入情报 raw queue。
- 热点消费层新增 `hotlist_radar_pack_v1`：代码只生成即时选题雷达、平台覆盖、重复 / 跨平台信号和 safe actions。
- `hotlist_radar_pack_v1` 不生成正文，不判断是否值得写，不沉淀 Wiki / CKR；日常轻量保存可用 L1 append-only `record_hotlist_candidate` 记录 quarantine / pending_review 候选 receipt；正式保存进入情报 raw queue 仍走 `preview_hotlist_intake` -> `execute_approved_hotlist_intake` -> receipt。
- 热点层不生成 Obsidian Wiki。

工程状态：

- 热点层工程链路审计精修已收口。
- 热点层人性化、功能化消费语义已收口。
- 当前进入实战验证期；后续只按真实运行问题做定向修正。

## 3. 情报层代码入口

- `services/src/services/app/world_intelligence_source_router.py`
- `services/src/services/app/world_intelligence_cn_wire.py`
- `services/src/services/app/world_intelligence_freshrss_adapter.py`
- `services/src/services/app/intelligence/build.py`
- `services/src/services/app/world_intelligence_freshrss_readback.py`
- `services/src/services/app/world_intelligence_frontdoor.py`
- `services/src/services/app/world_intelligence_consumption.py`
- `services/src/services/app/world_intelligence_feedback.py`
- `solo-agent/src/solo_agent/control_plane/catalog_world_intelligence.py`
- `solo-agent/src/solo_agent/control_plane/read_models.py`
- `solo-agent/src/solo_agent/interfaces/world_intelligence_collect.py`
- `solo-agent/src/solo_agent/interfaces/world_intelligence_process.py`

当前口径：

- 当前正式情报源以 FreshRSS 的情报源分类为入口。
- 对外业务别名可叫 `intel_feed`，内部历史 key 仍可能保留 `cn_wire`。
- 情报消费层新增 `world_intelligence_attention_pack_v1`、`world_intelligence_event_decision_card_v1`、`world_intelligence_attention_policy_v1`、`world_intelligence_feedback_v1`：代码只生成结构化材料、决策卡、预算规则和 append-only 反馈 receipt。
- 情报 views 面新增 `world_intelligence_period_views_bundle_v1`：面向 Hermes 提供 daily / weekly / monthly 只读结构化 period views，复用 Obsidian 周/月视图逻辑；它不是 `daily_brief_body`，不生成简报正文，不写 DB / NAS，不触发知识层 promotion。
- `world_intelligence_feedback_v1` 的 `request_id` 是幂等键：同 payload replay 返回原 receipt + `idempotent_replay=true`；同 `request_id` 不同 payload 返回 `request_id_conflict` 且不追加 receipt。
- 日常清理情报 inbox 可用 `world_intelligence_batch_mark_read` 或 L1 `execute_approved_world_intelligence_batch_actions` 的 read-state 批处理（`mark_read` / `mark_read_by_event_ids` / `mark_unread_by_event_ids` / `cleanup_low_signal_unread` / `mark_read_except_followup`）；它们需要 request_id、操作者、reason、显式确认和 receipt 幂等，但不需要 L2 approval verdict / execution lease。`merge` / `relink` / duplicate candidate / suggestion 等治理动作被阻断并引导到 `preview_world_intelligence_governance_actions` + `execute_approved_world_intelligence_governance_actions`，L2 gate 不放松。
- duplicate candidate 读面保留 `source_merged_into` / `target_merged_into` 兼容字段，并新增 `*_merged_into_event_id`、canonical event、`is_zombie_candidate`、`zombie_reason`；frontdoor 默认排除 zombie，但 `zombie_filter=only` 可直接取僵尸候选样本。L2 governance execute 在同一请求内可刷新前序 merge 导致的 target 版本漂移，外部漂移会返回 current version 和 `retry_action`。
- 时间筛选读面建议传 `timezone="Asia/Shanghai"` 或 `Asia/Hong_Kong`；Hermes 默认按 Asia/Shanghai 解释 naive before/after 并在 filters 中返回 UTC Z 归一化结果与 `timezone_applied`。
- daily / weekly 简报正文、写作叙事和渠道排版不属于情报层代码，由 agent skill / LLM 消费 attention pack 后生成。
- Event Clustering V3 已从 active / legacy 调用面和 services core residue 删除；若出现相关字符串，应只属于退役提示、历史 payload 兼容或负向断言。

工程状态：

- 情报层工程链路审计精修已收口。
- 情报层人性化、功能化消费语义已收口。
- 当前进入实战验证期；后续只按真实运行问题做定向修正。

## 4. 知识层代码入口

- `services/src/services/app/knowledge_freshrss_adapter.py`
- `services/src/services/app/knowledge_pipeline/inbox_ingest.py`
- `services/src/services/app/knowledge_pipeline/inbox_extract.py`
- `services/src/services/app/knowledge_pipeline/inbox_triage.py`
- `services/src/services/app/knowledge_pipeline/inbox_write.py`
- `services/src/services/app/knowledge/index_sync.py`
- `services/src/services/app/knowledge/view_factory.py`
- `services/src/services/app/knowledge/wiki_compile.py`
- `services/src/services/app/knowledge/consumption.py`
- `services/src/services/app/formal_knowledge_governance.py`
- `knowledge-base/src/knowledge_base/store.py`
- `knowledge-base/src/knowledge_base/store_inbox.py`
- `knowledge-base/src/knowledge_base/store_ckr.py`
- `knowledge-base/src/knowledge_base/commands/freshrss.py`
- `knowledge-base/src/knowledge_base/commands/pipeline.py`
- `knowledge-base/src/knowledge_base/telegram_knowledge_adapter.py`
- `services/src/services/app/youtube_knowledge_intake.py`

当前口径：

- FreshRSS 知识源、Telegram 剪藏、YouTube staging 等入口长期应统一进入 `knowledge_inbox`。
- Telegram 入口以“用户主动投喂”为默认语义：纯文本、短文本、长文本、文本+URL 的正文都作为 primary material 进入知识 pipeline；URL-only 仍走 URL 抽取；图片-only 进入 `telegram_image`，在未接 OCR / Vision 前以 `unsupported_vision_extract` 进入可观察 dead letter，不生成空 document / KO。
- CKR 是事实源。
- Obsidian Wiki 和向量库是派生层。
- 向量索引用于 LLM 检索，不取代 CKR。
- registered views 的默认持久落点由 `registered_views_path` 决定：显式 `KNOWLEDGE_REGISTERED_VIEWS_PATH` / `SOLO_INFRA_REGISTERED_VIEWS_PATH` 优先，其次从 `SOLO_ARCHIVE_PATH/human/knowledge-views` 推导，最后才回退到旧 `human_notes` 推导。
- 知识消费层新增 `knowledge_context_pack_v1`、`knowledge_object_decision_card_v1`、`knowledge_learning_pack_v1`、`knowledge_governance_attention_pack_v1`、`knowledge_feedback_v1`：代码只生成结构化材料、决策卡、学习路径、治理注意力队列和 append-only 反馈 receipt；attention pack 的 promote candidates 只是推荐展示，`review_queue_summary` 才标明真实队列总量。
- `knowledge_feedback_v1` 与情报 feedback 一样以 `request_id` 作为幂等键，不把 agent 网络重试写成第二条 receipt。
- material pool dead letter 已有 L0 只读工具 `knowledge_material_pool_dead_letters`，用于逐条查看 source、失败阶段、失败原因和 retry 信息；L1 单条 retry 工具仍是后续项。
- 知识对象合并治理走标准链路：`preview_knowledge_merge_actions` -> `execute_approved_knowledge_merge_actions` -> `inspect_knowledge_merge_action_receipts`。Hermes 统一入口可见 execute 工具，但执行仍需显式确认、request_id / reviewed_by / reason 和 receipt。
- pipeline worker 已具备 interactive extract 优先、extract heartbeat、triage schema repair / fallback、index vector path health check，以及 stale processing 自动回收 / dead-letter escalation。
- 写作正文、daily / weekly 简报叙事、账号风格和研究方法不属于知识层代码，由 agent skill / LLM 消费知识材料包后完成。

工程状态：

- 知识层工程链路审计精修已收口。
- 知识层人性化、功能化消费语义已收口。
- 当前进入实战验证期；后续只按真实运行问题做定向修正。

## 5. Wiki 与索引入口

- `services/src/services/app/world_intelligence_obsidian.py`
- `services/src/services/app/knowledge/wiki_compile.py`
- `services/src/services/app/knowledge/view_factory.py`
- `services/src/services/app/knowledge/index_sync.py`

当前口径：

- 情报层可以形成周、月、年事件 Wiki。
- 知识层可以形成 `topic_wiki`、`event_dossier`、`topic_chronicle`、`period_index` 等视图。
- 知识层自动注册 view 的默认 authority 门槛是 `formal`；`compiled` 仍可显式指定，但不再作为自动 Wiki 覆盖率默认门槛。生产刷新脚本默认 `topic_limit=0` / `event_limit=0` / `refresh_limit=0`，表示全量覆盖 formal topics/events，并循环刷新直到本轮无 stale view。
- `topic_wiki` 是 read-only knowledge note，默认包含 Overview、Key Concepts、Core Claims、Evidence Chain、Counterpoints / Uncertainties、Related Topics、Source Threads 等结构化章节；确定性 fallback 也必须比空壳页厚。
- 热点层不生成 Obsidian Wiki。

## 6. Agent 驾驶舱与 Control Plane

- `solo-agent/src/solo_agent/control_plane/catalog.py`
- `solo-agent/src/solo_agent/control_plane/`
- `solo-agent/src/solo_agent/interfaces/`

当前口径：

- Agent 驾驶舱产品口径已内联到本节：它是 Solo-Infra 的主要 agent 操作面；自然语言理解由 agent / LLM 完成，Control Plane 提供稳定结构化合同。
- Hermes、Codex、Claude Code、Telegram operator、Web operator 等 profile 是 agent 驾驶舱入口。
- Agent 驾驶舱 v1 已完成工程链路与人类消费语义最小闭环，进入实战验证期：`subsystem_inventory`、`action_catalog`、`session_start_bundle` 三个 L0/read-only 工程入口已作为结构化会话入口暴露，`action_catalog` / `session_start_bundle` / `command_center_bundle` 已输出 per-capability gate summary。
- 人类用户面新增三个 L0/read-only 消费合同：`agent_cockpit_operator_brief` 汇总当前能看什么、该先看什么、哪些需要确认；`agent_cockpit_action_plan_preview` 把“帮我处理 X”转成 read / preview / confirmation-required write 计划；`agent_cockpit_permission_explain` 解释当前 profile/session 能做什么、缺什么、为什么不能做。
- `agent_cockpit_action_plan_preview` 对“帮我处理热点/情报/知识/创作”必须返回可消费路径：read steps、preview-only steps、confirmation-required write steps、receipt inspection steps 和 stop conditions；Hermes 使用单一 `solo-infra` MCP 连接，不通过第二条 MCP 连接升权。
- `session_start_bundle` 与 `command_center_bundle` 追加 `operator_brief_summary`、`human_guidance`、`suggested_prompts`、`confirmation_needed_count`、`safe_to_run_count`，用于 agent 稳定转述，不生成正文。
- 写操作必须走 preview / execute / receipt / recover 等合同。
- `next_safe_actions` 不推荐 execute / publish / upsert / record；L1/L2 写能力只能作为可发现 capability，必须带 gate reason、required inputs、approval/receipt/recovery 指引。
- Hermes MCP 口径：只保留一个 MCP server，名称为 `solo-infra`，profile / cockpit 使用 `hermes_operator`，工具前缀统一为 `mcp_solo_infra_*`。旧 `solo-infra-production-node` / `solo-infra-workflow` 与 `mcp_solo_infra_production-node_*` / `mcp_solo_infra_workflow_*` 全部废弃。
- production-node 只表示 production control-plane 所在容器，不表示只读；权限模型由 profile 决定可见工具子集，并由 gate / required_confirmation / required_inputs / receipt 控制执行边界。
- `hermes_operator` 是 unified mixed cockpit：读、preview、受控写与 Content Workspace 写入都在同一 profile 内可见；execute / record / publish / upsert 不能出现在 `next_safe_actions` 或 `recommended_next_steps`。
- TaskForge 对 Hermes 暴露 L0 read / preview 面板：`taskforge_dashboard`、`taskforge_project_review`、`taskforge_inbox`、`preview_taskforge_inbox_batch_apply`。`execute_approved_taskforge_inbox_batch_apply` 仍是 L2 explicit approval，不进入 safe / recommended actions。
- Control Plane operations 面新增四个 L0/read-only 诊断与导航入口：`control_plane_receipt_lookup_by_request_id` 按 request_id 跨 lane 查 compact receipt，`operator_today_bundle` 聚合 Hermes 日常第一屏，`profile_tool_coverage_diff` 解释当前 profile 可见 / 隐藏工具及隐藏原因，`control_plane_tool_health_matrix` 汇总工具合同、风险边界和测试建议；这些工具不写 receipt，不执行动作。
- 测试产物标记使用 L1 append-only `mark_test_artifact`，只写 `control_plane_write_audit_events` 审计 marker，要求 `request_id` / `actor` / `reason` / allowlisted target / marker 并幂等 replay；它不删除、不回滚、不改业务主表、不隐藏审计日志，也不进入 safe / recommended actions。
- 下一轮 L2 governance 只允许 preview-only 验证，不实现、不测试、不执行 L2 execute 变化。
- topic research / watchlist / publish 已在驾驶舱写入生命周期 metadata 中标为 L1 写 fact store / staging 或 L2 external publish；底层业务实现仍按现有工具执行，不生成研究报告正文。
- 风险分级以 `ARCHITECTURE.md` 为准。
- Agent 驾驶舱是可插拔 Solo-Infra 全功能主驾驶舱；当前 v1 先服务认知创作子系统，但后续任务管理、健康管理、关系管理、运维等子系统应注册进同一个 subsystem / capability / action catalog 框架，而不是复制驾驶舱或继续硬堆进 `command_center_bundle`。
- 新增子系统应注册 subsystem、capability/action、status entry、write lane 和 receipt/recovery 入口；`command_center_bundle` 只兼容聚合旧字段，不应成为新子系统的硬编码主入口。
- topic research preview 到执行的衔接使用 `preview_topic_research_execution_request` 生成 `execute_topic_research` 参数草案；该桥接工具不执行、不写 `topic_research_history`、不产生 receipt，只提示 operator confirmation required。
- 自然语言理解仍由 agent / LLM 完成；Control Plane 只提供稳定结构化消费合同，不下沉长篇叙事到 Service。
- 旧 WebUI / `world-intelligence-web.service` 已退役，不再作为 optional observation surface、active cockpit 或第二套后台。
- L1/L2 写操作默认回到 Agent 驾驶舱，通过 preview / execute / receipt / recover 合同执行。

知识治理操作经验：

- `knowledge_review_queue_list` 是知识审查队列的分页读入口，用于遍历 `under_review` / `candidate` 对象；`knowledge_frontdoor_bundle` 只保留摘要和 pagination hint，不承载全量列表。offset 超过实时筛选总量时返回 `pagination_state=offset_out_of_range`、`should_reset_offset=true` 和 `suggested_offset=0`。
- `execute_approved_knowledge_governance_decisions` 的 `request_id` 是幂等键，并带 decision fingerprint。相同 `request_id` + 相同 `decisions/reason/reviewed_by` 返回同一 receipt；相同 `request_id` + 不同 payload 返回 `request_fingerprint_mismatch`，不得写库。
- `request_id` 不应使用短序号从 `001` 开始，容易撞到历史会话。推荐使用时间戳格式，例如 `hermes-kb-promote-20260430-232732` 或 `hermes-kb-promote-20260430-232732-neuralink`。
- execute 异常、超时或返回不明时，先调用 `inspect_knowledge_governance_receipts` 检查原 `request_id`；若 receipt 已成功或对象状态已变化，禁止换新 `request_id` 重试。
- promote 成功后 `governance_status=promoted`、`authority_level=formal` 是主判据；`index_sync_status=pending` 是异步索引刷新中的正常短暂状态，几分钟后再复查是否回到 `synced`。

## 7. production-node 部署 preflight 入口

- `scripts/check_world_intelligence_systemd_preflight.sh`
- `scripts/install_world_intelligence_services.sh`
- `scripts/run_control_plane_server.sh`
- `services/src/services/app/world_intelligence_deploy.py`
- `solo-agent/config.yaml.example`

当前口径：

- 部署前 preflight 必须验证当前 branch、`origin` URL、`HEAD` commit、工作树干净度、core service set 和 control-plane 私有配置。
- 默认 production branch 是 `main`；默认 `origin` 指向 `example-owner/solo-infra.git`，HTTPS 与 SSH GitHub URL canonical 后等价，用于防止 production-node 再次指向旧 `solo-infra.git`。
- `HEAD` 对齐 `EXPECTED_COMMIT` 或本地 `origin/main`，不把远端网络访问作为硬依赖。
- `solo-agent/config.yaml` 是私有文件，不纳入 Git；缺失、不可读或缺少 `state.fact_db` / `state.machine_vectors` / `state.human_notes` 时，preflight / server runner 应清晰失败。若设置 `CONTROL_PLANE_CONFIG_PATH`，shell preflight 与 Python `load_runtime_config()` 必须读取同一文件。无密钥模板见 `solo-agent/config.yaml.example`。
- core services 为 poller / processor / governance-worker / hotlist / control-plane；旧 WebUI 不再是部署单元。

## 8. 创作应用层

当前第一版只服务单账号 `示例账号` 的长文渠道头条单篇母稿。

目标设计：

- `docs/content-workspace-v1-design.md` 是后续 Content Workspace V1 开发遵循的设计/spec；它定义“好用、够用、高质量”的头条生产闭环。后续开发采取 no-compat 迁移：先退役旧 `content_headline_topic_candidates` / `content_headline_draft_pack` 和 loose content skills，再从 V1 schema 与合同重建，不继续扩展旧 loose skill 口径。Content Workspace V1 除消费热点层、情报层、知识层外，还必须把 OpenChronicle 作为一等输入源，用于提供工作历程和真实案例。

当前 active 入口：

- `services/src/services/app/content_workspace.py`
- `solo-agent/src/solo_agent/control_plane/catalog_content_workspace.py`
- `content_headline_candidates`
- `content_headline_project_create`
- `content_headline_draft_context`
- `content_headline_draft_record`
- `skills/ai-butaidong-headline.md`
- `docs/content-workspace-v1-dry-run-2026-05-03.md`
- `docs/content-workspace-v2-design.md`

已退役入口：

- `services/src/services/app/content_creation.py`
- `solo-agent/src/solo_agent/control_plane/catalog_content_creation.py`
- `skills/ai-butaidong-headline.md`
- `skills/content-mill.md`
- `content_headline_topic_candidates_v1`
- `content_headline_draft_pack_v1`

当前口径：

- 不新增 agent；复用 Hermes 现有驾驶舱和 MCP control-plane。
- 不保留旧 `content_headline_topic_candidates` / `content_headline_draft_pack` 兼容入口。
- 不保留旧 `ai-butaidong-headline` loose skill；后续按 `content_headline_draft_context` 输入重新创建。
- 不保留旧 `content-mill` 独立内容生产线；如需访谈能力，后续并入 Content Workspace V1 项目流程。
- `external-content-assets` 作为已有创作资产来源逐步受控吸收，不整体粗暴迁入。
- 次条、三条、长文渠道 HTML 排版、小红书改版、自动发布和运营数据回写后续再接入。
- OpenChronicle 主路径是 Hermes / skill 直接调用本地 OpenChronicle MCP，并把真实案例按 `chronicle_refs` / `fresh_cases` 注入 Content Workspace；Content Workspace service 不直接依赖 MCP。没有外部 URL 时使用 `openchronicle://entry/<id>`。
- `content_headline_draft_record` 保留 append-only 草稿记录能力，但当项目 `needs_research`、draft context blocked 或 duplicate risk high 时默认返回 structured blocked；只有用户明确提供 `quality_override_reason` 时才允许风险草稿，并在 receipt / draft metadata 中标记 `risk_override` / needs review。
- V2 先按 `docs/content-workspace-v2-design.md` 设计推进，不直接铺大实现。
