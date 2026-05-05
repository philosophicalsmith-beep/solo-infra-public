#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TMP_DIR="$(mktemp -d)"
trap 'rm -rf "$TMP_DIR"' EXIT

FACT_DB_PATH="$TMP_DIR/fact.db"
KB_DB_PATH="$TMP_DIR/knowledge_base.db"
ARTIFACT_ROOT="$TMP_DIR/control-plane-artifacts"
STAGING_ROOT="$TMP_DIR/staging"

mkdir -p \
  "$ARTIFACT_ROOT/resume" \
  "$STAGING_ROOT/daily" \
  "$STAGING_ROOT/topic" \
  "$STAGING_ROOT/wiki"

cd "$ROOT_DIR"

cat > "$ARTIFACT_ROOT/resume/latest.json" <<'JSON'
{"contract_name":"control_plane_operator_resume_pack_v1","generated_at":"2026-04-12T12:00:00+0800"}
JSON

KB_DB_PATH="$KB_DB_PATH" FACT_DB_PATH="$FACT_DB_PATH" ARTIFACT_ROOT="$ARTIFACT_ROOT" STAGING_ROOT="$STAGING_ROOT" uv run python - <<'PY'
import os
import sqlite3

from solo_agent.control_plane.read_models import command_center_bundle_data
from solo_agent.control_plane.server import create_control_plane_server


class FakeFastMCP:
    def __init__(self, name: str, instructions: str = ""):
        self.name = name
        self.instructions = instructions
        self.tools = {}

    def tool(self, *, name: str, description: str):
        def decorator(func):
            self.tools[name] = {"description": description, "func": func}
            return func

        return decorator

    def run(self) -> None:
        return None


kb_db_path = os.environ["KB_DB_PATH"]
fact_db_path = os.environ["FACT_DB_PATH"]
artifact_root = os.environ["ARTIFACT_ROOT"]
staging_root = os.environ["STAGING_ROOT"]

conn = sqlite3.connect(kb_db_path)
conn.row_factory = sqlite3.Row
conn.execute(
    """
    CREATE TABLE knowledge_objects (
        id TEXT PRIMARY KEY,
        object_type TEXT NOT NULL,
        title TEXT NOT NULL,
        canonical_text TEXT NOT NULL,
        authority_level TEXT NOT NULL DEFAULT 'compiled',
        confidence TEXT NOT NULL DEFAULT 'mid',
        primary_topic TEXT DEFAULT '',
        facets_json TEXT DEFAULT '{}',
        source_refs_json TEXT DEFAULT '[]',
        status TEXT NOT NULL DEFAULT 'shadow',
        reviewed_by TEXT DEFAULT '',
        reviewed_at TEXT DEFAULT '',
        review_note TEXT DEFAULT '',
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )
    """
)
conn.execute(
    """
    CREATE TABLE knowledge_feedback (
        id TEXT PRIMARY KEY,
        knowledge_id TEXT NOT NULL,
        feedback_type TEXT NOT NULL,
        feedback_text TEXT NOT NULL,
        source_run_id TEXT DEFAULT '',
        created_by TEXT NOT NULL,
        created_at TEXT NOT NULL
    )
    """
)
conn.execute(
    """
    INSERT INTO knowledge_objects (
        id, object_type, title, canonical_text, authority_level, confidence,
        primary_topic, facets_json, source_refs_json, status, reviewed_by,
        reviewed_at, review_note, created_at, updated_at
    )
    VALUES (?, ?, ?, ?, ?, 'mid', ?, '{}', '[]', ?, '', '', '', ?, ?)
    """,
    (
        "claim-1",
        "claim",
        "CLI-first 更稳",
        "CLI-first agent 在可控性上更稳。",
        "compiled",
        "ai-agents",
        "review_pending",
        "2026-04-12T11:50:00+08:00",
        "2026-04-12T11:50:00+08:00",
    ),
)
conn.execute(
    """
    INSERT INTO knowledge_feedback (
        id, knowledge_id, feedback_type, feedback_text, source_run_id, created_by, created_at
    )
    VALUES (?, ?, ?, ?, '', ?, ?)
    """,
    (
        "fb-1",
        "claim-1",
        "wrong_summary",
        "摘要还不够像人话",
        "operator",
        "2026-04-12T11:55:00+08:00",
    ),
)
conn.commit()
conn.close()

runtime_config = {
    "state": {"fact_db": fact_db_path},
    "knowledge_base": {
        "db_path": kb_db_path,
        "telegram_bot_token": "bot-token",
        "telegram_chat_id": "123456",
        "staging_inbox_path": os.path.join(staging_root, "daily"),
        "topic_research_staging_inbox_path": os.path.join(staging_root, "topic"),
        "wiki_staging_inbox_path": os.path.join(staging_root, "wiki"),
    },
}

payload = command_center_bundle_data(
    runtime_config=runtime_config,
    artifact_root=artifact_root,
    principal_id="hermes-bot",
    capability_profile="hermes_operator",
    cockpit_name="hermes_operator",
    session_id="session-hermes-frontdoor-1",
)
assert payload["shared_contract"]["contract_name"] == "command_center_bundle_v1"
assert payload["frontdoor"]["primary_entry"]["tool_name"] == "command_center_bundle"
assert payload["frontdoor"]["today_summary"]["pending_knowledge_reviews"] == 1
assert payload["knowledge_frontdoor"]["summary"]["primary_capture_surface"] == "telegram_share"
assert payload["knowledge_frontdoor"]["review_queue"]["items"][0]["knowledge_id"] == "claim-1"

server = create_control_plane_server(
    fact_db_path=fact_db_path,
    control_plane_artifact_root=artifact_root,
    runtime_config=runtime_config,
    principal_id="hermes-bot",
    capability_profile="hermes_operator",
    cockpit_name="hermes_operator",
    fastmcp_cls=FakeFastMCP,
)
tool_payload = server.tools["command_center_bundle"]["func"](limit=3)
assert tool_payload["frontdoor"]["entrypoints"][1]["tool_name"] == "private_knowledge_base_search"
assert tool_payload["knowledge_frontdoor"]["capture_surfaces"][0]["surface"] == "telegram_share"

print("[OK] wave8 hermes frontdoor local surface passed")
PY
