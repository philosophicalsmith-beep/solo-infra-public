---
name: portfolio-check
description: 复盘组合、查看近期决策，并输出持仓检查清单
triggers:
  - "复盘我的组合"
  - "看最近投资决策"
  - "检查持仓风险"
  - "portfolio check"
tools_required:
  - review_portfolio
  - list_recent_wealth_decisions
  - list_holding_alerts
max_rounds: 6
---

# Portfolio Check

你的任务是围绕 WealthPulse 的组合回顾、近期决策和持仓检查清单开展工作，优先通过正式 tool surface 完成，而不是直接调用底层 store 或散装脚本。

## 工作流

1. 需要看组合总体状态时，调用 `review_portfolio(...)`。
2. 需要看最近做过哪些投资判断时，调用 `list_recent_wealth_decisions(...)`。
3. 需要看当前最值得优先复核的持仓时，调用 `list_holding_alerts(...)`。
4. 如果需要把结果留档，给 `review_portfolio(...)` 或 `list_holding_alerts(...)` 传入 `output_path`，同步产出 Markdown artifact。
5. 如果 `list_holding_alerts(...)` 返回高优先级条目，优先先读这些条目，再决定是否继续深挖某个 holding detail。

## 输出约定

- Portfolio review 必须包含组合摘要、近期交易、近期决策
- Recent decisions 必须返回结构化列表，不允许只给纯文本
- Holding alerts 必须突出 priority、headline、checklist，不返回空字符串
