from __future__ import annotations

from services.app.world_intelligence_classify import classify_world_intel_event, classify_world_intel_event_rules_only


def test_classify_world_intel_event_rules_only_understands_chinese_economic_titles():
    result = classify_world_intel_event_rules_only(
        {
            "title_original": "美联储维持利率不变，市场重新评估通胀路径",
            "snippet_original": "美元与债券市场同步波动，投资者关注后续政策信号。",
        }
    )

    assert result["main_category"] == "经济"
    assert result["classification_confidence"] >= 0.72


def test_classify_world_intel_event_normalizes_noncanonical_cloud_category():
    result = classify_world_intel_event(
        {
            "title_original": "geelong oil refinery fire live updates",
            "snippet_original": "Fire crews respond to a refinery blaze in Australia.",
        },
        classify_fn=lambda item: {
            "main_category": "事故",
            "topic_tags": ["工业事故", "火灾", "安全事故"],
            "classification_confidence": 0.88,
            "title_cn": "吉朗炼油厂火灾实时更新",
            "summary_cn": "澳大利亚吉朗炼油厂发生火灾，消防员正在现场处置。",
        },
    )

    assert result["main_category"] == "社会"
    assert result["topic_tags"][0] == "社会"
    assert result["title_cn"] == "吉朗炼油厂火灾实时更新"


def test_classify_world_intel_event_normalizes_additional_cloud_aliases():
    result = classify_world_intel_event(
        {
            "title_original": "new tariff plan reshapes foreign affairs agenda",
            "snippet_original": "Cabinet officials outline a new trade and diplomacy package.",
        },
        classify_fn=lambda item: {
            "main_category": "国际政治",
            "topic_tags": ["外交", "关税"],
            "classification_confidence": 0.87,
            "title_cn": "新关税方案重塑外交议程",
            "summary_cn": "内阁官员公布新的贸易与外交组合方案。",
        },
    )

    assert result["main_category"] == "国际"
    assert result["topic_tags"][0] == "国际"


def test_classify_world_intel_event_rules_only_routes_public_safety_story_to_social():
    result = classify_world_intel_event_rules_only(
        {
            "title_original": "Police investigate downtown shooting after shelter lockdown",
            "snippet_original": "Officers made an arrest after an emergency shelter closure triggered a citywide alert.",
        }
    )

    assert result["main_category"] == "社会"
    assert result["classification_confidence"] >= 0.82


# --- P2: 英文 alias 归一化测试 ---

def test_classify_normalizes_english_entertainment_alias():
    """LLM 返回英文 'entertainment' 应归一化为 '娱乐'。"""
    from services.app.world_intelligence_classify import normalize_world_intel_main_category

    assert normalize_world_intel_main_category("entertainment") == "娱乐"
    assert normalize_world_intel_main_category("Entertainment") == "娱乐"


def test_classify_normalizes_english_military_alias():
    from services.app.world_intelligence_classify import normalize_world_intel_main_category

    assert normalize_world_intel_main_category("military") == "军事"


def test_classify_normalizes_english_technology_alias():
    from services.app.world_intelligence_classify import normalize_world_intel_main_category

    assert normalize_world_intel_main_category("technology") == "科技"
    assert normalize_world_intel_main_category("tech") == "科技"


def test_classify_normalizes_english_economy_alias():
    from services.app.world_intelligence_classify import normalize_world_intel_main_category

    assert normalize_world_intel_main_category("economy") == "经济"
    assert normalize_world_intel_main_category("economics") == "经济"
    assert normalize_world_intel_main_category("finance") == "经济"


def test_classify_normalizes_english_politics_alias():
    from services.app.world_intelligence_classify import normalize_world_intel_main_category

    assert normalize_world_intel_main_category("politics") == "政治"


def test_classify_normalizes_english_sports_alias():
    from services.app.world_intelligence_classify import normalize_world_intel_main_category

    assert normalize_world_intel_main_category("sports") == "体育"
    assert normalize_world_intel_main_category("sport") == "体育"


def test_classify_normalizes_english_society_alias():
    from services.app.world_intelligence_classify import normalize_world_intel_main_category

    assert normalize_world_intel_main_category("society") == "社会"


def test_classify_normalizes_english_international_alias():
    from services.app.world_intelligence_classify import normalize_world_intel_main_category

    assert normalize_world_intel_main_category("international") == "国际"


# --- 边界审计 #4: 分类模糊时降低 confidence ---


def test_classify_rules_only_lowers_confidence_when_ambiguous():
    """关键词投票分差 ≤ 1 时，confidence 应低于 LLM 升级阈值 (0.82)。"""
    # "policy market inflation" 同时命中 政治(policy) 和 经济(market,inflation)
    # 经济=2, 政治=1, 分差=1 → 应该 low confidence
    result = classify_world_intel_event_rules_only(
        {
            "title_original": "policy market inflation trends",
            "snippet_original": "",
        }
    )
    assert result["classification_confidence"] < 0.82
    assert result["main_category"] == "经济"  # 经济命中 2 个


def test_classify_rules_only_high_confidence_when_clear():
    """关键词投票明确（分差 > 1 且 ≥ 3 关键词）时，confidence ≥ 0.82。"""
    result = classify_world_intel_event_rules_only(
        {
            "title_original": "market inflation gdp earnings",
            "snippet_original": "funding merger",
        }
    )
    assert result["classification_confidence"] >= 0.82
    assert result["main_category"] == "经济"


def test_classify_rules_only_zero_match_gets_lowest_confidence():
    """无关键词命中时 confidence 最低。"""
    result = classify_world_intel_event_rules_only(
        {
            "title_original": "lorem ipsum dolor sit amet",
            "snippet_original": "",
        }
    )
    assert result["classification_confidence"] < 0.50
