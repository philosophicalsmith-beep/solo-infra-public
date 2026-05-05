"""Tests for the Wave 5A survival pack bundle."""

from __future__ import annotations

from solo_agent.control_plane.survival_pack_bundle import build_survival_pack_bundle


def test_build_survival_pack_bundle_summarizes_restore_state(tmp_path):
    result = build_survival_pack_bundle(
        repo_root=str(tmp_path),
        runtime_config={"state": {"fact_db": str(tmp_path / "state" / "fact.db")}},
        manifest_builder=lambda root_dir, **kwargs: {
            "status": "attention",
            "generated_at": "2026-04-10T21:50:00+0800",
            "summary": {"recovery_readiness": "blocked"},
            "blocking_missing_keys": ["fact_db"],
            "advisory_missing_keys": ["profiles_dir"],
            "recovery_entrypoints": [
                {"key": "current_state", "path": f"{root_dir}/docs/current-state.md", "exists": True}
            ],
        },
    )

    assert result["status"] == "attention"
    assert result["surface"] == "survival_pack"
    assert result["restore_manifest"]["summary"]["recovery_readiness"] == "blocked"
    assert result["recovery_entrypoints"][0]["key"] == "current_state"
    assert result["recommended_next_steps"]

