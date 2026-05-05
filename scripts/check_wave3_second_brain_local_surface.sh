#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TMP_DIR="$(mktemp -d)"
trap 'rm -rf "$TMP_DIR"' EXIT

FACT_DB_PATH="$TMP_DIR/fact.db"
STAGING_DIR="$TMP_DIR/knowledge/staging/topic-research"
mkdir -p "$STAGING_DIR/inbox"

cd "$ROOT_DIR"

FACT_DB_PATH="$FACT_DB_PATH" STAGING_DIR="$STAGING_DIR" uv run python - <<'PY'
import os

from services.app.topic_research import build_topic_research_closeout_bundle, upsert_topic_watchlist
from services.app.topic_research.storage import persist_research_bundle
from solo_agent.control_plane.read_models import topic_research_closeout_bundle_data

fact_db_path = os.environ["FACT_DB_PATH"]
staging_dir = os.environ["STAGING_DIR"]

upsert_topic_watchlist(
    fact_db_path,
    watchlist_set="default",
    topic="AI infra",
    locales=["dual"],
    notes="wave3 smoke",
)
persist_research_bundle(
    fact_db_path,
    {
        "run_id": "20260410-220000-monthly-topic-landscape-default",
        "parent_run_id": "",
        "topic": "monthly-landscape:default",
        "locale": "dual",
        "run_type": "monthly_topic_landscape",
        "watchlist_set": "default",
        "window_days": 30,
        "depth": "standard",
        "delivery_mode": "kb_only",
        "status": "ok",
        "summary": {"topic_count": 1},
        "report_json": {},
        "report_markdown": "# Topic Research Report",
        "source_run_ids": ["20260410-210000-manual-topic-research"],
        "findings": [
            {
                "finding_id": "finding-1",
                "topic": "monthly-landscape:default",
                "locale": "dual",
                "platform": "hackernews",
                "title": "AI infra remains a monthly priority",
                "summary": "Monthly replay still surfaces durable infra demand.",
                "url": "https://example.com/monthly-1",
                "score": 91,
                "source": "Hacker News",
                "relevance": "high",
                "rank_index": 1,
            }
        ],
        "kb_candidates": [
            {
                "candidate_id": "candidate-1",
                "finding_id": "finding-1",
                "topic": "monthly-landscape:default",
                "locale": "dual",
                "title": "AI infra remains a monthly priority",
                "summary": "Monthly replay still surfaces durable infra demand.",
                "url": "https://example.com/monthly-1",
                "status": "staged",
                "staging_path": os.path.join(staging_dir, "inbox", "candidate-1.md"),
                "payload": {"score": 91},
            }
        ],
    },
)

bundle = build_topic_research_closeout_bundle(
    fact_db_path,
    run_id="20260410-220000-monthly-topic-landscape-default",
    watchlist_set="default",
    min_task_score=80,
    preview_limit=5,
    history_limit=5,
)
assert bundle["status"] == "ok"
assert bundle["taskforge_preview"]["mode"] == "preview"
assert bundle["taskforge_preview"]["summary"]["selected_count"] == 1
assert bundle["monthly_replay"]["items"][0]["replay_key"] == "default:dual:30"

payload = topic_research_closeout_bundle_data(
    fact_db_path,
    run_id="20260410-220000-monthly-topic-landscape-default",
    watchlist_set="default",
)
assert payload["shared_contract"]["contract_name"] == "topic_research_closeout_bundle_v1"
assert payload["operator_surface"]["tool_name"] == "topic_research_closeout_bundle"

print("[OK] wave3 second brain local surface passed")
PY
