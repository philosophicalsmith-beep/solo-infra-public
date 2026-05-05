"""Topic research service tests."""

from pathlib import Path

import pytest

from services.app.topic_research import (
    build_topic_research_closeout_bundle,
    execute_monthly_topic_landscape,
    execute_topic_research,
    get_topic_research_run_detail,
    list_topic_research_runs,
    preview_monthly_topic_landscape,
    preview_topic_research,
    render_topic_research_message,
    render_topic_research_messages,
    upsert_topic_watchlist,
)
from services.app.topic_research.normalizer import normalize_engine_reports
from services.app.topic_research.report_synthesizer import (
    _build_messages,
    _build_translation_messages,
    _require_llm_config,
    _sanitize_report_markdown,
)
from services.app.topic_research.storage import persist_research_bundle
from services.taskforge.store import list_inbox_items


def test_execute_topic_research_persists_run_findings_and_candidates(tmp_path, monkeypatch):
    fact_db_path = str(tmp_path / "fact.db")
    staging_root = tmp_path / "knowledge" / "staging"
    (staging_root / "topic-research").mkdir(parents=True)

    monkeypatch.setattr(
        "services.app.topic_research.runner.build_engine_requests",
        lambda **kwargs: ["dummy-request"],
    )
    monkeypatch.setattr(
        "services.app.topic_research.runner.run_engine_requests",
        lambda requests: [
            {
                "engine_name": "external-topic-research",
                "locale": "en",
                "status": "ok",
                "report": {
                    "reddit": [
                        {
                            "id": "r1",
                            "title": "AI infra demand stays strong",
                            "url": "https://example.com/r1",
                            "subreddit": "LocalLLaMA",
                            "why_relevant": "GPU infra and agent frameworks keep accelerating.",
                            "score": 88,
                            "date": "2026-04-01T00:00:00Z",
                        }
                    ],
                    "hackernews": [
                        {
                            "id": "hn1",
                            "title": "OpenCode - Open source AI coding agent",
                            "url": "",
                            "hn_url": "https://news.ycombinator.com/item?id=1",
                            "author": "dang",
                            "score": 85,
                            "date": "2026-04-02T00:00:00Z",
                            "excerpt": "Open source agent tooling is showing durable traction.",
                        }
                    ]
                },
            }
        ],
    )
    monkeypatch.setattr(
        "services.app.topic_research.runner.synthesize_topic_research_report",
        lambda **kwargs: {
            "report_locale": "en",
            "report_markdown": (
                "# Topic Research Report: AI infra\n\n"
                "- locale: en\n- run_type: manual_topic_research\n- window_days: 30\n"
                "- depth: standard\n- finding_count: 2\n- error_count: 0\n\n"
                "## Executive Summary\n\n"
                "- Durable infra demand remains visible across reddit and Hacker News. [F1][F2]\n\n"
                "## Source Appendix\n\n"
                "- [F1] https://example.com/r1\n"
                "- [F2] https://news.ycombinator.com/item?id=1\n"
            ),
            "llm": {"model": "test-model", "base_url": "https://llm.example.com", "temperature": 0.2, "max_tokens": 4096},
            "citations": [{"citation_id": "F1"}, {"citation_id": "F2"}],
        },
    )

    result = execute_topic_research(
        runtime_config={
            "state": {"fact_db": fact_db_path},
            "archival": {"staging_dir": str(staging_root / "daily-briefing")},
            "telegram": {"bot_token": "", "chat_id": ""},
            "llm": {"api_key": "test-key", "base_url": "https://llm.example.com/v1", "model": "test-model"},
        },
        topic="AI infra",
        locale="en",
        delivery_mode="kb_only",
    )

    assert result["status"] == "ok"
    assert result["run"]["topic"] == "AI infra"
    assert result["run"]["finding_count"] == 2
    assert result["kb_candidates"][0]["status"] == "staged"
    assert result["report_artifact"]["status"] == "staged"
    assert "Topic Research Report: AI infra" in result["run"]["report_markdown"]
    assert "Executive Summary" in result["run"]["report_markdown"]
    assert "Source Appendix" in result["run"]["report_markdown"]
    assert "[F1]" in result["run"]["report_markdown"]
    assert "https://news.ycombinator.com/item?id=1" in result["run"]["report_markdown"]
    report_artifact_path = Path(result["report_artifact"]["staging_path"])
    assert report_artifact_path.exists()
    report_artifact_markdown = report_artifact_path.read_text(encoding="utf-8")
    assert 'source_type: "topic_research_report"' in report_artifact_markdown
    assert 'authority_level: "promoted"' in report_artifact_markdown
    assert 'promotion_status: "formalized"' in report_artifact_markdown
    assert f'run_id: "{result["run"]["run_id"]}"' in report_artifact_markdown
    assert "source_run_ids:" in report_artifact_markdown
    assert f'  - "{result["run"]["run_id"]}"' in report_artifact_markdown
    history = list_topic_research_runs(fact_db_path, limit=5)
    assert history[0]["topic"] == "AI infra"
    detail = get_topic_research_run_detail(fact_db_path, result["run"]["run_id"])
    assert detail is not None
    assert detail["finding_count"] == 2
    assert detail["kb_candidate_count"] == 2
    assert detail["report_json"]["synthesis_mode"] == "llm"
    assert detail["report_json"]["llm"]["model"] == "test-model"
    assert detail["report_json"]["durable_retrieval_artifact"]["source_type"] == "topic_research_report"
    assert detail["report_json"]["durable_retrieval_artifact"]["authority_level"] == "promoted"


def test_preview_topic_research_is_true_dry_run_without_history_or_artifact_writes(tmp_path, monkeypatch):
    fact_db_path = str(tmp_path / "fact.db")
    persist_research_bundle(
        fact_db_path,
        {
            "run_id": "existing-run",
            "topic": "AI infra",
            "locale": "en",
            "run_type": "manual_topic_research",
            "status": "ok",
            "findings": [],
            "kb_candidates": [],
            "report_markdown": "# Existing",
        },
    )
    before = list_topic_research_runs(fact_db_path, limit=10)

    monkeypatch.setattr(
        "services.app.topic_research.runner.build_engine_requests",
        lambda **kwargs: ["dummy-request"],
    )
    monkeypatch.setattr(
        "services.app.topic_research.runner.run_engine_requests",
        lambda requests: [
            {
                "engine_name": "external-topic-research",
                "locale": "en",
                "status": "ok",
                "report": {
                    "hackernews": [
                        {
                            "id": "hn-preview",
                            "title": "Preview signal",
                            "url": "https://example.com/preview",
                            "score": 81,
                            "excerpt": "Preview-only evidence.",
                        }
                    ]
                },
            }
        ],
    )
    monkeypatch.setattr(
        "services.app.topic_research.runner.synthesize_topic_research_report",
        lambda **kwargs: {
            "report_locale": "en",
            "report_markdown": "# Topic Research Report: AI infra\n\n## Coverage Gap\n\n- Need more evidence.",
            "llm": {"model": "test-model"},
            "citations": [{"citation_id": "F1"}],
        },
    )

    result = preview_topic_research(
        runtime_config={
            "state": {"fact_db": fact_db_path},
            "archival": {"staging_dir": str(tmp_path / "knowledge" / "staging" / "daily-briefing")},
        },
        topic="AI infra",
        locale="en",
        delivery_mode="kb_only",
    )

    after = list_topic_research_runs(fact_db_path, limit=10)
    assert len(after) == len(before) == 1
    assert after[0]["run_id"] == "existing-run"
    assert result["mode"] == "preview"
    assert result["db_write_count"] == 0
    assert result["persistence"]["write_count"] == 0
    assert result["persistence"]["artifact_write_count"] == 0
    assert result["persistence"]["publish_side_effect_count"] == 0
    assert result["would_write"]["topic_research_history"] is True
    assert result["report_artifact"]["status"] == "preview_only"
    assert result["report_artifact"]["would_stage"] is True
    assert "durable_retrieval_artifact" not in result["run"]["report_json"]
    assert "Coverage Gap" in result["report_artifact"]["report_markdown"]
    assert not (tmp_path / "knowledge" / "staging" / "topic-research").exists()


def test_preview_topic_research_empty_topic_returns_structured_invalid_input(tmp_path, monkeypatch):
    fact_db_path = str(tmp_path / "fact.db")
    persist_research_bundle(
        fact_db_path,
        {
            "run_id": "existing-run",
            "topic": "Existing",
            "locale": "en",
            "run_type": "manual_topic_research",
            "watchlist_set": "",
            "window_days": 30,
            "depth": "standard",
            "delivery_mode": "kb_only",
            "status": "ok",
            "summary_json": {},
            "report_json": {},
            "report_markdown": "",
            "findings": [],
            "kb_candidates": [],
        },
    )
    monkeypatch.setattr(
        "services.app.topic_research.runner.run_engine_requests",
        lambda requests: (_ for _ in ()).throw(AssertionError("preview should not call engine for empty topic")),
    )

    before = list_topic_research_runs(fact_db_path, limit=10)
    result = preview_topic_research(
        runtime_config={"state": {"fact_db": fact_db_path}},
        topic="",
        locale="en",
        delivery_mode="kb_only",
    )
    after = list_topic_research_runs(fact_db_path, limit=10)

    assert result["status"] == "invalid_input"
    assert result["reason"] == "topic_required"
    assert result["db_write_count"] == 0
    assert result["persistence"]["write_count"] == 0
    assert result["persistence"]["db_write_count"] == 0
    assert after == before


def test_execute_monthly_topic_landscape_aggregates_watchlist(tmp_path, monkeypatch):
    fact_db_path = str(tmp_path / "fact.db")
    staging_root = tmp_path / "knowledge" / "staging"
    (staging_root / "topic-research").mkdir(parents=True)
    upsert_topic_watchlist(
        fact_db_path,
        watchlist_set="default",
        topic="AI编程助手",
        locales=["cn"],
    )
    upsert_topic_watchlist(
        fact_db_path,
        watchlist_set="default",
        topic="AI coding agents",
        locales=["en"],
    )

    def _fake_execute_topic_research(**kwargs):
        topic = kwargs["topic"]
        locale = kwargs["locale"]
        return {
            "status": "ok",
            "run": {
                "run_id": f"run-{topic}",
                "topic": topic,
                "locale": locale,
                "status": "ok",
                "finding_count": 1,
            },
            "findings": [
                {
                    "finding_id": f"finding-{topic}",
                    "topic": topic,
                    "locale": locale,
                    "platform": "bilibili" if locale == "cn" else "hackernews",
                    "title": f"{topic} signal",
                    "summary": f"{topic} summary",
                    "url": f"https://example.com/{topic}",
                    "score": 82 if locale == "en" else 76,
                    "source": "reddit" if locale == "en" else "B站",
                }
            ],
            "report_markdown": f"report for {topic}",
        }

    monkeypatch.setattr(
        "services.app.topic_research.monthly_watchlist.execute_topic_research",
        _fake_execute_topic_research,
    )
    monkeypatch.setattr(
        "services.app.topic_research.monthly_watchlist.synthesize_topic_research_report",
        lambda **kwargs: {
            "report_locale": "dual",
            "report_markdown": (
                "# 主题研究报告: monthly-landscape:default\n\n"
                "- 语言范围: dual\n- 运行类型: monthly_topic_landscape\n- 观察窗口: 30\n"
                "- 深度模式: standard\n- 信号数量: 2\n- 错误数量: 0\n\n"
                "## 执行摘要\n\n- 月度主题研究完成。[F1][F2]\n\n"
                "## 英文互联网信号\n\n- AI coding agents signal [F1]\n\n"
                "## 中文互联网信号\n\n- AI编程助手 signal [F2]\n\n"
                "## 中英文互联网对照\n\n- 两侧信号已完成对照。[F1][F2]\n"
            ),
            "llm": {"model": "test-model", "base_url": "https://llm.example.com", "temperature": 0.2, "max_tokens": 4096},
            "citations": [{"citation_id": "F1"}, {"citation_id": "F2"}],
        },
    )

    result = execute_monthly_topic_landscape(
        runtime_config={
            "state": {"fact_db": fact_db_path},
            "archival": {"staging_dir": str(staging_root / "daily-briefing")},
            "llm": {"api_key": "test-key", "base_url": "https://llm.example.com/v1", "model": "test-model"},
        },
        watchlist_set="default",
        locale="dual",
    )

    assert result["status"] == "ok"
    assert len(result["child_runs"]) == 2
    assert result["run"]["run_type"] == "monthly_topic_landscape"
    assert result["run"]["finding_count"] == 2
    assert "中英文互联网对照" in result["run"]["report_markdown"]
    assert "英文互联网信号" in result["run"]["report_markdown"]
    assert "中文互联网信号" in result["run"]["report_markdown"]
    assert "AI coding agents signal" in result["run"]["report_markdown"]
    assert "AI编程助手 signal" in result["run"]["report_markdown"]
    assert all(item["status"] == "staged" for item in result["kb_candidates"])
    assert all(Path(item["staging_path"]).exists() for item in result["kb_candidates"])
    assert result["report_artifact"]["status"] == "staged"
    monthly_report_artifact_path = Path(result["report_artifact"]["staging_path"])
    assert monthly_report_artifact_path.exists()
    monthly_report_artifact = monthly_report_artifact_path.read_text(encoding="utf-8")
    assert 'source_type: "topic_research_report"' in monthly_report_artifact
    assert 'authority_level: "promoted"' in monthly_report_artifact
    assert 'watchlist_set: "default"' in monthly_report_artifact
    assert "source_run_ids:" in monthly_report_artifact
    assert '  - "run-AI编程助手"' in monthly_report_artifact
    assert '  - "run-AI coding agents"' in monthly_report_artifact
    persisted = list_topic_research_runs(fact_db_path, run_type="monthly_topic_landscape", limit=5)
    assert persisted
    assert persisted[0]["watchlist_set"] == "default"
    assert persisted[0]["kb_candidate_count"] == 2
    assert persisted[0]["report_json"]["durable_retrieval_artifact"]["watchlist_set"] == "default"
    assert set(persisted[0]["report_json"]["durable_retrieval_artifact"]["source_run_ids"]) == {
        "run-AI编程助手",
        "run-AI coding agents",
    }


def test_preview_monthly_topic_landscape_aggregates_fixture_watchlist(tmp_path, monkeypatch):
    fact_db_path = str(tmp_path / "fact.db")
    upsert_topic_watchlist(
        fact_db_path,
        watchlist_set="default",
        topic="机器人",
        locales=["cn"],
    )

    monkeypatch.setattr(
        "services.app.topic_research.monthly_watchlist.preview_topic_research",
        lambda **kwargs: {
            "status": "ok",
            "run": {
                "run_id": "preview-run-robot",
                "topic": kwargs["topic"],
                "locale": kwargs["locale"],
                "status": "ok",
                "finding_count": 1,
            },
            "findings": [
                {
                    "finding_id": "finding-robot",
                    "topic": kwargs["topic"],
                    "locale": kwargs["locale"],
                    "platform": "bilibili",
                    "title": "机器人信号",
                    "summary": "机器人产业变化",
                    "url": "https://example.test/robot",
                    "score": 80,
                }
            ],
        },
    )
    monkeypatch.setattr(
        "services.app.topic_research.monthly_watchlist.synthesize_topic_research_report",
        lambda **kwargs: {
            "report_locale": "cn",
            "report_markdown": "# 月度主题研究\n\n- 机器人信号 [F1]",
            "llm": {"model": "test-model"},
            "citations": [{"citation_id": "F1"}],
        },
    )

    result = preview_monthly_topic_landscape(
        runtime_config={"state": {"fact_db": fact_db_path}},
        watchlist_set="default",
        locale="cn",
    )

    assert result["status"] == "ok"
    assert result["mode"] == "preview"
    assert result["run"]["run_type"] == "monthly_topic_landscape"
    assert result["run"]["summary"]["topic_count"] == 1
    assert result["findings"][0]["title"] == "机器人信号"
    assert list_topic_research_runs(fact_db_path, run_type="monthly_topic_landscape", limit=5) == []


def test_build_topic_research_closeout_bundle_summarizes_wave3_chain(tmp_path):
    fact_db_path = str(tmp_path / "fact.db")
    staging_root = tmp_path / "knowledge" / "staging"
    (staging_root / "topic-research" / "inbox").mkdir(parents=True)

    upsert_topic_watchlist(
        fact_db_path,
        watchlist_set="default",
        topic="AI infra",
        locales=["dual"],
        notes="track durable infra",
    )
    persist_payload = {
        "parent_run_id": "",
        "window_days": 30,
        "depth": "standard",
        "delivery_mode": "kb_only",
        "status": "ok",
        "summary": {},
        "report_json": {},
        "report_markdown": "# Topic Research Report",
    }
    persist_research_bundle(
        fact_db_path,
        {
            **persist_payload,
            "run_id": "20260410-120000-manual-topic-research",
            "topic": "AI infra",
            "locale": "en",
            "run_type": "manual_topic_research",
            "watchlist_set": "",
            "findings": [
                {
                    "finding_id": "finding-manual-1",
                    "topic": "AI infra",
                    "locale": "en",
                    "platform": "reddit",
                    "title": "AI infra demand stays strong",
                    "summary": "Strong signal for infra operators.",
                    "url": "https://example.com/manual-1",
                    "score": 84,
                    "source": "LocalLLaMA",
                    "relevance": "high",
                    "rank_index": 1,
                }
            ],
            "kb_candidates": [],
        },
    )
    persist_research_bundle(
        fact_db_path,
        {
            **persist_payload,
            "run_id": "20260410-130000-monthly-topic-landscape-default",
            "topic": "monthly-landscape:default",
            "locale": "dual",
            "run_type": "monthly_topic_landscape",
            "watchlist_set": "default",
            "summary": {"topic_count": 1},
            "source_run_ids": ["20260410-120000-manual-topic-research"],
            "findings": [
                {
                    "finding_id": "finding-monthly-1",
                    "topic": "monthly-landscape:default",
                    "locale": "dual",
                    "platform": "hackernews",
                    "title": "AI infra remains a monthly priority",
                    "summary": "The watchlist keeps surfacing durable infra signals.",
                    "url": "https://example.com/monthly-1",
                    "score": 91,
                    "source": "Hacker News",
                    "relevance": "high",
                    "rank_index": 1,
                }
            ],
            "kb_candidates": [
                {
                    "candidate_id": "candidate-monthly-1",
                    "finding_id": "finding-monthly-1",
                    "topic": "monthly-landscape:default",
                    "locale": "dual",
                    "title": "AI infra remains a monthly priority",
                    "summary": "The watchlist keeps surfacing durable infra signals.",
                    "url": "https://example.com/monthly-1",
                    "status": "staged",
                    "staging_path": str(staging_root / "topic-research" / "inbox" / "candidate-monthly-1.md"),
                    "payload": {"score": 91},
                }
            ],
        },
    )

    bundle = build_topic_research_closeout_bundle(
        fact_db_path,
        run_id="20260410-130000-monthly-topic-landscape-default",
        watchlist_set="default",
        min_task_score=80,
        preview_limit=5,
        history_limit=5,
    )

    assert bundle["status"] == "ok"
    assert bundle["selected_run"]["run_id"] == "20260410-130000-monthly-topic-landscape-default"
    assert bundle["latest_manual_run"]["run_id"] == "20260410-120000-manual-topic-research"
    assert bundle["latest_monthly_run"]["run_id"] == "20260410-130000-monthly-topic-landscape-default"
    assert bundle["watchlist"]["watchlist_set"] == "default"
    assert bundle["watchlist"]["count"] == 1
    assert bundle["kb_candidates"]["status_counts"]["staged"] == 1
    assert bundle["taskforge_preview"]["status"] == "ok"
    assert bundle["taskforge_preview"]["mode"] == "preview"
    assert bundle["taskforge_preview"]["summary"]["selected_count"] == 1
    assert bundle["monthly_replay"]["items"][0]["replay_key"] == "default:dual:30"
    assert bundle["monthly_replay"]["items"][0]["source_run_ids"] == ["20260410-120000-manual-topic-research"]
    assert list_inbox_items(fact_db_path, limit=5) == []


def test_execute_topic_research_renders_chinese_report_and_publish_message(tmp_path, monkeypatch):
    fact_db_path = str(tmp_path / "fact.db")
    staging_root = tmp_path / "knowledge" / "staging"
    (staging_root / "topic-research").mkdir(parents=True)

    monkeypatch.setattr(
        "services.app.topic_research.runner.build_engine_requests",
        lambda **kwargs: ["dummy-request"],
    )
    monkeypatch.setattr(
        "services.app.topic_research.runner.run_engine_requests",
        lambda requests: [
            {
                "engine_name": "external-topic-research-cn",
                "locale": "cn",
                "status": "ok",
                "report": {
                    "bilibili": [
                        {
                            "id": "b1",
                            "title": "AI编程助手入门指南",
                            "url": "https://example.com/b1",
                            "channel_name": "B站创作者",
                            "why_relevant": "教程和上手内容正在快速增多。",
                            "score": 78,
                            "date": "2026-04-03",
                        }
                    ]
                },
            }
        ],
    )
    monkeypatch.setattr(
        "services.app.topic_research.runner.synthesize_topic_research_report",
        lambda **kwargs: {
            "report_locale": "cn",
            "report_markdown": (
                "# 主题研究报告: AI编程助手\n\n"
                "- 语言范围: cn\n- 运行类型: manual_topic_research\n- 观察窗口: 30\n"
                "- 深度模式: standard\n- 信号数量: 1\n- 错误数量: 0\n\n"
                "## 执行摘要\n\n- 教程型信号正在增加。[F1]\n\n"
                "## 证据附录\n\n- [F1] https://example.com/b1\n"
            ),
            "llm": {"model": "test-model", "base_url": "https://llm.example.com", "temperature": 0.2, "max_tokens": 4096},
            "citations": [{"citation_id": "F1"}],
        },
    )

    result = execute_topic_research(
        runtime_config={
            "state": {"fact_db": fact_db_path},
            "archival": {"staging_dir": str(staging_root / "daily-briefing")},
            "telegram": {"bot_token": "", "chat_id": ""},
            "llm": {"api_key": "test-key", "base_url": "https://llm.example.com/v1", "model": "test-model"},
        },
        topic="AI编程助手",
        locale="cn",
        delivery_mode="kb_only",
    )

    report = result["run"]["report_markdown"]
    assert "主题研究报告: AI编程助手" in report
    assert "执行摘要" in report
    assert "证据附录" in report
    assert "Executive Summary" not in report
    message = render_topic_research_message({**result["run"], "findings": result["findings"]})
    assert message.startswith("🧭 专题研究")
    assert "🏷️ 主题：AI编程助手" in message
    assert "【执行摘要】" in message
    assert "【证据附录】" in message


def test_render_topic_research_messages_batches_sections_with_infostream_style_header():
    messages = render_topic_research_messages(
        {
            "run_id": "run-1",
            "topic": "AI coding agents",
            "locale": "en",
            "run_type": "manual_topic_research",
            "window_days": 30,
            "depth": "standard",
            "status": "ok",
            "finding_count": 3,
            "report_markdown": (
                "# Topic Research Report: AI coding agents\n\n"
                "## Executive Summary\n\n"
                "- **Main Judgment**: Example [F1]\n\n"
                "## Source Landscape\n\n"
                "All evidence comes from one platform [F1][F2].\n\n"
                "## Operator Next Steps\n\n"
                "- Add follow-up watchlist [F1]\n"
            ),
        }
    )

    assert messages
    assert messages[0].startswith("🧭 专题研究")
    assert "🏷️ 主题：AI coding agents" in messages[0]
    assert "🌐 范围：英文互联网" in messages[0]
    assert "【Executive Summary】" in messages[0]
    assert any("【Source Landscape】" in message for message in messages)


def test_execute_monthly_topic_landscape_can_publish_report(tmp_path, monkeypatch):
    fact_db_path = str(tmp_path / "fact.db")
    upsert_topic_watchlist(
        fact_db_path,
        watchlist_set="default",
        topic="AI coding agents",
        locales=["en"],
    )
    monkeypatch.setattr(
        "services.app.topic_research.monthly_watchlist.execute_topic_research",
        lambda **kwargs: {
            "status": "ok",
            "run": {
                "run_id": "child-run-1",
                "topic": kwargs["topic"],
                "locale": kwargs["locale"],
                "status": "ok",
                "finding_count": 1,
            },
            "findings": [
                {
                    "finding_id": "finding-1",
                    "topic": kwargs["topic"],
                    "locale": kwargs["locale"],
                    "platform": "hackernews",
                    "title": "Signal",
                    "summary": "Summary",
                    "url": "https://example.com/1",
                    "score": 85,
                    "source": "hackernews",
                }
            ],
        },
    )
    monkeypatch.setattr(
        "services.app.topic_research.monthly_watchlist.synthesize_topic_research_report",
        lambda **kwargs: {
            "report_locale": "cn",
            "report_markdown": (
                "# 主题研究报告: monthly-landscape:default\n\n"
                "## 执行摘要\n\n- 月报完成。[F1]\n\n"
                "## 证据附录\n\n- [F1] https://example.com/1\n"
            ),
            "llm": {"model": "test-model"},
            "citations": [{"citation_id": "F1"}],
        },
    )
    published: dict = {}
    monkeypatch.setattr(
        "services.app.topic_research.monthly_watchlist._publish_topic_research_report",
        lambda **kwargs: published.update(kwargs) or {"status": "published", "message_count": 2},
    )

    result = execute_monthly_topic_landscape(
        runtime_config={
            "state": {"fact_db": fact_db_path},
            "telegram": {"bot_token": "bot", "chat_id": "chat"},
            "llm": {"api_key": "test-key", "base_url": "https://llm.example.com/v1", "model": "test-model"},
        },
        watchlist_set="default",
        locale="dual",
        delivery_mode="telegram_and_kb",
    )

    assert result["publish_result"]["status"] == "published"
    assert published["bot_token"] == "bot"
    assert published["chat_id"] == "chat"
    assert result["run"]["published_message_count"] == 2


def test_execute_topic_research_requires_llm_config(tmp_path, monkeypatch):
    fact_db_path = str(tmp_path / "fact.db")
    monkeypatch.setattr(
        "services.app.topic_research.runner.build_engine_requests",
        lambda **kwargs: ["dummy-request"],
    )
    monkeypatch.setattr(
        "services.app.topic_research.runner.run_engine_requests",
        lambda requests: [
            {
                "engine_name": "external-topic-research",
                "locale": "en",
                "status": "ok",
                "report": {
                    "reddit": [
                        {
                            "id": "r1",
                            "title": "AI infra demand stays strong",
                            "url": "https://example.com/r1",
                            "subreddit": "LocalLLaMA",
                            "why_relevant": "GPU infra and agent frameworks keep accelerating.",
                            "score": 88,
                            "date": "2026-04-01T00:00:00Z",
                        }
                    ]
                },
            }
            ],
        )
    monkeypatch.setattr(
        "services.app.topic_research.report_synthesizer.resolve_llm_runtime",
        lambda *args, **kwargs: {
            "api_key": "",
            "base_url": "",
            "model": "",
            "timeout_seconds": 250.0,
            "max_tokens": 8192,
            "temperature": 0.2,
        },
    )

    with pytest.raises(ValueError, match="强依赖 topic_research.llm_model"):
        execute_topic_research(
            runtime_config={"state": {"fact_db": fact_db_path}},
            topic="AI infra",
            locale="en",
            delivery_mode="kb_only",
        )


def test_render_topic_research_message_requires_report_markdown():
    with pytest.raises(ValueError, match="缺少 report_markdown"):
        render_topic_research_message(
            {
                "topic": "AI infra",
                "locale": "en",
                "run_type": "manual_topic_research",
                "summary": {"finding_count": 1},
                "findings": [],
            }
        )


def test_topic_research_llm_config_prefers_scoped_model_override():
    config = _require_llm_config(
        {
            "llm": {
                "api_key": "global-key",
                "base_url": "https://global.example.com/v1",
                "model": "qwen3-coder-next",
                "max_tokens": 16000,
                "temperature": 0.3,
            },
            "topic_research": {
                "llm_model": "qwen3.5-plus",
                "llm_max_tokens": 8192,
                "llm_temperature": 0.2,
            },
        }
    )

    assert config["model"] == "qwen3.5-plus"
    assert config["api_key"] == "global-key"
    assert config["base_url"] == "https://global.example.com/v1"
    assert config["max_tokens"] == 8192
    assert config["temperature"] == 0.2


def test_topic_research_llm_config_uses_250s_default_timeout():
    config = _require_llm_config(
        {
            "llm": {
                "api_key": "global-key",
                "base_url": "https://global.example.com/v1",
                "model": "qwen3.5-plus",
            },
            "topic_research": {
                "llm_model": "qwen3.5-plus",
            },
        }
    )

    assert config["timeout_seconds"] == 250.0


def test_topic_research_prompt_requires_judgment_counterevidence_and_actions():
    messages = _build_messages(
        topic="AI coding agents",
        locale="en",
        run_type="manual_topic_research",
        window_days=30,
        depth="standard",
        summary={
            "finding_count": 2,
            "error_count": 0,
            "platform_summary": [{"platform": "hackernews", "count": 2, "max_score": 85}],
            "top_findings": [],
            "child_runs": [],
            "locales": ["en"],
        },
        findings=[
            {
                "topic": "AI coding agents",
                "locale": "en",
                "platform": "hackernews",
                "source": "hackernews",
                "title": "OpenCode ships new agent runtime",
                "summary": "Evidence about orchestration.",
                "score": 85,
                "published_at": "2026-04-06",
                "url": "https://example.com/1",
            },
            {
                "topic": "AI coding agents",
                "locale": "en",
                "platform": "reddit",
                "source": "reddit",
                "title": "Developers worry about cost",
                "summary": "Evidence about budget burn.",
                "score": 82,
                "published_at": "2026-04-05",
                "url": "https://example.com/2",
            },
        ],
        report_locale="en",
    )

    system_prompt = messages[0]["content"]
    user_prompt = messages[1]["content"]
    assert "资深互联网开源情报分析师" in system_prompt
    assert "反证" in user_prompt
    assert "主判断 / 支撑证据 / 反证 / 未覆盖风险" in user_prompt
    assert "Main Judgment/主判断" in user_prompt
    assert "Supporting Evidence/支撑证据" in user_prompt
    assert "Counter-Evidence/反证" in user_prompt
    assert "Uncovered Risks/未覆盖风险" in user_prompt
    assert "Executive Summary" in user_prompt
    assert "Source Landscape" in user_prompt
    assert "最重要的核心判断" in user_prompt
    assert "来源偏差、覆盖缺口" in user_prompt
    assert "solo-infra" in user_prompt
    assert "KB staging" in user_prompt
    assert "watchlist" in user_prompt
    assert "verification chain" in user_prompt.lower()
    assert "cockpit" in user_prompt.lower()
    assert "现有能力表面" in user_prompt
    assert "Coverage Diagnostics" in user_prompt
    assert "Evidence List" in user_prompt
    assert "Platform Summary" in user_prompt
    assert "solo_infra_action_catalog" in user_prompt
    assert "禁止直接泄漏这些字段名" in system_prompt
    assert "不要直接输出" in user_prompt


def test_topic_research_prompt_includes_all_findings_not_top_12_only():
    findings = [
        {
            "topic": "AI coding agents",
            "locale": "en",
            "platform": "hackernews",
            "source": "hackernews",
            "title": f"Signal {i}",
            "summary": f"Summary {i}",
            "score": 90 - i,
            "published_at": "2026-04-06",
            "url": f"https://example.com/{i}",
        }
        for i in range(15)
    ]
    messages = _build_messages(
        topic="AI coding agents",
        locale="en",
        run_type="manual_topic_research",
        window_days=30,
        depth="standard",
        summary={
            "finding_count": 15,
            "error_count": 0,
            "platform_summary": [{"platform": "hackernews", "count": 15, "max_score": 90}],
            "top_findings": [],
            "child_runs": [],
            "locales": ["en"],
        },
        findings=findings,
        report_locale="en",
    )

    user_prompt = messages[1]["content"]
    assert '"citation_id": "F12"' in user_prompt
    assert '"citation_id": "F13"' in user_prompt
    assert '"citation_id": "F15"' in user_prompt


def test_topic_research_prompt_uses_chinese_web_display_name():
    messages = _build_messages(
        topic="AI编程助手",
        locale="cn",
        run_type="manual_topic_research",
        window_days=30,
        depth="standard",
        summary={
            "finding_count": 2,
            "error_count": 0,
            "platform_summary": [{"platform": "web", "count": 2, "max_score": 85}],
            "top_findings": [{"platform": "web", "title": "示例", "score": 85, "url": "https://example.com/1"}],
            "child_runs": [],
            "locales": ["cn"],
        },
        findings=[
            {
                "topic": "AI编程助手",
                "locale": "cn",
                "platform": "web",
                "source": "blog.csdn.net",
                "title": "AI 编程助手趋势全景",
                "summary": "社区经验总结。",
                "score": 85,
                "published_at": "2026-04-06",
                "url": "https://example.com/1",
            },
        ],
        report_locale="cn",
    )

    user_prompt = messages[1]["content"]
    assert '"platform": "中文网页"' in user_prompt
    assert '"platform": "web"' not in user_prompt


def test_normalize_engine_reports_dedupes_duplicate_urls_before_report():
    normalized = normalize_engine_reports(
        run_id="run-1",
        topic="AI编程助手",
        engine_reports=[
            {
                "engine_name": "external-topic-research-cn",
                "locale": "cn",
                "status": "ok",
                "report": {
                    "web": [
                        {
                            "id": "WEB1",
                            "title": "AI 编程助手趋势全景",
                            "url": "https://example.com/post?utm_source=a",
                            "source_domain": "example.com",
                            "why_relevant": "第一篇",
                            "score": 88,
                            "date": "2026-04-06",
                        },
                        {
                            "id": "WEB2",
                            "title": "AI 编程助手趋势全景",
                            "url": "https://example.com/post?utm_source=b",
                            "source_domain": "example.com",
                            "why_relevant": "重复文章",
                            "score": 86,
                            "date": "2026-04-06",
                        },
                    ]
                },
            }
        ],
    )

    findings = normalized["findings"]
    assert len(findings) == 1
    assert normalized["summary"]["finding_count"] == 1
    assert findings[0]["platform"] == "web"


def test_topic_research_translation_prompt_preserves_markdown_and_citations():
    messages = _build_translation_messages(
        topic="AI coding agents",
        report_markdown=(
            "# Topic Research Report: AI coding agents\n\n"
            "## Executive Summary\n\n"
            "- **Main Judgment**: Example [F1]\n\n"
            "## Source Appendix\n\n"
            "| ID | Title | Link |\n|---|---|---|\n| F1 | Example | https://example.com |\n"
        ),
    )

    system_prompt = messages[0]["content"]
    user_prompt = messages[1]["content"]
    assert "忠实翻译成简体中文" in system_prompt
    assert "保留原有 markdown 结构、引用编号、链接、表格结构" in system_prompt
    assert "不允许中英混合章节标签" in system_prompt
    assert "Coverage Diagnostics" in system_prompt
    assert "不要把翻译变成摘要" in user_prompt
    assert "Main Judgment" in user_prompt
    assert "主判断" in user_prompt
    assert "不允许双语并列或混合输出" in user_prompt
    assert "Source Landscape" in user_prompt
    assert "来源格局" in user_prompt
    assert "研究员判断感" in user_prompt
    assert "Evidence List" in user_prompt
    assert "solo_infra_action_catalog" in user_prompt


def test_topic_research_sanitize_report_removes_internal_placeholders():
    report = _sanitize_report_markdown(
        "来源格局 [Platform Summary]\n\nCoverage Diagnostics\nEvidence List\nsolo_infra_action_catalog"
    )

    assert "Platform Summary" not in report
    assert "Coverage Diagnostics" not in report
    assert "Evidence List" not in report
    assert "solo_infra_action_catalog" not in report
