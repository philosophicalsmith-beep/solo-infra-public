"""本地 operator gate：接驳 Heart gate 执行逻辑，注入 control-plane runner。"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone

from solo_agent.control_plane.session_scope import add_session_scope_arguments, resolve_session_scope_args
from solo_agent.control_plane.smoke import SMOKE_PROFILES
from solo_agent.control_plane.smoke import run_local_smoke
from solo_agent.core.config import load_runtime_config
from services.app.knowledge.frontdoor import build_knowledge_frontdoor_bundle
from services.app.world_intelligence_frontdoor import build_world_intelligence_frontdoor_bundle_from_db
from services.app.world_intelligence_hotlist_projection import build_hotlist_status_bundle
from services.heart.gate import execute_operator_gate
from services.heart.gate_contract import build_health_verdict


def run_local_operator_gate(
    *,
    runtime_config: dict | None = None,
    profile: str | None = None,
    max_gap_hours: int = 28,
    write_report: bool = False,
    principal_id: str = "",
    capability_profile: str = "",
    cockpit_name: str = "",
    session_id: str = "",
    health_handler=None,
    smoke_runner=None,
    emit=None,
    now=None,
) -> dict:
    """执行一次本地 operator gate，并将 control_plane 的实现注入 Heart 执行器。"""
    config = runtime_config or load_runtime_config()
    fact_db_path = str(((config or {}).get("state", {}) or {}).get("fact_db", "") or "").strip()
    
    normalized_profile = _normalize_profile(profile)
    normalized_max_gap_hours = _normalize_positive_int(max_gap_hours, default=28)

    # 默认注入 control-plane 的实现
    actual_health_handler = health_handler or _build_frontdoor_health_handler(runtime_config=config)
    actual_smoke_runner = smoke_runner or run_local_smoke

    def scoped_smoke_runner(**kwargs):
        return actual_smoke_runner(
            principal_id=principal_id,
            capability_profile=capability_profile,
            cockpit_name=cockpit_name,
            session_id=session_id,
            **kwargs,
        )

    return execute_operator_gate(
        fact_db_path=fact_db_path,
        profile=normalized_profile,
        max_gap_hours=normalized_max_gap_hours,
        health_handler=actual_health_handler,
        smoke_runner=scoped_smoke_runner,
        runtime_config=config,
        write_report=write_report,
        emit=emit,
        now=now,
    )


def main() -> None:
    """执行 control-plane operator gate。"""
    parser = argparse.ArgumentParser(description="solo-agent control-plane operator gate")
    parser.add_argument("--profile", choices=sorted(SMOKE_PROFILES), default="metadata-only", help="使用固定 smoke profile")
    parser.add_argument("--max-gap-hours", type=int, default=28, help="兼容 Heart gate 合同的健康阈值参数")
    parser.add_argument("--write-report", action="store_true", help="把联合 gate 结果写入默认 artifact 目录")
    parser.add_argument("--no-strict", action="store_true", help="即使 gate 结果不是 passed 也返回 0，仅输出结果")
    add_session_scope_arguments(parser)
    args = parser.parse_args()
    session_scope = resolve_session_scope_args(args)

    result = run_local_operator_gate(
        profile=args.profile,
        max_gap_hours=args.max_gap_hours,
        write_report=args.write_report,
        **session_scope,
        emit=lambda message: print(message, file=sys.stderr),
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if result["summary"]["overall_status"] != "passed" and not args.no_strict:
        raise SystemExit(1)


def _normalize_profile(profile: str | None) -> str:
    normalized = str(profile or "metadata-only").strip() or "metadata-only"
    if normalized not in SMOKE_PROFILES:
        raise ValueError(f"未知的 control-plane gate profile: {normalized}")
    return normalized


def _normalize_positive_int(value: int, *, default: int) -> int:
    normalized = int(value or default)
    if normalized <= 0:
        raise ValueError("max_gap_hours 必须是正整数")
    return normalized


def _build_frontdoor_health_handler(*, runtime_config: dict):
    def handler(fact_db_path: str, *, max_gap_hours: int = 28) -> dict:
        hotlist = build_hotlist_status_bundle(fact_db_path, limit=1, run_limit=1)
        intelligence = build_world_intelligence_frontdoor_bundle_from_db(fact_db_path, limit=1)
        knowledge = build_knowledge_frontdoor_bundle(runtime_config=runtime_config, limit=1)
        surface_payloads = {
            "hotlist_status_bundle": hotlist,
            "world_intelligence_frontdoor_bundle": intelligence,
            "knowledge_frontdoor_bundle": knowledge,
        }
        alerts = [
            f"{surface_name}_{status}"
            for surface_name, payload in surface_payloads.items()
            if (status := str(payload.get("status") or "unknown")) != "ok"
        ]
        return {
            **build_health_verdict(
                checked_at=datetime.now(timezone.utc).isoformat(),
                status="healthy" if not alerts else "alert",
                alerts=alerts,
                max_gap_hours=_normalize_positive_int(max_gap_hours, default=28),
                gap_hours=0 if not alerts else None,
                latest_success_run=None,
                recent_daily_runs=[],
                recent_failure_count=len(alerts),
                recent_success_count=len(surface_payloads) - len(alerts),
            ),
            "surface_health": {
                surface_name: {
                    "status": str(payload.get("status") or "unknown"),
                    "reason": str(payload.get("reason") or ""),
                    "summary": dict(payload.get("summary") or {}),
                }
                for surface_name, payload in surface_payloads.items()
            },
        }

    return handler

if __name__ == "__main__":
    main()
