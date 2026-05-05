"""联合门禁执行协议：对应 Heart H3 Health Gating 职责。"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

OPERATOR_GATE_REPORT_CONTRACT_NAME = "control_plane_operator_gate_v1"


def execute_operator_gate(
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
    """执行操作员门禁，依赖均通过外部注入以保证零向依赖。"""
    log = emit or (lambda _message: None)

    if not fact_db_path:
        raise RuntimeError("fact_db_path 必须提供")

    now_fn = now or datetime.now

    log("[control-plane-gate] 读取 control-plane health surface")
    health_payload = health_handler(
        fact_db_path,
        max_gap_hours=max_gap_hours,
    )

    log(f"[control-plane-gate] 运行 control-plane smoke (profile={profile})")
    smoke_payload = smoke_runner(
        runtime_config=runtime_config or {},
        profile=profile,
        write_report=False,
        emit=log,
    )

    report_path: Path | None = None
    if write_report:
        report_path = _build_gate_report_path(
            fact_db_path=fact_db_path,
            profile=profile,
            now=now_fn(),
        )

    from services.heart.gate_contract import build_operator_gate_chain_bundle

    chain_bundle = build_operator_gate_chain_bundle(
        health_payload=health_payload,
        smoke_payload=smoke_payload,
        report_path=str(report_path) if report_path is not None else None,
    )

    result = {
        "status": "ok",
        "contract_name": OPERATOR_GATE_REPORT_CONTRACT_NAME,
        "fact_db_path": fact_db_path,
        "profile": profile,
        "max_gap_hours": max_gap_hours,
        "health": health_payload,
        "smoke": smoke_payload,
        **chain_bundle,
    }

    if report_path is not None:
        result["report_path"] = str(report_path)
        _write_gate_report(result, report_path=report_path)
        log(f"[control-plane-gate] 已写入报告: {report_path}")

    log("[control-plane-gate] gate 完成")
    log(result["summary_report"])
    log(result["operator_report"])
    return result


def _build_gate_report_path(*, fact_db_path: str, profile: str, now: datetime) -> Path:
    """解析联合 gate 报告路径，供 gate chain builder 与落盘复用。"""
    report_dir = Path(fact_db_path).expanduser().resolve().parent / "control-plane-artifacts" / "gate"
    report_dir.mkdir(parents=True, exist_ok=True)
    timestamp = now.strftime("%Y%m%d-%H%M%S")
    profile_slug = str(profile or "metadata-only").replace("_", "-")
    return report_dir / f"control-plane-gate-{profile_slug}-{timestamp}.json"


def _write_gate_report(payload: dict, *, report_path: Path) -> Path:
    """把联合 gate 结果写入默认 artifact 目录。"""
    report_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return report_path


__all__ = [
    "OPERATOR_GATE_REPORT_CONTRACT_NAME",
    "execute_operator_gate",
]
