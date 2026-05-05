"""NetWeave identity preview surface tests."""

from datetime import datetime

from services.netweave.store import create_contact


def test_netweave_identity_preview_renders_resolution_and_candidates(tmp_path):
    from services.app.netweave_identity_preview import execute

    db_path = str(tmp_path / "fact.db")
    create_contact(
        db_path,
        full_name="王伟",
        relationship_type="partner",
        importance="high",
        primary_channel="email",
        now=datetime(2026, 4, 1, 9, 0, 0),
    )
    create_contact(
        db_path,
        full_name="王伟",
        relationship_type="partner",
        importance="medium",
        primary_channel="wechat",
        now=datetime(2026, 4, 2, 9, 0, 0),
    )

    result = execute(
        db_path,
        full_name="王伟",
        primary_channel="wechat",
        now=datetime(2026, 4, 3, 9, 0, 0),
    )

    assert result["preview"]["resolution"] == "matched_existing"
    assert result["preview"]["resolved_contact"]["primary_channel"] == "wechat"
    assert len(result["preview"]["merge_candidates"]) == 1
    assert "NetWeave Identity Preview" in result["markdown"]
