from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
from typing import Any

import yaml  # type: ignore[import-untyped]


SERVICE_TEMPLATES = {
    "world-intelligence-poller.service": {
        "description": "World Intelligence Poller",
        "script_name": "run_world_intelligence_poller.sh",
    },
    "world-intelligence-processor.service": {
        "description": "World Intelligence Processor",
        "script_name": "run_world_intelligence_processor.sh",
    },
    "world-intelligence-governance-worker.service": {
        "description": "World Intelligence Governance Worker",
        "script_name": "run_world_intelligence_governance_worker.sh",
    },
    "world-intelligence-hotlist.service": {
        "description": "World Intelligence Hotlist Poller",
        "script_name": "run_world_intelligence_hotlist_poller.sh",
    },
    "world-intelligence-control-plane.service": {
        "description": "World Intelligence Control Plane SSE",
        "script_name": "run_control_plane_sse_server.sh",
    },
}

SERVICE_DEPLOYMENT_METADATA = {
    service_name: {
        "optional": False,
        "default_enabled": True,
        "role": "core",
    }
    for service_name in SERVICE_TEMPLATES
}

EXPECTED_PRODUCTION_BRANCH = "main"
EXPECTED_PRODUCTION_ORIGIN_URL = "https://github.com/example-owner/solo-infra.git"
DEFAULT_CONTROL_PLANE_CONFIG_PATH = "solo-agent/config.yaml"
DEFAULT_NAS_MOUNT_ROOTS = ("/mnt/nas",)
DEFAULT_BACKUP_TIMER = "world-intelligence-backup.timer"
REQUIRED_CONTROL_PLANE_STATE_FIELDS = ("fact_db", "machine_vectors", "human_notes")
REQUIRED_CORE_SERVICES = (
    "world-intelligence-poller.service",
    "world-intelligence-processor.service",
    "world-intelligence-governance-worker.service",
    "world-intelligence-hotlist.service",
    "world-intelligence-control-plane.service",
)

SYSTEMD_UNIT_TEMPLATE = """[Unit]
Description={description}
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User={service_user}
WorkingDirectory={repo_root}
EnvironmentFile={env_file}
ExecStart={exec_start}
Restart=always
RestartSec=10

[Install]
WantedBy=multi-user.target
"""

DEFAULT_ENV_KEYS = (
    "FACT_DB_PATH",
    "SINCE_HOURS",
    "POLL_SECONDS",
    "PROCESSOR_IDLE_SECONDS",
    "PROCESSOR_HOT_SECONDS",
    "WORLD_INTEL_CN_WIRE_MIN_INTERVAL_SECONDS",
    "WORLD_INTEL_CLOUD_BATCH_SIZE",
    "WORLD_INTEL_IMPORTANCE_CLOUD_BATCH_SIZE",
    "WORLD_INTEL_CLOUD_TIMEOUT_SECONDS",
    "WORLD_INTEL_LOCAL_TIMEOUT_SECONDS",
    "WORLD_INTEL_STORY_LIMIT",
    "WORLD_INTEL_MODEL_EVENT_BUDGET",
    "WORLD_INTEL_BACKLOG_PENDING_RAW_THRESHOLD",
    "WORLD_INTEL_BACKLOG_STORY_LIMIT",
    "WORLD_INTEL_PROCESS_TIMEOUT_SECONDS",
    "WORLD_INTEL_GOVERNANCE_POLL_SECONDS",
    "WORLD_INTEL_GOVERNANCE_BATCH_LIMIT",
    "WORLD_INTEL_GOVERNANCE_RETRY_AFTER_SECONDS",
    "WORLD_INTEL_GOVERNANCE_MAX_ATTEMPTS",
    "WORLD_INTEL_GOVERNANCE_CLOUD_TIMEOUT_SECONDS",
    "WORLD_INTEL_GOVERNANCE_CLOUD_BASE_URL",
    "WORLD_INTEL_GOVERNANCE_CLOUD_MODEL",
    "HOTLIST_POLL_SECONDS",
    "CONTROL_PLANE_SSE_HOST",
    "CONTROL_PLANE_SSE_PORT",
)

SENSITIVE_ENV_KEY_MARKERS = (
    "KEY",
    "TOKEN",
    "PASSWORD",
    "PASS",
    "SECRET",
    "COOKIE",
    "CREDENTIAL",
    "AUTH",
)


def _repo_root_path(repo_root: str) -> Path:
    return Path(str(repo_root or "").strip()).expanduser().resolve()


def _systemd_dir(repo_root: Path) -> Path:
    return repo_root / "systemd"


def _render_exec_start(repo_root: Path, script_name: str) -> str:
    return f"/bin/bash {repo_root / 'scripts' / script_name}"


def _read_env_file(env_file: Path) -> dict[str, str]:
    if not env_file.exists():
        return {}
    values: dict[str, str] = {}
    for raw_line in env_file.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key.strip()] = value.strip()
    return values


def _write_env_file(env_file: Path, values: dict[str, str]) -> None:
    env_file.parent.mkdir(parents=True, exist_ok=True)
    ordered_lines = [f"{key}={values[key]}" for key in sorted(values)]
    env_file.write_text("\n".join(ordered_lines) + "\n", encoding="utf-8")


def _is_sensitive_env_key(key: str) -> bool:
    normalized_key = str(key or "").upper()
    return any(marker in normalized_key for marker in SENSITIVE_ENV_KEY_MARKERS)


def _build_env_output_summary(values: dict[str, str]) -> dict[str, object]:
    return {
        "key_count": len(values),
        "keys": sorted(values),
        "value_status": {
            key: {
                "present": bool(str(value or "")),
                "sensitive": _is_sensitive_env_key(key),
                "value": "<redacted>" if _is_sensitive_env_key(key) else "<present>",
            }
            for key, value in sorted(values.items())
        },
    }


def _redact_env_payload(payload: dict[str, object]) -> dict[str, object]:
    values = payload.get("values")
    redacted = dict(payload)
    if isinstance(values, dict):
        redacted.pop("values", None)
        redacted["env"] = _build_env_output_summary({str(key): str(value) for key, value in values.items()})
    return redacted


def write_world_intelligence_env_file(
    *,
    env_file: str,
    defaults: dict[str, str] | None = None,
) -> dict[str, object]:
    path = Path(env_file).expanduser()
    existing = _read_env_file(path)
    merged = dict(existing)
    for key, value in dict(defaults or {}).items():
        normalized_key = str(key or "").strip()
        if not normalized_key:
            continue
        merged.setdefault(normalized_key, str(value or "").strip())
    _write_env_file(path, merged)
    return {
        "status": "ok",
        "env_file": str(path),
        "values": merged,
    }


def render_world_intelligence_systemd_units(
    *,
    repo_root: str,
    env_file: str,
    service_user: str,
    output_dir: str = "",
) -> dict[str, str]:
    repo_path = _repo_root_path(repo_root)
    rendered: dict[str, str] = {}

    for service_name, metadata in SERVICE_TEMPLATES.items():
        content = SYSTEMD_UNIT_TEMPLATE.format(
            description=metadata["description"],
            service_user=str(service_user or "").strip() or "root",
            repo_root=str(repo_path),
            env_file=str(Path(env_file).expanduser()),
            exec_start=_render_exec_start(repo_path, metadata["script_name"]),
        )
        rendered[service_name] = content

    if output_dir:
        target_dir = Path(output_dir).expanduser()
        target_dir.mkdir(parents=True, exist_ok=True)
        for service_name, content in rendered.items():
            (target_dir / service_name).write_text(content, encoding="utf-8")

    return rendered


def get_world_intelligence_service_deployment_metadata() -> dict[str, dict[str, object]]:
    return {service_name: dict(metadata) for service_name, metadata in SERVICE_DEPLOYMENT_METADATA.items()}


def get_world_intelligence_core_services() -> list[str]:
    return [
        service_name
        for service_name, metadata in sorted(SERVICE_DEPLOYMENT_METADATA.items())
        if metadata.get("role") == "core" and metadata.get("default_enabled") is True
    ]


def run_world_intelligence_deploy_preflight(
    *,
    repo_root: str,
    env_file: str,
    fact_db_path: str,
    expected_branch: str = EXPECTED_PRODUCTION_BRANCH,
    expected_origin_url: str = EXPECTED_PRODUCTION_ORIGIN_URL,
    expected_commit: str = "",
    allow_dirty: bool = False,
    control_plane_config_path: str = DEFAULT_CONTROL_PLANE_CONFIG_PATH,
) -> dict[str, object]:
    repo_path = _repo_root_path(repo_root)
    env_path = Path(env_file).expanduser()
    fact_db = Path(fact_db_path).expanduser()
    git_status = _build_git_preflight_status(
        repo_path=repo_path,
        expected_branch=expected_branch,
        expected_origin_url=expected_origin_url,
        expected_commit=expected_commit,
        allow_dirty=allow_dirty,
    )
    service_status = _build_service_preflight_status(repo_path)
    config_status = _build_control_plane_config_status(
        repo_path=repo_path,
        control_plane_config_path=control_plane_config_path,
        env_file=env_path,
    )
    checks = {
        "repo_root_exists": repo_path.exists(),
        "venv_exists": (repo_path / ".venv").exists(),
        "unit_renderer_available": bool(SYSTEMD_UNIT_TEMPLATE.strip()),
        "scripts_present": all(
            (repo_path / "scripts" / metadata["script_name"]).exists()
            for metadata in SERVICE_TEMPLATES.values()
        ),
        "env_parent_exists": env_path.parent.exists(),
        "fact_db_parent_exists": fact_db.parent.exists(),
        "branch_matches": git_status["branch"]["ok"],
        "origin_url_matches": git_status["origin_url"]["ok"],
        "head_commit_available": git_status["head_commit"]["ok"],
        "head_commit_matches_expected": git_status["head_commit_match"]["ok"],
        "worktree_clean": git_status["worktree"]["ok"],
        "core_services_match": service_status["core_services"]["ok"],
        "control_plane_config_ready": config_status["ok"],
        "production_storage_ready": bool((config_status.get("production_storage") or {}).get("ok", True)),
    }
    status = "ok" if all(checks.values()) else "error"
    return {
        "status": status,
        "repo_root": str(repo_path),
        "env_file": str(env_path),
        "fact_db_path": str(fact_db),
        "checks": checks,
        "git": git_status,
        "services": service_status,
        "control_plane_config": config_status,
    }


def _build_git_preflight_status(
    *,
    repo_path: Path,
    expected_branch: str,
    expected_origin_url: str,
    expected_commit: str,
    allow_dirty: bool,
) -> dict[str, Any]:
    branch = _run_git(repo_path, "branch", "--show-current")
    origin_url = _run_git(repo_path, "remote", "get-url", "origin")
    head = _run_git(repo_path, "rev-parse", "--verify", "HEAD")
    target_commit = _normalize_expected_commit(expected_commit)
    target_source = "expected_commit"
    if not target_commit:
        target_commit = _git_stdout(_run_git(repo_path, "rev-parse", "--verify", f"origin/{str(expected_branch or 'main').strip()}"))
        target_source = f"origin/{str(expected_branch or 'main').strip()}"
    dirty_status = _run_git(repo_path, "status", "--porcelain")

    actual_branch = _git_stdout(branch)
    actual_origin_url = _git_stdout(origin_url)
    actual_head = _git_stdout(head)
    normalized_expected_branch = str(expected_branch or "").strip()
    normalized_expected_origin_url = str(expected_origin_url or "").strip()
    canonical_expected_origin_url = _canonicalize_git_remote_url(normalized_expected_origin_url)
    canonical_actual_origin_url = _canonicalize_git_remote_url(actual_origin_url)
    dirty_output = _git_stdout(dirty_status)
    return {
        "branch": _comparison_check(
            expected=normalized_expected_branch,
            actual=actual_branch,
            ok=branch.returncode == 0 and actual_branch == normalized_expected_branch,
            label="git branch",
            command=branch.args,
            stderr=branch.stderr,
        ),
        "origin_url": _comparison_check(
            expected=normalized_expected_origin_url,
            actual=actual_origin_url,
            ok=origin_url.returncode == 0
            and bool(canonical_expected_origin_url)
            and canonical_actual_origin_url == canonical_expected_origin_url,
            label="git origin url",
            command=origin_url.args,
            stderr=origin_url.stderr,
            expected_canonical=canonical_expected_origin_url,
            actual_canonical=canonical_actual_origin_url,
        ),
        "head_commit": {
            "ok": head.returncode == 0 and len(actual_head) == 40,
            "actual": actual_head,
            "message": "HEAD commit available" if head.returncode == 0 else f"HEAD unavailable: {head.stderr.strip()}",
        },
        "head_commit_match": _comparison_check(
            expected=target_commit,
            actual=actual_head,
            ok=head.returncode == 0 and bool(target_commit) and actual_head == target_commit,
            label=f"HEAD vs {target_source}",
            command=head.args,
            stderr="" if target_commit else f"missing comparison target {target_source}",
        ),
        "worktree": {
            "ok": allow_dirty or dirty_status.returncode == 0 and not dirty_output,
            "allow_dirty": allow_dirty,
            "actual": "dirty" if dirty_output else "clean",
            "dirty_paths": dirty_output.splitlines(),
            "message": "worktree clean or explicitly allowed"
            if allow_dirty or not dirty_output
            else "worktree dirty; re-run with --allow-dirty only for non-production smoke",
        },
    }


def _normalize_expected_commit(expected_commit: str) -> str:
    normalized = str(expected_commit or "").strip()
    return normalized if len(normalized) == 40 else ""


def _run_git(repo_path: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=str(repo_path),
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
    )


def _git_stdout(result: subprocess.CompletedProcess[str]) -> str:
    return str(result.stdout or "").strip()


def _comparison_check(
    *,
    expected: str,
    actual: str,
    ok: bool,
    label: str,
    command: object,
    stderr: str,
    expected_canonical: str = "",
    actual_canonical: str = "",
) -> dict[str, Any]:
    payload = {
        "ok": ok,
        "expected": expected,
        "actual": actual,
        "message": f"{label} ok" if ok else f"{label} mismatch: expected {expected!r}, actual {actual!r}",
        "command": list(command) if isinstance(command, list) else command,
        "stderr": str(stderr or "").strip(),
    }
    if expected_canonical or actual_canonical:
        payload["expected_canonical"] = expected_canonical
        payload["actual_canonical"] = actual_canonical
    return payload


def _canonicalize_git_remote_url(remote_url: str) -> str:
    normalized = str(remote_url or "").strip().rstrip("/")
    if not normalized:
        return ""
    scp_like = re.fullmatch(r"git@github\.com:(?P<owner>[^/]+)/(?P<repo>[^/]+?)(?:\.git)?", normalized)
    if scp_like:
        return f"github.com/{scp_like.group('owner')}/{scp_like.group('repo')}.git".lower()
    match = re.fullmatch(
        r"(?:https?://github\.com/|ssh://git@github\.com/)(?P<owner>[^/]+)/(?P<repo>[^/]+?)(?:\.git)?",
        normalized,
    )
    if match:
        return f"github.com/{match.group('owner')}/{match.group('repo')}.git".lower()
    return normalized.lower()


def _build_service_preflight_status(repo_path: Path) -> dict[str, Any]:
    core_services = get_world_intelligence_core_services()
    return {
        "core_services": {
            "ok": tuple(core_services) == tuple(sorted(REQUIRED_CORE_SERVICES)),
            "expected": sorted(REQUIRED_CORE_SERVICES),
            "actual": core_services,
            "message": "core services match expected poller/processor/governance-worker/hotlist/control-plane set",
        },
        "scripts": {
            service_name: str(repo_path / "scripts" / metadata["script_name"])
            for service_name, metadata in SERVICE_TEMPLATES.items()
        },
    }


def _build_control_plane_config_status(*, repo_path: Path, control_plane_config_path: str, env_file: Path) -> dict[str, Any]:
    config_path = Path(str(control_plane_config_path or DEFAULT_CONTROL_PLANE_CONFIG_PATH)).expanduser()
    if not config_path.is_absolute():
        config_path = repo_path / config_path
    recovery_guidance = {
        "do_not_commit": "Do not commit private solo-agent/config.yaml into Git.",
        "deploy_path": str(repo_path / DEFAULT_CONTROL_PLANE_CONFIG_PATH),
        "template": str(repo_path / "solo-agent" / "config.yaml.example"),
        "env_file": "SOLO_INFRA_ENV_FILE may point to the shared runtime env file for secrets/env overrides.",
    }
    if not config_path.exists():
        return {
            "ok": False,
            "path": str(config_path),
            "reason": "control_plane_config_missing",
            "message": f"missing private control-plane config: {config_path}",
            "recovery_guidance": recovery_guidance,
        }
    if not os.access(config_path, os.R_OK):
        return {
            "ok": False,
            "path": str(config_path),
            "reason": "control_plane_config_not_readable",
            "message": f"private control-plane config is not readable: {config_path}",
            "recovery_guidance": recovery_guidance,
        }
    try:
        config = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError) as exc:
        return {
            "ok": False,
            "path": str(config_path),
            "reason": "control_plane_config_invalid_yaml",
            "message": f"private control-plane config is not valid YAML: {exc}",
            "recovery_guidance": recovery_guidance,
        }
    state = config.get("state") if isinstance(config, dict) else {}
    state = state if isinstance(state, dict) else {}
    missing_fields = [field for field in REQUIRED_CONTROL_PLANE_STATE_FIELDS if not str(state.get(field) or "").strip()]
    env_values = _read_env_file(env_file)
    production_storage = _build_production_storage_status(
        config=config if isinstance(config, dict) else {},
        repo_path=repo_path,
        env_values=env_values,
    )
    if missing_fields:
        return {
            "ok": False,
            "path": str(config_path),
            "reason": "control_plane_config_missing_required_state",
            "missing_fields": [f"state.{field}" for field in missing_fields],
            "message": f"private control-plane config must define: {', '.join(f'state.{field}' for field in missing_fields)}",
            "recovery_guidance": recovery_guidance,
            "production_storage": production_storage,
        }
    return {
        "ok": bool(production_storage.get("ok", True)),
        "path": str(config_path),
        "required_fields": [f"state.{field}" for field in REQUIRED_CONTROL_PLANE_STATE_FIELDS],
        "message": "private control-plane config is present and declares required state paths",
        "production_storage": production_storage,
    }


def _build_production_storage_status(
    *,
    config: dict[str, Any],
    repo_path: Path,
    env_values: dict[str, str],
) -> dict[str, Any]:
    production_config = dict(config.get("production_storage") or {})
    state = dict(config.get("state") or {})
    knowledge_base = dict(config.get("knowledge_base") or {})
    knowledge_wiki = dict(config.get("knowledge_wiki") or {})
    nas_roots = _split_path_list(
        production_config.get("nas_mount_roots")
        or env_values.get("SOLO_INFRA_NAS_MOUNT_ROOTS")
        or os.getenv("SOLO_INFRA_NAS_MOUNT_ROOTS", "")
    ) or list(DEFAULT_NAS_MOUNT_ROOTS)
    require_nas = _truthy(
        production_config.get("require_nas_storage")
        or env_values.get("SOLO_INFRA_REQUIRE_NAS_STORAGE")
        or os.getenv("SOLO_INFRA_REQUIRE_NAS_STORAGE", "")
    )
    human_notes = str(state.get("human_notes") or knowledge_base.get("human_notes_path") or "").strip()
    human_notes_path = Path(human_notes or "~/.solo-infra/human/notes").expanduser()
    human_root = human_notes_path.parent if human_notes_path.name == "notes" else human_notes_path
    fact_db = str(state.get("fact_db") or env_values.get("FACT_DB_PATH") or "").strip()
    knowledge_db = str(knowledge_base.get("db_path") or env_values.get("KNOWLEDGE_BASE_DB_PATH") or "").strip()
    machine_vectors = str(
        state.get("machine_vectors")
        or knowledge_base.get("vector_store_path")
        or ""
    ).strip()
    wiki_dir = str(knowledge_wiki.get("wiki_dir") or human_root / "knowledge-wiki" / "wiki")
    wiki_staging_dir = str(knowledge_wiki.get("staging_dir") or human_root / "knowledge-wiki" / "staging" / "wiki")
    registered_views_base = str(human_root / "knowledge-views")
    backup_dir = str(
        production_config.get("backup_dir")
        or env_values.get("SOLO_INFRA_BACKUP_DIR")
        or env_values.get("BACKUP_DIR")
        or os.getenv("SOLO_INFRA_BACKUP_DIR", "")
        or "/srv/solo-infra/backups"
    ).strip()
    backup_include_paths = [
        str(item or "").strip()
        for item in list(production_config.get("backup_include_paths") or [])
        if str(item or "").strip()
    ] or [fact_db, knowledge_db, machine_vectors, wiki_dir, wiki_staging_dir, registered_views_base]
    critical_paths = {
        "world_intelligence_fact_db": fact_db,
        "knowledge_base_db": knowledge_db,
        "vector_store": machine_vectors,
        "human_notes": str(human_notes_path),
        "knowledge_wiki_wiki_dir": wiki_dir,
        "knowledge_wiki_staging_dir": wiki_staging_dir,
        "registered_views_base": registered_views_base,
    }
    path_checks = {
        label: _nas_path_check(path, nas_roots=nas_roots, require_nas=require_nas)
        for label, path in critical_paths.items()
        if str(path or "").strip()
    }
    registered_view_outputs = _sample_registered_view_outputs(knowledge_db, repo_path=repo_path)
    registered_view_output_checks = [
        {
            "path": output_path,
            **_nas_path_check(output_path, nas_roots=nas_roots, require_nas=require_nas),
        }
        for output_path in registered_view_outputs
    ]
    backup_path_checks = {
        "backup_dir": _nas_path_check(backup_dir, nas_roots=nas_roots, require_nas=require_nas),
        "include_paths": [
            {"path": path, **_nas_path_check(path, nas_roots=nas_roots, require_nas=False)}
            for path in backup_include_paths
            if str(path or "").strip()
        ],
    }
    warning_paths = [
        label
        for label, payload in path_checks.items()
        if not bool(payload.get("on_nas_mount"))
    ]
    warning_paths.extend(
        f"registered_view:{item['path']}"
        for item in registered_view_output_checks
        if not bool(item.get("on_nas_mount"))
    )
    if not bool(backup_path_checks["backup_dir"].get("on_nas_mount")):
        warning_paths.append("backup_dir")
    ok = not require_nas or not warning_paths
    severity = "ok" if not warning_paths else ("error" if require_nas else "warning")
    return {
        "ok": ok,
        "severity": severity,
        "require_nas_storage": require_nas,
        "nas_mount_roots": [str(Path(root).expanduser()) for root in nas_roots],
        "message": (
            "production human/wiki/views and backup paths are under configured NAS roots"
            if not warning_paths
            else "production human/wiki/views or backup paths are not under configured NAS roots"
        ),
        "warning_paths": warning_paths,
        "path_checks": path_checks,
        "registered_view_output_samples": registered_view_output_checks,
        "backup": {
            "timer": str(production_config.get("backup_timer") or DEFAULT_BACKUP_TIMER),
            "backup_dir": backup_dir,
            "checks": backup_path_checks,
            "required_backup_scope": [
                "world-intelligence.fact.db",
                "knowledge_base.db",
                "knowledge/vectors or configured Chroma vector store",
                "human notes / knowledge wiki / registered views Markdown",
            ],
        },
        "recovery_guidance": {
            "configure_nas": "Set state.human_notes, knowledge_wiki.wiki_dir/staging_dir, registered view output roots, and backup_dir under a mounted NAS path such as /mnt/nas/solo-infra/...",
            "do_not_migrate_here": "Preflight only reports storage placement; migrate production files with the runbook and verified backups.",
        },
    }


def _truthy(value: object) -> bool:
    return str(value or "").strip().lower() in {"1", "true", "yes", "on"}


def _split_path_list(value: object) -> list[str]:
    if isinstance(value, list | tuple):
        return [str(item).strip() for item in value if str(item).strip()]
    raw = str(value or "").strip()
    if not raw:
        return []
    return [item.strip() for item in re.split(r"[:,]", raw) if item.strip()]


def _nas_path_check(path: str, *, nas_roots: list[str], require_nas: bool) -> dict[str, Any]:
    normalized_path = Path(str(path or "").strip()).expanduser()
    resolved_path = normalized_path.resolve(strict=False)
    normalized_roots = [Path(root).expanduser().resolve(strict=False) for root in nas_roots if str(root or "").strip()]
    on_nas = any(_path_is_relative_to(resolved_path, root) for root in normalized_roots)
    return {
        "ok": bool(on_nas or not require_nas),
        "path": str(normalized_path),
        "resolved_path": str(resolved_path),
        "on_nas_mount": bool(on_nas),
        "message": "path is under configured NAS root" if on_nas else "path is not under configured NAS root",
    }


def _path_is_relative_to(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
    except ValueError:
        return False
    return True


def _sample_registered_view_outputs(knowledge_db_path: str, *, repo_path: Path, limit: int = 20) -> list[str]:
    raw_path = str(knowledge_db_path or "").strip()
    if not raw_path:
        return []
    db_path = Path(raw_path).expanduser()
    if not db_path.is_absolute():
        db_path = repo_path / db_path
    if not db_path.exists():
        return []
    try:
        with sqlite3.connect(f"file:{db_path}?mode=ro", uri=True) as conn:
            rows = conn.execute(
                """
                SELECT output_path
                FROM knowledge_view_registry
                WHERE COALESCE(output_path, '') <> ''
                ORDER BY created_at DESC
                LIMIT ?
                """,
                (max(int(limit or 1), 1),),
            ).fetchall()
    except sqlite3.Error:
        return []
    return [str(row[0] or "") for row in rows if str(row[0] or "").strip()]


def _build_env_defaults(args: argparse.Namespace) -> dict[str, str]:
    values = {
        "FACT_DB_PATH": str(args.fact_db_path or "").strip(),
        "SINCE_HOURS": str(args.since_hours or "").strip(),
        "POLL_SECONDS": str(args.poll_seconds or "").strip(),
        "PROCESSOR_IDLE_SECONDS": str(args.processor_idle_seconds or "").strip(),
    }
    for key in DEFAULT_ENV_KEYS:
        if key in values and values[key]:
            continue
        if os.getenv(key):
            values[key] = str(os.getenv(key) or "").strip()
    return {key: value for key, value in values.items() if value}


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="World intelligence systemd deploy helper")
    parser.add_argument("--mode", choices=("render", "env-file", "preflight"), default="render")
    parser.add_argument("--repo-root", default=".")
    parser.add_argument("--env-file", required=True)
    parser.add_argument("--fact-db-path", default="")
    parser.add_argument("--service-user", default="root")
    parser.add_argument("--output-dir", default="")
    parser.add_argument("--since-hours", default="24")
    parser.add_argument("--poll-seconds", default="120")
    parser.add_argument("--processor-idle-seconds", default="150")
    parser.add_argument("--expected-branch", default=os.getenv("EXPECTED_GIT_BRANCH", EXPECTED_PRODUCTION_BRANCH))
    parser.add_argument("--expected-origin-url", default=os.getenv("EXPECTED_ORIGIN_URL", EXPECTED_PRODUCTION_ORIGIN_URL))
    parser.add_argument("--expected-commit", default=os.getenv("EXPECTED_COMMIT", ""))
    parser.add_argument("--allow-dirty", action="store_true")
    parser.add_argument(
        "--control-plane-config-path",
        default=os.getenv("CONTROL_PLANE_CONFIG_PATH", DEFAULT_CONTROL_PLANE_CONFIG_PATH),
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)

    if args.mode == "preflight":
        payload = run_world_intelligence_deploy_preflight(
            repo_root=args.repo_root,
            env_file=args.env_file,
            fact_db_path=args.fact_db_path,
            expected_branch=args.expected_branch,
            expected_origin_url=args.expected_origin_url,
            expected_commit=args.expected_commit,
            allow_dirty=bool(args.allow_dirty),
            control_plane_config_path=args.control_plane_config_path,
        )
        print(json.dumps(payload, ensure_ascii=False))
        return 0 if payload.get("status") == "ok" else 1

    if args.mode == "env-file":
        payload = write_world_intelligence_env_file(
            env_file=args.env_file,
            defaults=_build_env_defaults(args),
        )
        print(json.dumps(_redact_env_payload(payload), ensure_ascii=False))
        return 0

    rendered = render_world_intelligence_systemd_units(
        repo_root=args.repo_root,
        env_file=args.env_file,
        service_user=args.service_user,
        output_dir=args.output_dir,
    )
    payload = {
        "status": "ok",
        "service_count": len(rendered),
        "services": sorted(rendered),
        "service_metadata": get_world_intelligence_service_deployment_metadata(),
        "output_dir": str(Path(args.output_dir).expanduser()) if args.output_dir else "",
    }
    print(json.dumps(payload, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
