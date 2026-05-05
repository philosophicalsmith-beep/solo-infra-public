"""Tests for world intelligence geo tagging (HC-1)."""

from __future__ import annotations

from services.app.world_intelligence_geo import (
    infer_geo_tags,
    select_primary_geo,
)


def _make_event(
    title_cn: str = "",
    title_original: str = "",
    summary_cn: str = "",
    sources: list | None = None,
    raw_payload: dict | None = None,
) -> dict:
    return {
        "title_cn": title_cn,
        "title_original": title_original,
        "summary_cn": summary_cn,
        "sources": sources or [],
        "source_mix_json": [],
        "raw_payload": raw_payload or {},
    }


# --- HC-1: No 'global' tag ---

def test_no_global_tag_ever():
    """HC-1: geo_tag values can only be 'china' or 'wuxi', never 'global'."""
    event = _make_event(title_cn="Some international event")
    tags = infer_geo_tags(event)
    assert "global" not in tags


# --- cn_hotlist → content-based (same as cn_wire) ---

def test_cn_hotlist_domestic_content_china():
    """cn_hotlist 提到中国内容时标 china。"""
    event = _make_event(
        title_cn="北京召开重要会议",
        sources=[{"source_type": "cn_hotlist", "publisher": "微博热搜"}],
    )
    tags = infer_geo_tags(event)
    assert "china" in tags


def test_cn_hotlist_international_content_no_china():
    """cn_hotlist 纯国际事件（无中国关键词）不标 china（反 P2 盲标）。"""
    event = _make_event(
        title_cn="美以对伊朗军事行动进入第49天",
        sources=[{"source_type": "cn_hotlist", "publisher": "微博热搜"}],
    )
    tags = infer_geo_tags(event)
    assert "china" not in tags


# --- cn_wire → content-based geo (no longer blindly tags china) ---

def test_cn_wire_domestic_content_china():
    event = _make_event(
        title_cn="中国经济增长超预期",
        sources=[{"source_type": "cn_wire", "publisher": "中新网"}],
    )
    tags = infer_geo_tags(event)
    assert "china" in tags


def test_cn_wire_international_no_china():
    event = _make_event(
        title_cn="特朗普宣布对伊朗新制裁",
        sources=[{"source_type": "cn_wire", "publisher": "联合早报 国际"}],
    )
    tags = infer_geo_tags(event)
    assert "china" not in tags


def test_cn_wire_wuxi_from_title():
    event = _make_event(
        title_cn="无锡市发布新政策",
        sources=[{"source_type": "cn_wire", "publisher": "中新网"}],
    )
    tags = infer_geo_tags(event)
    assert "china" in tags
    assert "wuxi" in tags


def test_cn_wire_wuxi_from_publisher():
    event = _make_event(
        sources=[{"source_type": "cn_wire", "publisher": "无锡日报"}],
    )
    tags = infer_geo_tags(event)
    assert "wuxi" in tags


# --- Fallback: keyword detection ---

def test_fallback_china_from_title_keywords():
    event = _make_event(title_cn="北京召开重要会议")
    tags = infer_geo_tags(event)
    assert "china" in tags


def test_fallback_wuxi_from_summary():
    """summary_cn no longer triggers geo — title-only check prevents false positives."""
    event = _make_event(summary_cn="无锡市政府宣布...")
    tags = infer_geo_tags(event)
    assert "wuxi" not in tags


def test_fallback_wuxi_from_title():
    event = _make_event(title_cn="无锡市政府宣布新规")
    tags = infer_geo_tags(event)
    assert "china" in tags
    assert "wuxi" in tags


def test_no_geo_for_international():
    event = _make_event(title_cn="法国巴黎举办奥运会")
    tags = infer_geo_tags(event)
    assert tags == []


def test_international_event_with_china_in_summary_not_tagged():
    """P0 regression: summary mentioning China shouldn't tag international events."""
    event = _make_event(
        title_cn="内塔尼亚胡称对伊朗军事行动可能再度爆发",
        summary_cn="以色列总理内塔尼亚胡在新闻发布会上表示，中国也对此表达了关切",
    )
    tags = infer_geo_tags(event)
    assert "china" not in tags


def test_expanded_china_keywords_province():
    """Expanded keyword list catches province mentions in titles."""
    event = _make_event(title_cn="广东省出台新就业政策")
    tags = infer_geo_tags(event)
    assert "china" in tags


def test_expanded_china_keywords_government():
    """Expanded keyword list catches government body mentions."""
    event = _make_event(title_cn="国务院发布最新经济工作指导意见")
    tags = infer_geo_tags(event)
    assert "china" in tags


def test_expanded_china_keywords_hong_kong_government():
    event = _make_event(title_cn="港府公布新一批重点企业引进计划")
    tags = infer_geo_tags(event)
    assert "china" in tags


def test_expanded_china_keywords_xi_name():
    event = _make_event(title_cn="习近平就霍尔木兹海峡局势提出停火主张")
    tags = infer_geo_tags(event)
    assert "china" in tags


# --- source_mix_json robustness: string list vs dict list ---

def test_source_mix_json_string_list_detects_cn_hotlist():
    """source_mix_json stored as plain string list (DB format) must still detect source type."""
    event = {
        "title_cn": "泰国泼水节交通事故致242人遇难",
        "title_original": "Thailand Songkran traffic accident kills 242",
        "summary_cn": "",
        "sources": [],
        "source_mix_json": '["cn_hotlist"]',
        "raw_payload": {},
    }
    tags = infer_geo_tags(event)
    assert "china" not in tags, "cn_hotlist international event should not be tagged china"


def test_source_mix_json_string_list_china_event():
    """cn_hotlist event with China keyword in title should still be tagged."""
    event = {
        "title_cn": "北京市发布新能源政策",
        "title_original": "",
        "summary_cn": "",
        "sources": [],
        "source_mix_json": '["cn_hotlist"]',
        "raw_payload": {},
    }
    tags = infer_geo_tags(event)
    assert "china" in tags


# --- select_primary_geo ---

def test_primary_geo_wuxi_wins():
    assert select_primary_geo(["china", "wuxi"]) == "wuxi"


def test_primary_geo_china():
    assert select_primary_geo(["china"]) == "china"


def test_primary_geo_empty():
    assert select_primary_geo([]) == "unknown"


def test_primary_geo_world_from_international_title():
    event = _make_event(
        title_cn="法国巴黎举行全国性抗议活动",
        sources=[{"source_type": "cn_wire", "publisher": "Reuters"}],
    )
    assert select_primary_geo([], event=event) == "world"


def test_primary_geo_unknown_without_any_signal():
    assert select_primary_geo([], event=_make_event()) == "unknown"


# --- New keyword coverage: governance/party terms ---

def test_china_keyword_party_committee():
    """New keyword: 党组 (party committee) in governance titles."""
    event = _make_event(title_cn="黄果出任国家药品监督管理局党组书记")
    tags = infer_geo_tags(event)
    assert "china" in tags


def test_china_keyword_tsmc():
    """New keyword: 台积电 (TSMC) — Taiwan semiconductor company."""
    event = _make_event(title_cn="台积电一季度净利大增58%")
    tags = infer_geo_tags(event)
    assert "china" in tags


def test_china_keyword_first_tier_city():
    """New keyword: 一线城市 — China-specific economic term."""
    event = _make_event(title_cn="一线城市房价环比双双转正")
    tags = infer_geo_tags(event)
    assert "china" in tags


def test_china_keyword_ndrc():
    """New keyword: 发改委 (NDRC)."""
    event = _make_event(title_cn="发改委：粮食与能源安全是必须牢牢守住的底线")
    tags = infer_geo_tags(event)
    assert "china" in tags


def test_china_keyword_csrc():
    """New keyword: 证监会 (CSRC)."""
    event = _make_event(title_cn="证监会发布上市公司退市新规")
    tags = infer_geo_tags(event)
    assert "china" in tags


# --- Publisher-based Wuxi detection ---

def test_wuxi_publisher_tags_wuxi():
    """Known Wuxi publisher auto-tags wuxi even without Wuxi keyword in title."""
    event = _make_event(
        title_cn="新吴区出台人才引进新政策",
        sources=[{"source_type": "cn_wire", "publisher": "无锡发布"}],
    )
    tags = infer_geo_tags(event)
    assert "wuxi" in tags
    assert "china" in tags


def test_wuxi_publisher_fallback():
    """Wuxi publisher without source_type still triggers via fallback path."""
    event = _make_event(
        title_cn="梅村古镇修缮工程启动",
        sources=[{"publisher": "太湖明珠网"}],
    )
    tags = infer_geo_tags(event)
    assert "wuxi" in tags
    assert "china" in tags


def test_non_wuxi_publisher_no_wuxi_tag():
    """Non-Wuxi publisher should not auto-tag wuxi."""
    event = _make_event(
        title_cn="上海发布新政策",
        sources=[{"source_type": "cn_wire", "publisher": "中新网"}],
    )
    tags = infer_geo_tags(event)
    assert "china" in tags
    assert "wuxi" not in tags


# --- Regression: Pentagon event should NOT be china ---

def test_pentagon_event_no_china():
    """Regression for wi_8839ddf96659: Pentagon defense event from cn_hotlist.
    No China keywords → should not be tagged china."""
    event = _make_event(
        title_cn="五角大楼拟动员汽车制造商等协助生产武器",
        sources=[{"source_type": "cn_hotlist", "publisher": "微博热搜"}],
    )
    tags = infer_geo_tags(event)
    assert "china" not in tags


# --- Regression: overly-broad keywords removed from _CHINA_KEYWORDS_PATTERN ---

def test_us_medicare_not_china():
    """'全国' in Chinese translation of US news should not trigger china.
    Regression: '全国医院撤离医保计划' was US Medicare story."""
    event = _make_event(
        title_cn="全国医院撤离医保计划致数千老人面临医生短缺危机",
        sources=[{"source_type": "cn_wire", "publisher": "纽约时报 英文版"}],
    )
    tags = infer_geo_tags(event)
    assert "china" not in tags


def test_us_health_secretary_not_china():
    """'医保' alone should not trigger china.
    Regression: '美国卫生部长拟改革医保筛查' misclassified as china."""
    event = _make_event(
        title_cn="美国卫生部长拟改革医保筛查覆盖决定委员会",
        sources=[{"source_type": "cn_wire", "publisher": "中国新闻网 国际"}],
    )
    tags = infer_geo_tags(event)
    assert "china" not in tags


def test_uk_ambassador_not_china():
    """'出任' alone should not trigger china.
    Regression: '曼德尔森出任驻美大使' misclassified as china."""
    event = _make_event(
        title_cn="曼德尔森因涉伊佩斯通案获最高安检权限出任驻美大使",
        sources=[{"source_type": "cn_wire", "publisher": "联合早报 国际"}],
    )
    tags = infer_geo_tags(event)
    assert "china" not in tags


def test_npc_still_china():
    """'全国人大' (complete phrase) should still trigger china."""
    event = _make_event(
        title_cn="全国人大常委会审议通过新法律",
        sources=[{"source_type": "cn_wire", "publisher": "新华社"}],
    )
    tags = infer_geo_tags(event)
    assert "china" in tags


# --- Foreign context exclusion tests ---

def test_spain_domestic_politics_not_china():
    """'西班牙首相的国内政治' should NOT be tagged china (the word '国内' was removed)."""
    event = _make_event(
        title_cn="西班牙首相桑切斯面临国内政治危机",
        sources=[{"source_type": "cn_wire", "publisher": "联合早报 国际"}],
    )
    tags = infer_geo_tags(event)
    assert "china" not in tags


def test_us_iran_not_china():
    """Pure US/Iran news should not be tagged china."""
    event = _make_event(
        title_cn="美国加码封锁霍尔木兹海峡",
        sources=[{"source_type": "cn_wire", "publisher": "中新网"}],
    )
    tags = infer_geo_tags(event)
    assert "china" not in tags


def test_huawei_with_foreign_context_still_china():
    """华为 is a strong China keyword — should tag china even with foreign context."""
    event = _make_event(
        title_cn="华为在德国发布新一代芯片",
        sources=[{"source_type": "cn_wire", "publisher": "中新网"}],
    )
    tags = infer_geo_tags(event)
    assert "china" in tags


def test_china_explicit_with_foreign_still_china():
    """'中国' explicit mention should always tag china."""
    event = _make_event(
        title_cn="中国与俄罗斯签署能源合作协议",
        sources=[{"source_type": "cn_wire", "publisher": "中新网"}],
    )
    tags = infer_geo_tags(event)
    assert "china" in tags


def test_pure_foreign_no_china_keyword():
    """Pure foreign news with no China keywords at all → no china tag."""
    event = _make_event(
        title_cn="法国总统马克龙会见德国总理",
        sources=[{"source_type": "cn_wire", "publisher": "联合早报 国际"}],
    )
    tags = infer_geo_tags(event)
    assert "china" not in tags


def test_a_stock_with_foreign_context_suppressed():
    """'A股' is a weak China keyword — should be suppressed when foreign context is dominant."""
    event = _make_event(
        title_cn="美国制裁波及A股相关概念股",
        sources=[{"source_type": "cn_wire", "publisher": "中新网"}],
    )
    tags = infer_geo_tags(event)
    # A股 is in CHINA_KEYWORDS but not in STRONG_CHINA — with "美国" foreign context it gets suppressed
    assert "china" not in tags
