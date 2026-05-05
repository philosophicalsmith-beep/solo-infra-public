from knowledge_base.store import enqueue_knowledge_inbox_item, init_db

from services.app.knowledge_freshrss_readback import (
    list_failed_knowledge_freshrss_readback,
    mark_consumed_knowledge_freshrss_items_read,
    retry_failed_knowledge_freshrss_readback,
)


def test_mark_consumed_knowledge_freshrss_items_read_marks_archive_items(tmp_path, monkeypatch):
    conn = init_db(str(tmp_path / "knowledge.db"))
    item = enqueue_knowledge_inbox_item(
        conn,
        {
            "source_type": "freshrss_knowledge",
            "source_channel": "freshrss",
            "source_item_id": "entry-1",
            "title": "知识材料",
            "raw_content": "正文",
            "content_hash": "hash-entry-1",
            "provenance": {"freshrss_id": "entry-1", "url": "https://example.com/a"},
        },
    )
    inbox_item = conn.execute("SELECT * FROM knowledge_inbox WHERE id = ?", (item["inbox_id"],)).fetchone()
    calls: list[str] = []

    monkeypatch.setattr(
        "services.app.knowledge_freshrss_readback.resolve_knowledge_freshrss_config",
        lambda: {
            "base_url": "https://rss.example.com",
            "user": "alice",
            "password": "secret",
            "category_label": "知识源订阅",
        },
    )
    monkeypatch.setattr(
        "services.app.knowledge_freshrss_readback.get_auth_token",
        lambda base_url, user, password: "token",
    )
    monkeypatch.setattr(
        "services.app.knowledge_freshrss_readback.mark_article_as_read",
        lambda base_url, token, article_id: calls.append(article_id),
    )

    result = mark_consumed_knowledge_freshrss_items_read(
        conn=conn,
        inbox_items=[dict(inbox_item)],
        stage="triage",
        worker_name="triage-worker",
    )

    assert result["candidate_count"] == 1
    assert result["marked_count"] == 1
    assert calls == ["entry-1"]
    row = conn.execute(
        "SELECT mark_status, route_decision, stage FROM knowledge_freshrss_consumption WHERE source_item_id = ?",
        ("entry-1",),
    ).fetchone()
    assert row[0] == "marked"
    assert row[1] == "archive_only"
    assert row[2] == "triage"
    conn.close()


def test_retry_failed_knowledge_freshrss_readback_retries_failed_rows(tmp_path, monkeypatch):
    conn = init_db(str(tmp_path / "knowledge.db"))
    item = enqueue_knowledge_inbox_item(
        conn,
        {
            "source_type": "freshrss_knowledge",
            "source_channel": "freshrss",
            "source_item_id": "entry-failed",
            "title": "失败材料",
            "raw_content": "正文",
            "content_hash": "hash-entry-failed",
            "provenance": {"freshrss_id": "entry-failed", "url": "https://example.com/failed"},
        },
    )
    inbox_item = conn.execute("SELECT * FROM knowledge_inbox WHERE id = ?", (item["inbox_id"],)).fetchone()

    monkeypatch.setattr(
        "services.app.knowledge_freshrss_readback.resolve_knowledge_freshrss_config",
        lambda: {
            "base_url": "https://rss.example.com",
            "user": "alice",
            "password": "secret",
            "category_label": "知识源订阅",
        },
    )
    monkeypatch.setattr(
        "services.app.knowledge_freshrss_readback.get_auth_token",
        lambda base_url, user, password: "token",
    )
    monkeypatch.setattr(
        "services.app.knowledge_freshrss_readback.mark_article_as_read",
        lambda base_url, token, article_id: (_ for _ in ()).throw(RuntimeError("marker down")),
    )
    first = mark_consumed_knowledge_freshrss_items_read(
        conn=conn,
        inbox_items=[dict(inbox_item)],
        route_decision="archive_only",
        stage="triage",
        worker_name="triage-worker",
    )
    assert first["failed_count"] == 1
    assert len(list_failed_knowledge_freshrss_readback(conn, limit=10)) == 1

    calls: list[str] = []
    monkeypatch.setattr(
        "services.app.knowledge_freshrss_readback.mark_article_as_read",
        lambda base_url, token, article_id: calls.append(article_id),
    )
    result = retry_failed_knowledge_freshrss_readback(conn=conn, limit=10)

    assert result["retry_candidate_count"] == 1
    assert result["marked_count"] == 1
    assert calls == ["entry-failed"]
    rows = list_failed_knowledge_freshrss_readback(conn, limit=10)
    assert rows == []
    conn.close()
