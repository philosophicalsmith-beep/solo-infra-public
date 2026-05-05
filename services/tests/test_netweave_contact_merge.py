"""NetWeave contact merge surface tests."""

from datetime import datetime

from services.netweave.store import create_contact, record_interaction


def test_netweave_contact_merge_executes_confirm_merge_and_renders_closeout(tmp_path):
    from services.app.netweave_contact_merge import execute

    db_path = str(tmp_path / "fact.db")
    target = create_contact(
        db_path,
        full_name="王伟",
        nickname="王总",
        relationship_type="partner",
        importance="high",
        primary_channel="email",
        now=datetime(2026, 4, 1, 9, 0, 0),
    )
    source = create_contact(
        db_path,
        full_name="王总",
        relationship_type="partner",
        importance="medium",
        primary_channel="wechat",
        now=datetime(2026, 4, 2, 9, 0, 0),
    )
    record_interaction(
        db_path,
        contact_id=source["id"],
        channel="wechat",
        summary="确认周内补发合作细节",
        occurred_at=datetime(2026, 4, 2, 20, 0, 0),
    )

    result = execute(
        db_path,
        source_contact_id=source["id"],
        target_contact_id=target["id"],
        now=datetime(2026, 4, 3, 10, 0, 0),
    )

    assert result["merge"]["target_contact"]["id"] == target["id"]
    assert result["merge"]["source_contact"]["id"] == source["id"]
    assert result["merge"]["moved_interaction_count"] == 1
    assert "NetWeave Contact Merge" in result["markdown"]
