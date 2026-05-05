"""告警通知模块：负责健康状态异常时向操作员发送通知。

本模块使用 services.heart.gate_contract 提供的统一 Heart contract：
- 接收 check_heartbeat 返回的 heartbeat session report
- 使用 contract.build_notify_session_report 构建 notify 最终结果
- 使用 contract.render_notify_operator_message 渲染 operator-facing 告警消息
"""

from __future__ import annotations

from datetime import datetime

from services.telegram.sender import send_message
from services.heart.heartbeat import check_heartbeat


def notify_operator_if_alert(
    trigger_payload: dict | None = None,
    *,
    db_path: str | None = None,
    telegram_config: dict | None = None,
    max_gap_hours: int | None = None,
    cadence_config: dict | None = None,
    now: datetime | None = None,
) -> dict:
    """执行心跳检查，并在发现告警时发送 Telegram 通知给操作员。

    使用统一的 Heart trigger contract:
    - trigger_payload: 由 build_operator_trigger_payload 构建的结构化触发请求（推荐）
    - 或向后兼容: 直接传入 db_path/telegram_config/max_gap_hours（不推荐，未来将废弃）
    
    返回结果包含:
    - status: healthy/alert/unknown
    - notified: 是否已发送告警
    - trigger_info: 触发请求的摘要信息
    """
    # 所有 operator trigger 入口都先走统一解析器，再进入 heartbeat / notify。 
    from services.heart.gate_contract import (
        build_error_summary,
        build_notify_session_report,
        build_trigger_info,
        merge_error_summaries,
        render_notify_operator_message,
        resolve_operator_trigger_payload,
    )
    
    resolved_trigger_payload, errors = resolve_operator_trigger_payload(
        trigger_payload,
        now=now,
        db_path=db_path,
        telegram_config=telegram_config,
        max_gap_hours=max_gap_hours,
        trigger_source="api",
        trigger_profile="health-check",
    )
    error_summary = build_error_summary()
    if errors:
        error_summary = merge_error_summaries(
            error_summary,
            build_error_summary(
                severity="warning",
                stage="notify",
                messages=[f"trigger payload 验证警告: {error}" for error in errors[:2]],
            ),
        )

    db_path = resolved_trigger_payload.get("db_path") or db_path
    telegram_config = resolved_trigger_payload.get("telegram_config") or telegram_config
    trigger_info = build_trigger_info(
        triggered_at=resolved_trigger_payload.get("triggered_at"),
        trigger_source=resolved_trigger_payload.get("trigger_source"),
        trigger_profile=resolved_trigger_payload.get("trigger_profile"),
    )
    
    # 执行心跳检查（使用 cadence contract 如果提供）
    result = check_heartbeat(
        db_path or "",
        cadence_config=cadence_config,
        now=now,
    )
    error_summary = merge_error_summaries(error_summary, result.get("error_summary"))
    session_report = build_notify_session_report(
        heartbeat_report=result,
        trigger_info=trigger_info,
        notified=False,
        error_summary=error_summary,
    )

    if result["status"] != "alert":
        return session_report

    message = render_notify_operator_message(session_report)

    # 使用 contract 保证的字段访问
    bot_token = str((telegram_config or {}).get("bot_token", "") or "")
    chat_id = str((telegram_config or {}).get("chat_id", "") or "")
    if bot_token and chat_id:
        send_message(bot_token, chat_id, message)
        return build_notify_session_report(
            heartbeat_report=result,
            trigger_info=trigger_info,
            notified=True,
            error_summary=error_summary,
        )

    return build_notify_session_report(
        heartbeat_report=result,
        trigger_info=trigger_info,
        notified=False,
        error_summary=merge_error_summaries(
            error_summary,
            build_error_summary(
                severity="warning",
                stage="notify",
                messages=["Telegram 配置不完整，跳过发送"],
            ),
        ),
    )


__all__ = ["notify_operator_if_alert"]
