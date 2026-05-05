from __future__ import annotations

from services.app.world_intelligence_quality import evaluate_world_intelligence_frontdoor


def test_evaluate_world_intelligence_frontdoor_passes_clean_chinese_frontdoor():
    frontdoor = {
        "top_events": [
            {
                "event_id": "evt-1",
                "current_theme_title": "澳防务开支因战略压力大幅攀升",
                "event_overview": "澳大利亚面临国防支出激增，反映区域战略博弈持续升级。",
                "summary_cn": "澳大利亚面临国防支出激增，反映区域战略博弈持续升级。",
            },
            {
                "event_id": "evt-2",
                "current_theme_title": "纽约州扩大手语服务覆盖范围",
                "event_overview": "纽约州推动无障碍沟通政策，扩大手语支持服务覆盖范围。",
                "summary_cn": "纽约州推动无障碍沟通政策，扩大手语支持服务覆盖范围。",
            },
        ],
        "priority_queue": [
            {
                "event_id": "evt-1",
                "frontdoor_state": "未读",
                "current_theme_title": "澳防务开支因战略压力大幅攀升",
                "event_overview": "澳大利亚面临国防支出激增，反映区域战略博弈持续升级。",
            },
            {
                "event_id": "evt-2",
                "frontdoor_state": "增量",
                "current_theme_title": "纽约州扩大手语服务覆盖范围",
                "event_overview": "纽约州推动无障碍沟通政策，扩大手语支持服务覆盖范围。",
            },
        ],
        "read_archive": [],
        "category_views": [],
        "quality_report": {
            "raw_event_count": 8,
            "suppressed_event_count": 1,
        },
        "summary": {
            "event_count": 2,
        },
    }

    report = evaluate_world_intelligence_frontdoor(frontdoor)

    assert report["status"] == "passed"
    assert report["error_count"] == 0
    assert report["stats"]["non_cjk_title_count"] == 0
    assert report["stats"]["machine_summary_count"] == 0


def test_evaluate_world_intelligence_frontdoor_flags_english_machine_and_sparse_frontdoor():
    frontdoor = {
        "top_events": [
            {
                "event_id": "evt-1",
                "current_theme_title": "increase triggers record spend on defence",
                "event_overview": "actor1=AUSTRALIA | actor2=GOVERNMENT | event_code=010 | source=theleader.com.au",
                "summary_cn": "actor1=AUSTRALIA | actor2=GOVERNMENT | event_code=010 | source=theleader.com.au",
            },
            {
                "event_id": "evt-2",
                "current_theme_title": "men charged hate crime attempted murder",
                "event_overview": "actor1= | actor2=PROSECUTOR | event_code=190 | location=2681959 | source=newsone.com",
                "summary_cn": "actor1= | actor2=PROSECUTOR | event_code=190 | location=2681959 | source=newsone.com",
            },
        ],
        "priority_queue": [
            {
                "event_id": "evt-1",
                "frontdoor_state": "未读",
                "current_theme_title": "increase triggers record spend on defence",
                "event_overview": "actor1=AUSTRALIA | actor2=GOVERNMENT | event_code=010 | source=theleader.com.au",
            },
            {
                "event_id": "evt-2",
                "frontdoor_state": "未读",
                "current_theme_title": "men charged hate crime attempted murder",
                "event_overview": "actor1= | actor2=PROSECUTOR | event_code=190 | location=2681959 | source=newsone.com",
            },
        ],
        "read_archive": [],
        "category_views": [],
        "quality_report": {
            "raw_event_count": 120,
            "suppressed_event_count": 118,
        },
        "summary": {
            "event_count": 2,
        },
    }

    report = evaluate_world_intelligence_frontdoor(frontdoor)

    assert report["status"] == "failed"
    assert "frontdoor_too_sparse" in report["error_codes"]
    assert "non_cjk_title_visible" in report["error_codes"]
    assert "machine_summary_visible" in report["error_codes"]
    assert report["stats"]["non_cjk_title_count"] == 2
    assert report["stats"]["machine_summary_count"] == 2
