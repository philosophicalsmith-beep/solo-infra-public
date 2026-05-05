"""Smoke tests for the suggestion shadow-eval CLI."""

from __future__ import annotations

import importlib.util
import sqlite3
import sys
from pathlib import Path

import pytest

from services.app.world_intelligence_duplicate_candidates import (
    refresh_world_intel_duplicate_candidates,
)
from services.app.world_intelligence_governance_suggestions import (
    list_governance_suggestions,
)
from services.app.world_intelligence_ingest import init_world_intelligence_tables

from test_world_intelligence_duplicate_candidates import (  # type: ignore
    _insert_event,
    _insert_source,
)


def _load_cli():
    repo_root = Path(__file__).resolve().parents[2]
    cli_path = repo_root / "scripts" / "world_intel_suggestion_shadow_eval.py"
    spec = importlib.util.spec_from_file_location("_shadow_eval_cli", cli_path)
    module = importlib.util.module_from_spec(spec)
    sys.modules["_shadow_eval_cli"] = module
    spec.loader.exec_module(module)  # type: ignore[union-attr]
    return module


def _seed(db_path):
    init_world_intelligence_tables(db_path)
    title = "美联储宣布加息二十五个基点市场反应平稳"
    with sqlite3.connect(db_path) as conn:
        _insert_event(conn, event_id="cli-a", title_cn=title, main_category="财经")
        _insert_event(conn, event_id="cli-b", title_cn=title + "详情", main_category="财经")
        _insert_source(conn, "cli-a", "https://x/a")
        _insert_source(conn, "cli-a", "https://x/a2", publisher="AP")
        _insert_source(conn, "cli-b", "https://x/b")
        _insert_source(conn, "cli-b", "https://x/b2", publisher="AP")
        conn.commit()
    refresh_world_intel_duplicate_candidates(db_path, lookback_hours=72,
                                             now="2026-04-15T10:00:00Z")


def test_default_dry_run_does_not_write(tmp_path, capsys):
    db_path = str(tmp_path / "fact.db")
    _seed(db_path)
    cli = _load_cli()
    rc = cli.main(["--db", db_path, "--json"])
    assert rc == 0
    out = capsys.readouterr().out
    assert "dry_run" in out
    assert list_governance_suggestions(db_path, status=None) == []


def test_dry_run_does_not_create_db_or_tables(tmp_path):
    """dry-run on a missing or empty DB must not bootstrap schema."""
    cli = _load_cli()
    missing = tmp_path / "absent.db"
    rc = cli.main(["--db", str(missing), "--json"])
    assert rc == 0
    assert not missing.exists()

    empty = tmp_path / "empty.db"
    sqlite3.connect(str(empty)).close()  # touch, but no schema
    mtime_before = empty.stat().st_mtime_ns
    rc = cli.main(["--db", str(empty), "--json"])
    assert rc == 0
    with sqlite3.connect(str(empty)) as conn:
        names = {r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        )}
    assert "world_intel_duplicate_candidates" not in names
    assert "world_intel_governance_suggestions" not in names
    assert "schema_versions" not in names
    # File should not have been written to.
    assert empty.stat().st_mtime_ns == mtime_before


def test_explicit_write_persists(tmp_path, capsys):
    db_path = str(tmp_path / "fact.db")
    _seed(db_path)
    cli = _load_cli()
    rc = cli.main(["--db", db_path, "--write", "--json"])
    assert rc == 0
    rows = list_governance_suggestions(db_path)
    assert rows


def test_llm_flag_rejected(tmp_path, capsys):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    cli = _load_cli()
    rc = cli.main(["--db", db_path, "--llm"])
    assert rc == 2
