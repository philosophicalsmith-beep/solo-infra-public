"""NetWeave merge review surface tests."""

from datetime import datetime

from services.netweave.store import create_contact


def test_netweave_merge_review_lists_candidates_with_reasons(tmp_path):
    from services.app.netweave_merge_review import execute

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
        limit=10,
        now=datetime(2026, 4, 3, 9, 0, 0),
    )

    assert result["summary"]["candidate_count"] == 1
    assert "same_full_name" in result["items"][0]["reason_codes"]
    assert "NetWeave Merge Review" in result["markdown"]
