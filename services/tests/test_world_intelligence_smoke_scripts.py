from __future__ import annotations

from pathlib import Path
import subprocess


def test_check_world_intelligence_local_surface_smoke_passes() -> None:
    repo_root = Path(__file__).resolve().parents[2]
    script_path = repo_root / "scripts" / "check_world_intelligence_local_surface.sh"

    result = subprocess.run(
        ["bash", str(script_path)],
        cwd=repo_root,
        capture_output=True,
        text=True,
    )

    assert result.returncode == 0, result.stderr or result.stdout
    assert "world intelligence local smoke: PASS" in result.stdout


def test_world_intelligence_shell_scripts_have_valid_bash_syntax() -> None:
    repo_root = Path(__file__).resolve().parents[2]
    scripts = [
        "run_world_intelligence_collect.sh",
        "run_world_intelligence_poller.sh",
        "run_world_intelligence_process.sh",
        "run_world_intelligence_processor.sh",
        "run_world_intelligence_governance_worker.sh",
        "run_world_intelligence_loop.sh",
    ]

    for script_name in scripts:
        script_path = repo_root / "scripts" / script_name
        result = subprocess.run(
            ["bash", "-n", str(script_path)],
            cwd=repo_root,
            capture_output=True,
            text=True,
        )
        assert result.returncode == 0, f"{script_name}: {result.stderr or result.stdout}"
