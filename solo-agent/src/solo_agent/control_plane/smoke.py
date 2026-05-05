"""控制平面本地 smoke helper。"""

from __future__ import annotations

import argparse
from datetime import datetime
import json
from pathlib import Path
import sys

from solo_agent.control_plane.catalog import CONTROL_PLANE_STAGE, CONTROL_PLANE_TOOL_SPECS
from solo_agent.control_plane.session_scope import add_session_scope_arguments, resolve_session_scope_args
from solo_agent.control_plane.server import create_control_plane_server
from solo_agent.core.config import load_runtime_config
from solo_agent.core.legacy_registry import LEGACY_DAILY_BRIEFING_DRY_RUN_SCOPE, LEGACY_DAILY_BRIEFING_DRY_RUN_TOOL


class _CollectingFastMCP:
    """仅用于本地 smoke 的最小 server 收集器。"""

    def __init__(self, name: str, instructions: str = ""):
        self.name = name
        self.instructions = instructions
        self.tools: dict[str, dict] = {}

    def tool(self, *, name: str, description: str):
        def decorator(func):
            self.tools[name] = {
                "description": description,
                "func": func,
            }
            return func

        return decorator

    def run(self) -> None:
        raise RuntimeError("_CollectingFastMCP 不支持 run()")


EXPECTED_TOOL_COUNT = len(CONTROL_PLANE_TOOL_SPECS)
EXPECTED_RISK_LEVELS = sorted({tool["risk"] for tool in CONTROL_PLANE_TOOL_SPECS})
EXPECTED_RISK_TIERS = sorted(
    {
        str(tool.get("risk_level") or "")
        for tool in CONTROL_PLANE_TOOL_SPECS
        if str(tool.get("risk_level") or "")
    }
)
EXPECTED_DRY_RUN_MODE = "dry_run"
EXPECTED_DRY_RUN_SCOPE = LEGACY_DAILY_BRIEFING_DRY_RUN_SCOPE
EXPECTED_DRY_RUN_CONTRACT = {
    "telegram_sent": False,
    "readback_applied": False,
    "settlement_applied": False,
    "archive_applied": False,
}
SMOKE_PROFILES = {
    "metadata-only": {
        "include_dry_run": False,
        "serial_mode": False,
        "full_window": False,
        "max_batches": 2,
        "max_cumulative_tokens": None,
    },
}


def run_local_smoke(
    *,
    runtime_config: dict | None = None,
    profile: str | None = None,
    include_dry_run: bool = False,
    prompt: str = "",
    serial_mode: bool = False,
    full_window: bool = False,
    max_batches: int = 2,
    max_cumulative_tokens: int | None = None,
    write_report: bool = False,
    principal_id: str = "",
    capability_profile: str = "",
    cockpit_name: str = "",
    session_id: str = "",
    server_builder=None,
    dry_run_handler=None,
    emit=None,
    now=None,
) -> dict:
    """运行控制平面的最小本地 smoke。"""
    log = emit or (lambda _message: None)
    config = runtime_config or load_runtime_config()
    fact_db_path = str(((config or {}).get("state", {}) or {}).get("fact_db", "") or "").strip()
    if not fact_db_path:
        raise RuntimeError("state.fact_db 未配置，无法执行控制平面 smoke")

    resolved_options = _resolve_smoke_options(
        profile=profile,
        include_dry_run=include_dry_run,
        serial_mode=serial_mode,
        full_window=full_window,
        max_batches=max_batches,
        max_cumulative_tokens=max_cumulative_tokens,
    )
    include_dry_run = resolved_options["include_dry_run"]
    serial_mode = resolved_options["serial_mode"]
    full_window = resolved_options["full_window"]
    max_batches = resolved_options["max_batches"]
    max_cumulative_tokens = resolved_options["max_cumulative_tokens"]

    if full_window and not serial_mode:
        raise ValueError("full_window 仅允许配合 serial_mode 使用")

    now_fn = now or datetime.now

    build_server = server_builder or create_control_plane_server
    log("[control-plane-smoke] 构造本地控制平面镜像")
    server_kwargs = {
        "fact_db_path": fact_db_path,
        "fastmcp_cls": _CollectingFastMCP,
        "runtime_config": config,
    }
    if any(str(value or "").strip() for value in (principal_id, capability_profile, cockpit_name, session_id)):
        server_kwargs.update(
            {
                "principal_id": principal_id,
                "capability_profile": capability_profile,
                "cockpit_name": cockpit_name,
                "session_id": session_id,
            }
        )
    server = build_server(
        **server_kwargs,
    )
    log("[control-plane-smoke] 检查 control_plane_about")
    about_payload, about_check = _run_check(
        server,
        tool_name="control_plane_about",
        invoker=lambda tool: tool(),
        evaluator=_evaluate_about_check,
    )
    checks = [about_check]
    expected_tool_names = {
        str(tool_name)
        for tool_name in list((about_payload or {}).get("tool_names", []) or [])
        if str(tool_name or "").strip()
    }

    log("[control-plane-smoke] 检查 list_control_plane_tools")
    catalog_payload, catalog_check = _run_check(
        server,
        tool_name="list_control_plane_tools",
        invoker=lambda tool: tool(),
        evaluator=lambda payload: _evaluate_catalog_check(
            payload,
            expected_tool_names=expected_tool_names,
        ),
    )
    checks.append(catalog_check)

    dry_run_payload = None
    if include_dry_run:
        log(f"[control-plane-smoke] 检查 {LEGACY_DAILY_BRIEFING_DRY_RUN_TOOL}")
        dry_run_payload, dry_run_check = _run_dry_run_check(
            handler=dry_run_handler,
            runtime_config=config,
            prompt=prompt,
            serial_mode=serial_mode,
            full_window=full_window,
            max_batches=max_batches,
            max_cumulative_tokens=max_cumulative_tokens,
        )
        checks.append(dry_run_check)
    log("[control-plane-smoke] smoke 完成")
    summary = _build_summary(checks)
    log(
        "[control-plane-smoke] 总结: "
        f"{summary['overall_status']} "
        f"({summary['passed_checks']}/{summary['total_checks']} checks passed)"
    )
    result = {
        "status": "ok",
        "fact_db_path": fact_db_path,
        "profile": resolved_options["profile"],
        "resolved_options": resolved_options,
        "include_dry_run": include_dry_run,
        "summary": summary,
        "checks": checks,
        "about": about_payload,
        "catalog": {
            "tool_count": (catalog_payload or {}).get("tool_count"),
            "risk_levels": (catalog_payload or {}).get("risk_levels", []),
            "risk_tiers": (catalog_payload or {}).get("risk_tiers", []),
            "category_counts": (catalog_payload or {}).get("category_counts", {}),
        },
        "dry_run": dry_run_payload,
        "dry_run_overview": _build_dry_run_overview(dry_run_payload),
    }
    if write_report:
        report_path = _write_smoke_report(
            result,
            fact_db_path=fact_db_path,
            profile=resolved_options["profile"],
            now=now_fn(),
        )
        result["report_path"] = str(report_path)
        log(f"[control-plane-smoke] 已写入报告: {report_path}")
    result["operator_summary"] = _build_operator_summary(
        summary=summary,
        resolved_options=resolved_options,
        dry_run_overview=result["dry_run_overview"],
        report_path=result.get("report_path"),
    )
    return result


def main() -> None:
    """执行控制平面的本地 smoke 检查。"""
    parser = argparse.ArgumentParser(description="solo-agent control-plane local smoke")
    parser.add_argument("--profile", choices=sorted(SMOKE_PROFILES), help="使用固定 smoke profile")
    parser.add_argument("--skip-dry-run", action="store_true", help="只检查 about 和工具目录，不触发 dry-run")
    parser.add_argument("--write-report", action="store_true", help="把 smoke 结果写入默认 artifact 目录")
    parser.add_argument("--no-strict", action="store_true", help="即使检查失败也返回 0，仅输出结果")
    parser.add_argument("--prompt", default="", help="可选 dry-run prompt")
    parser.add_argument("--serial-mode", action="store_true", help="dry-run 使用 daily shadow serial 模式")
    parser.add_argument("--full-window", action="store_true", help="dry-run 使用 full-window；仅允许与 --serial-mode 配合")
    parser.add_argument("--max-batches", type=int, default=2, help="dry-run 最大 batch 数")
    parser.add_argument("--max-cumulative-tokens", type=int, default=None, help="dry-run token 上限")
    add_session_scope_arguments(parser)
    args = parser.parse_args()
    session_scope = resolve_session_scope_args(args)

    if args.profile and (
        args.skip_dry_run
        or args.serial_mode
        or args.full_window
        or args.max_batches != 2
        or args.max_cumulative_tokens is not None
    ):
        parser.error("--profile 不能与 --skip-dry-run/--serial-mode/--full-window/--max-batches/--max-cumulative-tokens 混用")

    result = run_local_smoke(
        profile=args.profile,
        include_dry_run=not args.skip_dry_run,
        write_report=args.write_report,
        prompt=args.prompt,
        serial_mode=args.serial_mode,
        full_window=args.full_window,
        max_batches=args.max_batches,
        max_cumulative_tokens=args.max_cumulative_tokens,
        **session_scope,
        emit=lambda message: print(message, file=sys.stderr),
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if result["summary"]["overall_status"] != "passed" and not args.no_strict:
        raise SystemExit(1)


def _write_smoke_report(payload: dict, *, fact_db_path: str, profile: str, now: datetime) -> Path:
    """把 smoke 结果写入默认 artifact 目录。"""
    report_dir = Path(fact_db_path).expanduser().resolve().parent / "control-plane-artifacts" / "smoke"
    report_dir.mkdir(parents=True, exist_ok=True)
    timestamp = now.strftime("%Y%m%d-%H%M%S")
    profile_slug = str(profile or "custom").replace("_", "-")
    report_path = report_dir / f"control-plane-smoke-{profile_slug}-{timestamp}.json"
    report_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return report_path


def _run_check(server, *, tool_name: str, invoker, evaluator):
    """执行单个 smoke 检查，并统一转成 operator 可读结构。"""
    tool_entry = server.tools.get(tool_name)
    if tool_entry is None:
        return None, {
            "tool": tool_name,
            "status": "missing_tool",
            "ok": False,
            "summary": {},
            "issues": ["tool_not_registered"],
        }
    try:
        payload = invoker(tool_entry["func"])
    except Exception as exc:
        return None, {
            "tool": tool_name,
            "status": "error",
            "ok": False,
            "summary": {},
            "issues": [f"tool_execution_failed:{type(exc).__name__}", str(exc)],
        }
    return payload, evaluator(payload)


def _run_dry_run_check(
    *,
    handler,
    runtime_config: dict,
    prompt: str,
    serial_mode: bool,
    full_window: bool,
    max_batches: int,
    max_cumulative_tokens: int | None,
) -> tuple[dict | None, dict]:
    """Execute the legacy dry-run path directly because it is no longer cataloged as an operator tool."""
    try:
        if handler is None:
            from solo_agent.control_plane.read_models import daily_briefing_dry_run_data

            handler = daily_briefing_dry_run_data
        payload = handler(
            runtime_config=runtime_config,
            prompt=prompt,
            serial_mode=serial_mode,
            full_window=full_window,
            max_batches=max_batches,
            max_cumulative_tokens=max_cumulative_tokens,
        )
    except Exception as exc:
        return None, {
            "tool": LEGACY_DAILY_BRIEFING_DRY_RUN_TOOL,
            "status": "error",
            "ok": False,
            "summary": {},
            "issues": [f"tool_execution_failed:{type(exc).__name__}", str(exc)],
        }
    return payload, _evaluate_dry_run_check(payload)


def _evaluate_about_check(payload: dict) -> dict:
    tool_names = [str(tool_name) for tool_name in list(payload.get("tool_names", []) or []) if str(tool_name or "").strip()]
    summary = {
        "stage": payload.get("stage"),
        "tool_count": payload.get("tool_count"),
        "fact_db_configured": payload.get("fact_db_configured"),
    }
    issues = []
    if str(payload.get("status", "")) != "ok":
        issues.append("about_status_not_ok")
    if payload.get("stage") != CONTROL_PLANE_STAGE:
        issues.append(f"stage_mismatch:{payload.get('stage')}")
    if not tool_names:
        issues.append("tool_names_missing")
    if payload.get("tool_count") != len(tool_names):
        issues.append(f"tool_count_mismatch:{payload.get('tool_count')}")
    if payload.get("fact_db_configured") is not True:
        issues.append("fact_db_not_configured")
    return {
        "tool": "control_plane_about",
        "status": str(payload.get("status", "unknown") or "unknown"),
        "ok": not issues,
        "summary": summary,
        "issues": issues,
    }


def _evaluate_catalog_check(payload: dict, *, expected_tool_names: set[str]) -> dict:
    tool_names = {tool.get("name") for tool in payload.get("tools", [])}
    expected_tool_count = len(expected_tool_names)
    # Compute expected risk levels from scoped tool set (not global)
    scoped_risk_levels = sorted({
        tool["risk"] for tool in CONTROL_PLANE_TOOL_SPECS
        if tool["name"] in expected_tool_names
    }) if expected_tool_names else EXPECTED_RISK_LEVELS
    scoped_risk_tiers = sorted(
        {
            str(tool.get("risk_level") or "")
            for tool in CONTROL_PLANE_TOOL_SPECS
            if tool["name"] in expected_tool_names and str(tool.get("risk_level") or "")
        }
    ) if expected_tool_names else EXPECTED_RISK_TIERS
    summary = {
        "tool_count": payload.get("tool_count"),
        "risk_levels": payload.get("risk_levels", []),
        "risk_tiers": payload.get("risk_tiers", []),
        "has_control_plane_operator_gate": "control_plane_operator_gate" in tool_names,
    }
    issues = []
    if str(payload.get("status", "")) != "ok":
        issues.append("catalog_status_not_ok")
    if not expected_tool_names:
        issues.append("about_tool_names_missing")
    if payload.get("tool_count") != expected_tool_count:
        issues.append(f"catalog_tool_count_mismatch:{payload.get('tool_count')}")
    if list(payload.get("risk_levels", [])) != scoped_risk_levels:
        issues.append(f"catalog_risk_levels_mismatch:{payload.get('risk_levels', [])}")
    if list(payload.get("risk_tiers", [])) != scoped_risk_tiers:
        issues.append(f"catalog_risk_tiers_mismatch:{payload.get('risk_tiers', [])}")
    missing_tools = sorted(str(tool_name) for tool_name in expected_tool_names - tool_names if str(tool_name or "").strip())
    extra_tools = sorted(str(tool_name) for tool_name in tool_names - expected_tool_names if str(tool_name or "").strip())
    issues.extend(f"{tool_name}_missing" for tool_name in missing_tools)
    issues.extend(f"{tool_name}_unexpected" for tool_name in extra_tools)
    return {
        "tool": "list_control_plane_tools",
        "status": str(payload.get("status", "unknown") or "unknown"),
        "ok": not issues,
        "summary": summary,
        "issues": issues,
    }


def _evaluate_dry_run_check(payload: dict) -> dict:
    dry_run_contract = dict(payload.get("dry_run_contract") or {})
    dry_run_contract_safe = dry_run_contract == EXPECTED_DRY_RUN_CONTRACT
    summary = {
        "execution_mode": payload.get("execution_mode"),
        "approved_scope": payload.get("approved_scope"),
        "run_id": payload.get("run_id"),
        "trace_status": payload.get("trace_status"),
        "stop_reason": payload.get("stop_reason"),
        "outcome_class": _classify_dry_run_outcome(payload),
        "result_summary_present": bool(str(payload.get("result_summary", "") or "").strip()),
        "final_text_present": bool(str(payload.get("final_text", "") or "").strip()),
        "dry_run_contract_safe": dry_run_contract_safe,
    }
    issues = []
    if str(payload.get("status", "")) != "ok":
        issues.append("dry_run_status_not_ok")
    if payload.get("execution_mode") != EXPECTED_DRY_RUN_MODE:
        issues.append(f"dry_run_mode_mismatch:{payload.get('execution_mode')}")
    if payload.get("approved_scope") != EXPECTED_DRY_RUN_SCOPE:
        issues.append(f"dry_run_scope_mismatch:{payload.get('approved_scope')}")
    if not str(payload.get("run_id", "") or "").strip():
        issues.append("dry_run_run_id_missing")
    if not str(payload.get("trace_status", "") or "").strip():
        issues.append("dry_run_trace_status_missing")
    if not str(payload.get("stop_reason", "") or "").strip():
        issues.append("dry_run_stop_reason_missing")
    if not dry_run_contract_safe:
        issues.append("dry_run_contract_unsafe")
    if not summary["result_summary_present"] and not summary["final_text_present"]:
        issues.append("dry_run_result_text_missing")
    return {
        "tool": LEGACY_DAILY_BRIEFING_DRY_RUN_TOOL,
        "status": str(payload.get("status", "unknown") or "unknown"),
        "ok": not issues,
        "summary": summary,
        "issues": issues,
    }


def _build_summary(checks: list[dict]) -> dict:
    total_checks = len(checks)
    passed_checks = sum(1 for check in checks if check.get("ok") is True)
    failed_checks = total_checks - passed_checks
    failed_tools = [check.get("tool") for check in checks if check.get("ok") is not True]
    return {
        "overall_status": "passed" if failed_checks == 0 else "failed",
        "total_checks": total_checks,
        "passed_checks": passed_checks,
        "failed_checks": failed_checks,
        "failed_tools": failed_tools,
    }


def _resolve_smoke_options(
    *,
    profile: str | None,
    include_dry_run: bool,
    serial_mode: bool,
    full_window: bool,
    max_batches: int,
    max_cumulative_tokens: int | None,
) -> dict:
    if profile:
        resolved = dict(SMOKE_PROFILES[profile])
        resolved["profile"] = profile
        return resolved
    return {
        "profile": "custom",
        "include_dry_run": include_dry_run,
        "serial_mode": serial_mode,
        "full_window": full_window,
        "max_batches": max_batches,
        "max_cumulative_tokens": max_cumulative_tokens,
    }


def _build_operator_summary(*, summary: dict, resolved_options: dict, dry_run_overview: dict | None, report_path: str | None) -> dict:
    mode = "dry_run" if resolved_options.get("include_dry_run") else "metadata_only"
    if summary["overall_status"] == "passed":
        recommended_action = "dry_run_smoke_passed" if mode == "dry_run" else "metadata_smoke_passed"
    else:
        recommended_action = "inspect_failed_checks"
    return {
        "profile": resolved_options["profile"],
        "mode": mode,
        "overall_status": summary["overall_status"],
        "recommended_action": recommended_action,
        "failed_tools": summary["failed_tools"],
        "dry_run_outcome_class": (dry_run_overview or {}).get("outcome_class"),
        "run_id": (dry_run_overview or {}).get("run_id"),
        "trace_status": (dry_run_overview or {}).get("trace_status"),
        "stop_reason": (dry_run_overview or {}).get("stop_reason"),
        "report_path": report_path,
    }


def _build_dry_run_overview(payload: dict | None) -> dict | None:
    if not payload:
        return None
    dry_run_contract = dict(payload.get("dry_run_contract") or {})
    return {
        "run_id": str(payload.get("run_id", "") or ""),
        "trace_status": str(payload.get("trace_status", "") or ""),
        "stop_reason": str(payload.get("stop_reason", "") or ""),
        "outcome_class": _classify_dry_run_outcome(payload),
        "approved_scope": payload.get("approved_scope"),
        "execution_mode": payload.get("execution_mode"),
        "result_summary": str(payload.get("result_summary", "") or ""),
        "final_text_present": bool(str(payload.get("final_text", "") or "").strip()),
        "dry_run_contract_safe": dry_run_contract == EXPECTED_DRY_RUN_CONTRACT,
    }


def _classify_dry_run_outcome(payload: dict) -> str:
    trace_status = str(payload.get("trace_status", "") or "").strip().lower()
    stop_reason = str(payload.get("stop_reason", "") or "").strip().lower()
    if trace_status == "completed" and stop_reason == "completed":
        return "completed"
    if trace_status in {"failed", "error"} or stop_reason in {"failed", "error"}:
        return "failed"
    if trace_status or stop_reason:
        return "attention"
    return "unknown"
