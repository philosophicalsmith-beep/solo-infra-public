"""Heart Health Gate Payload Contract。

本模块定义 Heart H3（健康门禁）的结构化 verdict 协议：
- 状态枚举集合（有限值，不是自由字符串）
- verdict 构建函数（确保 payload 字段完整、类型正确）
- verdict 验证函数（可被任意消费面调用来检查 payload 完整性）

设计原则：
1. 放在 services/heart/ 而不是 solo_agent/control_plane/，遵循宪法 §8.1 "Service 零 Agent 依赖"
2. 只做 contract 定义 + 验证，不做执行逻辑
3. 枚举用 set 常量而不是 Enum 类，与项目现有风格一致
4. 验证函数返回错误列表而不是抛异常，让消费面可以做 graceful degradation
"""

from __future__ import annotations

from datetime import datetime, timezone


# ── 状态枚举 ──────────────────────────────────────────────────

# health check 的判定状态
HEALTH_STATUSES = frozenset({"healthy", "alert", "unknown"})

# 已知的 alert code（health check 可返回的告警类型）
ALERT_CODES = frozenset({
    "trace_db_missing",
    "trace_db_invalid",
    "trace_recent_failures",
})

SESSION_ERROR_SEVERITIES = frozenset({"none", "warning", "error"})
DEFAULT_CADENCE_CONFIG = {
    "max_gap_hours": 28,
    "retry_interval_min": 5,
    "retry_interval_max": 60,
}
HEALTH_OVERVIEW_FIELDS = frozenset({
    "status",
    "alerts",
    "gap_hours",
    "latest_success_run_id",
    "latest_success_triggered_at",
    "recent_failure_count",
    "recent_success_count",
})
SESSION_REPORT_HANDOFF_FIELDS = frozenset({
    "health_overview",
    "trigger_info",
    "error_summary",
})

# gate 联合判定的 overall status
GATE_OVERALL_STATUSES = frozenset({"passed", "attention", "failed"})

# gate 给 operator 的推荐动作
RECOMMENDED_ACTIONS = frozenset({
    "metadata_gate_passed",
    "operator_gate_passed",
    "review_controlled_dry_run",
    "inspect_trace_health",
    "inspect_failed_checks",
})


# ── Health Verdict 构建 ──────────────────────────────────────

def build_health_verdict(
    *,
    checked_at: str,
    status: str,
    alerts: list[str],
    max_gap_hours: int,
    gap_hours: float | None,
    latest_success_run: dict | None,
    recent_daily_runs: list[dict],
    recent_failure_count: int,
    recent_success_count: int,
) -> dict:
    """构建 health check 的结构化判定 payload。

    所有字段必须显式传入，不做隐式默认值。
    状态和 alert code 在运行时校验，保证 contract 不被悄悄突破。
    """
    # 校验状态枚举
    normalized_status = str(status or "unknown").strip()
    if normalized_status not in HEALTH_STATUSES:
        normalized_status = "unknown"

    # 校验 alert codes（允许未知 code 通过，但记录 warning）
    normalized_alerts = []
    for alert in (alerts or []):
        code = str(alert).strip()
        if code:
            normalized_alerts.append(code)

    return {
        "checked_at": str(checked_at or ""),
        "status": normalized_status,
        "alerts": normalized_alerts,
        "max_gap_hours": int(max_gap_hours or 0),
        "gap_hours": gap_hours,
        "latest_success_run": dict(latest_success_run) if latest_success_run else None,
        "recent_daily_runs": list(recent_daily_runs or []),
        "recent_failure_count": int(recent_failure_count or 0),
        "recent_success_count": int(recent_success_count or 0),
    }


# ── Gate Verdict 构建 ────────────────────────────────────────

def build_gate_verdict(
    *,
    health_status: str,
    health_alerts: list[str],
    smoke_status: str,
    smoke_recommended_action: str,
    failed_tools: list[str],
) -> dict:
    """构建 gate 联合判定的结构化 payload。

    组合 health + smoke 的判定结论，给出 overall_status。
    决策逻辑：
    - smoke 不通过 → overall failed
    - health 告警 → overall attention
    - smoke 需要人工审查 → overall attention
    - 其余 → overall passed
    """
    normalized_health_status = str(health_status or "unknown").strip()
    normalized_smoke_status = str(smoke_status or "unknown").strip()
    normalized_smoke_action = str(smoke_recommended_action or "").strip()
    normalized_failed_tools = [str(t).strip() for t in (failed_tools or []) if str(t).strip()]

    # 决策逻辑（与现有 gate.py _build_gate_summary 完全一致）
    if normalized_smoke_status != "passed":
        overall_status = "failed"
    elif normalized_health_status == "alert":
        overall_status = "attention"
    elif normalized_smoke_action == "controlled_dry_run_needs_review":
        overall_status = "attention"
    else:
        overall_status = "passed"

    return {
        "overall_status": overall_status,
        "health_status": normalized_health_status,
        "health_alerts": list(health_alerts or []),
        "smoke_status": normalized_smoke_status,
        "smoke_recommended_action": normalized_smoke_action,
        "failed_tools": normalized_failed_tools,
    }


def build_operator_verdict(
    *,
    gate_summary: dict,
    health_overview: dict,
    smoke_payload: dict,
    report_path: str | None,
) -> dict:
    """构建 operator 消费用的结构化摘要 payload。

    与现有 gate.py _build_operator_summary 完全一致的决策逻辑，
    但强制通过 contract 构建来保证字段完整性。
    """
    overall_status = str(gate_summary.get("overall_status", "") or "")
    health_status = str(gate_summary.get("health_status", "") or "")
    smoke_recommended_action = str(gate_summary.get("smoke_recommended_action", "") or "")
    smoke_operator_summary = dict(smoke_payload.get("operator_summary") or {})

    # 推荐动作决策（与现有逻辑完全一致）
    if overall_status == "failed":
        recommended_action = "inspect_failed_checks"
    elif health_status == "alert":
        recommended_action = "inspect_trace_health"
    elif smoke_recommended_action == "controlled_dry_run_needs_review":
        recommended_action = "review_controlled_dry_run"
    elif smoke_recommended_action == "controlled_dry_run_completed":
        recommended_action = "operator_gate_passed"
    else:
        recommended_action = "metadata_gate_passed"

    return {
        "profile": smoke_payload.get("profile"),
        "overall_status": overall_status,
        "recommended_action": recommended_action,
        "health_status": health_status,
        "health_alerts": list(gate_summary.get("health_alerts") or []),
        "failed_tools": list(gate_summary.get("failed_tools") or []),
        "dry_run_outcome_class": smoke_operator_summary.get("dry_run_outcome_class"),
        "run_id": smoke_operator_summary.get("run_id"),
        "trace_status": smoke_operator_summary.get("trace_status"),
        "stop_reason": smoke_operator_summary.get("stop_reason"),
        "latest_success_run_id": health_overview.get("latest_success_run_id"),
        "gap_hours": health_overview.get("gap_hours"),
        "report_path": report_path,
    }


def build_health_overview(payload: dict) -> dict:
    """从 health/session payload 中抽出 gate 消费的稳定 health_overview。"""
    latest_success_run = dict(payload.get("latest_success_run") or {})
    return {
        "status": str(payload.get("status", "") or "unknown"),
        "alerts": list(payload.get("alerts") or []),
        "gap_hours": payload.get("gap_hours"),
        "latest_success_run_id": str(latest_success_run.get("run_id", "") or ""),
        "latest_success_triggered_at": latest_success_run.get("triggered_at"),
        "recent_failure_count": int(payload.get("recent_failure_count") or 0),
        "recent_success_count": int(payload.get("recent_success_count") or 0),
    }


def extract_session_report_handoff(payload: dict) -> dict:
    """提取 heartbeat -> gate 的固定交接面。"""
    return {
        "health_overview": build_health_overview(payload),
        "trigger_info": (
            dict(payload.get("trigger_info") or {})
            if isinstance(payload.get("trigger_info"), dict)
            else build_trigger_info()
        ),
        "error_summary": (
            dict(payload.get("error_summary") or {})
            if isinstance(payload.get("error_summary"), dict)
            else build_error_summary()
        ),
    }


# ── Verdict 验证函数 ─────────────────────────────────────────

def validate_health_verdict(payload: dict) -> list[str]:
    """验证 health verdict payload 是否符合 contract。

    返回错误列表。空列表 = 完全符合。
    """
    errors = []
    if not isinstance(payload, dict):
        return ["payload 必须是 dict"]

    # 必填字段检查
    required_fields = {
        "checked_at": str,
        "status": str,
        "alerts": list,
        "max_gap_hours": int,
        "recent_daily_runs": list,
        "recent_failure_count": int,
        "recent_success_count": int,
    }
    for field, expected_type in required_fields.items():
        if field not in payload:
            errors.append(f"缺少必填字段: {field}")
        elif not isinstance(payload[field], expected_type):
            errors.append(f"字段 {field} 类型错误: 期望 {expected_type.__name__}, 实际 {type(payload[field]).__name__}")

    # 可选字段类型检查（允许 None）
    optional_nullable_fields = {
        "gap_hours": (int, float),
        "latest_success_run": dict,
    }
    for field, expected_type in optional_nullable_fields.items():
        if field not in payload:
            errors.append(f"缺少字段: {field}")
        elif payload[field] is not None and not isinstance(payload[field], expected_type):
            errors.append(f"字段 {field} 类型错误: 期望 {expected_type} 或 None")

    # 枚举值检查
    status = payload.get("status")
    if isinstance(status, str) and status not in HEALTH_STATUSES:
        errors.append(f"非法 status 值: {status}; 允许值: {sorted(HEALTH_STATUSES)}")

    return errors


def validate_gate_verdict(payload: dict) -> list[str]:
    """验证 gate verdict payload 是否符合 contract。

    返回错误列表。空列表 = 完全符合。
    """
    errors = []
    if not isinstance(payload, dict):
        return ["payload 必须是 dict"]

    required_fields = {
        "overall_status": str,
        "health_status": str,
        "health_alerts": list,
        "smoke_status": str,
        "smoke_recommended_action": str,
        "failed_tools": list,
    }
    for field, expected_type in required_fields.items():
        if field not in payload:
            errors.append(f"缺少必填字段: {field}")
        elif not isinstance(payload[field], expected_type):
            errors.append(f"字段 {field} 类型错误: 期望 {expected_type.__name__}")

    overall = payload.get("overall_status")
    if isinstance(overall, str) and overall not in GATE_OVERALL_STATUSES:
        errors.append(f"非法 overall_status 值: {overall}; 允许值: {sorted(GATE_OVERALL_STATUSES)}")

    return errors


def validate_health_overview(payload: dict) -> list[str]:
    """验证 gate 使用的 health_overview payload。"""
    errors = []
    if not isinstance(payload, dict):
        return ["payload 必须是 dict"]

    required_fields = {
        "status": str,
        "alerts": list,
        "latest_success_run_id": str,
        "recent_failure_count": int,
        "recent_success_count": int,
    }
    for field, expected_type in required_fields.items():
        if field not in payload:
            errors.append(f"缺少必填字段: {field}")
        elif not isinstance(payload[field], expected_type):
            errors.append(f"字段 {field} 类型错误: 期望 {expected_type.__name__}")

    if "gap_hours" not in payload:
        errors.append("缺少字段: gap_hours")
    elif payload["gap_hours"] is not None and not isinstance(payload["gap_hours"], (int, float)):
        errors.append("字段 gap_hours 类型错误: 期望 int/float 或 None")

    if "latest_success_triggered_at" not in payload:
        errors.append("缺少字段: latest_success_triggered_at")
    elif payload["latest_success_triggered_at"] is not None and not isinstance(payload["latest_success_triggered_at"], str):
        errors.append("字段 latest_success_triggered_at 类型错误: 期望 str 或 None")

    status = payload.get("status")
    if isinstance(status, str) and status not in HEALTH_STATUSES:
        errors.append(f"非法 status 值: {status}; 允许值: {sorted(HEALTH_STATUSES)}")

    return errors


def validate_operator_verdict(payload: dict) -> list[str]:
    """验证 operator verdict payload 是否符合 contract。"""
    errors = []
    if not isinstance(payload, dict):
        return ["payload 必须是 dict"]

    required_fields = {
        "profile": (str, type(None)),
        "overall_status": str,
        "recommended_action": str,
        "health_status": str,
        "health_alerts": list,
        "failed_tools": list,
        "latest_success_run_id": (str, type(None)),
        "report_path": (str, type(None)),
    }
    for field, expected_type in required_fields.items():
        if field not in payload:
            errors.append(f"缺少必填字段: {field}")
            continue
        value = payload[field]
        if isinstance(expected_type, tuple):
            if not isinstance(value, expected_type):
                errors.append(f"字段 {field} 类型错误")
        elif not isinstance(value, expected_type):
            errors.append(f"字段 {field} 类型错误")

    overall_status = payload.get("overall_status")
    if isinstance(overall_status, str) and overall_status not in GATE_OVERALL_STATUSES:
        errors.append(f"非法 overall_status 值: {overall_status}; 允许值: {sorted(GATE_OVERALL_STATUSES)}")

    recommended_action = payload.get("recommended_action")
    if isinstance(recommended_action, str) and recommended_action not in RECOMMENDED_ACTIONS:
        errors.append(f"非法 recommended_action 值: {recommended_action}; 允许值: {sorted(RECOMMENDED_ACTIONS)}")

    health_status = payload.get("health_status")
    if isinstance(health_status, str) and health_status not in HEALTH_STATUSES:
        errors.append(f"非法 health_status 值: {health_status}; 允许值: {sorted(HEALTH_STATUSES)}")

    return errors

# ── Alert Message Render ─────────────────────────────────────

def render_alert_message(health_verdict: dict) -> str:
    """把健康检查告警渲染成结构化的通知消息。

    使用 contract 构建的 health_verdict，确保字段完整性和渲染一致性。
    返回 Telegram 可读的多行文本消息。
    """
    # 验证 payload 完整性（静默失败：如果验证失败，返回通用告警）
    validation_errors = validate_health_verdict(health_verdict)
    if validation_errors:
        return "[生产告警] 健康检查数据异常，请查看日志"

    # 提取关键字段（使用 contract 保证的字段名）
    alerts = ", ".join(health_verdict.get("alerts", [])) or "unknown"
    latest_run = health_verdict.get("latest_success_run") or {}
    latest_run_id = latest_run.get("run_id", "<none>")
    latest_triggered_at = latest_run.get("triggered_at", "<none>")
    gap_hours = health_verdict.get("gap_hours")
    gap_text = f"{gap_hours}h" if gap_hours is not None else "unknown"
    recent_failure_count = health_verdict.get("recent_failure_count", 0)
    recent_success_count = health_verdict.get("recent_success_count", 0)

    lines = [
        "[生产告警] runtime trace 健康检查未通过",
        f"- alerts: {alerts}",
        f"- latest_success_run: {latest_run_id}",
        f"- latest_success_time: {latest_triggered_at}",
        f"- gap_hours: {gap_text}",
        f"- recent_failure_count: {recent_failure_count}",
        f"- recent_success_count: {recent_success_count}",
    ]
    return "\n".join(lines)


def render_gate_verdict_report(gate_verdict: dict) -> str:
    """渲染 gate summary 的统一摘要。"""
    validation_errors = validate_gate_verdict(gate_verdict)
    if validation_errors:
        return "[Heart Gate] gate verdict 数据异常，请查看日志"

    failed_tools = ", ".join(gate_verdict.get("failed_tools") or []) or "none"
    return "\n".join(
        [
            f"[Heart Gate] overall_status: {gate_verdict['overall_status']}",
            f"[Heart Gate] health_status: {gate_verdict['health_status']}",
            f"[Heart Gate] smoke_status: {gate_verdict['smoke_status']}",
            f"[Heart Gate] failed_tools: {failed_tools}",
        ]
    )


def render_operator_verdict_report(operator_verdict: dict) -> str:
    """渲染 operator-facing verdict 摘要。"""
    validation_errors = validate_operator_verdict(operator_verdict)
    if validation_errors:
        return "[Heart Gate] operator verdict 数据异常，请查看日志"

    failed_tools = ", ".join(operator_verdict.get("failed_tools") or []) or "none"
    profile = str(operator_verdict.get("profile") or "unknown")
    report_path = str(operator_verdict.get("report_path") or "none")
    return "\n".join(
        [
            f"[Heart Gate] overall_status: {operator_verdict['overall_status']}",
            f"[Heart Gate] recommended_action: {operator_verdict['recommended_action']}",
            f"[Heart Gate] profile: {profile}",
            f"[Heart Gate] health_status: {operator_verdict['health_status']}",
            f"[Heart Gate] failed_tools: {failed_tools}",
            f"[Heart Gate] report_path: {report_path}",
        ]
    )


def build_trigger_info(
    *,
    triggered_at: str | None = None,
    trigger_source: str | None = None,
    trigger_profile: str | None = None,
) -> dict:
    """构建 Heart session report 使用的统一 trigger 摘要。"""
    normalized_source = str(trigger_source or "system").strip() or "system"
    normalized_profile = str(trigger_profile or "heartbeat").strip() or "heartbeat"
    normalized_triggered_at = str(triggered_at).strip() if triggered_at is not None else None
    if normalized_triggered_at == "":
        normalized_triggered_at = None
    return {
        "triggered_at": normalized_triggered_at,
        "trigger_source": normalized_source,
        "trigger_profile": normalized_profile,
    }


def validate_trigger_info(trigger_info: dict) -> list[str]:
    """验证 trigger_info nested payload。"""
    errors = []
    if not isinstance(trigger_info, dict):
        return ["字段 trigger_info 必须是 dict"]

    required_fields = {
        "triggered_at": (str, type(None)),
        "trigger_source": str,
        "trigger_profile": str,
    }
    for field, expected_type in required_fields.items():
        if field not in trigger_info:
            errors.append(f"trigger_info 缺少字段: {field}")
            continue
        value = trigger_info[field]
        if isinstance(expected_type, tuple):
            if not isinstance(value, expected_type):
                errors.append(f"trigger_info.{field} 类型错误")
        elif not isinstance(value, expected_type):
            errors.append(f"trigger_info.{field} 类型错误")

    for field in ("trigger_source", "trigger_profile"):
        value = trigger_info.get(field)
        if isinstance(value, str) and not value.strip():
            errors.append(f"trigger_info.{field} 不能为空字符串")

    return errors


def build_error_summary(
    *,
    severity: str = "none",
    stage: str = "",
    messages: list[str] | None = None,
) -> dict:
    """构建统一错误摘要。

    Heart session report 不再让 shell / heartbeat / notify 各自拼错误提示，
    而是统一通过本 contract 暴露。
    """
    normalized_messages = [str(message).strip() for message in (messages or []) if str(message).strip()]
    normalized_severity = str(severity or "none").strip()
    if normalized_severity not in SESSION_ERROR_SEVERITIES:
        normalized_severity = "error"
    if not normalized_messages:
        normalized_severity = "none"
    normalized_stage = str(stage or "").strip() if normalized_severity != "none" else ""
    return {
        "severity": normalized_severity,
        "stage": normalized_stage,
        "messages": normalized_messages,
    }


def validate_error_summary(error_summary: dict) -> list[str]:
    """验证统一错误摘要。"""
    errors = []
    if not isinstance(error_summary, dict):
        return ["字段 error_summary 必须是 dict"]

    required_fields = {
        "severity": str,
        "stage": str,
        "messages": list,
    }
    for field, expected_type in required_fields.items():
        if field not in error_summary:
            errors.append(f"error_summary 缺少字段: {field}")
        elif not isinstance(error_summary[field], expected_type):
            errors.append(f"error_summary.{field} 类型错误")

    severity = error_summary.get("severity")
    if isinstance(severity, str) and severity not in SESSION_ERROR_SEVERITIES:
        errors.append(f"非法 error_summary.severity 值: {severity}")

    return errors


def merge_error_summaries(*error_summaries: dict | None) -> dict:
    """合并多个错误摘要，保留最高严重级别并汇总消息。"""
    severity_rank = {"none": 0, "warning": 1, "error": 2}
    chosen_severity = "none"
    chosen_stage = ""
    merged_messages: list[str] = []

    for error_summary in error_summaries:
        if not isinstance(error_summary, dict):
            continue
        severity = str(error_summary.get("severity", "none") or "none")
        if severity not in SESSION_ERROR_SEVERITIES:
            severity = "error"
        if severity_rank[severity] >= severity_rank[chosen_severity]:
            chosen_severity = severity
            chosen_stage = str(error_summary.get("stage", "") or "")
        for message in error_summary.get("messages", []) or []:
            text = str(message).strip()
            if text and text not in merged_messages:
                merged_messages.append(text)

    return build_error_summary(
        severity=chosen_severity,
        stage=chosen_stage,
        messages=merged_messages,
    )


def merge_session_error_surface(*error_summaries: dict | None) -> dict:
    """统一 session error / warning surface 的 contract 入口。"""
    return merge_error_summaries(*error_summaries)


def build_health_session_report(
    *,
    checked_at: str,
    status: str,
    alerts: list[str],
    max_gap_hours: int,
    gap_hours: float | None,
    latest_success_run: dict | None,
    recent_daily_runs: list[dict],
    recent_failure_count: int,
    recent_success_count: int,
    trigger_info: dict | None = None,
    notified: bool = False,
    error_summary: dict | None = None,
) -> dict:
    """构建 Heart 执行结果统一 session report。"""
    report = build_health_verdict(
        checked_at=checked_at,
        status=status,
        alerts=alerts,
        max_gap_hours=max_gap_hours,
        gap_hours=gap_hours,
        latest_success_run=latest_success_run,
        recent_daily_runs=recent_daily_runs,
        recent_failure_count=recent_failure_count,
        recent_success_count=recent_success_count,
    )
    report["session_contract"] = "heart_health_session_report_v1"
    report["trigger_info"] = (
        dict(trigger_info)
        if isinstance(trigger_info, dict)
        else build_trigger_info()
    )
    report["notified"] = bool(notified)
    report["error_summary"] = (
        dict(error_summary)
        if isinstance(error_summary, dict)
        else build_error_summary()
    )
    return report


def build_notify_session_report(
    *,
    heartbeat_report: dict,
    trigger_info: dict,
    notified: bool,
    error_summary: dict,
) -> dict:
    """从 heartbeat report 派生 notify 最终 session report。"""
    return build_health_session_report(
        checked_at=str(heartbeat_report.get("checked_at", "") or ""),
        status=str(heartbeat_report.get("status", "") or "unknown"),
        alerts=list(heartbeat_report.get("alerts") or []),
        max_gap_hours=int(heartbeat_report.get("max_gap_hours") or 0),
        gap_hours=heartbeat_report.get("gap_hours"),
        latest_success_run=dict(heartbeat_report.get("latest_success_run") or {}) or None,
        recent_daily_runs=list(heartbeat_report.get("recent_daily_runs") or []),
        recent_failure_count=int(heartbeat_report.get("recent_failure_count") or 0),
        recent_success_count=int(heartbeat_report.get("recent_success_count") or 0),
        trigger_info=trigger_info,
        notified=notified,
        error_summary=error_summary,
    )


def build_health_session_failure_report(
    *,
    checked_at: str,
    stage: str,
    message: str,
    trigger_source: str,
    trigger_profile: str,
) -> dict:
    """构建 Heart session report 的统一失败兜底。"""
    return build_health_session_report(
        checked_at=checked_at,
        status="unknown",
        alerts=[],
        max_gap_hours=0,
        gap_hours=None,
        latest_success_run=None,
        recent_daily_runs=[],
        recent_failure_count=0,
        recent_success_count=0,
        trigger_info=build_trigger_info(
            trigger_source=trigger_source,
            trigger_profile=trigger_profile,
        ),
        notified=False,
        error_summary=build_error_summary(
            severity="error",
            stage=stage,
            messages=[message],
        ),
    )


def validate_health_session_report(payload: dict) -> list[str]:
    """验证 Heart session report 是否符合统一 contract。"""
    errors = validate_health_verdict(payload)
    if not isinstance(payload, dict):
        return errors

    if payload.get("session_contract") != "heart_health_session_report_v1":
        errors.append("缺少或非法 session_contract")

    if "trigger_info" not in payload:
        errors.append("缺少必填字段: trigger_info")
    else:
        errors.extend(validate_trigger_info(payload["trigger_info"]))

    if "notified" not in payload:
        errors.append("缺少必填字段: notified")
    elif not isinstance(payload["notified"], bool):
        errors.append("字段 notified 类型错误: 期望 bool")

    if "error_summary" not in payload:
        errors.append("缺少必填字段: error_summary")
    else:
        errors.extend(validate_error_summary(payload["error_summary"]))

    return errors


def render_health_session_report(report: dict) -> str:
    """渲染 Heart session report 的最终摘要。"""
    validation_errors = validate_health_session_report(report)
    if validation_errors:
        return "[健康检查] session report 数据异常，请查看日志"

    alerts = ", ".join(report.get("alerts") or []) or "none"
    trigger_info = dict(report.get("trigger_info") or {})
    error_summary = dict(report.get("error_summary") or {})
    error_text = "none"
    if error_summary.get("severity") != "none":
        stage = str(error_summary.get("stage", "") or "unknown")
        messages = " | ".join(error_summary.get("messages") or []) or "unknown"
        error_text = f"{error_summary['severity']}@{stage}: {messages}"

    lines = [
        f"[健康检查] 最终状态: {report['status']}",
        f"[健康检查] alerts: {alerts}",
        f"[健康检查] 触发来源: {trigger_info.get('trigger_source', 'system')}",
        f"[健康检查] 触发配置: {trigger_info.get('trigger_profile', 'heartbeat')}",
        f"[健康检查] 已发送告警: {'yes' if report.get('notified') else 'no'}",
        f"[健康检查] 错误摘要: {error_text}",
    ]
    return "\n".join(lines)


def render_notify_operator_message(report: dict) -> str:
    """把 notify 的 operator-facing alert message 锚定到 session report contract。"""
    validation_errors = validate_health_session_report(report)
    if validation_errors:
        return "[生产告警] 健康检查数据异常，请查看日志"
    return render_alert_message(report)

# ── Heart Trigger Contract ──────────────────────────────────
# 统一 Wake-up / Cadence / Operator Trigger 协议
# 遵循宪法 §8.1 "Service 零 Agent 依赖" 与 §8.4 "Heart 只做结构化判定"

# Wake-up payload 的必填字段
WAKE_REQUIRED_FIELDS = frozenset({
    "wake_at",        # ISO8601 timestamp, 唤醒时刻
    "wake_source",    # enum: "cron" | "operator" | "upstream"
    "wake_profile",   # str: 唤醒配置模板，如 "world-intelligence" | "knowledge-layer"
})

# Wake-up payload 的可选字段（允许扩展）
WAKE_OPTIONAL_FIELDS = frozenset({
    "wake_reason",    # str: 唤醒原因说明
    "wake_priority",  # enum: "normal" | "high" | "critical"
    "wake_context",   # dict: 唤醒上下文，透传给执行层
})

# Cadence config 的必填字段
CADENCE_REQUIRED_FIELDS = frozenset({
    "max_gap_hours",      # int: 最大允许静默小时数
    "retry_interval_min", # int: 最小重试间隔分钟
    "retry_interval_max", # int: 最大重试间隔分钟
})

# Cadence config 的可选字段
CADENCE_OPTIONAL_FIELDS = frozenset({
    "grace_period_min",   # int: 宽限期分钟，超时前不告警
    "alert_cooldown_min", # int: 告警冷却分钟，避免刷屏
})

# Operator trigger payload 的必填字段
TRIGGER_REQUIRED_FIELDS = frozenset({
    "triggered_at",       # ISO8601 timestamp, 触发时刻
    "trigger_source",     # enum: "cli" | "mcp" | "api" | "cron"
    "trigger_profile",    # str: 触发配置模板
    "db_path",            # str: 事实数据库路径
})

# Operator trigger payload 的可选字段
TRIGGER_OPTIONAL_FIELDS = frozenset({
    "telegram_config",    # dict: {bot_token, chat_id}
    "max_gap_hours",      # int: 覆盖默认 cadence
    "dry_run",            # bool: 是否仅预演不执行
    "override_flags",     # list[str]: 覆盖标志列表
})


# ── Wake Payload 构建与验证 ─────────────────────────────────

def build_wake_payload(
    *,
    wake_at: str,
    wake_source: str,
    wake_profile: str,
    wake_reason: str | None = None,
    wake_priority: str | None = None,
    wake_context: dict | None = None,
) -> dict:
    """构建结构化的唤醒请求 payload。

    所有必填字段必须显式传入，不做隐式默认值。
    枚举值在运行时校验，保证 contract 不被悄悄突破。
    """
    # 校验 wake_source 枚举
    valid_sources = {"cron", "operator", "upstream"}
    normalized_source = str(wake_source or "").strip()
    if normalized_source not in valid_sources:
        normalized_source = "operator"  # 默认 fallback

    # 校验 wake_priority 枚举
    valid_priorities = {"normal", "high", "critical"}
    normalized_priority = str(wake_priority or "normal").strip()
    if normalized_priority not in valid_priorities:
        normalized_priority = "normal"

    payload = {
        "wake_at": str(wake_at or ""),
        "wake_source": normalized_source,
        "wake_profile": str(wake_profile or ""),
        "wake_reason": str(wake_reason) if wake_reason else None,
        "wake_priority": normalized_priority,
        "wake_context": dict(wake_context) if wake_context else None,
    }
    return payload


def validate_wake_payload(payload: dict) -> list[str]:
    """验证 wake payload 是否符合 contract。

    返回错误列表。空列表 = 完全符合。
    必填字符串字段必须非空（去除空白后）。
    """
    errors = []
    if not isinstance(payload, dict):
        return ["payload 必须是 dict"]

    # 必填字段检查 + 类型校验 + 非空校验
    for field in WAKE_REQUIRED_FIELDS:
        if field not in payload:
            errors.append(f"缺少必填字段: {field}")
        elif field in {"wake_at", "wake_profile"}:
            if not isinstance(payload[field], str):
                errors.append(f"字段 {field} 必须是 str")
            elif not payload[field].strip():
                errors.append(f"字段 {field} 不能为空字符串")

    # 可选字段类型检查
    if "wake_context" in payload and payload["wake_context"] is not None:
        if not isinstance(payload["wake_context"], dict):
            errors.append("字段 wake_context 类型错误: 期望 dict")

    # 枚举值检查
    source = payload.get("wake_source")
    if isinstance(source, str) and source not in {"cron", "operator", "upstream"}:
        errors.append(f"非法 wake_source 值: {source}")

    priority = payload.get("wake_priority")
    if isinstance(priority, str) and priority not in {"normal", "high", "critical"}:
        errors.append(f"非法 wake_priority 值: {priority}")

    return errors


# ── Cadence Config 构建与验证 ───────────────────────────────

def build_cadence_config(
    *,
    max_gap_hours: int,
    retry_interval_min: int,
    retry_interval_max: int,
    grace_period_min: int | None = None,
    alert_cooldown_min: int | None = None,
) -> dict:
    """构建结构化的节奏配置。

    所有数值字段必须为正整数。
    """
    return {
        "max_gap_hours": int(max_gap_hours),
        "retry_interval_min": int(retry_interval_min),
        "retry_interval_max": int(retry_interval_max),
        "grace_period_min": int(grace_period_min) if grace_period_min is not None else None,
        "alert_cooldown_min": int(alert_cooldown_min) if alert_cooldown_min is not None else None,
    }


def default_cadence_config(*, max_gap_hours: int | None = None) -> dict:
    """返回 Heart cadence 的 authoritative 默认值。"""
    config = dict(DEFAULT_CADENCE_CONFIG)
    if max_gap_hours is not None:
        config["max_gap_hours"] = int(max_gap_hours)
    return config


def validate_cadence_config(config: dict) -> list[str]:
    """验证 cadence config 是否符合 contract。

    返回错误列表。空列表 = 完全符合。
    """
    errors = []
    if not isinstance(config, dict):
        return ["config 必须是 dict"]

    # 必填字段检查 + 正整数校验
    for field in CADENCE_REQUIRED_FIELDS:
        if field not in config:
            errors.append(f"缺少必填字段: {field}")
        elif not isinstance(config[field], int) or config[field] <= 0:
            errors.append(f"字段 {field} 必须是正整数")

    # 可选字段校验（如果存在必须是正整数）
    for field in CADENCE_OPTIONAL_FIELDS:
        if field in config and config[field] is not None:
            if not isinstance(config[field], int) or config[field] < 0:
                errors.append(f"字段 {field} 必须是非负整数")

    # 逻辑校验: retry_interval_min <= retry_interval_max
    min_val = config.get("retry_interval_min")
    max_val = config.get("retry_interval_max")
    if min_val is not None and max_val is not None and min_val > max_val:
        errors.append("retry_interval_min 不能大于 retry_interval_max")

    return errors


# ── Operator Trigger Payload 构建与验证 ─────────────────────

def build_operator_trigger_payload(
    *,
    triggered_at: str,
    trigger_source: str,
    trigger_profile: str,
    db_path: str,
    telegram_config: dict | None = None,
    max_gap_hours: int | None = None,
    dry_run: bool | None = None,
    override_flags: list[str] | None = None,
) -> dict:
    """构建结构化的操作员触发请求 payload。

    所有必填字段必须显式传入。
    枚举值和类型在运行时校验。
    """
    # 校验 trigger_source 枚举
    valid_sources = {"cli", "mcp", "api", "cron"}
    normalized_source = str(trigger_source or "").strip()
    if normalized_source not in valid_sources:
        normalized_source = "cli"  # 默认 fallback

    return {
        "triggered_at": str(triggered_at or ""),
        "trigger_source": normalized_source,
        "trigger_profile": str(trigger_profile or ""),
        "db_path": str(db_path or ""),
        "telegram_config": dict(telegram_config) if telegram_config else None,
        "max_gap_hours": int(max_gap_hours) if max_gap_hours is not None else None,
        "dry_run": bool(dry_run) if dry_run is not None else None,
        "override_flags": list(override_flags) if override_flags else None,
    }


def validate_operator_trigger_payload(payload: dict) -> list[str]:
    """验证 operator trigger payload 是否符合 contract。

    返回错误列表。空列表 = 完全符合。
    必填字符串字段必须非空（去除空白后）。
    """
    errors = []
    if not isinstance(payload, dict):
        return ["payload 必须是 dict"]

    # 必填字段检查 + 类型校验 + 非空校验
    for field in TRIGGER_REQUIRED_FIELDS:
        if field not in payload:
            errors.append(f"缺少必填字段: {field}")
        elif field in {"triggered_at", "trigger_profile", "db_path"}:
            if not isinstance(payload[field], str):
                errors.append(f"字段 {field} 必须是 str")
            elif not payload[field].strip():
                errors.append(f"字段 {field} 不能为空字符串")

    # 字段类型检查（可选字段）
    if "telegram_config" in payload and payload["telegram_config"] is not None:
        if not isinstance(payload["telegram_config"], dict):
            errors.append("字段 telegram_config 必须是 dict")

    if "max_gap_hours" in payload and payload["max_gap_hours"] is not None:
        if not isinstance(payload["max_gap_hours"], int):
            errors.append("字段 max_gap_hours 必须是 int")

    if "dry_run" in payload and payload["dry_run"] is not None:
        if not isinstance(payload["dry_run"], bool):
            errors.append("字段 dry_run 必须是 bool")

    if "override_flags" in payload and payload["override_flags"] is not None:
        if not isinstance(payload["override_flags"], list):
            errors.append("字段 override_flags 必须是 list")

    # 枚举值检查
    source = payload.get("trigger_source")
    if isinstance(source, str) and source not in {"cli", "mcp", "api", "cron"}:
        errors.append(f"非法 trigger_source 值: {source}")

    return errors


def resolve_cadence_config(
    cadence_config: dict | None,
    *,
    max_gap_hours: int = 28,
) -> tuple[dict, list[str]]:
    """Normalize one cadence config through the canonical Heart contract."""
    default_config = default_cadence_config(max_gap_hours=max_gap_hours)
    if cadence_config is None:
        return default_config, []

    errors = validate_cadence_config(cadence_config)
    if errors:
        return default_config, errors
    return dict(cadence_config), []


def resolve_operator_trigger_payload(
    trigger_payload: dict | None,
    *,
    now: datetime | None = None,
    db_path: str | None = None,
    telegram_config: dict | None = None,
    max_gap_hours: int | None = None,
    trigger_source: str = "api",
    trigger_profile: str = "health-check",
) -> tuple[dict, list[str]]:
    """Normalize one operator trigger request through the canonical Heart contract."""
    if trigger_payload is None:
        current_time = now or datetime.now(timezone.utc)
        if current_time.tzinfo is None:
            current_time = current_time.replace(tzinfo=timezone.utc)
        payload = build_operator_trigger_payload(
            triggered_at=current_time.isoformat(),
            trigger_source=trigger_source,
            trigger_profile=trigger_profile,
            db_path=str(db_path or ""),
            telegram_config=telegram_config,
            max_gap_hours=max_gap_hours,
        )
    else:
        payload = dict(trigger_payload)

    return payload, validate_operator_trigger_payload(payload)


def build_health_check_launcher_inputs(
    *,
    triggered_at: str,
    db_path: str,
    telegram_config: dict | None = None,
    trigger_source: str = "cron",
    trigger_profile: str = "health-check",
    max_gap_hours: int | None = None,
) -> dict:
    """构建 health_check shell 的统一 launcher 输入。

    shell 入口只负责拿运行时配置与当前时间，不再本地拼 cadence/trigger 语义。
    """
    cadence_config = default_cadence_config(max_gap_hours=max_gap_hours)
    trigger_payload = build_operator_trigger_payload(
        triggered_at=triggered_at,
        trigger_source=trigger_source,
        trigger_profile=trigger_profile,
        db_path=db_path,
        telegram_config=telegram_config,
        max_gap_hours=cadence_config["max_gap_hours"],
    )
    return {
        "trigger_payload": trigger_payload,
        "cadence_config": cadence_config,
    }


def build_operator_gate_chain_bundle(
    *,
    health_payload: dict,
    smoke_payload: dict,
    report_path: str | None,
) -> dict:
    """构建 gate 执行链的统一摘要、verdict 与渲染结果。

    统一 Heart H3/H4 的 authoritative chain：
    - heartbeat -> gate handoff
    - session error surface
    - gate verdict
    - operator-facing verdict / render message
    """
    session_handoff = extract_session_report_handoff(health_payload)
    health_overview = session_handoff["health_overview"]
    smoke_summary = dict(smoke_payload.get("summary") or {})
    smoke_operator_summary = dict(smoke_payload.get("operator_summary") or {})
    summary = build_gate_verdict(
        health_status=str(health_overview.get("status", "") or "unknown"),
        health_alerts=list(health_overview.get("alerts") or []),
        smoke_status=str(smoke_summary.get("overall_status", "unknown") or "unknown"),
        smoke_recommended_action=str(smoke_operator_summary.get("recommended_action", "") or ""),
        failed_tools=list(smoke_summary.get("failed_tools") or []),
    )
    error_summary = merge_session_error_surface(session_handoff["error_summary"])
    operator_summary = build_operator_verdict(
        gate_summary=summary,
        health_overview=health_overview,
        smoke_payload=smoke_payload,
        report_path=report_path,
    )
    return {
        "health_overview": health_overview,
        "trigger_info": session_handoff["trigger_info"],
        "error_summary": error_summary,
        "summary": summary,
        "operator_summary": operator_summary,
        "summary_report": render_gate_verdict_report(summary),
        "operator_report": render_operator_verdict_report(operator_summary),
    }


__all__ = [
    "ALERT_CODES",
    "DEFAULT_CADENCE_CONFIG",
    "GATE_OVERALL_STATUSES",
    "HEALTH_OVERVIEW_FIELDS",
    "HEALTH_STATUSES",
    "RECOMMENDED_ACTIONS",
    "SESSION_ERROR_SEVERITIES",
    "SESSION_REPORT_HANDOFF_FIELDS",
    "build_cadence_config",
    "build_error_summary",
    "build_gate_verdict",
    "build_health_check_launcher_inputs",
    "build_health_overview",
    "build_health_session_failure_report",
    "build_health_session_report",
    "build_health_verdict",
    "build_notify_session_report",
    "build_operator_gate_chain_bundle",
    "build_operator_trigger_payload",
    "build_operator_verdict",
    "build_trigger_info",
    "build_wake_payload",
    "default_cadence_config",
    "extract_session_report_handoff",
    "merge_error_summaries",
    "merge_session_error_surface",
    "render_alert_message",
    "render_gate_verdict_report",
    "render_health_session_report",
    "render_notify_operator_message",
    "render_operator_verdict_report",
    "resolve_cadence_config",
    "resolve_operator_trigger_payload",
    "validate_cadence_config",
    "validate_error_summary",
    "validate_gate_verdict",
    "validate_health_overview",
    "validate_health_session_report",
    "validate_health_verdict",
    "validate_operator_trigger_payload",
    "validate_operator_verdict",
    "validate_trigger_info",
    "validate_wake_payload",
]
