"""Tests for top-level CLI command dispatch ordering."""

from types import SimpleNamespace

import solo_agent.interfaces.cli as cli


def test_maybe_handle_cli_command_respects_order_and_stops_after_first_match(monkeypatch):
    calls: list[str] = []

    monkeypatch.setattr(
        cli._taskforge,
        "maybe_handle_command",
        lambda *args, **kwargs: calls.append("taskforge") or None,
    )
    monkeypatch.setattr(
        cli._operations,
        "maybe_handle_pre_audit_command",
        lambda *args, **kwargs: calls.append("pre_audit") or None,
    )
    monkeypatch.setattr(
        cli._audits,
        "maybe_handle_read_only_command",
        lambda *args, **kwargs: calls.append("audits") or {"status": "ok", "source": "audits"},
    )
    result = cli._maybe_handle_cli_command(
        SimpleNamespace(),
        fact_db_path="/tmp/fact.db",
        runtime_config={"telegram": {}, "state": {}},
    )

    assert result == {"status": "ok", "source": "audits"}
    assert calls == ["taskforge", "pre_audit", "audits"]


def test_maybe_handle_cli_command_delegates_to_shared_command_contracts(monkeypatch):
    captured = {}

    monkeypatch.setattr(
        cli._operations,
        "build_cli_command_contracts",
        lambda args, fact_db_path, runtime_config, handlers: captured.update(
            {
                "build_args": {
                    "args": args,
                    "fact_db_path": fact_db_path,
                    "runtime_config": runtime_config,
                    "handlers": dict(handlers),
                }
            }
        )
        or ({"handler_name": "audits", "handler_args": (), "handler_kwargs": {}},),
        raising=False,
    )
    monkeypatch.setattr(
        cli._operations,
        "invoke_cli_command_contracts",
        lambda command_contracts, handlers: captured.update(
            {
                "invoke_args": {
                    "command_contracts": tuple(command_contracts),
                    "handlers": dict(handlers),
                }
            }
        )
        or {"status": "ok", "source": "shared-contract"},
        raising=False,
    )

    args = SimpleNamespace()
    runtime_config = {"telegram": {}, "state": {}}
    result = cli._maybe_handle_cli_command(
        args,
        fact_db_path="/tmp/fact.db",
        runtime_config=runtime_config,
    )

    assert result == {"status": "ok", "source": "shared-contract"}
    assert captured["build_args"]["args"] is args
    assert captured["build_args"]["fact_db_path"] == "/tmp/fact.db"
    assert captured["build_args"]["runtime_config"] == runtime_config
    assert callable(captured["build_args"]["handlers"]["taskforge"])
    assert callable(captured["invoke_args"]["handlers"]["audits"])


def test_runtime_compat_retired_residues_remain_absent_and_surviving_shims_remain_callable():
    retirement = cli._RUNTIME_COMPAT_SYMBOL_RETIREMENT

    for symbol in retirement["retired_residues"]:
        assert not hasattr(cli, symbol)

    for symbol in tuple(retirement["stable_shims"]) + tuple(retirement["test_seams"]):
        assert hasattr(cli, symbol)
        assert callable(getattr(cli, symbol))