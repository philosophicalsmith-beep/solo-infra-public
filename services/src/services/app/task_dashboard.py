"""TaskForge dashboard artifact helpers (pure read model).

[V4.5 Preserve / Limbs]
- This file is a TaskForge operator dashboard read model.
- It remains a stable App Service/Limbs boundary and must stay read-only.

Returns a structured dict only.
- To write a human-readable artifact: call ``services.app.task_artifacts.write_dashboard_artifact``
- To record a run: call ``services.app.task_artifacts.record_dashboard_run``
"""

from __future__ import annotations

from datetime import datetime

from services.app.task_autopilot_history import execute as review_autopilot_history
from services.app.task_control_actions import execute as review_task_control_actions
from services.app.task_control_history import execute as review_task_control_history
from services.app.task_control_remediation import execute as review_task_control_remediation
from services.app.task_inbox import execute as review_inbox
from services.app.task_inbox_batch import execute as run_inbox_batch
from services.app.task_governance import build_governance_snapshot
from services.app.task_project_feedback import execute as review_project_feedback
from services.app.task_reminders import execute as review_task_reminders
from services.app.task_scheduler import execute as build_today_plan


def execute(
    db_path: str,
    *,
    limit: int = 5,
    since_days: int = 7,
    now: datetime | None = None,
) -> dict:
    """Build one read-friendly TaskForge control dashboard (read-only)."""
    current = (now or datetime.now().astimezone()).replace(microsecond=0)
    inbox = review_inbox(db_path, limit=limit)
    reminders = review_task_reminders(db_path, limit=limit, write_artifact=False, now=current)
    today_plan = build_today_plan(db_path, limit=limit, write_artifact=False, now=current)
    governance = build_governance_snapshot(db_path, since_days=since_days, project_limit=max(limit, 5))
    autopilot_history = review_autopilot_history(db_path, scope="all", limit=max(limit * 2, 10))
    control_history = review_task_control_history(db_path, scope="all", limit=max(limit * 2, 10))
    control_actions = review_task_control_actions(db_path, limit=limit, since_days=since_days, now=current)
    control_remediation = review_task_control_remediation(db_path, limit=limit, since_days=since_days, now=current)
    project_feedback = review_project_feedback(db_path, since_days=since_days, limit=limit, apply_updates=False, now=current)
    inbox_batch_preview = run_inbox_batch(db_path, limit=limit, accept_threshold=85, apply_changes=False, now=current)
    drift_alerts = build_dashboard_drift_alerts(
        generated_at=current.isoformat(),
        governance=governance,
        today_plan=today_plan,
        autopilot_history=autopilot_history,
        inbox_batch_preview=inbox_batch_preview,
        reference_now=current,
    )
    result = {
        "generated_at": current.isoformat(),
        "inbox": inbox,
        "reminders": reminders,
        "today_plan": today_plan,
        "governance": governance,
        "autopilot_history": autopilot_history,
        "control_history": control_history,
        "control_actions": control_actions,
        "control_remediation": control_remediation,
        "project_feedback": project_feedback,
        "inbox_batch_preview": inbox_batch_preview,
        "drift_alerts": drift_alerts,
    }
    return result


def render_task_dashboard(
    *,
    generated_at: str,
    inbox: dict,
    reminders: dict,
    today_plan: dict,
    governance: dict,
    autopilot_history: dict,
    control_history: dict,
    control_actions: dict,
    control_remediation: dict,
    project_feedback: dict,
    inbox_batch_preview: dict,
    drift_alerts: list[dict],
    artifact_index: dict,
) -> str:
    """Render one TaskForge dashboard snapshot."""
    lines = [
        "# TaskForge Dashboard",
        "",
        f"- 生成时间：{generated_at}",
        (
            f"- Inbox new {inbox['summary']['new_count']}"
            f" | Reminder {len(reminders['reminders'])}"
            f" | Escalation {len(reminders['escalations'])}"
        ),
        (
            f"- Queue {len(today_plan['execution_queue'])}"
            f" | Blocked {len(today_plan.get('blocked_tasks', []))}"
            f" | Governance {governance['governance_score']}"
        ),
        (
            f"- Autopilot runs {autopilot_history['summary']['run_count']}"
            f" | 最近 Daily {autopilot_history['summary'].get('latest_daily_run_at', '') or '无'}"
            f" | 最近 Weekly {autopilot_history['summary'].get('latest_weekly_run_at', '') or '无'}"
        ),
        (
            f"- Inbox Batch preview accept {inbox_batch_preview['summary']['candidate_accept_count']}"
            f" | reject {inbox_batch_preview['summary']['candidate_reject_count']}"
            f" | hold {inbox_batch_preview['summary']['candidate_hold_count']}"
        ),
        (
            f"- Control runs {control_history['summary']['run_count']}"
            f" | dashboard {control_history['summary']['dashboard_run_count']}"
            f" | feedback apply {control_history['summary']['project_feedback_apply_count']}"
        ),
        (
            f"- Control trend {control_history['summary'].get('trend_status', 'unknown')}"
            f" | score {control_history['summary'].get('trend_score', 0)}"
        ),
        (
            f"- Control actions {control_actions['summary']['total_count']}"
            f" | P0 {control_actions['summary']['p0_count']}"
            f" | P1 {control_actions['summary']['p1_count']}"
        ),
        (
            f"- Remediation hooks {control_remediation['summary']['total_count']}"
            f" | high {control_remediation['summary']['high_count']}"
            f" | medium {control_remediation['summary']['medium_count']}"
        ),
    ]
    if drift_alerts:
        lines.extend(["", "## Drift Alerts", ""])
        for item in drift_alerts[:5]:
            lines.append(f"- [{item['severity']}] {item['code']} | {item['message']}")
    latest_artifacts = dict(artifact_index.get("latest", {}) or {})
    if latest_artifacts:
        lines.extend(["", "## Latest Artifacts", ""])
        for artifact_type, path in sorted(latest_artifacts.items()):
            lines.append(f"- {artifact_type}: {path}")
    if today_plan.get("execution_queue"):
        lines.extend(["", "## Execution Queue", ""])
        for item in today_plan["execution_queue"][:5]:
            lines.append(f"- #{item['slot']} [{item['priority']}] {item['title']} | score={item['queue_score']} | lane={item['lane']}")
    if governance.get("project_controls"):
        lines.extend(["", "## Risk Projects", ""])
        for item in governance["project_controls"][:5]:
            project = item["project"]
            control = item["control"]
            lines.append(f"- [{project['priority']}] {project['name']} | health={control['health']} | next_action={control['next_action']}")
    if control_history.get("summary", {}).get("dashboard_delta", {}).get("status") == "ok":
        delta = control_history["summary"]["dashboard_delta"]["changes"]
        lines.extend(["", "## Dashboard Delta", ""])
        lines.append(
            f"- governance {delta.get('governance_score', 0)} | queue {delta.get('queue_count', 0)} | alerts {delta.get('alert_count', 0)} | feedback {delta.get('feedback_count', 0)}"
        )
    if control_actions.get("actions"):
        lines.extend(["", "## Action Board", ""])
        for item in control_actions["actions"][:5]:
            lines.append(f"- [{item['priority']}] {item['title']} | cmd: {item['command']}")
    if control_remediation.get("hooks"):
        lines.extend(["", "## Remediation Hooks", ""])
        for item in control_remediation["hooks"][:5]:
            lines.append(f"- [{item['severity']}] {item['title']} | cmd: {item['command']}")
    if project_feedback.get("items"):
        lines.extend(["", "## Feedback Candidates", ""])
        for item in project_feedback["items"][:5]:
            project = item["project"]
            lines.append(f"- {project['name']} | candidate={item['candidate_next_action']} | applied={item['applied']}")
    return "\n".join(lines).strip()


def build_dashboard_drift_alerts(
    *,
    generated_at: str,
    governance: dict,
    today_plan: dict,
    autopilot_history: dict,
    inbox_batch_preview: dict,
    reference_now: datetime | None = None,
) -> list[dict]:
    """Build lightweight drift alerts for the dashboard."""
    alerts: list[dict] = []
    current = reference_now or datetime.fromisoformat(generated_at)
    latest_daily = str(autopilot_history["summary"].get("latest_daily_run_at", "") or "")
    latest_weekly = str(autopilot_history["summary"].get("latest_weekly_run_at", "") or "")
    if latest_daily and (current - datetime.fromisoformat(latest_daily)).days >= 2:
        alerts.append({"severity": "medium", "code": "daily_autopilot_stale", "message": "最近 48 小时没有 daily autopilot 运行。"})
    if latest_weekly and (current - datetime.fromisoformat(latest_weekly)).days >= 8:
        alerts.append({"severity": "medium", "code": "weekly_autopilot_stale", "message": "最近 8 天没有 weekly autopilot 运行。"})
    if int(governance.get("governance_score", 0) or 0) < 70:
        alerts.append({"severity": "high", "code": "governance_score_low", "message": f"governance score 下降到 {governance.get('governance_score', 0)}。"})
    if int(today_plan.get("overload", {}).get("queue_overflow", 0) or 0) > 0:
        alerts.append({"severity": "high", "code": "queue_overflow", "message": "Today Plan 已经超载，需要先收口而不是继续加任务。"})
    daily_delta = autopilot_history["summary"].get("daily_delta", {})
    if daily_delta.get("status") == "ok" and int(daily_delta.get("changes", {}).get("queue_count", 0) or 0) >= 2:
        alerts.append({"severity": "medium", "code": "daily_queue_expanding", "message": "最近一次 daily queue 明显变长，说明执行面正在扩散。"})
    weekly_delta = autopilot_history["summary"].get("weekly_delta", {})
    if weekly_delta.get("status") == "ok" and int(weekly_delta.get("changes", {}).get("governance_score", 0) or 0) <= -10:
        alerts.append({"severity": "high", "code": "weekly_governance_drop", "message": "最近一周 governance score 明显下滑。"})
    if int(inbox_batch_preview.get("summary", {}).get("candidate_accept_count", 0) or 0) >= 3:
        alerts.append({"severity": "medium", "code": "batch_triage_backlog", "message": "Inbox 中已有多条可直接批量接收的候选，说明 triage 正在积压。"})
    return alerts


def render_task_dashboard_html(
    *,
    generated_at: str,
    inbox: dict,
    reminders: dict,
    today_plan: dict,
    governance: dict,
    drift_alerts: list[dict],
) -> str:
    """生成自包含的静态 HTML 仪表盘（inline CSS，无外部依赖）。"""
    # 统计数字
    summary = reminders.get("summary", {})
    open_count = summary.get("open_count", 0)
    overdue_count = summary.get("overdue_count", 0)
    due_today = summary.get("due_today_count", 0)
    high_priority = summary.get("high_priority_open_count", 0)
    inbox_new = inbox.get("summary", {}).get("new_count", 0)
    gov_score = governance.get("scorecard", {}).get("overall", 0)
    workload = today_plan.get("workload", {})
    queue = today_plan.get("execution_queue", [])

    # 漂移告警 HTML
    alert_rows = ""
    for alert in drift_alerts:
        color = "#ff6b6b" if alert["severity"] == "high" else "#ffd93d"
        alert_rows += f'<div style="padding:8px 12px;margin:4px 0;background:{color}20;border-left:3px solid {color};border-radius:4px;font-size:14px">[{alert["severity"].upper()}] {_html_escape(alert["message"])}</div>\n'

    # 执行队列 HTML
    queue_rows = ""
    for item in queue[:8]:
        est = item.get("estimated_minutes", 0) or 0
        est_label = f"{est}m" if est else "-"
        queue_rows += f'<tr><td>{item.get("slot","")}</td><td><span style="font-weight:600">{_html_escape(item.get("title",""))}</span></td><td>{item.get("priority","")}</td><td>{item.get("lane","")}</td><td>{est_label}</td><td>{item.get("queue_score","")}</td></tr>\n'

    # 提醒列表 HTML
    reminder_rows = ""
    for item in reminders.get("reminders", [])[:6]:
        sev_color = "#ff6b6b" if item["severity"] == "high" else "#ffd93d"
        reminder_rows += f'<div style="padding:6px 10px;margin:3px 0;border-left:3px solid {sev_color};font-size:13px">[{item["priority"]}] {_html_escape(item["title"])} — {_html_escape(item["reason"])}</div>\n'

    # 工时进度条
    budget_min = workload.get("budget_minutes", 480)
    total_est = workload.get("total_estimated_minutes", 0)
    pct = min(round(total_est / max(budget_min, 1) * 100), 100)
    bar_color = "#ff6b6b" if workload.get("over_budget") else "#51cf66"

    html = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>TaskForge Dashboard</title>
<style>
*{{margin:0;padding:0;box-sizing:border-box}}
body{{font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;background:#1a1b26;color:#c0caf5;padding:20px;max-width:960px;margin:0 auto}}
h1{{font-size:20px;font-weight:700;margin-bottom:4px;color:#7aa2f7}}
.meta{{font-size:12px;color:#565f89;margin-bottom:20px}}
.cards{{display:grid;grid-template-columns:repeat(auto-fit,minmax(140px,1fr));gap:12px;margin-bottom:24px}}
.card{{background:#24283b;border-radius:8px;padding:16px;text-align:center}}
.card .num{{font-size:28px;font-weight:700;line-height:1.2}}
.card .label{{font-size:12px;color:#565f89;margin-top:4px}}
.num.red{{color:#ff6b6b}}.num.yellow{{color:#ffd93d}}.num.green{{color:#51cf66}}.num.blue{{color:#7aa2f7}}
section{{background:#24283b;border-radius:8px;padding:16px;margin-bottom:16px}}
section h2{{font-size:15px;font-weight:600;color:#bb9af7;margin-bottom:10px}}
table{{width:100%;border-collapse:collapse;font-size:13px}}
th{{text-align:left;color:#565f89;font-weight:500;padding:6px 8px;border-bottom:1px solid #3b4261}}
td{{padding:6px 8px;border-bottom:1px solid #292e42}}
.bar-bg{{background:#292e42;border-radius:4px;height:16px;margin-top:8px}}
.bar-fill{{height:16px;border-radius:4px;font-size:11px;color:#1a1b26;text-align:center;line-height:16px;font-weight:600}}
</style>
</head>
<body>
<h1>TaskForge Dashboard</h1>
<div class="meta">生成时间：{_html_escape(generated_at)}</div>

<div class="cards">
<div class="card"><div class="num blue">{open_count}</div><div class="label">打开任务</div></div>
<div class="card"><div class="num red">{overdue_count}</div><div class="label">逾期</div></div>
<div class="card"><div class="num yellow">{due_today}</div><div class="label">今日到期</div></div>
<div class="card"><div class="num red">{high_priority}</div><div class="label">高优先级</div></div>
<div class="card"><div class="num blue">{inbox_new}</div><div class="label">Inbox 待处理</div></div>
<div class="card"><div class="num green">{gov_score}</div><div class="label">治理评分</div></div>
</div>

<section>
<h2>工时预算</h2>
<div style="font-size:13px">今日预估 {total_est} 分钟 / 预算 {budget_min} 分钟</div>
<div class="bar-bg"><div class="bar-fill" style="width:{pct}%;background:{bar_color}">{pct}%</div></div>
</section>

<section>
<h2>执行队列</h2>
<table>
<thead><tr><th>#</th><th>任务</th><th>优先级</th><th>Lane</th><th>预估</th><th>Score</th></tr></thead>
<tbody>{queue_rows}</tbody>
</table>
</section>

<section>
<h2>提醒 &amp; 升级</h2>
{reminder_rows if reminder_rows else '<div style="font-size:13px;color:#565f89">当前没有需要提醒的任务。</div>'}
</section>

{"<section><h2>漂移告警</h2>" + alert_rows + "</section>" if alert_rows else ""}

</body>
</html>"""
    return html


def _html_escape(text: str) -> str:
    """最小 HTML 转义。"""
    return (
        str(text or "")
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )
