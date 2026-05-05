"""Mail triage status bundle tests."""

from __future__ import annotations

import json
from datetime import UTC, datetime

import services.app.mail_triage_status_bundle as bundle_module
from services.app.mail_triage_status_bundle import build_mail_triage_status_bundle


def test_build_mail_triage_status_bundle_summarizes_reply_needed_and_preview_actions(tmp_path):
    fixture_dir = tmp_path / "mail"
    fixture_dir.mkdir(parents=True, exist_ok=True)
    (fixture_dir / "inbox.json").write_text(
        json.dumps(
            [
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
            ],
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )

    bundle = build_mail_triage_status_bundle(
        db_path=str(tmp_path / "fact.db"),
        source="fixture",
        fixture_dir=str(fixture_dir),
        now=datetime(2026, 4, 10, 10, 0, 0),
    )

    assert bundle["status"] == "ok"
    assert bundle["surface"] == "mail_triage"
    assert bundle["write_mode"] == "preview_only"
    assert bundle["summary"]["message_count"] == 2
    assert bundle["summary"]["reply_needed_count"] == 1
    assert bundle["summary"]["park_count"] == 1
    assert bundle["summary"]["written_count"] == 0
    assert bundle["triage_results"][0]["triage_decision"] == "reply_needed"
    assert bundle["action_candidates"][0]["target_surface"] == "attention_triage"
    assert bundle["recommended_next_steps"][0]["tool_name"] == "mail_triage_status_bundle"


def test_build_mail_triage_status_bundle_degrades_when_fixture_dir_missing(tmp_path):
    bundle = build_mail_triage_status_bundle(
        db_path=str(tmp_path / "fact.db"),
        source="fixture",
        fixture_dir="",
        now=datetime(2026, 4, 10, 10, 5, 0),
    )

    assert bundle["status"] == "unavailable"
    assert bundle["reason"] == "fixture_dir_not_configured"
    assert bundle["surface"] == "mail_triage"
    assert bundle["summary"]["message_count"] == 0
    assert bundle["triage_results"] == []


def test_build_mail_triage_status_bundle_degrades_when_interests_profile_missing(tmp_path):
    fixture_dir = tmp_path / "mail"
    fixture_dir.mkdir(parents=True, exist_ok=True)
    (fixture_dir / "inbox.json").write_text(
        json.dumps(
            [
                {
                    "from": "maintainer@example.com",
                    "subject": "AI Agent rollout",
                    "snippet": "Need to confirm Python deploy plan before Friday deadline.",
                    "received_at": "2026-04-10T09:15:00",
                    "is_unread": True,
                    "thread_id": "thread-agent-1",
                }
            ],
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )

    bundle = build_mail_triage_status_bundle(
        db_path=str(tmp_path / "fact.db"),
        source="fixture",
        fixture_dir=str(fixture_dir),
        interests_path=str(tmp_path / "missing-interests.yaml"),
        now=datetime(2026, 4, 10, 10, 10, 0),
    )

    assert bundle["status"] == "unavailable"
    assert bundle["reason"] == "interests_profile_unavailable"
    assert bundle["surface"] == "mail_triage"
    assert bundle["summary"]["message_count"] == 0


def test_build_mail_triage_status_bundle_uses_utc_now_when_now_not_provided(tmp_path, monkeypatch):
    class FakeDateTime:
        @classmethod
        def now(cls, tz=None):
            if tz is UTC:
                return datetime(2026, 4, 10, 14, 0, 0, tzinfo=UTC)
            return datetime(2026, 4, 10, 22, 0, 0)

    monkeypatch.setattr(bundle_module, "datetime", FakeDateTime)

    bundle = build_mail_triage_status_bundle(
        db_path=str(tmp_path / "fact.db"),
        source="fixture",
        fixture_dir="",
    )

    assert bundle["generated_at"] == "2026-04-10T14:00:00+00:00"
