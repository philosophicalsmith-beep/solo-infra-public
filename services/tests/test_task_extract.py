"""Task extraction tests."""

from services.app.task_extract import build_task_candidates, execute


def test_build_task_candidates_prefers_explicit_follow_up():
    candidates = build_task_candidates(
        [
            {
                "id": "a1",
                "title": "OpenAI 发布新 Agent 框架",
                "summary": "对现有 agent infra 可能有直接影响。",
                "score": 92,
                "ai_category": "technology",
                "follow_up": "对比现有 orchestrator 约束，评估是否值得借鉴",
            }
        ]
    )

    assert len(candidates) == 1
    assert candidates[0]["title"] == "对比现有 orchestrator 约束，评估是否值得借鉴"
    assert candidates[0]["source_ref"] == "a1"


def test_build_task_candidates_can_fallback_to_generic_high_signal_task():
    candidates = build_task_candidates(
        [
            {
                "event_id": "event-9",
                "event_title": "Anthropic 发布模型上下文工程最佳实践",
                "summary": "涉及 agent 可靠性和工作流设计。",
                "score": 90,
                "ai_category": "technology",
                "is_urgent": False,
            }
        ],
        min_score=85,
    )

    assert len(candidates) == 1
    assert candidates[0]["title"] == "调研：Anthropic 发布模型上下文工程最佳实践"
    assert candidates[0]["source_ref"] == "event-9"


def test_execute_creates_tasks_in_fact_db(tmp_path):
    db_path = str(tmp_path / "fact.db")

    tasks = execute(
        db_path,
        [
            {
                "id": "a1",
                "title": "苹果发布新芯片",
                "summary": "可能影响 AAPL 持仓判断。",
                "score": 97,
                "ai_category": "finance",
                "is_urgent": True,
            }
        ],
        min_score=90,
    )

    assert len(tasks) == 1
    assert tasks[0]["title"] == "尽快跟进：苹果发布新芯片"
    assert tasks[0]["priority"] == "P1"
    assert tasks[0]["source_type"] == "briefing"


def test_execute_refreshes_existing_task_when_dedupe_key_matches(tmp_path):
    db_path = str(tmp_path / "fact.db")

    first = execute(
        db_path,
        [
            {
                "event_id": "event-1",
                "event_title": "OpenAI 发布 Agents SDK",
                "summary": "第一次出现。",
                "score": 95,
                "ai_category": "technology",
            }
        ],
    )
    second = execute(
        db_path,
        [
            {
                "event_id": "event-1",
                "event_title": "OpenAI 发布 Agents SDK",
                "summary": "第二次出现。",
                "score": 99,
                "ai_category": "technology",
            }
        ],
    )

    assert len(first) == 1
    assert len(second) == 1
    assert second[0]["id"] == first[0]["id"]
    assert second[0]["dedupe_key"] == first[0]["dedupe_key"]
