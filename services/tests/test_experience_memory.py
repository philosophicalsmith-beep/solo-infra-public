"""Experience memory feedback loop tests."""

from datetime import datetime

from services.app.experience_memory import record_judgment, record_outcome, summarize_backtest


def test_experience_memory_records_judgments_outcomes_and_backtest_summary(tmp_path):
    db_path = str(tmp_path / "fact.db")

    judgment = record_judgment(
        db_path,
        surface="attention-triage",
        item_key="article-1",
        score=92,
        rationale="需要优先跟进",
        judged_at=datetime(2026, 4, 9, 8, 0, 0),
        now=datetime(2026, 4, 9, 8, 0, 0),
    )
    record_judgment(
        db_path,
        surface="attention-triage",
        item_key="article-2",
        score=35,
        rationale="暂不升级",
        judged_at=datetime(2026, 4, 9, 8, 5, 0),
        now=datetime(2026, 4, 9, 8, 5, 0),
    )
    pending = record_judgment(
        db_path,
        surface="wealthpulse",
        item_key="holding-700",
        score=78,
        rationale="仓位需要复核",
        judged_at=datetime(2026, 4, 9, 8, 10, 0),
        now=datetime(2026, 4, 9, 8, 10, 0),
    )

    first_outcome = record_outcome(
        db_path,
        surface="attention-triage",
        item_key="article-1",
        outcome="confirmed",
        outcome_score=88,
        observed_at=datetime(2026, 4, 10, 9, 0, 0),
        now=datetime(2026, 4, 10, 9, 0, 0),
    )
    second_outcome = record_outcome(
        db_path,
        surface="attention-triage",
        item_key="article-2",
        outcome="missed",
        outcome_score=82,
        observed_at=datetime(2026, 4, 10, 9, 30, 0),
        now=datetime(2026, 4, 10, 9, 30, 0),
    )

    attention_summary = summarize_backtest(
        db_path,
        surface="attention-triage",
        limit=10,
        now=datetime(2026, 4, 10, 10, 0, 0),
    )
    overall_summary = summarize_backtest(
        db_path,
        limit=10,
        now=datetime(2026, 4, 10, 10, 0, 0),
    )

    assert judgment["surface"] == "attention-triage"
    assert judgment["status"] == "pending"
    assert first_outcome["judgment_id"] == judgment["id"]
    assert second_outcome["status"] == "resolved"

    assert attention_summary["summary"]["judgment_count"] == 2
    assert attention_summary["summary"]["resolved_count"] == 2
    assert attention_summary["summary"]["pending_count"] == 0
    assert attention_summary["summary"]["hit_count"] == 1
    assert attention_summary["summary"]["miss_count"] == 1
    assert attention_summary["summary"]["accuracy"] == 0.5
    assert attention_summary["summary"]["mean_absolute_error"] == 25.5
    assert attention_summary["items"][0]["item_key"] == "article-2"
    assert attention_summary["items"][0]["verdict"] == "miss"
    assert attention_summary["items"][1]["verdict"] == "hit"

    assert overall_summary["summary"]["judgment_count"] == 3
    assert overall_summary["summary"]["pending_count"] == 1
    assert overall_summary["summary"]["resolved_count"] == 2
    assert overall_summary["surface_breakdown"][0]["surface"] == "attention-triage"
    assert overall_summary["surface_breakdown"][0]["resolved_count"] == 2
    assert overall_summary["items"][-1]["id"] == pending["id"]
    assert overall_summary["items"][-1]["status"] == "pending"
