from __future__ import annotations

import json

from services.app.intelligence.build import _prepare_default_classification_map
from services.app.world_intelligence_governance_contract import apply_world_intel_governance_action
from services.app.world_intelligence_governance_memory import (
    distill_world_intel_governance_memory,
    list_active_world_intel_governance_memories,
    list_world_intel_manual_corrections,
)
from services.app.world_intelligence_ingest import connect_world_intelligence_db, init_world_intelligence_tables


def _seed_event(
    db_path: str,
    *,
    event_id: str,
    title_cn: str,
    event_version: int = 1,
    created_at: str = "2026-04-24T12:00:00Z",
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
                ?, 'test-run', ?, ?, ?, ?, ?, '', '国际', '[]',
                1, 1, 'medium', 'new',
                '', 1.0, 1.0,
                '[]', 'mid', '[]', 'unread', 'fresh',
                ?, ?, ?, '',
                '', 0, 1, '2026-04-24',
                '2026-W17', '2026-04', ?, '',
                ?, '', 'stable'
            )
            """,
            (
                event_id,
                f"story-{event_id}",
                created_at,
                created_at,
                title_cn,
                title_cn,
                created_at,
                created_at,
                created_at,
                created_at,
                event_version,
            ),
        )
        conn.commit()


def test_list_world_intel_manual_corrections_returns_structured_ledger_fields(tmp_path):
    db_path = str(tmp_path / "fact.db")
    _seed_event(db_path, event_id="wi_source", title_cn="来源事件")
    _seed_event(db_path, event_id="wi_target", title_cn="目标事件")

    result = apply_world_intel_governance_action(
        db_path,
        action_type="merge",
        source_event_id="wi_source",
        target_event_id="wi_target",
        expected_source_version=1,
        expected_target_version=1,
        actor="manual",
        idempotency_key="human-1",
        reason="same story",
        candidate_snapshot={"candidate_ids": ["wi_target"]},
        now="2026-04-24T12:00:00Z",
    )

    ledger = list_world_intel_manual_corrections(db_path, limit=1)

    assert result["status"] == "ok"
    assert len(ledger) == 1
    assert ledger[0]["reason"] == "same story"
    assert ledger[0]["candidate_snapshot"]["candidate_ids"] == ["wi_target"]
    assert ledger[0]["before_state"]["source_event_id"] == "wi_source"
    assert ledger[0]["after_state"]["target_event_id"] == "wi_target"


def test_distill_governance_memory_writes_separate_memory_table(tmp_path):
    db_path = str(tmp_path / "fact.db")
    _seed_event(db_path, event_id="wi_source", title_cn="来源事件")
    _seed_event(db_path, event_id="wi_target", title_cn="目标事件")
    apply_world_intel_governance_action(
        db_path,
        action_type="merge",
        source_event_id="wi_source",
        target_event_id="wi_target",
        expected_source_version=1,
        expected_target_version=1,
        actor="manual",
        idempotency_key="human-1",
        reason="same story",
        candidate_snapshot={"candidate_ids": ["wi_target"]},
        now="2026-04-24T12:00:00Z",
    )

    result = distill_world_intel_governance_memory(
        db_path,
        distill_runner=lambda corrections: [
            {
                "memory_kind": "merge_preference",
                "scope_key": "openai|microsoft",
                "summary_text": "涉及 OpenAI 与微软财报时优先拆开公司级事件。",
                "source_correction_ids": [str(corrections[0]["correction_id"])],
            }
        ],
        now="2026-04-24T13:00:00Z",
    )
    memories = list_active_world_intel_governance_memories(db_path, limit=8)

    assert result["memory_written"] == 1
    assert len(memories) == 1
    assert memories[0]["memory_kind"] == "merge_preference"
    assert memories[0]["scope_key"] == "openai|microsoft"
    assert memories[0]["summary_text"] == "涉及 OpenAI 与微软财报时优先拆开公司级事件。"


def test_prepare_default_classification_map_prefers_governance_memory_over_raw_corrections(monkeypatch):
    captured: dict[str, object] = {}

    def _fake_batch_world_intelligence_classification(*, items, config=None, **kwargs):
        captured["config"] = dict(config or {})
        return [
            {
                "main_category": "科技",
                "topic_tags": ["AI"],
                "classification_confidence": 0.95,
                "title_cn": "测试标题",
                "summary_cn": "测试摘要",
                "classification_source": "cloud_model",
            }
            for _ in items
        ]

    monkeypatch.setattr(
        "services.app.intelligence.build.batch_world_intelligence_classification",
        _fake_batch_world_intelligence_classification,
    )

    governance_memory = [
        {
            "memory_id": "wgm_1",
            "memory_kind": "merge_preference",
            "scope_key": "openai",
            "summary_text": "涉及 OpenAI 财报时优先拆开公司级事件。",
            "source_correction_ids": ["corr_1"],
        }
    ]
    prepared, stats = _prepare_default_classification_map(
        story_contexts=[
            {
                "story_key": "story-1",
                "group": {
                    "title_original": "OpenAI posts quarterly results",
                    "snippet_original": "Quarterly results show cloud spending shifts.",
                    "source_count": 1,
                },
            }
        ],
        classification_story_budget=1,
        governance_memory=governance_memory,
    )

    assert stats["attempted_count"] == 1
    assert prepared["story-1"]["classification_source"] == "cloud_model"
    assert captured["config"] == {"governance_memory": governance_memory}
