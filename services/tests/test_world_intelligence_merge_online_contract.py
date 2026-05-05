from __future__ import annotations

import json
import sqlite3

from services.app.world_intelligence_build import execute_world_intelligence_build
from services.app.world_intelligence_ingest import connect_world_intelligence_db, init_world_intelligence_tables, record_world_intel_raw_items


def _seed_single_story(db_path: str, *, source_item_id: str, title: str, url: str) -> None:
    init_world_intelligence_tables(db_path)
    record_world_intel_raw_items(
        db_path,
        run_id=f"raw-{source_item_id}",
        source_name="legacy_feed",
        items=[
            {
                "source_item_id": source_item_id,
                "source_type": "legacy_feed",
                "title_original": title,
                "snippet_original": "merge online contract seed",
                "url": url,
                "publisher": "Reuters",
                "language": "English",
                "published_at": "2026-04-24T08:00:00Z",
                "raw_payload": {},
            }
        ],
    )


def _default_classify(_item):
    return {
        "main_category": "科技",
        "topic_tags": ["AI"],
        "classification_confidence": 0.92,
        "title_cn": "OpenAI 智能体部署扩大",
    }


def _default_importance(_item):
    return {
        "importance_judgement": "medium",
        "why_included": "在线 merge 合同验证",
        "summary_cn": "该事件显示 OpenAI 正在扩大智能体部署范围。",
    }


def _seed_existing_event(
    db_path: str,
    *,
    event_id: str,
    story_key: str,
    title_cn: str,
    event_version: int = 1,
) -> None:
    init_world_intelligence_tables(db_path)
    with connect_world_intelligence_db(db_path) as conn:
        conn.execute(
            """
            INSERT INTO world_intel_events (
                event_id, run_id, story_key, window_start, window_end,
                title_cn, title_original, summary_cn, main_category, topic_tags_json,
                source_count, rough_authority_count, importance_judgement, continuity_state,
                why_included, classification_confidence, merge_confidence,
                source_mix_json, rank_bucket, rank_tuple_json, read_state, attention_state,
                first_seen_at, last_seen_at, last_material_update_at, material_update_reason,
                last_read_at, read_version, active_in_window, window_bucket_day,
                window_bucket_week, window_bucket_month, created_at, primary_geo,
                event_version, merged_into_event_id, governance_state
            ) VALUES (
                ?, 'seed-run', ?, '2026-04-23T08:00:00Z', '2026-04-23T09:00:00Z',
                ?, ?, 'seed summary', '科技', '["AI"]',
                1, 1, 'medium', 'new',
                '', 0.9, 0.9,
                '["legacy_feed"]', 'mid', '[]', 'unread', 'fresh',
                '2026-04-23T08:00:00Z', '2026-04-23T09:00:00Z', '2026-04-23T09:00:00Z', 'new_event',
                '', 0, 1, '2026-04-23',
                '2026-W17', '2026-04', '2026-04-23T08:00:00Z', '',
                ?, '', 'stable'
            )
            """,
            (
                event_id,
                story_key,
                title_cn,
                title_cn,
                event_version,
            ),
        )
        conn.commit()


def test_ambiguous_merge_no_longer_requeues_story(tmp_path):
    db_path = str(tmp_path / "fact.db")
    _seed_single_story(
        db_path,
        source_item_id="merge-ambiguous-1",
        title="OpenAI broadens agent tooling rollout",
        url="https://example.com/merge-ambiguous-1",
    )

    report = execute_world_intelligence_build(
        db_path,
        since_hours=24,
        now="2026-04-24T12:00:00Z",
        classify_fn=_default_classify,
        importance_fn=_default_importance,
        merge_decision_fn=lambda event, candidates: {
            "decision": "new_thread",
            "target_event_id": "",
            "used_cloud": False,
            "queue_for_cloud_retry": True,
            "governance_required": True,
            "governance_reason": "ambiguous_merge",
        },
    )

    processor_report = dict(report["processor_report"])
    assert int(processor_report["retry_scheduled_count"]) == 0
    assert int(processor_report["merge_cloud_retry_scheduled_count"]) == 0
    assert int(processor_report["processed_event_count"]) >= 1

    with sqlite3.connect(db_path) as conn:
        row = conn.execute(
            """
            SELECT job_type, payload_json
            FROM world_intel_governance_jobs
            ORDER BY created_at DESC
            LIMIT 1
            """
        ).fetchone()
    assert row is not None
    assert str(row[0] or "") == "event_governance"
    payload = json.loads(str(row[1] or "{}"))
    assert str(payload.get("reason") or "") == "ambiguous_merge"


def test_merge_timeout_falls_back_to_provisional_output_instead_of_story_retry(tmp_path):
    db_path = str(tmp_path / "fact.db")
    _seed_single_story(
        db_path,
        source_item_id="merge-timeout-1",
        title="OpenAI broadens model launch windows",
        url="https://example.com/merge-timeout-1",
    )

    report = execute_world_intelligence_build(
        db_path,
        since_hours=24,
        now="2026-04-24T12:00:00Z",
        classify_fn=_default_classify,
        importance_fn=_default_importance,
        merge_decision_fn=lambda event, candidates: {
            "decision": "new_thread",
            "target_event_id": "",
            "used_cloud": False,
            "attempted_cloud": True,
            "cloud_error_kind": "merge_timeout",
            "queue_for_cloud_retry": False,
            "governance_required": True,
            "governance_reason": "timeout_fallback",
        },
    )

    processor_report = dict(report["processor_report"])
    assert int(processor_report["retry_scheduled_count"]) == 0
    assert int(processor_report["merge_cloud_retry_scheduled_count"]) == 0
    assert int(processor_report["processed_event_count"]) >= 1

    with sqlite3.connect(db_path) as conn:
        row = conn.execute(
            """
            SELECT job_type, payload_json
            FROM world_intel_governance_jobs
            ORDER BY created_at DESC
            LIMIT 1
            """
        ).fetchone()
    assert row is not None
    assert str(row[0] or "") == "event_governance"
    payload = json.loads(str(row[1] or "{}"))
    assert str(payload.get("reason") or "") == "timeout_fallback"


def test_outer_merge_timeout_falls_back_to_governance_instead_of_story_retry(tmp_path, monkeypatch):
    db_path = str(tmp_path / "fact.db")
    _seed_single_story(
        db_path,
        source_item_id="merge-timeout-outer-1",
        title="OpenAI broadens model launch governance",
        url="https://example.com/merge-timeout-outer-1",
    )

    def _raise_timeout(*_args, **_kwargs):
        raise TimeoutError("merge request timeout")

    monkeypatch.setattr(
        "services.app.world_intelligence_build.retrieve_merge_candidates",
        _raise_timeout,
    )

    report = execute_world_intelligence_build(
        db_path,
        since_hours=24,
        now="2026-04-24T12:00:00Z",
        classify_fn=_default_classify,
        importance_fn=_default_importance,
    )

    processor_report = dict(report["processor_report"])
    assert int(processor_report["retry_scheduled_count"]) == 0
    assert int(processor_report["merge_cloud_retry_scheduled_count"]) == 0
    assert int(processor_report["processed_event_count"]) >= 1

    with sqlite3.connect(db_path) as conn:
        event_row = conn.execute(
            """
            SELECT governance_state, merged_into_event_id
            FROM world_intel_events
            ORDER BY created_at DESC
            LIMIT 1
            """
        ).fetchone()
        job_row = conn.execute(
            """
            SELECT job_type, payload_json
            FROM world_intel_governance_jobs
            ORDER BY created_at DESC
            LIMIT 1
            """
        ).fetchone()

    assert event_row == ("provisional", "")
    assert job_row is not None
    assert str(job_row[0] or "") == "event_governance"
    payload = json.loads(str(job_row[1] or "{}"))
    assert str(payload.get("reason") or "") == "cloud_merge_fallback"


def test_online_new_thread_always_persists_provisional_state_and_enqueues_governance(tmp_path, monkeypatch):
    db_path = str(tmp_path / "fact.db")
    _seed_single_story(
        db_path,
        source_item_id="merge-provisional-1",
        title="OpenAI broadens agent tooling rollout",
        url="https://example.com/merge-provisional-1",
    )
    monkeypatch.setattr(
        "services.app.world_intelligence_build.assess_world_intelligence_localization",
        lambda **_kwargs: {"ready": True, "reason": ""},
    )

    report = execute_world_intelligence_build(
        db_path,
        since_hours=24,
        now="2026-04-24T12:00:00Z",
        classify_fn=_default_classify,
        importance_fn=_default_importance,
        merge_decision_fn=lambda event, candidates: {
            "decision": "new_thread",
            "target_event_id": "",
            "used_cloud": False,
        },
    )

    with sqlite3.connect(db_path) as conn:
        row = conn.execute(
            """
            SELECT governance_state, event_version, merged_into_event_id
            FROM world_intel_events
            ORDER BY created_at DESC
            LIMIT 1
            """
        ).fetchone()
        governance_job_count = conn.execute(
            """
            SELECT count(*)
            FROM world_intel_governance_jobs
            WHERE event_id = (
                SELECT event_id
                FROM world_intel_events
                ORDER BY created_at DESC
                LIMIT 1
            )
            """
        ).fetchone()

    assert int(report["processor_report"]["processed_event_count"]) == 1
    assert row == ("provisional", 1, "")
    assert governance_job_count == (1,)


def test_online_upsert_bumps_event_version_when_existing_event_is_updated(tmp_path, monkeypatch):
    db_path = str(tmp_path / "fact.db")
    _seed_single_story(
        db_path,
        source_item_id="merge-version-bump-1",
        title="OpenAI broadens enterprise agent rollout",
        url="https://example.com/merge-version-bump-1",
    )
    _seed_existing_event(
        db_path,
        event_id="wi_existing",
        story_key="story-existing",
        title_cn="OpenAI 企业智能体部署",
        event_version=1,
    )
    monkeypatch.setattr(
        "services.app.world_intelligence_build.assess_world_intelligence_localization",
        lambda **_kwargs: {"ready": True, "reason": ""},
    )

    report = execute_world_intelligence_build(
        db_path,
        since_hours=24,
        now="2026-04-24T12:00:00Z",
        classify_fn=_default_classify,
        importance_fn=_default_importance,
        merge_decision_fn=lambda event, candidates: {
            "decision": "incremental_update",
            "target_event_id": "wi_existing",
            "used_cloud": False,
        },
    )

    with sqlite3.connect(db_path) as conn:
        row = conn.execute(
            """
            SELECT event_version, governance_state
            FROM world_intel_events
            WHERE event_id = 'wi_existing'
            """
        ).fetchone()
        governance_job_count = conn.execute(
            """
            SELECT count(*)
            FROM world_intel_governance_jobs
            WHERE event_id = 'wi_existing'
            """
        ).fetchone()

    assert int(report["processor_report"]["processed_event_count"]) == 1
    assert row == (2, "provisional")
    assert governance_job_count == (1,)


def test_online_merge_contract_does_not_call_default_cloud_merge_when_fast_path_is_ambiguous(tmp_path, monkeypatch):
    db_path = str(tmp_path / "fact.db")
    _seed_single_story(
        db_path,
        source_item_id="merge-no-cloud-1",
        title="OpenAI broadens enterprise agent rollout",
        url="https://example.com/merge-no-cloud-1",
    )
    candidate = {
        "event_id": "wi-existing",
        "story_key": "story-existing",
        "title_cn": "OpenAI 企业智能体部署",
        "title_original": "OpenAI expands enterprise agent deployment",
        "summary_cn": "既有事件摘要",
        "main_category": "科技",
        "topic_tags": ["AI"],
        "merge_score": 8.2,
        "source_count": 2,
        "is_near_field": True,
        "alias_story_hit": False,
        "alias_title_hit": False,
        "candidate_recall_reason": "event_snapshot",
        "recent_titles": ["OpenAI expands enterprise agent deployment"],
        "last_seen_at": "2026-04-24T07:00:00Z",
    }

    def _fail_if_called(*_args, **_kwargs):
        raise AssertionError("default_world_intelligence_merge_decision should not be called for ambiguous online merge")

    monkeypatch.setattr(
        "services.app.world_intelligence_build.default_world_intelligence_merge_decision",
        _fail_if_called,
    )
    monkeypatch.setattr(
        "services.app.world_intelligence_build.retrieve_merge_candidates",
        lambda *_args, **_kwargs: [dict(candidate)],
    )
    monkeypatch.setattr(
        "services.app.world_intelligence_build._select_deterministic_merge_fast_path",
        lambda *_args, **_kwargs: None,
    )

    report = execute_world_intelligence_build(
        db_path,
        since_hours=24,
        now="2026-04-24T12:00:00Z",
        classify_fn=_default_classify,
        importance_fn=_default_importance,
    )

    processor_report = dict(report["processor_report"])
    assert int(processor_report["processed_event_count"]) >= 1
    assert int(processor_report["llm_merge_cloud_used_count"]) == 0
    assert int(processor_report["merge_cloud_retry_scheduled_count"]) == 0

    with sqlite3.connect(db_path) as conn:
        event_row = conn.execute(
            """
            SELECT governance_state
            FROM world_intel_events
            ORDER BY created_at DESC
            LIMIT 1
            """
        ).fetchone()
        job_row = conn.execute(
            """
            SELECT count(*)
            FROM world_intel_governance_jobs
            """
        ).fetchone()

    assert event_row == ("provisional",)
    assert job_row == (1,)
