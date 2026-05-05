from __future__ import annotations

import json
from pathlib import Path
import subprocess


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


def _git(args: list[str], cwd: Path) -> str:
    result = subprocess.run(["git", *args], cwd=str(cwd), check=True, text=True, stdout=subprocess.PIPE)
    return result.stdout.strip()


def _make_preflight_repo(tmp_path: Path) -> tuple[Path, Path, str]:
    from services.app.world_intelligence_deploy import SERVICE_TEMPLATES

    repo = tmp_path / "repo"
    scripts_dir = repo / "scripts"
    scripts_dir.mkdir(parents=True)
    (repo / ".venv").mkdir()
    (repo / "pyproject.toml").write_text("[project]\nname='solo-infra-test'\n", encoding="utf-8")
    for metadata in SERVICE_TEMPLATES.values():
        script_path = scripts_dir / str(metadata["script_name"])
        script_path.write_text("#!/usr/bin/env bash\nexit 0\n", encoding="utf-8")
    config_path = repo / "solo-agent" / "config.yaml"
    config_path.parent.mkdir(parents=True)
    config_path.write_text(
        "state:\n  fact_db: /tmp/world-intelligence.fact.db\n  machine_vectors: /tmp/vectors\n  human_notes: /tmp/notes\n",
        encoding="utf-8",
    )
    _git(["init", "-b", "main"], cwd=repo)
    _git(["config", "user.email", "test@example.com"], cwd=repo)
    _git(["config", "user.name", "Test User"], cwd=repo)
    _git(["add", "."], cwd=repo)
    _git(["commit", "-m", "initial"], cwd=repo)
    _git(["remote", "add", "origin", "https://github.com/example-owner/solo-infra.git"], cwd=repo)
    head = _git(["rev-parse", "HEAD"], cwd=repo)
    _git(["update-ref", "refs/remotes/origin/main", head], cwd=repo)
    return repo, config_path, head


def test_render_world_intelligence_systemd_units_returns_all_units(tmp_path):
    from services.app.world_intelligence_deploy import (
        get_world_intelligence_service_deployment_metadata,
        render_world_intelligence_systemd_units,
    )

    rendered = render_world_intelligence_systemd_units(
        repo_root=str(_repo_root()),
        env_file=str(tmp_path / "solo-infra.env"),
        service_user="root",
    )

    assert sorted(rendered) == [
        "world-intelligence-control-plane.service",
        "world-intelligence-governance-worker.service",
        "world-intelligence-hotlist.service",
        "world-intelligence-poller.service",
        "world-intelligence-processor.service",
    ]
    assert "run_control_plane_sse_server.sh" in rendered["world-intelligence-control-plane.service"]
    assert "run_world_intelligence_governance_worker.sh" in rendered["world-intelligence-governance-worker.service"]
    assert "run_world_intelligence_hotlist_poller.sh" in rendered["world-intelligence-hotlist.service"]
    assert "run_world_intelligence_poller.sh" in rendered["world-intelligence-poller.service"]
    assert "run_world_intelligence_processor.sh" in rendered["world-intelligence-processor.service"]

    metadata = get_world_intelligence_service_deployment_metadata()
    assert metadata["world-intelligence-control-plane.service"]["default_enabled"] is True
    assert "world-intelligence-web.service" not in metadata


def test_render_world_intelligence_systemd_units_can_write_units_to_target_dir(tmp_path):
    from services.app.world_intelligence_deploy import render_world_intelligence_systemd_units

    output_dir = tmp_path / "systemd"
    written = render_world_intelligence_systemd_units(
        repo_root=str(_repo_root()),
        env_file=str(tmp_path / "solo-infra.env"),
        service_user="root",
        output_dir=str(output_dir),
    )

    for name in written:
        assert (output_dir / name).exists()


def test_write_world_intelligence_env_file_preserves_existing_values(tmp_path):
    from services.app.world_intelligence_deploy import write_world_intelligence_env_file

    env_file = tmp_path / "solo-infra.env"
    env_file.write_text("CONTROL_PLANE_SSE_HOST=127.0.0.1\nCONTROL_PLANE_SSE_PORT=9999\n", encoding="utf-8")

    payload = write_world_intelligence_env_file(
        env_file=str(env_file),
        defaults={
            "FACT_DB_PATH": "/tmp/world-intelligence.fact.db",
            "CONTROL_PLANE_SSE_HOST": "0.0.0.0",
            "CONTROL_PLANE_SSE_PORT": "8765",
            "SINCE_HOURS": "168",
        },
    )

    assert payload["values"]["CONTROL_PLANE_SSE_HOST"] == "127.0.0.1"
    assert payload["values"]["CONTROL_PLANE_SSE_PORT"] == "9999"
    assert payload["values"]["SINCE_HOURS"] == "168"
    assert "FACT_DB_PATH=/tmp/world-intelligence.fact.db" in env_file.read_text(encoding="utf-8")


def test_world_intelligence_env_file_cli_redacts_values(capsys, tmp_path):
    from services.app.world_intelligence_deploy import main

    env_file = tmp_path / "solo-infra.env"
    env_file.write_text("OPENAI_API_KEY=secret-token\nCONTROL_PLANE_SSE_HOST=127.0.0.1\n", encoding="utf-8")

    assert main(["--mode", "env-file", "--env-file", str(env_file)]) == 0

    output = capsys.readouterr().out
    payload = json.loads(output)

    assert "values" not in payload
    assert payload["env"]["value_status"]["OPENAI_API_KEY"]["value"] == "<redacted>"
    assert payload["env"]["value_status"]["OPENAI_API_KEY"]["present"] is True
    assert payload["env"]["value_status"]["CONTROL_PLANE_SSE_HOST"]["value"] == "<present>"
    assert "secret-token" not in output


def test_run_world_intelligence_deploy_preflight_reports_ok_for_expected_repo(tmp_path):
    from services.app.world_intelligence_deploy import run_world_intelligence_deploy_preflight

    repo, config_path, head = _make_preflight_repo(tmp_path)
    env_file = tmp_path / "solo-infra.env"
    payload = run_world_intelligence_deploy_preflight(
        repo_root=str(repo),
        env_file=str(env_file),
        fact_db_path=str(tmp_path / "world-intelligence.fact.db"),
        expected_commit=head,
        control_plane_config_path=str(config_path),
    )

    assert payload["status"] == "ok"
    assert payload["checks"]["repo_root_exists"] is True
    assert payload["checks"]["venv_exists"] is True
    assert payload["checks"]["unit_renderer_available"] is True
    assert payload["checks"]["origin_url_matches"] is True
    assert payload["checks"]["branch_matches"] is True
    assert payload["checks"]["head_commit_matches_expected"] is True
    assert payload["checks"]["core_services_match"] is True
    assert payload["checks"]["production_storage_ready"] is True
    assert payload["control_plane_config"]["production_storage"]["severity"] == "warning"
    assert "human_notes" in payload["control_plane_config"]["production_storage"]["warning_paths"]


def test_run_world_intelligence_deploy_preflight_accepts_equivalent_github_ssh_origin(tmp_path):
    from services.app.world_intelligence_deploy import run_world_intelligence_deploy_preflight

    repo, config_path, head = _make_preflight_repo(tmp_path)
    _git(["remote", "set-url", "origin", "git@github.com:example-owner/solo-infra.git"], cwd=repo)

    payload = run_world_intelligence_deploy_preflight(
        repo_root=str(repo),
        env_file=str(tmp_path / "solo-infra.env"),
        fact_db_path=str(tmp_path / "world-intelligence.fact.db"),
        expected_origin_url="https://github.com/example-owner/solo-infra.git",
        expected_commit=head,
        control_plane_config_path=str(config_path),
    )

    assert payload["status"] == "ok"
    assert payload["checks"]["origin_url_matches"] is True
    assert payload["git"]["origin_url"]["actual"] == "git@github.com:example-owner/solo-infra.git"
    assert payload["git"]["origin_url"]["expected_canonical"] == "github.com/example-owner/solo-infra-x.git"
    assert payload["git"]["origin_url"]["actual_canonical"] == "github.com/example-owner/solo-infra-x.git"


def test_run_world_intelligence_deploy_preflight_reports_remote_mismatch(tmp_path):
    from services.app.world_intelligence_deploy import run_world_intelligence_deploy_preflight

    repo, config_path, head = _make_preflight_repo(tmp_path)
    payload = run_world_intelligence_deploy_preflight(
        repo_root=str(repo),
        env_file=str(tmp_path / "solo-infra.env"),
        fact_db_path=str(tmp_path / "world-intelligence.fact.db"),
        expected_origin_url="https://github.com/example-owner/solo-infra.git",
        expected_commit=head,
        control_plane_config_path=str(config_path),
    )

    assert payload["status"] == "error"
    assert payload["checks"]["origin_url_matches"] is False
    assert payload["git"]["origin_url"]["expected"] == "https://github.com/example-owner/solo-infra.git"
    assert payload["git"]["origin_url"]["actual"] == "https://github.com/example-owner/solo-infra.git"
    assert "mismatch" in payload["git"]["origin_url"]["message"]


def test_run_world_intelligence_deploy_preflight_reports_branch_mismatch(tmp_path):
    from services.app.world_intelligence_deploy import run_world_intelligence_deploy_preflight

    repo, config_path, head = _make_preflight_repo(tmp_path)
    payload = run_world_intelligence_deploy_preflight(
        repo_root=str(repo),
        env_file=str(tmp_path / "solo-infra.env"),
        fact_db_path=str(tmp_path / "world-intelligence.fact.db"),
        expected_branch="release",
        expected_commit=head,
        control_plane_config_path=str(config_path),
    )

    assert payload["status"] == "error"
    assert payload["checks"]["branch_matches"] is False
    assert payload["git"]["branch"]["expected"] == "release"
    assert payload["git"]["branch"]["actual"] == "main"
    assert "mismatch" in payload["git"]["branch"]["message"]


def test_run_world_intelligence_deploy_preflight_reports_missing_control_plane_config(tmp_path):
    from services.app.world_intelligence_deploy import run_world_intelligence_deploy_preflight

    repo, _config_path, head = _make_preflight_repo(tmp_path)
    missing_config = repo / "solo-agent" / "missing-config.yaml"
    payload = run_world_intelligence_deploy_preflight(
        repo_root=str(repo),
        env_file=str(tmp_path / "solo-infra.env"),
        fact_db_path=str(tmp_path / "world-intelligence.fact.db"),
        expected_commit=head,
        control_plane_config_path=str(missing_config),
    )

    assert payload["status"] == "error"
    assert payload["checks"]["control_plane_config_ready"] is False
    assert payload["control_plane_config"]["reason"] == "control_plane_config_missing"
    assert "Do not commit private solo-agent/config.yaml" in payload["control_plane_config"]["recovery_guidance"]["do_not_commit"]


def test_run_world_intelligence_deploy_preflight_reports_missing_control_plane_state_fields(tmp_path):
    from services.app.world_intelligence_deploy import run_world_intelligence_deploy_preflight

    repo, config_path, head = _make_preflight_repo(tmp_path)
    config_path.write_text("state:\n  fact_db: /tmp/world-intelligence.fact.db\n", encoding="utf-8")

    payload = run_world_intelligence_deploy_preflight(
        repo_root=str(repo),
        env_file=str(tmp_path / "solo-infra.env"),
        fact_db_path=str(tmp_path / "world-intelligence.fact.db"),
        expected_commit=head,
        control_plane_config_path=str(config_path),
    )

    assert payload["status"] == "error"
    assert payload["checks"]["control_plane_config_ready"] is False
    assert payload["control_plane_config"]["reason"] == "control_plane_config_missing_required_state"
    assert payload["control_plane_config"]["missing_fields"] == ["state.machine_vectors", "state.human_notes"]


def test_run_world_intelligence_deploy_preflight_accepts_configured_nas_storage_roots(tmp_path):
    from services.app.world_intelligence_deploy import run_world_intelligence_deploy_preflight

    repo, config_path, head = _make_preflight_repo(tmp_path)
    nas_root = tmp_path / "nas"
    (nas_root / "solo-infra").mkdir(parents=True)
    config_path.write_text(
        "\n".join(
            [
                "state:",
                f"  fact_db: {nas_root / 'solo-infra' / 'world-intelligence.fact.db'}",
                f"  machine_vectors: {nas_root / 'solo-infra' / 'knowledge' / 'vectors'}",
                f"  human_notes: {nas_root / 'solo-infra' / 'human' / 'notes'}",
                "knowledge_base:",
                f"  db_path: {nas_root / 'solo-infra' / 'knowledge_base.db'}",
                f"  vector_store_path: {nas_root / 'solo-infra' / 'knowledge' / 'vectors'}",
                "knowledge_wiki:",
                f"  wiki_dir: {nas_root / 'solo-infra' / 'human' / 'knowledge-wiki' / 'wiki'}",
                f"  staging_dir: {nas_root / 'solo-infra' / 'human' / 'knowledge-wiki' / 'staging' / 'wiki'}",
                "production_storage:",
                f"  nas_mount_roots: ['{nas_root}']",
                "  require_nas_storage: true",
                f"  backup_dir: {nas_root / 'solo-infra' / 'backups'}",
                "  backup_include_paths:",
                f"    - {nas_root / 'solo-infra' / 'world-intelligence.fact.db'}",
                f"    - {nas_root / 'solo-infra' / 'knowledge_base.db'}",
                f"    - {nas_root / 'solo-infra' / 'knowledge' / 'vectors'}",
                f"    - {nas_root / 'solo-infra' / 'human'}",
                "",
            ]
        ),
        encoding="utf-8",
    )
    _git(["add", "solo-agent/config.yaml"], cwd=repo)
    _git(["commit", "-m", "update config"], cwd=repo)
    head = _git(["rev-parse", "HEAD"], cwd=repo)
    _git(["update-ref", "refs/remotes/origin/main", head], cwd=repo)

    payload = run_world_intelligence_deploy_preflight(
        repo_root=str(repo),
        env_file=str(tmp_path / "solo-infra.env"),
        fact_db_path=str(nas_root / "solo-infra" / "world-intelligence.fact.db"),
        expected_commit=head,
        control_plane_config_path=str(config_path),
    )

    storage = payload["control_plane_config"]["production_storage"]
    assert payload["status"] == "ok"
    assert storage["severity"] == "ok"
    assert storage["warning_paths"] == []
    assert storage["path_checks"]["knowledge_wiki_wiki_dir"]["on_nas_mount"] is True
    assert storage["backup"]["checks"]["backup_dir"]["on_nas_mount"] is True


def test_run_world_intelligence_deploy_preflight_fails_when_nas_required_but_paths_are_local(tmp_path):
    from services.app.world_intelligence_deploy import run_world_intelligence_deploy_preflight

    repo, config_path, head = _make_preflight_repo(tmp_path)
    nas_root = tmp_path / "nas"
    config_path.write_text(
        "\n".join(
            [
                "state:",
                "  fact_db: /srv/solo-infra/data/world-intelligence.fact.db",
                "  machine_vectors: /srv/solo-infra/data/knowledge/vectors",
                "  human_notes: /srv/solo-infra/data/human/notes",
                "knowledge_wiki:",
                "  wiki_dir: /srv/solo-infra/data/human/knowledge-wiki/wiki",
                "  staging_dir: /srv/solo-infra/data/human/knowledge-wiki/staging/wiki",
                "production_storage:",
                f"  nas_mount_roots: ['{nas_root}']",
                "  require_nas_storage: true",
                "  backup_dir: /srv/solo-infra/backups",
                "",
            ]
        ),
        encoding="utf-8",
    )

    payload = run_world_intelligence_deploy_preflight(
        repo_root=str(repo),
        env_file=str(tmp_path / "solo-infra.env"),
        fact_db_path="/srv/solo-infra/data/world-intelligence.fact.db",
        expected_commit=head,
        control_plane_config_path=str(config_path),
    )

    storage = payload["control_plane_config"]["production_storage"]
    assert payload["status"] == "error"
    assert payload["checks"]["production_storage_ready"] is False
    assert storage["severity"] == "error"
    assert "knowledge_wiki_wiki_dir" in storage["warning_paths"]
    assert "backup_dir" in storage["warning_paths"]


def test_run_world_intelligence_deploy_preflight_checks_registered_view_output_paths(tmp_path):
    from services.app.world_intelligence_deploy import run_world_intelligence_deploy_preflight

    repo, config_path, head = _make_preflight_repo(tmp_path)
    nas_root = tmp_path / "nas"
    knowledge_db = tmp_path / "knowledge.db"
    import sqlite3

    with sqlite3.connect(knowledge_db) as conn:
        conn.execute("CREATE TABLE knowledge_view_registry (output_path TEXT, created_at TEXT)")
        conn.execute(
            "INSERT INTO knowledge_view_registry (output_path, created_at) VALUES (?, ?)",
            ("/srv/solo-infra/data/human/knowledge-views/auto/topic.md", "2026-04-30T00:00:00Z"),
        )
        conn.commit()
    config_path.write_text(
        "\n".join(
            [
                "state:",
                f"  fact_db: {nas_root / 'solo-infra' / 'world-intelligence.fact.db'}",
                f"  machine_vectors: {nas_root / 'solo-infra' / 'knowledge' / 'vectors'}",
                f"  human_notes: {nas_root / 'solo-infra' / 'human' / 'notes'}",
                "knowledge_base:",
                f"  db_path: {knowledge_db}",
                "knowledge_wiki:",
                f"  wiki_dir: {nas_root / 'solo-infra' / 'human' / 'knowledge-wiki' / 'wiki'}",
                f"  staging_dir: {nas_root / 'solo-infra' / 'human' / 'knowledge-wiki' / 'staging' / 'wiki'}",
                "production_storage:",
                f"  nas_mount_roots: ['{nas_root}']",
                "  require_nas_storage: true",
                f"  backup_dir: {nas_root / 'solo-infra' / 'backups'}",
                "",
            ]
        ),
        encoding="utf-8",
    )

    payload = run_world_intelligence_deploy_preflight(
        repo_root=str(repo),
        env_file=str(tmp_path / "solo-infra.env"),
        fact_db_path=str(nas_root / "solo-infra" / "world-intelligence.fact.db"),
        expected_commit=head,
        control_plane_config_path=str(config_path),
    )

    storage = payload["control_plane_config"]["production_storage"]
    assert payload["status"] == "error"
    assert storage["registered_view_output_samples"][0]["on_nas_mount"] is False
    assert "registered_view:/srv/solo-infra/data/human/knowledge-views/auto/topic.md" in storage["warning_paths"]


def test_run_world_intelligence_process_script_uses_uv_python_runtime():
    script_path = _repo_root() / "scripts" / "run_world_intelligence_process.sh"
    content = script_path.read_text(encoding="utf-8")

    assert "uv run python -m solo_agent.interfaces.world_intelligence_process" in content
    assert "/.venv/bin/python" not in content


def test_run_world_intelligence_processor_script_marks_timeout_runs():
    script_path = _repo_root() / "scripts" / "run_world_intelligence_processor.sh"
    content = script_path.read_text(encoding="utf-8")

    assert "--mark-timeout" in content


def test_run_world_intelligence_governance_worker_script_uses_worker_module_and_real_exit_code():
    script_path = _repo_root() / "scripts" / "run_world_intelligence_governance_worker.sh"
    content = script_path.read_text(encoding="utf-8")

    assert "services.app.world_intelligence_governance_worker" in content
    assert "status=$?" in content
    assert 'if [[ "${status}" -ne 0 ]]; then' in content


def test_world_intelligence_loop_script_declares_legacy_build_loop_mode():
    script_path = _repo_root() / "scripts" / "run_world_intelligence_loop.sh"
    content = script_path.read_text(encoding="utf-8")

    assert "mode=legacy_build_loop" in content
    assert "mode=poller_plus_processor" not in content
