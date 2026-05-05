"""Telegram approval inbox cockpit for the control plane."""

from __future__ import annotations

import argparse
from datetime import datetime
import hashlib
import json
from pathlib import Path

from solo_agent.control_plane.catalog import build_about_payload
from solo_agent.control_plane.read_models import (
    control_plane_batch_governance_data,
    control_plane_guided_workflow_data,
    control_plane_operator_actions_data,
    control_plane_operator_gate_data,
    inspect_parent_approval_ledger_data,
)
from solo_agent.control_plane.session_scope import (
    add_session_scope_arguments,
    build_operator_trigger_bundle,
    default_artifact_root,
    resolve_fact_db_path,
    resolve_session_scope_args,
)
from solo_agent.core.config import load_runtime_config
from services.telegram.sender import send_message


TELEGRAM_COCKPIT_NAME = "telegram_operator"
TELEGRAM_CAPABILITY_PROFILE = "approval_inbox"
TELEGRAM_PRINCIPAL_ID = "telegram-bot"
TELEGRAM_DEDUPE_WINDOW_MINUTES = 30
TELEGRAM_LEASE_WARNING_MINUTES = 30
TELEGRAM_QUIET_HOURS = ""
TELEGRAM_QUIET_BYPASS_SEVERITIES = (
    "lease_expiring",
    "recovery_required",
)
TELEGRAM_INBOX_SNAPSHOT_CONTRACT_NAME = "control_plane_telegram_inbox_snapshot_v1"
TELEGRAM_DELIVERY_RECEIPT_CONTRACT_NAME = "control_plane_telegram_delivery_receipt_v1"


def build_telegram_approval_inbox(
    *,
    runtime_config: dict | None = None,
    principal_id: str = TELEGRAM_PRINCIPAL_ID,
    capability_profile: str = TELEGRAM_CAPABILITY_PROFILE,
    cockpit_name: str = TELEGRAM_COCKPIT_NAME,
    session_id: str = "",
    limit: int = 5,
    lane: str = "",
    include_gate: bool = True,
    max_gap_hours: int = 28,
    about_builder=None,
    governance_handler=None,
    actions_handler=None,
    workflow_handler=None,
    ledger_handler=None,
    gate_handler=None,
    dedupe_window_minutes: int = TELEGRAM_DEDUPE_WINDOW_MINUTES,
    lease_warning_minutes: int = TELEGRAM_LEASE_WARNING_MINUTES,
    quiet_hours: str = TELEGRAM_QUIET_HOURS,
    quiet_bypass_severities: tuple[str, ...] | list[str] = TELEGRAM_QUIET_BYPASS_SEVERITIES,
    now_fn=None,
    trigger_source: str = "cli",
    write_artifact: bool = True,
) -> dict:
    """Build one Telegram-friendly approval inbox snapshot."""
    config = runtime_config or load_runtime_config()
    fact_db_path = resolve_fact_db_path(config)
    if not fact_db_path:
        raise RuntimeError("state.fact_db 未配置，无法构造 Telegram approval inbox")
    artifact_root = default_artifact_root(fact_db_path)
    scope = {
        "principal_id": str(principal_id or "").strip() or TELEGRAM_PRINCIPAL_ID,
        "capability_profile": str(capability_profile or "").strip() or TELEGRAM_CAPABILITY_PROFILE,
        "cockpit_name": str(cockpit_name or "").strip() or TELEGRAM_COCKPIT_NAME,
        "session_id": str(session_id or "").strip() or f"{TELEGRAM_COCKPIT_NAME}:{str(principal_id or '').strip() or TELEGRAM_PRINCIPAL_ID}",
    }
    normalized_limit = max(int(limit or 5), 1)
    normalized_lane = str(lane or "").strip()

    resolved_about_builder = about_builder or build_about_payload
    about_payload = resolved_about_builder(
        fact_db_path=fact_db_path,
        artifact_root=artifact_root,
        **scope,
    )
    actions_payload = control_plane_operator_actions_data(
        runtime_config=config,
        limit=normalized_limit,
        actions_handler=actions_handler,
    )
    batch_governance_payload = control_plane_batch_governance_data(
        runtime_config=config,
        limit=normalized_limit,
        lease_warning_minutes=max(int(lease_warning_minutes or TELEGRAM_LEASE_WARNING_MINUTES), 1),
        governance_handler=governance_handler,
    )
    workflow_payload = control_plane_guided_workflow_data(
        runtime_config=config,
        limit=normalized_limit,
        workflow_handler=workflow_handler,
    )
    ledger_lane = normalized_lane or _select_focus_lane(
        actions_payload=actions_payload,
        batch_governance_payload=batch_governance_payload,
    )
    ledger_payload = inspect_parent_approval_ledger_data(
        runtime_config=config,
        lane=ledger_lane,
        limit=normalized_limit,
        ledger_handler=ledger_handler,
    )
    gate_payload = None
    if include_gate:
        gate_payload = control_plane_operator_gate_data(
            runtime_config=config,
            profile="metadata-only",
            max_gap_hours=max(int(max_gap_hours or 28), 1),
            **scope,
            gate_handler=gate_handler,
        )
    operator_trigger = build_operator_trigger_bundle(
        fact_db_path=fact_db_path,
        trigger_source=trigger_source,
        trigger_profile="control-plane-telegram-inbox",
        max_gap_hours=max(int(max_gap_hours or 28), 1) if include_gate else None,
        override_flags=[
            f"limit={normalized_limit}",
            f"lane={ledger_lane}",
            f"include_gate={bool(include_gate)}",
            f"quiet_hours={str(quiet_hours or '').strip()}",
        ],
        **scope,
    )

    message_text = render_telegram_approval_inbox_message(
        about_payload=about_payload,
        batch_governance_payload=batch_governance_payload,
        actions_payload=actions_payload,
        workflow_payload=workflow_payload,
        ledger_payload=ledger_payload,
        gate_payload=gate_payload,
    )
    delivery_plan = _build_telegram_delivery_plan(
        artifact_root=artifact_root,
        session_scope=scope,
        operator_trigger=operator_trigger,
        message_text=message_text,
        actions_payload=actions_payload,
        batch_governance_payload=batch_governance_payload,
        dedupe_window_minutes=max(int(dedupe_window_minutes or TELEGRAM_DEDUPE_WINDOW_MINUTES), 1),
        quiet_hours=str(quiet_hours or _resolve_telegram_inbox_policy(config).get("quiet_hours", "") or "").strip(),
        quiet_bypass_severities=_normalize_severity_list(
            quiet_bypass_severities or _resolve_telegram_inbox_policy(config).get("quiet_bypass_severities", [])
        ),
        now_fn=now_fn,
    )
    result = {
        "status": "ok",
        "contract_name": TELEGRAM_INBOX_SNAPSHOT_CONTRACT_NAME,
        "generated_at": datetime.now().astimezone().isoformat(),
        "cockpit_name": TELEGRAM_COCKPIT_NAME,
        "session_scope": scope,
        "operator_trigger": operator_trigger,
        "about": about_payload,
        "batch_governance": batch_governance_payload,
        "actions": actions_payload,
        "workflow": workflow_payload,
        "approval_ledger": ledger_payload,
        "gate": gate_payload,
        "message_text": message_text,
        "delivery_plan": delivery_plan,
        "delivery": {
            "status": "preview",
            "channel": "telegram",
            "should_send": bool(delivery_plan.get("should_send", True)),
            "reason": str(delivery_plan.get("skip_reason", "") or ""),
        },
    }
    if write_artifact:
        result["artifact_paths"] = _write_telegram_inbox_artifact(artifact_root=artifact_root, payload=result)
    return result


def send_telegram_approval_inbox(
    *,
    runtime_config: dict | None = None,
    principal_id: str = TELEGRAM_PRINCIPAL_ID,
    capability_profile: str = TELEGRAM_CAPABILITY_PROFILE,
    cockpit_name: str = TELEGRAM_COCKPIT_NAME,
    session_id: str = "",
    limit: int = 5,
    lane: str = "",
    include_gate: bool = True,
    max_gap_hours: int = 28,
    about_builder=None,
    governance_handler=None,
    actions_handler=None,
    workflow_handler=None,
    ledger_handler=None,
    gate_handler=None,
    dedupe_window_minutes: int = TELEGRAM_DEDUPE_WINDOW_MINUTES,
    lease_warning_minutes: int = TELEGRAM_LEASE_WARNING_MINUTES,
    allow_repeat: bool = False,
    quiet_hours: str = TELEGRAM_QUIET_HOURS,
    quiet_bypass_severities: tuple[str, ...] | list[str] = TELEGRAM_QUIET_BYPASS_SEVERITIES,
    now_fn=None,
    trigger_source: str = "cli",
    write_artifact: bool = True,
) -> dict:
    """Build and send one Telegram approval inbox snapshot."""
    config = runtime_config or load_runtime_config()
    payload = build_telegram_approval_inbox(
        runtime_config=config,
        principal_id=principal_id,
        capability_profile=capability_profile,
        cockpit_name=cockpit_name,
        session_id=session_id,
        limit=limit,
        lane=lane,
        include_gate=include_gate,
        max_gap_hours=max_gap_hours,
        about_builder=about_builder,
        governance_handler=governance_handler,
        actions_handler=actions_handler,
        workflow_handler=workflow_handler,
        ledger_handler=ledger_handler,
        gate_handler=gate_handler,
        dedupe_window_minutes=dedupe_window_minutes,
        lease_warning_minutes=lease_warning_minutes,
        quiet_hours=quiet_hours,
        quiet_bypass_severities=quiet_bypass_severities,
        now_fn=now_fn,
        trigger_source=trigger_source,
        write_artifact=False,
    )
    artifact_root = default_artifact_root(resolve_fact_db_path(config))
    delivery_plan = dict(payload.get("delivery_plan", {}) or {})
    if not allow_repeat and not bool(delivery_plan.get("should_send", True)):
        payload["delivery"] = {
            "status": "skipped",
            "channel": "telegram",
            "reason": str(delivery_plan.get("skip_reason", "") or "duplicate_within_dedupe_window"),
            "chat_id": str(dict((config or {}).get("telegram", {}) or {}).get("chat_id", "") or ""),
        }
        if write_artifact:
            payload["artifact_paths"] = _write_telegram_inbox_artifact(artifact_root=artifact_root, payload=payload)
        return payload
    telegram_config = dict((config or {}).get("telegram", {}) or {})
    send_message(
        str(telegram_config.get("bot_token", "") or ""),
        str(telegram_config.get("chat_id", "") or ""),
        payload["message_text"],
    )
    _record_telegram_delivery_receipt(
        artifact_root=artifact_root,
        delivery_plan=delivery_plan,
        chat_id=str(telegram_config.get("chat_id", "") or ""),
    )
    payload["delivery"] = {
        "status": "sent",
        "channel": "telegram",
        "chat_id": str(telegram_config.get("chat_id", "") or ""),
        "dedupe_window_minutes": max(int(dedupe_window_minutes or TELEGRAM_DEDUPE_WINDOW_MINUTES), 1),
    }
    if write_artifact:
        payload["artifact_paths"] = _write_telegram_inbox_artifact(artifact_root=artifact_root, payload=payload)
    return payload


def render_telegram_approval_inbox_message(
    *,
    about_payload: dict,
    batch_governance_payload: dict,
    actions_payload: dict,
    workflow_payload: dict,
    ledger_payload: dict,
    gate_payload: dict | None,
) -> str:
    """Render one concise Telegram inbox message."""
    session = dict((about_payload.get("active_session") or {}).get("session", {}) or {})
    principal = dict((about_payload.get("active_session") or {}).get("principal", {}) or {})
    governance_summary = dict(batch_governance_payload.get("summary", {}) or {})
    focus_lane = dict(batch_governance_payload.get("recommended_focus_lane", {}) or {})
    summary = dict(actions_payload.get("summary", {}) or {})
    next_step = dict(workflow_payload.get("next_step", {}) or {})
    request_statuses = list(ledger_payload.get("request_statuses", []) or [])
    severity = _resolve_telegram_severity(actions_payload=actions_payload, batch_governance_payload=batch_governance_payload)

    lines = [
        "Solo-Infra Telegram Approval Inbox",
        (
            f"session={session.get('cockpit_name', TELEGRAM_COCKPIT_NAME)}"
            f" | profile={principal.get('capability_profile', TELEGRAM_CAPABILITY_PROFILE)}"
            f" | principal={principal.get('principal_id', TELEGRAM_PRINCIPAL_ID)}"
        ),
        (
            f"pending={summary.get('pending_approval_count', 0)}"
            f" | active_leases={summary.get('active_lease_count', 0)}"
            f" | recovery={summary.get('recovery_required_count', 0)}"
            f" | kb_reconcile={summary.get('pending_kb_reconcile_count', 0)}"
        ),
        (
            f"severity={severity}"
            f" | focus_lane={focus_lane.get('lane', '-') or '-'}"
            f" | expiring={governance_summary.get('expiring_lease_count', 0)}"
        ),
        (
            f"next={next_step.get('tool_name', 'control_plane_operator_gate')}"
            f" | reason={next_step.get('reason', '')}"
        ),
    ]
    if gate_payload is not None:
        gate_summary = dict((gate_payload.get("summary") or {}) or {})
        lines.append(
            f"gate={gate_summary.get('overall_status', gate_payload.get('status', 'unknown'))}"
            f" | checks={gate_summary.get('check_status', 'unknown')}"
        )
    if request_statuses:
        lines.append("")
        lines.append("待处理队列:")
        for item in request_statuses[:5]:
            approved_operations = list(item.get("approved_operations", []) or [])
            operation_summary = ",".join(approved_operations[:3]) if approved_operations else "-"
            lines.append(
                f"- lane={item.get('lane', '')} | request={item.get('request_id', '')} | "
                f"lease={item.get('lease_status', '')} | ops={operation_summary}"
            )
    else:
        lines.append("")
        lines.append("待处理队列: 空")
    recommended_tools = list(actions_payload.get("recommended_tools", []) or [])
    if recommended_tools:
        lines.append("")
        lines.append("建议工具: " + ", ".join(recommended_tools[:4]))
    return "\n".join(line for line in lines if str(line).strip()).strip()


def main() -> None:
    """Build or send one Telegram approval inbox snapshot."""
    parser = argparse.ArgumentParser(description="solo-agent control-plane telegram approval inbox")
    parser.add_argument("--send", action="store_true", help="直接发送到 Telegram")
    parser.add_argument("--limit", type=int, default=5, help="最多展示多少条 approval/lease")
    parser.add_argument("--lane", default="", help="可选聚焦某条 bounded write lane")
    parser.add_argument("--no-gate", action="store_true", help="不附带 metadata gate 摘要")
    parser.add_argument("--max-gap-hours", type=int, default=28, help="附带 gate 时允许的最大 legacy briefing gap")
    parser.add_argument("--dedupe-window-minutes", type=int, default=TELEGRAM_DEDUPE_WINDOW_MINUTES, help="相同消息在该分钟窗口内默认不重复发送")
    parser.add_argument("--allow-repeat", action="store_true", help="忽略去重窗口，强制重复发送")
    parser.add_argument("--quiet-hours", default=TELEGRAM_QUIET_HOURS, help="静默时段，格式 HH:MM-HH:MM；severity 跃迁或高严重度可穿透")
    parser.add_argument("--quiet-bypass-severities", default=",".join(TELEGRAM_QUIET_BYPASS_SEVERITIES), help="允许穿透静默时段的 severity 列表，逗号分隔")
    add_session_scope_arguments(
        parser,
        default_principal_id=TELEGRAM_PRINCIPAL_ID,
        default_capability_profile=TELEGRAM_CAPABILITY_PROFILE,
        default_cockpit_name=TELEGRAM_COCKPIT_NAME,
    )
    args = parser.parse_args()
    scope = resolve_session_scope_args(
        args,
        default_principal_id=TELEGRAM_PRINCIPAL_ID,
        default_capability_profile=TELEGRAM_CAPABILITY_PROFILE,
        default_cockpit_name=TELEGRAM_COCKPIT_NAME,
    )
    runner = send_telegram_approval_inbox if args.send else build_telegram_approval_inbox
    runner_kwargs = {
        "limit": args.limit,
        "lane": str(args.lane or "").strip(),
        "include_gate": not args.no_gate,
        "max_gap_hours": args.max_gap_hours,
        "dedupe_window_minutes": args.dedupe_window_minutes,
        "quiet_hours": str(getattr(args, "quiet_hours", "") or "").strip(),
        "quiet_bypass_severities": _normalize_severity_list(str(getattr(args, "quiet_bypass_severities", "") or "").split(",")),
        **scope,
    }
    if args.send:
        runner_kwargs["allow_repeat"] = bool(getattr(args, "allow_repeat", False))
    result = runner(
        **runner_kwargs,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))


def _select_focus_lane(*, actions_payload: dict, batch_governance_payload: dict) -> str:
    focus_lane = str(
        dict(batch_governance_payload.get("recommended_focus_lane", {}) or {}).get("lane", "") or ""
    ).strip()
    if focus_lane:
        return focus_lane
    pending = list(actions_payload.get("pending_approvals", []) or [])
    if pending:
        return str(pending[0].get("lane", "") or "")
    active_leases = list(actions_payload.get("active_leases", []) or [])
    if active_leases:
        return str(active_leases[0].get("lane", "") or "")
    recovery_queue = list(actions_payload.get("recovery_queue", []) or [])
    if recovery_queue:
        return str(recovery_queue[0].get("lane", "") or "")
    return ""


def _resolve_telegram_severity(*, actions_payload: dict, batch_governance_payload: dict) -> str:
    action_summary = dict(actions_payload.get("summary", {}) or {})
    governance_summary = dict(batch_governance_payload.get("summary", {}) or {})
    if int(action_summary.get("recovery_required_count", 0) or 0) > 0:
        return "recovery_required"
    if int(governance_summary.get("expiring_lease_count", 0) or 0) > 0:
        return "lease_expiring"
    if int(action_summary.get("active_lease_count", 0) or 0) > 0:
        return "active_lease"
    if int(action_summary.get("pending_approval_count", 0) or 0) > 0:
        return "pending_approval"
    return "idle"


def _build_telegram_delivery_plan(
    *,
    artifact_root: str,
    session_scope: dict,
    operator_trigger: dict,
    message_text: str,
    actions_payload: dict,
    batch_governance_payload: dict,
    dedupe_window_minutes: int,
    quiet_hours: str,
    quiet_bypass_severities: list[str],
    now_fn,
) -> dict:
    receipt_path = _telegram_last_delivery_path(artifact_root)
    last_receipt = _load_json_file(receipt_path)
    current_time = now_fn() if callable(now_fn) else datetime.now().astimezone()
    severity = _resolve_telegram_severity(
        actions_payload=actions_payload,
        batch_governance_payload=batch_governance_payload,
    )
    fingerprint = hashlib.sha1(message_text.encode("utf-8")).hexdigest()[:16]
    should_send = True
    skip_reason = ""
    last_sent_at = str(last_receipt.get("sent_at", "") or "")
    previous_severity = str(last_receipt.get("severity", "") or "")
    severity_escalated = bool(previous_severity) and _severity_has_escalated(previous_severity, severity)
    quiet_window = _build_quiet_window_state(quiet_hours=quiet_hours, current_time=current_time)
    bypass_quiet = severity_escalated or severity in set(_normalize_severity_list(quiet_bypass_severities))
    if bool(quiet_window.get("active")) and not bypass_quiet:
        should_send = False
        skip_reason = "quiet_window_active"
    if (
        should_send
        and
        str(last_receipt.get("fingerprint", "") or "") == fingerprint
        and not severity_escalated
    ):
        age_minutes = _minutes_since_iso(last_sent_at)
        if age_minutes is not None and age_minutes < max(int(dedupe_window_minutes or TELEGRAM_DEDUPE_WINDOW_MINUTES), 1):
            should_send = False
            skip_reason = "duplicate_within_dedupe_window"
    return {
        "severity": severity,
        "fingerprint": fingerprint,
        "dedupe_window_minutes": max(int(dedupe_window_minutes or TELEGRAM_DEDUPE_WINDOW_MINUTES), 1),
        "should_send": should_send,
        "skip_reason": skip_reason,
        "last_sent_at": last_sent_at,
        "previous_severity": previous_severity,
        "severity_escalated": severity_escalated,
        "quiet_window": quiet_window,
        "quiet_bypass_severities": _normalize_severity_list(quiet_bypass_severities),
        "receipt_path": str(receipt_path),
        "session_scope": dict(session_scope or {}),
        "operator_trigger": dict(operator_trigger or {}),
    }


def _record_telegram_delivery_receipt(*, artifact_root: str, delivery_plan: dict, chat_id: str) -> None:
    now = datetime.now().astimezone().isoformat()
    artifact_dir = _telegram_artifact_dir(artifact_root)
    artifact_dir.mkdir(parents=True, exist_ok=True)
    receipt = {
        "status": "ok",
        "contract_name": TELEGRAM_DELIVERY_RECEIPT_CONTRACT_NAME,
        "generated_at": now,
        "sent_at": now,
        "fingerprint": str(delivery_plan.get("fingerprint", "") or ""),
        "severity": str(delivery_plan.get("severity", "") or ""),
        "chat_id": str(chat_id or ""),
        "quiet_window": dict(delivery_plan.get("quiet_window", {}) or {}),
        "session_scope": dict(delivery_plan.get("session_scope", {}) or {}),
        "operator_trigger": dict(delivery_plan.get("operator_trigger", {}) or {}),
    }
    receipt_path = _telegram_last_delivery_path(artifact_root)
    receipt_path.write_text(json.dumps(receipt, ensure_ascii=False, indent=2), encoding="utf-8")
    history_path = artifact_dir / "history" / f"{_slugify_iso_timestamp(now)}-{receipt['fingerprint']}.json"
    history_path.parent.mkdir(parents=True, exist_ok=True)
    history_path.write_text(json.dumps(receipt, ensure_ascii=False, indent=2), encoding="utf-8")


def _telegram_artifact_dir(artifact_root: str) -> Path:
    return Path(artifact_root).expanduser().resolve() / "telegram-inbox"


def _telegram_last_delivery_path(artifact_root: str) -> Path:
    return _telegram_artifact_dir(artifact_root) / "last-delivery.json"


def _telegram_latest_snapshot_path(artifact_root: str) -> Path:
    return _telegram_artifact_dir(artifact_root) / "latest.json"


def _write_telegram_inbox_artifact(*, artifact_root: str, payload: dict) -> dict:
    artifact_dir = _telegram_artifact_dir(artifact_root)
    artifact_dir.mkdir(parents=True, exist_ok=True)
    generated_at = str(payload.get("generated_at", "") or datetime.now().astimezone().isoformat())
    fingerprint = str(dict(payload.get("delivery_plan", {}) or {}).get("fingerprint", "") or "no-fingerprint")
    normalized_payload = dict(payload)
    normalized_payload["generated_at"] = generated_at
    normalized_payload.setdefault("contract_name", TELEGRAM_INBOX_SNAPSHOT_CONTRACT_NAME)
    latest_path = _telegram_latest_snapshot_path(artifact_root)
    history_path = artifact_dir / "history" / f"{_slugify_iso_timestamp(generated_at)}-snapshot-{fingerprint}.json"
    history_path.parent.mkdir(parents=True, exist_ok=True)
    latest_path.write_text(json.dumps(normalized_payload, ensure_ascii=False, indent=2), encoding="utf-8")
    history_path.write_text(json.dumps(normalized_payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return {
        "latest_path": str(latest_path),
        "history_path": str(history_path),
    }


def _load_json_file(path: Path) -> dict:
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return {}


def _minutes_since_iso(value: str) -> int | None:
    normalized = str(value or "").strip()
    if not normalized:
        return None
    try:
        delta = datetime.now().astimezone() - datetime.fromisoformat(normalized)
    except ValueError:
        return None
    return int(delta.total_seconds() // 60)


def _severity_has_escalated(previous: str, current: str) -> bool:
    order = {
        "idle": 0,
        "pending_approval": 1,
        "active_lease": 2,
        "lease_expiring": 3,
        "recovery_required": 4,
    }
    return order.get(str(current or "").strip(), 0) > order.get(str(previous or "").strip(), 0)


def _resolve_telegram_inbox_policy(runtime_config: dict | None) -> dict:
    control_plane_config = dict((runtime_config or {}).get("control_plane", {}) or {})
    telegram_inbox_config = dict(control_plane_config.get("telegram_inbox", {}) or {})
    return {
        "quiet_hours": str(telegram_inbox_config.get("quiet_hours", "") or TELEGRAM_QUIET_HOURS).strip(),
        "quiet_bypass_severities": _normalize_severity_list(
            telegram_inbox_config.get("quiet_bypass_severities", TELEGRAM_QUIET_BYPASS_SEVERITIES)
        ),
    }


def _normalize_severity_list(values) -> list[str]:
    if isinstance(values, str):
        source = values.split(",")
    else:
        source = list(values or [])
    normalized: list[str] = []
    for item in source:
        value = str(item or "").strip()
        if value and value not in normalized:
            normalized.append(value)
    return normalized


def _build_quiet_window_state(*, quiet_hours: str, current_time: datetime) -> dict:
    normalized_quiet_hours = str(quiet_hours or "").strip()
    if not normalized_quiet_hours:
        return {
            "configured": False,
            "active": False,
            "quiet_hours": "",
        }
    start_minutes, end_minutes = _parse_quiet_hours(normalized_quiet_hours)
    current_minutes = current_time.hour * 60 + current_time.minute
    if start_minutes <= end_minutes:
        active = start_minutes <= current_minutes < end_minutes
    else:
        active = current_minutes >= start_minutes or current_minutes < end_minutes
    return {
        "configured": True,
        "active": active,
        "quiet_hours": normalized_quiet_hours,
        "current_local_time": current_time.isoformat(),
    }


def _parse_quiet_hours(value: str) -> tuple[int, int]:
    normalized = str(value or "").strip()
    if "-" not in normalized:
        raise ValueError(f"非法 quiet_hours 配置: {normalized}")
    start_text, end_text = normalized.split("-", 1)
    return _parse_hhmm(start_text), _parse_hhmm(end_text)


def _parse_hhmm(value: str) -> int:
    normalized = str(value or "").strip()
    hour_text, minute_text = normalized.split(":", 1)
    hour = int(hour_text)
    minute = int(minute_text)
    if hour < 0 or hour > 23 or minute < 0 or minute > 59:
        raise ValueError(f"非法时间: {normalized}")
    return hour * 60 + minute


def _slugify_iso_timestamp(value: str) -> str:
    return (
        str(value or "")
        .replace(":", "")
        .replace("-", "")
        .replace("+", "_")
        .replace(".", "_")
    )


if __name__ == "__main__":
    main()
