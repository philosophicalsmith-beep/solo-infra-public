"""Basic read-only audit helpers for solo-agent CLI."""

import argparse


READ_ONLY_AUDIT_ARGUMENTS = (
    ("--snapshot-backlog", {"action": "store_true", "help": "查看已预警但尚未结算的文章"}),
    ("--incomplete-trace-audit", {"action": "store_true", "help": "查看最近的 incomplete runtime traces 与已落账的恢复上下文"}),
)


def register_arguments(parser: argparse.ArgumentParser) -> None:
    """Register read-only audit flags onto the main CLI parser."""
    for option, kwargs in READ_ONLY_AUDIT_ARGUMENTS:
        parser.add_argument(option, **kwargs)


def maybe_handle_read_only_command(
    args: argparse.Namespace,
    *,
    fact_db_path: str,
    handlers: dict[str, object] | None = None,
) -> dict | None:
    """Dispatch one read-only audit command when a matching flag is selected."""
    command_handlers = handlers or {
        "snapshot_backlog": snapshot_backlog,
        "incomplete_trace_audit": incomplete_trace_audit,
    }

    if args.snapshot_backlog:
        return command_handlers["snapshot_backlog"](fact_db_path, since_hours=args.since_hours, limit=args.limit)
    if args.incomplete_trace_audit:
        return command_handlers["incomplete_trace_audit"](fact_db_path, run_id=args.run_id, limit=args.limit)
    return None


def snapshot_backlog(fact_db_path: str, since_hours: int = 48, limit: int = 10) -> dict:
    return _run_shared_aux_reader("snapshot_backlog_articles", fact_db_path, since_hours=since_hours, limit=limit)


def incomplete_trace_audit(fact_db_path: str, run_id: str | None = None, limit: int = 10) -> dict:
    return _run_shared_run_audit("incomplete_trace_runs", fact_db_path, run_id=run_id, limit=limit)


def _run_shared_run_audit(reader_name: str, fact_db_path: str, *, run_id: str | None = None, limit: int = 10) -> dict:
    from solo_agent.control_plane import read_models as control_plane_read_models

    reader = getattr(control_plane_read_models, reader_name)
    return reader(fact_db_path, run_id=run_id, limit=limit)


def _run_shared_aux_reader(reader_name: str, fact_db_path: str, **kwargs) -> dict:
    from solo_agent.control_plane import read_models as control_plane_read_models

    reader = getattr(control_plane_read_models, reader_name)
    return reader(fact_db_path, **kwargs)
