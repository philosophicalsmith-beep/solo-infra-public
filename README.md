# Solo-Infra

> 这是脱敏后的 public snapshot，用于代码和架构审阅；私有部署 runbook、历史计划、真实运维观察、个人账号名和机器现场信息已移除或泛化。导出说明见 [PUBLIC_EXPORT_NOTES.md](PUBLIC_EXPORT_NOTES.md)。

Solo-Infra 是一个面向个人使用的数字基础设施项目。当前主线是“认知创作系统”：把外部信息变成可阅读、可判断、可沉淀、可复用的材料，并通过 agent 驾驶舱支撑研究、写作、简报和知识治理。

这个仓库不是一个单体应用，也不是通用 SaaS。它更像一套个人操作系统里的业务底座：确定性服务负责采集、存储、状态机、索引和审计；Hermes、Codex、Claude Code 等 agent 通过 control-plane 合同来观察、预演、执行和恢复操作。

## 当前架构

当前有效顶层设计见 [ARCHITECTURE.md](ARCHITECTURE.md)，工程索引见 [docs/implementation-map.md](docs/implementation-map.md)。

核心模型：

```text
认知创作系统
= 三层认知底座
+ 应用 skills
```

三层认知底座：

- 热点层：低成本抓取公开热榜，提供即时选题雷达。
- 情报层：把新闻流压成事件，跟踪变化、重复、增量和治理状态。
- 知识层：把长期值得保留的材料沉淀为 CKR、Wiki、向量索引和可复用视图。

应用 skills 消费这三层底座，用于研究、写作、简报、复盘、选题和审稿。写作叙事、账号风格和判断型流程主要留在 skill / agent 侧，核心代码只负责可审计、可恢复的业务状态和材料包。

## 目录结构

```text
solo-infra/
├── services/          # 确定性业务逻辑与 app services
├── solo-agent/        # Agent core、control-plane、工具暴露和 CLI
├── knowledge-base/    # 知识库存储、检索、抽取、RAG
├── skills/            # 面向 LLM / agent 的操作手册
├── profiles/          # 无密钥 profile 示例
├── docs/              # 架构、设计、runbook 和实现索引
├── scripts/           # 运维、检查和批处理脚本
├── ARCHITECTURE.md
└── pyproject.toml
```

根目录 `uv` workspace 包含：

- `services`
- `solo-agent`
- `knowledge-base`

注意：`knowledge-base` 有独立 `uv.lock`，安装和测试需要在它自己的目录下单独执行。

## 快速开始

安装根 workspace 依赖：

```bash
uv sync --dev
```

安装 knowledge-base 依赖：

```bash
cd knowledge-base
uv sync --dev
```

本仓库不会提交真实运行配置。启动 control-plane 前，需要基于模板准备私有配置：

```bash
cp solo-agent/config.yaml.example solo-agent/config.yaml
```

真实 `solo-agent/config.yaml` 不应提交。至少需要配置：

- `state.fact_db`
- `state.machine_vectors`
- `state.human_notes`

也可以通过 `CONTROL_PLANE_CONFIG_PATH` 指向其他私有配置文件。

## 常用开发命令

Lint：

```bash
uv tool run ruff check services/src solo-agent/src knowledge-base/src
```

类型检查：

```bash
uv run mypy
```

编译检查：

```bash
uv run python -m compileall -q services/src solo-agent/src knowledge-base/src
```

services + solo-agent 测试：

```bash
PYTHONPATH=services/src:solo-agent/src uv run pytest services/tests solo-agent/tests \
  --cov=services --cov=solo_agent --cov-fail-under=84 --timeout=60
```

knowledge-base 测试：

```bash
cd knowledge-base
uv run pytest tests --cov=src/knowledge_base --cov-fail-under=70 --timeout=60
```

如果改了 SQLite schema，需要同步 schema guard 并运行：

```bash
./scripts/run_sqlite_schema_guard.sh
```

## Agent 驾驶舱

Solo-Infra 的主要操作面是 agent 驾驶舱，而不是传统 WebUI。Control Plane 将底层能力包装为稳定合同，agent 可以按以下链路执行操作：

```text
observe
-> prepare / preview
-> risk gate
-> commit
-> receipt
-> recover
```

风险分级简化理解：

- L0：只读、诊断、preview、候选列表、材料包生成。
- L1：低风险、可追踪、可恢复写入，需要 request id、操作者、reason 和 receipt。
- L2：高风险治理、不可逆覆盖、对外发布、部署配置等，需要显式 approval。

Hermes 使用统一 `hermes_operator` profile 作为主驾驶舱。写操作必须通过合同执行，不应让 agent 直接自由写库。

## 配置与隐私边界

公开仓库只保留模板和无密钥示例。以下内容不应提交：

- `.env`
- 真实 `profiles/*.yaml`
- 真实 `solo-agent/config.yaml`
- 私有基础设施文档
- 本地数据库、向量库、Obsidian / NAS 数据
- API key、token、SSH key、服务密码

可参考的无密钥模板包括：

- [solo-agent/config.yaml.example](solo-agent/config.yaml.example)
- [profiles/holdings.example.yaml](profiles/holdings.example.yaml)
- [profiles/interests.example.yaml](profiles/interests.example.yaml)
- [profiles/youtube_channels.example.yaml](profiles/youtube_channels.example.yaml)
- [docs/infrastructure.example.md](docs/infrastructure.example.md)

## 当前状态

当前主干聚焦认知创作系统，旧 WebUI 已退役。热点层、情报层、知识层和 Agent 驾驶舱都已进入实战验证期，后续优先根据真实使用暴露的问题做小步修正。

未来可以继续扩展任务管理、健康管理等个人基础设施系统，但它们应注册进同一个 subsystem / capability / action catalog 框架，不应复制第二套驾驶舱。

## 许可证

当前仓库尚未声明开源许可证。默认保留全部权利；如需复用代码，请先联系仓库所有者。
