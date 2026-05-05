#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TMP_DIR="$(mktemp -d)"
FACT_DB_PATH="${TMP_DIR}/fact.db"
export FACT_DB_PATH

cd "${ROOT_DIR}"
PYTHONPATH=services/src:solo-agent/src uv run python - <<'PY'
import os

from services.app.world_intelligence_archive import export_world_intelligence_archive
from services.app.world_intelligence_build import execute_world_intelligence_build
from services.app.world_intelligence_frontdoor import build_world_intelligence_frontdoor_from_db
from services.app.world_intelligence_ingest import init_world_intelligence_tables, record_world_intel_raw_items
from services.app.world_intelligence_read_state import mark_event_read

db_path = os.environ["FACT_DB_PATH"]
init_world_intelligence_tables(db_path)
record_world_intel_raw_items(
    db_path,
    run_id="wi-raw-smoke",
    source_name="cn_wire",
    items=[
        {
            "source_item_id": "smoke-1",
            "source_type": "cn_wire",
            "title_original": "OpenAI launches new agent tooling",
            "snippet_original": "A new agent protocol is released.",
            "url": "https://example.com/a",
            "publisher": "Reuters",
            "language": "English",
            "published_at": "2026-04-14T00:00:00Z",
            "raw_payload": {"title": "OpenAI launches new agent tooling"},
        },
        {
            "source_item_id": "smoke-2",
            "source_type": "cn_wire",
            "title_original": "OpenAI launches new agent tooling",
            "snippet_original": "Another report confirms the new agent protocol.",
            "url": "https://example.com/b",
            "publisher": "BBC",
            "language": "English",
            "published_at": "2026-04-14T00:10:00Z",
            "raw_payload": {"title": "OpenAI launches new agent tooling"},
        },
        {
            "source_item_id": "smoke-3",
            "source_type": "cn_wire",
            "title_original": "Mystery global event remains unclear",
            "snippet_original": "Ambiguous signal that should stay in review queue.",
            "url": "https://example.com/c",
            "publisher": "Example",
            "language": "English",
            "published_at": "2026-04-14T01:00:00Z",
            "raw_payload": {"title": "Mystery global event remains unclear"},
        },
    ],
)

def classify_fn(item):
    title = str(item.get("title_original", ""))
    if "Mystery" in title:
        return {
            "main_category": "国际",
            "topic_tags": ["外交"],
            "classification_confidence": 0.4,
            "title_cn": "全球局势出现待核实异常信号",
            "summary_cn": "该事件线索仍然模糊，暂时保留在人工复核队列中。",
        }
    return {
        "main_category": "科技",
        "topic_tags": ["AI", "平台"],
        "classification_confidence": 0.88,
        "title_cn": "OpenAI 发布新一代智能体工具链",
        "summary_cn": "OpenAI 推出新一代智能体协议与工具链，相关生态正在快速跟进。",
    }

bundle = execute_world_intelligence_build(
    db_path,
    since_hours=24,
    now="2026-04-14T08:00:00Z",
    classify_fn=classify_fn,
    importance_fn=lambda item: {
        "importance_judgement": "high" if int(item.get("source_count", 0)) >= 2 else "medium",
        "why_included": "多源确认后的结构性变化" if int(item.get("source_count", 0)) >= 2 else "待观察事件",
        "summary_cn": "过去24小时内值得关注的世界事件",
    },
)

assert bundle["categories"], bundle
assert bundle["categories"][0]["events"][0]["source_count"] == 2, bundle
assert bundle["categories"][0]["events"][0]["continuity_state"] in {"new", "continuing", "turning"}, bundle
assert bundle["categories"][0]["events"][0]["sources"][0]["url"], bundle
assert bundle["classification_review_queue"], bundle
assert bundle["quality_report"]["coverage_status_by_category"]["政治"] == "possibly_coverage_gap", bundle
assert bundle["summary"]["unread_count"] >= 1, bundle
assert bundle["priority_queue"][0]["frontdoor_state"] == "未读", bundle
assert bundle["frontdoor_quality_gate"]["status"] == "passed", bundle

event_id = bundle["top_events"][0]["event_id"]
mark_event_read(db_path, event_id=event_id, read_at="2026-04-14T08:05:00Z")
frontdoor = build_world_intelligence_frontdoor_from_db(
    db_path,
    since_hours=24,
    now="2026-04-14T08:05:00Z",
)
read_event = next(item for item in frontdoor["read_archive"] if item["event_id"] == event_id)
assert read_event["frontdoor_state"] == "已读", frontdoor

record_world_intel_raw_items(
    db_path,
    run_id="wi-raw-smoke-2",
    source_name="cn_wire",
    items=[
        {
            "source_item_id": "smoke-4",
            "source_type": "cn_wire",
            "title_original": "OpenAI launches new agent tooling with partner backing",
            "snippet_original": "Reuters confirms a wider rollout.",
            "url": "https://example.com/d",
            "publisher": "Reuters",
            "language": "English",
            "published_at": "2026-04-14T09:00:00Z",
            "raw_payload": {"title": "OpenAI launches new agent tooling with partner backing"},
        }
    ],
)
bundle_after_update = execute_world_intelligence_build(
    db_path,
    since_hours=24,
    now="2026-04-14T10:00:00Z",
    classify_fn=classify_fn,
    importance_fn=lambda item: {
        "importance_judgement": "high",
        "why_included": "多源确认后的结构性变化",
        "summary_cn": "过去24小时内值得关注的世界事件",
    },
    merge_decision_fn=lambda event, candidates: {
        "decision": "incremental_update",
        "target_event_id": event_id,
    },
)
assert bundle_after_update["priority_queue"][0]["frontdoor_state"] == "增量", bundle_after_update

archive = export_world_intelligence_archive(db_path, period_type="week", period_key="2026-W16")
assert archive["top_events"], archive
print("world intelligence local smoke: PASS")
PY
