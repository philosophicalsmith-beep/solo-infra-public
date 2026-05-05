"""Attention triage scoring service tests."""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from services.app.attention_triage_scoring import auto_decide_obvious, score_triage_items


def test_high_keyword_match_gets_high_score():
    now = datetime(2026, 4, 7, 12, 0, 0)

    scored = score_triage_items(
        [
            {
                "title": "AI Agent 基础设施发布计划",
                "snippet": "需要确认 Python 自动化接线和上线步骤",
                "source_type": "briefing",
                "created_at": now.isoformat(),
            }
        ],
        interests_path="profiles/interests.yaml",
    )

    assert scored[0]["signal_strength"] >= 0.8


def test_no_match_gets_low_score():
    now = datetime(2026, 4, 7, 12, 0, 0)

    scored = score_triage_items(
        [
            {
                "title": "地方体育赛事回顾",
                "snippet": "主要讨论赛后采访和现场观众反馈",
                "source_type": "manual",
                "created_at": now.isoformat(),
            }
        ],
        interests_path="profiles/interests.yaml",
    )

    assert scored[0]["signal_strength"] <= 0.2


def test_interests_yaml_loaded_correctly():
    now = datetime(2026, 4, 7, 12, 0, 0)

    scored = score_triage_items(
        [
            {
                "title": "ETF 组合再平衡提醒",
                "snippet": "检查美股仓位和量化信号变化",
                "source_type": "email",
                "created_at": now.isoformat(),
            }
        ],
        interests_path="profiles/interests.yaml",
    )

    assert scored[0]["signal_strength"] >= 0.55


def test_auto_decide_promotes_high_score():
    decided = auto_decide_obvious(
        [
            {
                "id": 1,
                "title": "高分项",
                "signal_strength": 0.91,
                "decision": "pending",
            }
        ]
    )

    assert decided[0]["decision"] == "promote"


def test_auto_decide_discards_low_score():
    decided = auto_decide_obvious(
        [
            {
                "id": 2,
                "title": "低分项",
                "signal_strength": 0.05,
                "decision": "pending",
            }
        ]
    )

    assert decided[0]["decision"] == "discard"


def test_middle_range_stays_pending():
    decided = auto_decide_obvious(
        [
            {
                "id": 3,
                "title": "中间项",
                "signal_strength": 0.55,
                "decision": "pending",
            }
        ]
    )

    assert decided[0]["decision"] == "pending"


def test_recency_affects_score():
    recent_now = datetime(2026, 4, 7, 12, 0, 0)
    stale_time = recent_now - timedelta(days=45)

    scored = score_triage_items(
        [
            {
                "title": "AI Agent 路线图更新",
                "snippet": "需要决定 Python 工具链调整",
                "source_type": "briefing",
                "created_at": recent_now.isoformat(),
            },
            {
                "title": "AI Agent 路线图更新",
                "snippet": "需要决定 Python 工具链调整",
                "source_type": "briefing",
                "created_at": stale_time.isoformat(),
            },
        ],
        interests_path="profiles/interests.yaml",
    )

    assert scored[0]["signal_strength"] > scored[1]["signal_strength"]


def test_invalid_interest_path_raises():
    with pytest.raises(FileNotFoundError):
        score_triage_items(
            [{"title": "AI", "source_type": "briefing"}],
            interests_path="profiles/missing-interests.yaml",
        )
