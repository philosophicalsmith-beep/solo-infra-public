"""Tests for CLI shadow parent helpers."""

import solo_agent.interfaces.cli_shadow_parent as cli_shadow_parent


def test_render_shadow_serial_summary_includes_parent_sections():
    rendered = cli_shadow_parent.render_shadow_serial_summary(
        parent_run_id="parent-run-1",
        summary={
            "requested_batch_count": 2,
            "executed_batch_count": 2,
            "completed_batch_count": 2,
            "window_event_count": 120,
            "planned_batch_count": 3,
            "cumulative_token_input": 3000,
            "cumulative_token_output": 300,
            "stopped_reason": "planned_batches_exhausted",
        },
        batches=[
            {
                "batch_index": 1,
                "child_run_id": "parent-run-1-batch-01",
                "event_count": 50,
                "preview_item_count": 7,
                "handoff_item_count": 1,
                "health_state": "stable",
                "error": "",
            }
        ],
        commit_summary={
            "publish_limit": 10,
            "publish_ready": True,
            "publish_health_state": "watch",
            "planned_batch_count": 3,
            "selected_batch_count": 2,
            "final_event_count": 2,
            "would_publish_count": 1,
            "publish_deferred_count": 1,
            "readback_ready": True,
            "readback_health_state": "watch",
            "settlement_ready": True,
            "settlement_health_state": "watch",
            "archive_ready": True,
            "archive_health_state": "watch",
            "published_settle_event_count": 1,
            "deferred_settle_event_count": 1,
            "published_readback_article_count": 2,
            "deferred_readback_article_count": 1,
            "published_archive_count": 1,
            "deferred_archive_count": 0,
            "health_state": "watch",
            "failure_stage": "",
            "commit_ready": True,
            "health_signals": ["child_batch_watch_present"],
        },
        parent_publish_result={"status": "applied", "delivery_mode": "telegram_only"},
        parent_archive_result={"status": "applied", "delivery_mode": "published_events_only_parent_staging"},
    )

    assert "已完成 daily shadow 串行预演：parent-run-1" in rendered
    assert "父级 commit 影子评估" in rendered
    assert "父级真实发布" in rendered
    assert "telegram_only" in rendered
    assert "父级真实 archive" in rendered
    assert "published_events_only_parent_staging" in rendered


def test_maybe_apply_parent_publish_sends_telegram_only(tmp_path):
    sent = {}
    recorded = {}

    result = cli_shadow_parent.maybe_apply_parent_publish(
        fact_db_path=str(tmp_path / "fact.db"),
        parent_run_id="parent-run-serial",
        commit_plan={
            "summary": {
                "publish_ready": True,
                "publish_preview_text": "高关注（1）\n- [90] 苹果英国年龄验证",
            },
            "published_articles": [{"id": "a1", "title": "苹果英国年龄验证"}],
        },
        config={"telegram": {"bot_token": "bot", "chat_id": "chat"}},
        apply_parent_publish=True,
        handlers={
            "send_message": lambda bot_token, chat_id, message: sent.update(
                {"bot_token": bot_token, "chat_id": chat_id, "message": message}
            ),
            "mark_shadow_daily_commit_publish_result": lambda db_path, parent_run_id, **kwargs: recorded.update(
                {"db_path": db_path, "parent_run_id": parent_run_id, **kwargs}
            ),
        },
    )

    assert result is not None
    assert result["status"] == "applied"
    assert sent["bot_token"] == "bot"
    assert sent["chat_id"] == "chat"
    assert "苹果英国年龄验证" in sent["message"]
    assert recorded["commit_status"] == "published_telegram_only"


def test_maybe_apply_parent_readback_marks_published_selection_only(tmp_path):
    captured = {}

    result = cli_shadow_parent.maybe_apply_parent_readback(
        fact_db_path=str(tmp_path / "fact.db"),
        parent_run_id="parent-run-serial",
        commit_plan={
            "summary": {"readback_ready": True},
            "items": [
                {
                    "publish_selected": True,
                    "settlement_decision": "would_settle",
                    "planned_readback_article_ids": ["a1", "a2"],
                },
                {
                    "publish_selected": False,
                    "settlement_decision": "would_settle",
                    "planned_readback_article_ids": ["a3"],
                },
            ],
        },
        config={"freshrss": {"url": "http://rss.local", "user": "u", "api_password": "p"}},
        apply_parent_readback=True,
        parent_publish_result={"status": "applied"},
        handlers={
            "get_auth_token": lambda base_url, user, api_password: "token",
            "mark_articles_as_read": lambda base_url, token, article_ids: captured.setdefault("read", list(article_ids)) or len(article_ids),
            "mark_shadow_daily_commit_readback_result": lambda db_path, parent_run_id, **kwargs: captured.update(
                {"db_path": db_path, "parent_run_id": parent_run_id, **kwargs}
            ),
        },
    )

    assert result is not None
    assert result["status"] == "applied"
    assert captured["read"] == ["a1", "a2"]
    assert captured["commit_status"] == "published_and_readback_applied"


def test_maybe_apply_parent_archive_exports_to_parent_staging(tmp_path):
    exported = {}
    recorded = {}

    result = cli_shadow_parent.maybe_apply_parent_archive(
        fact_db_path=str(tmp_path / "fact.db"),
        parent_run_id="parent-run-serial",
        commit_plan={
            "summary": {"archive_ready": True},
            "published_archive_records": [{"article_id": "a1", "title": "苹果英国年龄验证"}],
        },
        config={"daily_commit": {"parent_archive_staging_dir": str(tmp_path / "parent-staging")}},
        apply_parent_archive=True,
        parent_publish_result={"status": "applied"},
        parent_readback_result={"status": "applied"},
        parent_settlement_result={"status": "applied"},
        handlers={
            "export_archives": lambda run_id, records, staging_dir: [
                {
                    "article_id": record["article_id"],
                    "staging_path": f"{staging_dir}/inbox/{run_id}__{record['article_id']}.md",
                    "status": "exported",
                    "error_message": "",
                }
                for record in records
            ],
            "attach_replay_context": lambda failed_exports, replay_results: [
                {**replay_results[index], "payload": failed_exports[index]["payload"]}
                for index in range(len(replay_results))
            ],
            "record_archive_exports": lambda db_path, run_id, exports: exported.update(
                {"db_path": db_path, "run_id": run_id, "exports": exports}
            ),
            "mark_shadow_daily_commit_archive_result": lambda db_path, parent_run_id, **kwargs: recorded.update(
                {"db_path": db_path, "parent_run_id": parent_run_id, **kwargs}
            ),
        },
    )

    assert result is not None
    assert result["status"] == "applied"
    assert result["exported_count"] == 1
    assert exported["run_id"] == "parent-run-serial"
    assert exported["exports"][0]["payload"]["article_id"] == "a1"
    assert recorded["commit_status"] == "archive_applied_shadow_kb_pending"