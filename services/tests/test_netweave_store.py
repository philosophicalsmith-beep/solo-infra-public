"""NetWeave 关系管理存储测试。"""

from datetime import datetime

from services.netweave.store import (
    build_contact_brief,
    archive_contact,
    close_relationship_review_session,
    confirm_contact_merge,
    create_relationship_review_session,
    create_contact,
    get_relationship_review_session,
    list_contact_merge_candidates,
    list_follow_up_queue,
    list_relationship_decisions,
    list_relationship_health_queue,
    list_contacts,
    list_interactions,
    preview_contact_identity,
    record_relationship_decision,
    record_interaction,
    summarize_maintenance_due,
    update_contact,
)


def test_create_contact_and_list_contacts(tmp_path):
    db_path = str(tmp_path / "fact.db")

    created = create_contact(
        db_path,
        full_name="张三",
        nickname="老张",
        relationship_type="friend",
        importance="high",
        maintenance_interval_days=30,
        primary_channel="wechat",
        now=datetime(2026, 4, 3, 9, 0, 0),
    )
    contacts = list_contacts(db_path, limit=10)

    assert created["full_name"] == "张三"
    assert created["nickname"] == "老张"
    assert created["relationship_type"] == "friend"
    assert created["importance"] == "high"
    assert created["primary_channel"] == "wechat"
    assert created["maintenance_interval_days"] == 30
    assert contacts[0]["id"] == created["id"]
    assert contacts[0]["last_interaction_at"] == ""


def test_record_interaction_updates_contact_and_history(tmp_path):
    db_path = str(tmp_path / "fact.db")
    contact = create_contact(
        db_path,
        full_name="李四",
        relationship_type="peer",
        maintenance_interval_days=21,
        now=datetime(2026, 4, 1, 8, 0, 0),
    )

    interaction = record_interaction(
        db_path,
        contact_id=contact["id"],
        channel="telegram",
        summary="聊了近期合作方向",
        sentiment="positive",
        follow_up_date="2026-04-10",
        occurred_at=datetime(2026, 4, 2, 20, 30, 0),
    )
    contacts = list_contacts(db_path, limit=10)
    interactions = list_interactions(db_path, contact_id=contact["id"], limit=10)

    assert interaction["channel"] == "telegram"
    assert interaction["summary"] == "聊了近期合作方向"
    assert interaction["follow_up_date"] == "2026-04-10"
    assert contacts[0]["last_interaction_at"] == "2026-04-02T20:30:00"
    assert contacts[0]["interaction_count"] == 1
    assert interactions[0]["id"] == interaction["id"]


def test_summarize_maintenance_due_marks_due_and_overdue_contacts(tmp_path):
    db_path = str(tmp_path / "fact.db")
    create_contact(
        db_path,
        full_name="王五",
        relationship_type="mentor",
        importance="high",
        maintenance_interval_days=14,
        now=datetime(2026, 3, 1, 9, 0, 0),
    )
    due_soon = create_contact(
        db_path,
        full_name="赵六",
        relationship_type="friend",
        importance="medium",
        maintenance_interval_days=7,
        now=datetime(2026, 3, 25, 9, 0, 0),
    )
    record_interaction(
        db_path,
        contact_id=due_soon["id"],
        channel="wechat",
        summary="确认下周见面",
        occurred_at=datetime(2026, 3, 28, 10, 0, 0),
    )

    summary = summarize_maintenance_due(
        db_path,
        now=datetime(2026, 4, 3, 9, 0, 0),
        limit=10,
    )

    assert summary["summary"]["due_count"] == 2
    assert summary["summary"]["overdue_count"] == 1
    assert summary["items"][0]["full_name"] == "王五"
    assert summary["items"][0]["maintenance_status"] == "overdue"
    assert summary["items"][1]["full_name"] == "赵六"
    assert summary["items"][1]["maintenance_status"] == "due"


def test_update_contact_and_archive_contact(tmp_path):
    db_path = str(tmp_path / "fact.db")
    contact = create_contact(
        db_path,
        full_name="孙七",
        relationship_type="friend",
        primary_channel="wechat",
        maintenance_interval_days=30,
        now=datetime(2026, 4, 1, 9, 0, 0),
    )

    updated = update_contact(
        db_path,
        contact_id=contact["id"],
        nickname="阿七",
        importance="high",
        relationship_goal="每月同步一次",
        maintenance_interval_days=14,
        now=datetime(2026, 4, 3, 10, 0, 0),
    )
    archived = archive_contact(
        db_path,
        contact_id=contact["id"],
        now=datetime(2026, 4, 5, 11, 0, 0),
    )
    active_contacts = list_contacts(db_path, limit=10)
    all_contacts = list_contacts(db_path, status="all", limit=10)

    assert updated["nickname"] == "阿七"
    assert updated["importance"] == "high"
    assert updated["relationship_goal"] == "每月同步一次"
    assert updated["maintenance_interval_days"] == 14
    assert archived["status"] == "archived"
    assert active_contacts == []
    assert all_contacts[0]["status"] == "archived"


def test_list_follow_up_queue_returns_latest_due_items_only(tmp_path):
    db_path = str(tmp_path / "fact.db")
    contact = create_contact(
        db_path,
        full_name="周八",
        relationship_type="peer",
        primary_channel="telegram",
        now=datetime(2026, 4, 1, 9, 0, 0),
    )
    record_interaction(
        db_path,
        contact_id=contact["id"],
        channel="telegram",
        summary="第一次沟通后约定下周再聊",
        follow_up_date="2026-04-04",
        occurred_at=datetime(2026, 4, 1, 10, 0, 0),
    )
    record_interaction(
        db_path,
        contact_id=contact["id"],
        channel="telegram",
        summary="补充了最新合作背景",
        follow_up_date="2026-04-03",
        occurred_at=datetime(2026, 4, 2, 10, 0, 0),
    )

    items = list_follow_up_queue(
        db_path,
        now=datetime(2026, 4, 3, 9, 0, 0),
        due_within_days=2,
        limit=10,
    )

    assert len(items) == 1
    assert items[0]["contact_id"] == contact["id"]
    assert items[0]["follow_up_date"] == "2026-04-03"
    assert items[0]["follow_up_status"] == "due"
    assert items[0]["summary"] == "补充了最新合作背景"


def test_create_contact_is_idempotent_for_same_dedupe_identity(tmp_path):
    db_path = str(tmp_path / "fact.db")

    first = create_contact(
        db_path,
        full_name="郑九",
        primary_channel="wechat",
        relationship_type="friend",
        importance="medium",
        now=datetime(2026, 4, 1, 9, 0, 0),
    )
    second = create_contact(
        db_path,
        full_name="郑九",
        nickname="老郑",
        primary_channel="wechat",
        relationship_type="friend",
        relationship_goal="保持月度同步",
        importance="high",
        now=datetime(2026, 4, 2, 9, 0, 0),
    )
    contacts = list_contacts(db_path, status="all", limit=10)

    assert first["id"] == second["id"]
    assert second["nickname"] == "老郑"
    assert second["relationship_goal"] == "保持月度同步"
    assert second["importance"] == "high"
    assert len(contacts) == 1


def test_list_relationship_health_queue_prioritizes_overdue_high_importance_contacts(tmp_path):
    db_path = str(tmp_path / "fact.db")
    strategic = create_contact(
        db_path,
        full_name="林总",
        relationship_type="partner",
        importance="high",
        primary_channel="wechat",
        relationship_goal="推进合作落地",
        maintenance_interval_days=14,
        now=datetime(2026, 2, 20, 9, 0, 0),
    )
    peer = create_contact(
        db_path,
        full_name="刘工",
        relationship_type="peer",
        importance="medium",
        primary_channel="telegram",
        relationship_goal="保持季度互通",
        maintenance_interval_days=21,
        now=datetime(2026, 3, 20, 9, 0, 0),
    )
    record_interaction(
        db_path,
        contact_id=strategic["id"],
        channel="wechat",
        summary="确认月底前给合作反馈",
        sentiment="neutral",
        follow_up_date="2026-04-02",
        occurred_at=datetime(2026, 3, 28, 19, 0, 0),
    )
    record_interaction(
        db_path,
        contact_id=peer["id"],
        channel="telegram",
        summary="同步了最近的项目进展",
        sentiment="positive",
        occurred_at=datetime(2026, 4, 1, 18, 0, 0),
    )

    items = list_relationship_health_queue(
        db_path,
        now=datetime(2026, 4, 3, 9, 0, 0),
        limit=10,
    )

    assert items[0]["contact_id"] == strategic["id"]
    assert items[0]["relationship_health_level"] == "critical"
    assert items[0]["relationship_health_score"] > items[1]["relationship_health_score"]
    assert "importance_high" in items[0]["reasons"]
    assert "follow_up_overdue" in items[0]["reasons"]
    assert items[1]["relationship_health_level"] in {"healthy", "watch"}


def test_list_relationship_health_queue_prioritizes_overdue_follow_up_over_stale_maintenance_when_scores_tie(tmp_path):
    db_path = str(tmp_path / "fact.db")
    mentor = create_contact(
        db_path,
        full_name="韩老师",
        relationship_type="mentor",
        importance="high",
        primary_channel="wechat",
        relationship_goal="保持季度同步",
        maintenance_interval_days=14,
        now=datetime(2026, 2, 20, 9, 0, 0),
    )
    partner = create_contact(
        db_path,
        full_name="魏总",
        relationship_type="partner",
        importance="high",
        primary_channel="email",
        relationship_goal="推进合作排期",
        maintenance_interval_days=21,
        now=datetime(2026, 3, 10, 9, 0, 0),
    )
    record_interaction(
        db_path,
        contact_id=mentor["id"],
        channel="wechat",
        summary="上次同步了季度进展",
        occurred_at=datetime(2026, 3, 1, 20, 0, 0),
    )
    record_interaction(
        db_path,
        contact_id=partner["id"],
        channel="email",
        summary="确认本周给合作排期反馈",
        follow_up_date="2026-04-02",
        occurred_at=datetime(2026, 3, 28, 11, 0, 0),
    )

    items = list_relationship_health_queue(
        db_path,
        now=datetime(2026, 4, 3, 9, 0, 0),
        limit=5,
    )

    assert items[0]["contact_id"] == partner["id"]
    assert items[0]["relationship_health_score"] == items[1]["relationship_health_score"]
    assert items[0]["latest_follow_up"]["follow_up_status"] == "overdue"
    assert items[1]["maintenance_status"] == "overdue"


def test_build_contact_brief_includes_health_reasons_recent_history_and_next_step(tmp_path):
    db_path = str(tmp_path / "fact.db")
    contact = create_contact(
        db_path,
        full_name="周老师",
        relationship_type="mentor",
        importance="high",
        primary_channel="wechat",
        relationship_goal="保持季度同步",
        maintenance_interval_days=15,
        now=datetime(2026, 2, 25, 9, 0, 0),
    )
    record_interaction(
        db_path,
        contact_id=contact["id"],
        channel="wechat",
        summary="汇报了本季度项目进展",
        sentiment="positive",
        occurred_at=datetime(2026, 3, 1, 20, 0, 0),
    )
    record_interaction(
        db_path,
        contact_id=contact["id"],
        channel="wechat",
        summary="约定本周补发合作材料",
        sentiment="neutral",
        follow_up_date="2026-04-02",
        occurred_at=datetime(2026, 3, 27, 12, 0, 0),
    )

    brief = build_contact_brief(
        db_path,
        contact_id=contact["id"],
        now=datetime(2026, 4, 3, 9, 0, 0),
        history_limit=5,
    )

    assert brief["contact"]["id"] == contact["id"]
    assert brief["health"]["relationship_health_level"] == "critical"
    assert "importance_high" in brief["health"]["reasons"]
    assert "follow_up_overdue" in brief["health"]["reasons"]
    assert brief["latest_follow_up"]["follow_up_status"] == "overdue"
    assert brief["recent_interactions"][0]["summary"] == "约定本周补发合作材料"
    assert brief["recommended_next_step"] != ""


def test_create_relationship_review_session_persists_summary_and_queue_snapshot(tmp_path):
    db_path = str(tmp_path / "fact.db")
    contact = create_contact(
        db_path,
        full_name="周总",
        relationship_type="partner",
        importance="high",
        primary_channel="email",
        relationship_goal="推进合作排期",
        now=datetime(2026, 4, 1, 9, 0, 0),
    )

    session = create_relationship_review_session(
        db_path,
        review_type="operator_review",
        summary={"total_contacts": 1, "critical_contacts": 1},
        queue_snapshot=[
            {
                "contact_id": contact["id"],
                "full_name": contact["full_name"],
                "relationship_health_level": "critical",
            }
        ],
        review_markdown="# Snapshot",
        now=datetime(2026, 4, 3, 9, 0, 0),
    )
    loaded = get_relationship_review_session(db_path, session["id"])

    assert loaded["id"] == session["id"]
    assert loaded["status"] == "open"
    assert loaded["review_type"] == "operator_review"
    assert loaded["summary"]["critical_contacts"] == 1
    assert loaded["queue_snapshot"][0]["contact_id"] == contact["id"]
    assert loaded["review_markdown"] == "# Snapshot"


def test_record_relationship_decision_tracks_latest_per_contact_and_blocks_after_close(tmp_path):
    db_path = str(tmp_path / "fact.db")
    contact = create_contact(
        db_path,
        full_name="王总",
        relationship_type="partner",
        importance="high",
        primary_channel="wechat",
        now=datetime(2026, 4, 1, 9, 0, 0),
    )
    session = create_relationship_review_session(
        db_path,
        review_type="operator_review",
        summary={"total_contacts": 1},
        queue_snapshot=[{"contact_id": contact["id"], "full_name": contact["full_name"]}],
        now=datetime(2026, 4, 3, 9, 0, 0),
    )

    first = record_relationship_decision(
        db_path,
        session_id=session["id"],
        contact_id=contact["id"],
        decision="watch",
        note="先观察窗口",
        now=datetime(2026, 4, 3, 9, 5, 0),
    )
    second = record_relationship_decision(
        db_path,
        session_id=session["id"],
        contact_id=contact["id"],
        decision="now",
        note="今天就跟进",
        now=datetime(2026, 4, 3, 9, 10, 0),
    )
    latest = list_relationship_decisions(db_path, session_id=session["id"])
    closed = close_relationship_review_session(
        db_path,
        session_id=session["id"],
        now=datetime(2026, 4, 3, 9, 30, 0),
    )

    assert first["decision"] == "watch"
    assert second["decision"] == "now"
    assert len(latest) == 1
    assert latest[0]["decision"] == "now"
    assert latest[0]["contact_id"] == contact["id"]
    assert latest[0]["note"] == "今天就跟进"
    assert closed["status"] == "closed"

    try:
        record_relationship_decision(
            db_path,
            session_id=session["id"],
            contact_id=contact["id"],
            decision="this_week",
            note="关闭后不应再写入",
            now=datetime(2026, 4, 3, 10, 0, 0),
        )
    except ValueError as exc:
        assert "已关闭" in str(exc)
    else:
        raise AssertionError("expected ValueError after session close")


def test_preview_contact_identity_matches_exact_contact_and_returns_resolution(tmp_path):
    db_path = str(tmp_path / "fact.db")
    contact = create_contact(
        db_path,
        full_name="周总",
        nickname="老周",
        relationship_type="partner",
        importance="high",
        primary_channel="email",
        now=datetime(2026, 4, 1, 9, 0, 0),
    )

    preview = preview_contact_identity(
        db_path,
        full_name="周总",
        primary_channel="email",
        nickname="老周",
    )

    assert preview["resolution"] == "matched_existing"
    assert preview["resolved_contact"]["id"] == contact["id"]
    assert preview["exact_match"]["id"] == contact["id"]
    assert preview["merge_candidates"] == []


def test_list_contact_merge_candidates_flags_same_full_name_duplicates(tmp_path):
    db_path = str(tmp_path / "fact.db")
    first = create_contact(
        db_path,
        full_name="王伟",
        relationship_type="partner",
        importance="high",
        primary_channel="email",
        now=datetime(2026, 4, 1, 9, 0, 0),
    )
    second = create_contact(
        db_path,
        full_name="王伟",
        nickname="王总",
        relationship_type="partner",
        importance="medium",
        primary_channel="wechat",
        now=datetime(2026, 4, 2, 9, 0, 0),
    )

    candidates = list_contact_merge_candidates(
        db_path,
        limit=10,
    )

    assert len(candidates) == 1
    assert {item["id"] for item in candidates[0]["contacts"]} == {first["id"], second["id"]}
    assert "same_full_name" in candidates[0]["reason_codes"]
    assert candidates[0]["recommended_primary_contact_id"] == first["id"]


def test_confirm_contact_merge_moves_histories_decisions_and_future_identity_resolution(tmp_path):
    db_path = str(tmp_path / "fact.db")
    target = create_contact(
        db_path,
        full_name="王伟",
        nickname="王总",
        relationship_type="partner",
        importance="high",
        primary_channel="email",
        relationship_goal="推进合作",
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
    session = create_relationship_review_session(
        db_path,
        review_type="operator_review",
        summary={"total_contacts": 2},
        queue_snapshot=[
            {"contact_id": target["id"], "full_name": target["full_name"]},
            {"contact_id": source["id"], "full_name": source["full_name"]},
        ],
        now=datetime(2026, 4, 3, 9, 0, 0),
    )
    record_relationship_decision(
        db_path,
        session_id=session["id"],
        contact_id=source["id"],
        decision="watch",
        note="先观察",
        now=datetime(2026, 4, 3, 9, 5, 0),
    )

    merged = confirm_contact_merge(
        db_path,
        source_contact_id=source["id"],
        target_contact_id=target["id"],
        now=datetime(2026, 4, 3, 10, 0, 0),
    )
    loaded_source = preview_contact_identity(
        db_path,
        full_name="王总",
        primary_channel="wechat",
    )
    target_interactions = list_interactions(db_path, contact_id=target["id"], limit=10)
    decisions = list_relationship_decisions(db_path, session_id=session["id"])
    session_after = get_relationship_review_session(db_path, session["id"])
    all_contacts = list_contacts(db_path, status="all", limit=10)
    source_after = next(item for item in all_contacts if item["id"] == source["id"])

    assert merged["target_contact"]["id"] == target["id"]
    assert merged["source_contact"]["id"] == source["id"]
    assert target_interactions[0]["contact_id"] == target["id"]
    assert target_interactions[0]["summary"] == "确认周内补发合作细节"
    assert decisions[0]["contact_id"] == target["id"]
    assert session_after["queue_snapshot"][1]["contact_id"] == target["id"]
    assert source_after["status"] == "archived"
    assert source_after["merged_into_contact_id"] == target["id"]
    assert loaded_source["resolution"] == "matched_alias"
    assert loaded_source["resolved_contact"]["id"] == target["id"]
