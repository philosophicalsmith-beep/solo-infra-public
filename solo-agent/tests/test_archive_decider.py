"""Archive decider tests."""

from services.app.archive_decider import decide_archives


def test_decide_archives_marks_selected_and_omitted_candidates():
    articles_by_id = {
        "a1": {"id": "a1", "title": "AI 基础设施", "content": "内容", "url": "https://a1"},
        "a2": {"id": "a2", "title": "重复文章", "content": "内容2", "url": "https://a2"},
        "a3": {"id": "a3", "title": "未入选", "content": "内容3", "url": "https://a3"},
    }
    scored_articles = [
        {
            "id": "a1",
            "title": "AI 基础设施",
            "score": 88,
            "ai_category": "AI",
            "summary": "值得长期保留",
            "merged_ids": ["a1", "a2"],
        }
    ]
    result = decide_archives(
        scored_articles=scored_articles,
        articles_by_id=articles_by_id,
        candidate_article_ids=["a1", "a2", "a3"],
        archival_config={
            "score_auto_archive": 80,
            "score_core_domain_archive": 70,
            "score_promote_candidate": 90,
            "core_domain_keywords": ["ai"],
            "non_archive_keywords": ["娱乐"],
        },
    )

    decisions = {item["article_id"]: item for item in result["decisions"]}
    assert decisions["a1"]["decision"] == "archived"
    assert decisions["a2"]["archive_reason"] == "merged_into_representative"
    assert decisions["a3"]["archive_reason"] == "not_selected_for_briefing"
    assert result["exports"][0]["article_id"] == "a1"


def test_decide_archives_promotes_core_high_score_articles():
    result = decide_archives(
        scored_articles=[
            {
                "id": "a1",
                "title": "关键宏观信号",
                "score": 95,
                "ai_category": "世界",
                "summary": "高优先级",
            }
        ],
        articles_by_id={
            "a1": {"id": "a1", "title": "关键宏观信号", "content": "正文", "url": "https://a1"}
        },
        candidate_article_ids=["a1"],
        archival_config={
            "score_auto_archive": 80,
            "score_core_domain_archive": 70,
            "score_promote_candidate": 90,
            "core_domain_keywords": ["世界"],
            "non_archive_keywords": [],
        },
    )

    assert result["decisions"][0]["decision"] == "promote_candidate"
    assert result["exports"][0]["promotion_status"] == "promote_candidate"


def test_decide_archives_blocks_non_archive_categories_even_if_high_score():
    result = decide_archives(
        scored_articles=[
            {
                "id": "a1",
                "title": "娱乐头条",
                "score": 99,
                "ai_category": "娱乐",
                "summary": "很热但无长期价值",
            }
        ],
        articles_by_id={
            "a1": {"id": "a1", "title": "娱乐头条", "content": "正文", "url": "https://a1"}
        },
        candidate_article_ids=["a1"],
        archival_config={
            "score_auto_archive": 80,
            "score_core_domain_archive": 70,
            "score_promote_candidate": 90,
            "core_domain_keywords": ["世界"],
            "non_archive_keywords": ["娱乐"],
        },
    )

    assert result["decisions"][0]["decision"] == "dismissed"
    assert result["decisions"][0]["archive_reason"] == "non_archive_category"
    assert result["exports"] == []


def test_decide_archives_accepts_english_core_domain_aliases():
    result = decide_archives(
        scored_articles=[
            {
                "id": "a1",
                "title": "宏观金融变化",
                "score": 74,
                "ai_category": "finance",
                "summary": "值得长期跟踪",
            }
        ],
        articles_by_id={
            "a1": {"id": "a1", "title": "宏观金融变化", "content": "正文", "url": "https://a1"}
        },
        candidate_article_ids=["a1"],
        archival_config={
            "score_auto_archive": 80,
            "score_core_domain_archive": 70,
            "score_promote_candidate": 90,
            "core_domain_keywords": ["finance", "world"],
            "non_archive_keywords": ["entertainment"],
        },
    )

    assert result["decisions"][0]["decision"] == "archived"
    assert result["decisions"][0]["archive_reason"] == "core_domain_signal"
