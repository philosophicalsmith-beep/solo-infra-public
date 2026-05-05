"""Restore manifest tests."""

from datetime import datetime

from services.app.restore_manifest import build_restore_manifest


def _build_manifest_root(
    tmp_path,
    *,
    create_profiles: bool = True,
    create_skills: bool = True,
    create_taskforge_schedules: bool = True,
    create_fact_db: bool = False,
    create_human_notes: bool = False,
):
    root = tmp_path / "solo-infra"
    (root / "solo-agent").mkdir(parents=True)
    if create_profiles:
        (root / "profiles").mkdir(parents=True)
    if create_skills:
        (root / "skills").mkdir(parents=True)
    (root / "docs" / "runbooks").mkdir(parents=True)
    (root / "services" / "src" / "services" / "heart").mkdir(parents=True)

    fact_db_path = root / "state" / "fact.db"
    human_notes_path = root / "state" / "human-notes"
    if create_fact_db:
        fact_db_path.parent.mkdir(parents=True, exist_ok=True)
        fact_db_path.write_text("", encoding="utf-8")
    if create_human_notes:
        human_notes_path.parent.mkdir(parents=True, exist_ok=True)
        human_notes_path.write_text("", encoding="utf-8")

    (root / "solo-agent" / "config.yaml").write_text(
        (
            "state:\n"
            f"  fact_db: {fact_db_path}\n"
            f"  human_notes: {human_notes_path}\n"
            f"  machine_vectors: {root / 'missing-state' / 'vectors'}\n"
        ),
        encoding="utf-8",
    )
    (root / "docs" / "current-state.md").write_text("# current-state\n", encoding="utf-8")
    if create_taskforge_schedules:
        (root / "services" / "src" / "services" / "heart" / "taskforge_schedules.yaml").write_text(
            "heart:\n  schedules: []\n",
            encoding="utf-8",
        )
    return root


def test_build_restore_manifest_reports_required_assets_and_missing_items(tmp_path):
    root = _build_manifest_root(tmp_path)

    manifest = build_restore_manifest(
        str(root),
        now=datetime(2026, 4, 9, 0, 30, 0),
    )

    assert manifest["root_dir"] == str(root)
    assert manifest["summary"]["total_required"] >= 6
    assert manifest["summary"]["missing_required"] == 2
    assert any(
        item["key"] == "runtime_config" and item["exists"]
        for item in manifest["required_assets"]
    )
    assert any(
        item["key"] == "fact_db" and not item["exists"]
        for item in manifest["required_assets"]
    )
    assert any(
        item["key"] == "human_notes" and not item["exists"]
        for item in manifest["required_assets"]
    )
    assert "Minimum Survival Pack" in manifest["markdown"]
    assert manifest["status"] == "attention"
    assert manifest["blocking_missing_keys"] == ["fact_db", "human_notes"]
    assert manifest["advisory_missing_keys"] == []
    assert manifest["summary"]["recovery_readiness"] == "blocked"
    assert manifest["recovery_entrypoints"][0]["key"] == "current_state"


def test_build_restore_manifest_reports_degraded_when_only_advisory_assets_are_missing(tmp_path):
    root = _build_manifest_root(
        tmp_path,
        create_profiles=False,
        create_fact_db=True,
        create_human_notes=True,
    )

    manifest = build_restore_manifest(
        str(root),
        now=datetime(2026, 4, 9, 0, 30, 0),
    )

    assert manifest["status"] == "attention"
    assert manifest["summary"]["recovery_readiness"] == "degraded"
    assert manifest["blocking_missing_keys"] == []
    assert manifest["advisory_missing_keys"] == ["profiles_dir"]


def test_build_restore_manifest_reports_ready_when_all_required_assets_exist(tmp_path):
    root = _build_manifest_root(
        tmp_path,
        create_fact_db=True,
        create_human_notes=True,
    )

    manifest = build_restore_manifest(
        str(root),
        now=datetime(2026, 4, 9, 0, 30, 0),
    )

    assert manifest["status"] == "ready"
    assert manifest["summary"]["recovery_readiness"] == "ready"
    assert manifest["blocking_missing_keys"] == []
    assert manifest["advisory_missing_keys"] == []
