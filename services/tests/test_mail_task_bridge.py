"""Mail triage bridge tests."""

from __future__ import annotations

import json
from datetime import datetime

from services.app.mail_task_bridge import execute
from services.taskforge.attention_triage import list_triage_items


def test_mail_task_bridge_triages_latest_thread_messages_and_writes_high_signal_items(tmp_path):
    db_path = str(tmp_path / "fact.db")
    fixture_dir = tmp_path / "mail"
    fixture_dir.mkdir(parents=True, exist_ok=True)
    fixture_path = fixture_dir / "inbox.json"
    fixture_path.write_text(
        json.dumps(
            [
                {
                    "from": "maintainer@example.com",
                    "subject": "AI Agent rollout",
                    "snippet": "Need to review the initial rollout draft.",
                    "received_at": "2026-04-10T08:30:00",
                    "is_unread": True,
                    "thread_id": "thread-agent-1",
                },
                {
                    "from": "maintainer@example.com",
                    "subject": "AI Agent rollout",
                    "snippet": "Need to confirm Python deploy plan before Friday deadline.",
                    "received_at": "2026-04-10T09:15:00",
                    "is_unread": True,
                    "thread_id": "thread-agent-1",
                },
                {
                    "from": "alerts@example.com",
                    "subject": "ETF watchlist note",
                    "snippet": "美股 ETF watchlist update for later review.",
                    "received_at": "2026-04-10T09:00:00",
                    "is_unread": True,
                    "thread_id": "thread-etf-1",
                },
                {
                    "from": "community@example.com",
                    "subject": "Local sports meetup",
                    "snippet": "Sharing photos from yesterday.",
                    "received_at": "2026-04-10T07:00:00",
                    "is_unread": True,
                    "thread_id": "thread-social-1",
                },
            ],
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )

    result = execute(
        db_path,
        source="fixture",
        fixture_dir=str(fixture_dir),
        interests_path="profiles/interests.yaml",
        now=datetime(2026, 4, 10, 10, 0, 0),
    )

    email_triage_items = list_triage_items(db_path, source_type="email", limit=10)

    assert result["summary"]["message_count"] == 3
    assert result["summary"]["reply_needed_count"] == 1
    assert result["summary"]["park_count"] == 1
    assert result["summary"]["discard_count"] == 1
    assert result["summary"]["written_count"] == 1
    assert result["triage_results"][0]["thread_id"] == "thread-agent-1"
    assert result["triage_results"][0]["triage_decision"] == "reply_needed"
    assert result["triage_results"][0]["signal_strength"] >= 0.55
    assert result["triage_results"][1]["triage_decision"] == "park"
    assert result["triage_results"][2]["triage_decision"] == "discard"
    assert result["action_candidates"][0]["recommended_action"] == "reply_needed"
    assert result["action_candidates"][0]["target_surface"] == "attention_triage"
    assert result["action_candidates"][1]["recommended_action"] == "park"
    assert len(email_triage_items) == 1
    assert email_triage_items[0]["title"] == "AI Agent rollout"
    assert email_triage_items[0]["source_ref"] == "thread-agent-1"
    assert email_triage_items[0]["metadata"]["sender"] == "maintainer@example.com"
    assert email_triage_items[0]["metadata"]["triage_decision"] == "reply_needed"
