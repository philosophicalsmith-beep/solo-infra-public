"""Heart 统一门面。"""

from __future__ import annotations

from datetime import datetime, timezone

from services.heart import event_wake
from services.heart import gate as gate_module
from services.heart import gate_contract
from services.heart import heartbeat as heartbeat_module


class HeartFacade:
    """统一暴露 Heart 的单一入口。

    设计纪律：
    - 不新增业务逻辑，只做调用面收口
    - 所有输入输出都通过现有 contract helper 构建或解析
    """

    @staticmethod
    def check_health(
        db_path: str,
        *,
        cadence_config: dict | None = None,
        now: datetime | None = None,
    ) -> dict:
        return heartbeat_module.check_heartbeat(
            db_path,
            cadence_config=cadence_config,
            now=now,
        )

    @staticmethod
    def should_wake(
        wake_payload: dict | None = None,
        *,
        wake_at: str | None = None,
        wake_source: str | None = None,
        wake_profile: str | None = None,
        wake_reason: str | None = None,
        wake_priority: str | None = None,
        wake_context: dict | None = None,
    ) -> dict:
        payload = (
            dict(wake_payload)
            if isinstance(wake_payload, dict)
            else gate_contract.build_wake_payload(
                wake_at=str(wake_at or ""),
                wake_source=str(wake_source or "operator"),
                wake_profile=str(wake_profile or ""),
                wake_reason=wake_reason,
                wake_priority=wake_priority,
                wake_context=wake_context,
            )
        )
        errors = gate_contract.validate_wake_payload(payload)
        return {
            "wake_payload": payload,
            "errors": errors,
            "should_wake": not errors,
        }

    @staticmethod
    def build_event_wake(
        *,
        wake_request: dict | None = None,
        event_source: str = "",
        event_name: str = "",
        event_ref: str | None = None,
        event_context: dict | None = None,
        now: datetime | None = None,
        wake_profile: str = "event-driven",
        allowed_sources: list[str] | None = None,
    ) -> dict:
        request = dict(wake_request or {})
        resolved_now = now
        if request.get("wake_at"):
            resolved_now = _resolve_wake_at(request.get("wake_at"), fallback=now)
        event_signal = event_wake.build_event_signal(
            event_source=str(request.get("event_source", "") or event_source),
            event_name=str(request.get("event_name", "") or event_name),
            event_ref=str(request.get("event_ref", "") or event_ref or "").strip() or None,
            event_context=dict(request.get("event_context", {}) or event_context or {}),
            now=resolved_now,
        )
        return event_wake.should_wake_for_event(
            event_signal,
            wake_profile=str(request.get("wake_profile", "") or wake_profile),
            allowed_sources=list(request.get("allowed_sources", []) or allowed_sources or []),
        )

    @staticmethod
    def resolve_cadence(
        cadence_config: dict | None = None,
        *,
        max_gap_hours: int = 28,
    ) -> tuple[dict, list[str]]:
        return gate_contract.resolve_cadence_config(
            cadence_config,
            max_gap_hours=max_gap_hours,
        )

    @staticmethod
    def build_operator_trigger(
        trigger_payload: dict | None = None,
        *,
        now: datetime | None = None,
        db_path: str | None = None,
        telegram_config: dict | None = None,
        max_gap_hours: int | None = None,
        trigger_source: str = "api",
        trigger_profile: str = "health-check",
    ) -> tuple[dict, list[str]]:
        current_time = now
        if current_time is None:
            current_time = datetime.now(timezone.utc)
        return gate_contract.resolve_operator_trigger_payload(
            trigger_payload,
            now=current_time,
            db_path=db_path,
            telegram_config=telegram_config,
            max_gap_hours=max_gap_hours,
            trigger_source=trigger_source,
            trigger_profile=trigger_profile,
        )

    @staticmethod
    def get_session_report(
        *,
        heartbeat_report: dict | None = None,
        checked_at: str | None = None,
        status: str | None = None,
        alerts: list[str] | None = None,
        max_gap_hours: int | None = None,
        gap_hours: float | None = None,
        latest_success_run: dict | None = None,
        recent_daily_runs: list[dict] | None = None,
        recent_failure_count: int | None = None,
        recent_success_count: int | None = None,
        trigger_info: dict | None = None,
        notified: bool = False,
        error_summary: dict | None = None,
    ) -> dict:
        if heartbeat_report is not None:
            return gate_contract.build_notify_session_report(
                heartbeat_report=heartbeat_report,
                trigger_info=(
                    dict(trigger_info)
                    if isinstance(trigger_info, dict)
                    else gate_contract.build_trigger_info()
                ),
                notified=bool(notified),
                error_summary=(
                    dict(error_summary)
                    if isinstance(error_summary, dict)
                    else gate_contract.build_error_summary()
                ),
            )

        return gate_contract.build_health_session_report(
            checked_at=str(checked_at or ""),
            status=str(status or "unknown"),
            alerts=list(alerts or []),
            max_gap_hours=int(max_gap_hours or 0),
            gap_hours=gap_hours,
            latest_success_run=latest_success_run,
            recent_daily_runs=list(recent_daily_runs or []),
            recent_failure_count=int(recent_failure_count or 0),
            recent_success_count=int(recent_success_count or 0),
            trigger_info=trigger_info,
            notified=bool(notified),
            error_summary=error_summary,
        )

    @staticmethod
    def run_gate(
        *,
        fact_db_path: str,
        profile: str,
        max_gap_hours: int,
        health_handler,
        smoke_runner,
        runtime_config: dict | None = None,
        write_report: bool = False,
        emit=None,
        now=None,
    ) -> dict:
        return gate_module.execute_operator_gate(
            fact_db_path=fact_db_path,
            profile=profile,
            max_gap_hours=max_gap_hours,
            health_handler=health_handler,
            smoke_runner=smoke_runner,
            runtime_config=runtime_config,
            write_report=write_report,
            emit=emit,
            now=now,
        )


__all__ = ["HeartFacade"]


def _resolve_wake_at(value: object, *, fallback: datetime | None) -> datetime | None:
    text = str(value or "").strip()
    if not text:
        return fallback
    normalized = text.replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(normalized)
    except ValueError:
        return fallback
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed
