from __future__ import annotations

from solo_agent.interfaces import world_intelligence_build


def test_run_world_intelligence_build_returns_bundle_summary(tmp_path):
    result = world_intelligence_build.run_world_intelligence_build(
        fact_db_path=str(tmp_path / "fact.db"),
        build_fn=lambda db_path, since_hours=24: {
            "headline": "过去24小时世界态势图",
            "categories": [],
            "quality_report": {},
        },
    )

    assert result["status"] == "ok"
    assert result["headline"] == "过去24小时世界态势图"
    assert result["processor_report"]["status"] == "ok"


def test_run_world_intelligence_build_ingest_live_uses_configured_source_router(tmp_path, monkeypatch):
    monkeypatch.setattr(
        world_intelligence_build,
        "execute_world_intelligence_collect",
        lambda db_path, since_hours=24: {
            "status": "ok",
            "source": "cn_wire",
            "enabled_sources": ["cn_wire"],
            "inserted_raw_count": 2,
        },
    )

    result = world_intelligence_build.run_world_intelligence_build(
        fact_db_path=str(tmp_path / "fact.db"),
        ingest_live=True,
        build_fn=lambda db_path, since_hours=24: {
            "headline": "过去24小时世界态势图",
            "categories": [],
            "quality_report": {},
        },
    )

    assert result["collect_report"]["source"] == "cn_wire"
    assert result["collect_report"]["enabled_sources"] == ["cn_wire"]


def test_run_world_intelligence_build_can_collect_live_before_build(tmp_path):
    result = world_intelligence_build.run_world_intelligence_build(
        fact_db_path=str(tmp_path / "fact.db"),
        ingest_live=True,
        collect_fn=lambda db_path, since_hours=24: {
            "status": "ok",
            "source": "cn_wire",
            "inserted_raw_count": 2,
            "query_count": 3,
        },
        build_fn=lambda db_path, since_hours=24: {
            "headline": "过去24小时世界态势图",
            "categories": [],
            "quality_report": {"source_health": "healthy"},
        },
    )

    assert result["status"] == "ok"
    assert result["collect_report"]["inserted_raw_count"] == 2
    assert result["collect_report"]["query_count"] == 3


def test_run_world_intelligence_build_returns_processor_report_and_frontdoor(tmp_path):
    result = world_intelligence_build.run_world_intelligence_build(
        fact_db_path=str(tmp_path / "fact.db"),
        ingest_live=True,
        collect_fn=lambda db_path, since_hours=24: {
            "status": "ok",
            "source": "cn_wire",
            "inserted_raw_count": 1,
        },
        build_fn=lambda db_path, since_hours=24: {
            "status": "ok",
            "run_id": "processor-1",
            "headline": "过去24小时世界态势图",
            "categories": [],
            "quality_report": {},
            "summary": {"event_count": 1},
        },
    )

    assert result["processor_report"]["status"] == "ok"
    assert result["frontdoor"]["summary"]["event_count"] == 1
