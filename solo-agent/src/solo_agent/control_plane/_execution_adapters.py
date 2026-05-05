"""集中吸收 control-plane execution 对 legacy CLI runtime shell 的依赖。"""

from __future__ import annotations

import json

import solo_agent.interfaces.cli_briefing as cli_briefing
import solo_agent.interfaces.cli_parent_dispatch as cli_parent_dispatch
import solo_agent.interfaces.cli_runtime as cli_runtime
import solo_agent.interfaces.cli_runtime_entrypoints as cli_runtime_entrypoints
import solo_agent.interfaces.cli_runtime_operations as cli_runtime_operations
from solo_agent.core.fact_store_schema import init_fact_tables as fact_init_fact_tables
from solo_agent.core.fact_store import (
    list_control_plane_active_execution_leases as fact_list_control_plane_active_execution_leases,
    list_control_plane_execution_receipts as fact_list_control_plane_execution_receipts,
    list_control_plane_pending_approval_requests as fact_list_control_plane_pending_approval_requests,
    list_control_plane_recovery_required_requests as fact_list_control_plane_recovery_required_requests,
    list_control_plane_write_audit_events as fact_list_control_plane_write_audit_events,
    list_control_plane_write_lane_statuses as fact_list_control_plane_write_lane_statuses,
    list_pending_parent_kb_reconciliations as fact_list_pending_parent_kb_reconciliations,
)


def validate_execution_args(contract: dict) -> None:
    cli_briefing.validate_execution_args(contract["args"], skill=contract["skill"])


def inspect_execution_args(*args, **kwargs) -> dict:
    return cli_briefing.inspect_execution_args(*args, **kwargs)


def require_fact_db(runtime_config: dict) -> str:
    trace_db = str(((runtime_config or {}).get("state", {}) or {}).get("fact_db", "") or "").strip()
    if not trace_db:
        raise ValueError("state.fact_db 未配置")
    return trace_db


def init_fact_tables(trace_db: str) -> None:
    fact_init_fact_tables(trace_db)


def build_runtime_handlers(*, emit=None, json_dumps=None) -> dict[str, object]:
    return cli_runtime_entrypoints.build_trace_runtime_handlers(
        emit=emit or (lambda _message: None),
        json_dumps=json_dumps or (lambda payload: json.dumps(payload, ensure_ascii=False)),
    )


def invoke_skill_execution(contract: dict) -> dict:
    handlers = contract.get("handlers") or build_runtime_handlers()
    return cli_runtime.run_skill_with_trace(
        contract["args"],
        skill=contract["skill"],
        config=contract["runtime_config"],
        trace_db=contract["trace_db"],
        handlers=handlers,
    )


def check_readiness(contract: dict) -> dict:
    return cli_runtime_entrypoints._parent_side_effect_readiness(
        contract["trace_db"],
        run_id=contract.get("run_id"),
        limit=int(contract.get("limit", 5) or 5),
        output_path=contract.get("output_path"),
    )


def invoke_parent_side_effect(contract: dict):
    stage_name = str(contract.get("stage_name", "") or "").strip()
    stage_handlers = {
        "publish": cli_runtime_entrypoints._maybe_apply_parent_publish,
        "readback": cli_runtime_entrypoints._maybe_apply_parent_readback,
        "settlement": cli_runtime_entrypoints._maybe_apply_parent_settlement,
        "archive": cli_runtime_entrypoints._maybe_apply_parent_archive,
    }
    handler = stage_handlers[stage_name]
    return handler(**dict(contract.get("kwargs", {}) or {}))


def build_parent_dispatch_handlers() -> dict[str, object]:
    return {
        "publish": lambda **kwargs: invoke_parent_side_effect({"stage_name": "publish", "kwargs": kwargs}),
        "readback": lambda **kwargs: invoke_parent_side_effect({"stage_name": "readback", "kwargs": kwargs}),
        "settlement": lambda **kwargs: invoke_parent_side_effect({"stage_name": "settlement", "kwargs": kwargs}),
        "archive": lambda **kwargs: invoke_parent_side_effect({"stage_name": "archive", "kwargs": kwargs}),
        "readiness": lambda trace_db, run_id=None, limit=5, output_path=None: check_readiness(
            {
                "trace_db": trace_db,
                "run_id": run_id,
                "limit": limit,
                "output_path": output_path,
            }
        ),
    }


def invoke_parent_dispatch(contract: dict) -> dict:
    return cli_parent_dispatch.apply_parent_side_effects(
        fact_db_path=contract["trace_db"],
        parent_run_id=contract["parent_run_id"],
        commit_plan=contract["commit_plan"],
        config=contract["runtime_config"],
        child_batches=contract["child_batches"],
        apply_parent_publish="publish" in contract["approved_side_effects"],
        apply_parent_readback="readback" in contract["approved_side_effects"],
        apply_parent_settlement="settlement" in contract["approved_side_effects"],
        apply_parent_archive="archive" in contract["approved_side_effects"],
        approval_verdict=dict(contract.get("approval_verdict", {}) or {}),
        execution_lease=dict(contract.get("execution_lease", {}) or {}),
        require_explicit_approval=bool(contract.get("require_explicit_approval", True)),
        handlers=dict(contract.get("handlers", {}) or {}),
    )


def get_parent_dispatch_admission_blockers(stage_name: str) -> set[str]:
    return set(cli_parent_dispatch._ADMISSION_BLOCKERS.get(str(stage_name or "").strip(), set()))


def invoke_parent_kb_reconcile(contract: dict) -> dict:
    return cli_runtime_operations.reconcile_parent_kb(
        fact_db_path=contract["trace_db"],
        parent_run_id=contract["parent_run_id"],
        config=contract["runtime_config"],
        handlers=dict(contract.get("handlers", {}) or {}),
    )


def load_parent_kb_receipt(receipts_dir: str, parent_run_id: str) -> dict | None:
    return cli_runtime_operations._load_parent_kb_receipt(receipts_dir, parent_run_id)


def list_pending_parent_kb_reconciliations(trace_db: str, *, limit: int = 10) -> list[dict]:
    return fact_list_pending_parent_kb_reconciliations(trace_db, limit=limit)


def ensure_materialized_write_lifecycle(trace_db: str, *, lane: str = "", parent_run_id: str = "") -> None:
    from solo_agent.control_plane import execution as execution_module

    execution_module._ensure_materialized_write_lifecycle(
        trace_db,
        lane=str(lane or "").strip(),
        parent_run_id=str(parent_run_id or "").strip(),
    )


def list_control_plane_write_audit_events(
    trace_db: str,
    *,
    lane: str = "",
    parent_run_id: str = "",
    limit: int = 20,
    event_types: list[str] | tuple[str, ...] | None = None,
) -> list[dict]:
    return fact_list_control_plane_write_audit_events(
        trace_db,
        lane=lane,
        parent_run_id=parent_run_id,
        limit=limit,
        event_types=event_types,
    )


def list_control_plane_write_lane_statuses(
    trace_db: str,
    *,
    lane: str = "",
    parent_run_id: str = "",
    limit: int = 20,
) -> list[dict]:
    return fact_list_control_plane_write_lane_statuses(
        trace_db,
        lane=lane,
        parent_run_id=parent_run_id,
        limit=limit,
    )


def list_control_plane_execution_receipts(
    trace_db: str,
    *,
    lane: str = "",
    parent_run_id: str = "",
    limit: int = 20,
) -> list[dict]:
    return fact_list_control_plane_execution_receipts(
        trace_db,
        lane=lane,
        parent_run_id=parent_run_id,
        limit=limit,
    )


def list_control_plane_pending_approval_requests(trace_db: str, *, limit: int = 10) -> list[dict]:
    return fact_list_control_plane_pending_approval_requests(trace_db, limit=limit)


def list_control_plane_active_execution_leases(trace_db: str, *, limit: int = 10) -> list[dict]:
    return fact_list_control_plane_active_execution_leases(trace_db, limit=limit)


def list_control_plane_recovery_required_requests(trace_db: str, *, limit: int = 10) -> list[dict]:
    return fact_list_control_plane_recovery_required_requests(trace_db, limit=limit)


def minutes_until_iso_timestamp(value: str) -> int | None:
    from solo_agent.control_plane import execution as execution_module

    return execution_module._minutes_until_iso_timestamp(value)
