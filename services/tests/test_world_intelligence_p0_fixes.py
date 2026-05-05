"""Tests for P0 visibility fixes: authority publishers, geo-tagging, importance gating."""

import pytest


def test_chinese_publishers_in_authority_list():
    """Chinese news sources must be recognized as authoritative."""
    from services.app.world_intelligence_config import ROUGH_AUTHORITY_PUBLISHERS

    expected = {"中国新闻网", "联合早报", "财新网", "澎湃新闻", "新浪新闻", "腾讯新闻"}
    for pub in expected:
        assert pub in ROUGH_AUTHORITY_PUBLISHERS, f"{pub} missing from ROUGH_AUTHORITY_PUBLISHERS"


def test_authority_identity_with_publisher_suffix():
    """Publisher names with feed suffixes (e.g. '中国新闻网 国际') must match."""
    from services.app.world_intelligence_models import canonical_authority_identity

    # Exact match
    assert canonical_authority_identity(publisher="中国新闻网") != ""
    # With suffix
    assert canonical_authority_identity(publisher="中国新闻网 国际") != ""
    assert canonical_authority_identity(publisher="联合早报 国际") != ""
    assert canonical_authority_identity(publisher="财新网 最新") != ""


def test_authority_identity_with_chinese_domain():
    """Chinese news URLs must be recognized via domain aliases."""
    from services.app.world_intelligence_models import canonical_authority_identity

    assert canonical_authority_identity(url="https://www.chinanews.com.cn/gj/2026/04-16/123.shtml") != ""
    assert canonical_authority_identity(url="https://www.zaobao.com/news/world/story20260416") != ""
    assert canonical_authority_identity(url="https://economy.caixin.com/2026-04-16/102434601.html") != ""
    assert canonical_authority_identity(url="https://www.thepaper.cn/newsDetail_forward_32984566") != ""
    assert canonical_authority_identity(url="https://finance.sina.com.cn/jjxw/2026-04-16/doc-123.shtml") != ""
    assert canonical_authority_identity(url="https://new.qq.com/rain/a/20260416A03T5H00") != ""


def test_is_rough_authority_detects_chinese_sources():
    """is_rough_authority_source must return True for Chinese authority sources."""
    from services.app.world_intelligence_models import is_rough_authority_source

    assert is_rough_authority_source(publisher="澎湃新闻")
    assert is_rough_authority_source(publisher="新浪新闻", url="https://finance.sina.com.cn/x")
    assert is_rough_authority_source(url="https://www.zaobao.com/x")
    # Non-authority still False
    assert not is_rough_authority_source(publisher="random-blog", url="https://example.com")


def test_cn_wire_international_event_no_china_geo():
    """cn_wire events about international affairs should NOT be tagged 'china'."""
    from services.app.world_intelligence_geo import infer_geo_tags

    event = {
        "title_cn": "特朗普宣称以黎领导人将举行34年来首次直接对话",
        "title_original": "特朗普称以黎将对话",
        "summary_cn": "特朗普宣称以黎领导人将举行34年来首次直接对话",
        "sources": [{"source_type": "cn_wire", "publisher": "联合早报 国际"}],
    }
    tags = infer_geo_tags(event)
    assert "china" not in tags, "International event from cn_wire should not be tagged china"


def test_cn_wire_domestic_event_gets_china_geo():
    """cn_wire events about China should be tagged 'china'."""
    from services.app.world_intelligence_geo import infer_geo_tags

    event = {
        "title_cn": "贵州茅台首次营收净利双负增 分红上调 4 个百分点",
        "title_original": "贵州茅台首次年收入和净利润双负增长",
        "summary_cn": "中国白酒巨头贵州茅台2025年首次营收净利双降",
        "sources": [{"source_type": "cn_wire", "publisher": "财新网 最新"}],
    }
    tags = infer_geo_tags(event)
    assert "china" in tags, "Domestic event about Chinese company should be tagged china"


def test_cn_wire_wuxi_event_gets_wuxi_geo():
    """cn_wire events mentioning Wuxi should get both china and wuxi tags."""
    from services.app.world_intelligence_geo import infer_geo_tags

    event = {
        "title_cn": "无锡市推进产业升级新政策",
        "summary_cn": "江苏无锡发布产业升级政策",
        "sources": [{"source_type": "cn_wire"}],
    }
    tags = infer_geo_tags(event)
    assert "china" in tags
    assert "wuxi" in tags


def test_cn_hotlist_international_event_no_china_geo():
    """P2 反转: cn_hotlist 国际事件不应盲标 china。

    微博/知乎/抖音等中国热榜是中国聚合器，但话题可能是国际事件
    （线上样本：'美以对伊朗军事行动第49天'、'伊朗击落美军C-130'）。
    这些事件在「中国」板块出现会误导用户。改为与 cn_wire 同 content-based 检测。
    """
    from services.app.world_intelligence_geo import infer_geo_tags

    event = {
        "title_cn": "特朗普对伊朗施压",
        "summary_cn": "美国制裁伊朗",
        "sources": [{"source_type": "cn_hotlist"}],
    }
    tags = infer_geo_tags(event)
    assert "china" not in tags, "cn_hotlist 国际事件不应盲标 china"


def test_cn_hotlist_domestic_event_gets_china_geo():
    """cn_hotlist 提到中国内容时仍应标 china。"""
    from services.app.world_intelligence_geo import infer_geo_tags

    event = {
        "title_cn": "海南足协处罚海口队违规行为",
        "summary_cn": "中国足协通报",
        "sources": [{"source_type": "cn_hotlist"}],
    }
    tags = infer_geo_tags(event)
    assert "china" in tags


def test_normalize_primary_geo_drops_stale_china_for_foreign_event():
    """已写入的 china 主地域在明显国际事件上应被读模型纠正。"""
    from services.app.world_intelligence_geo import normalize_primary_geo

    event = {
        "title_cn": "马里国防部长萨迪奥·卡马拉在协调袭击中身亡",
        "summary_cn": "马里多地发生协同攻击，国防部长在住所遭袭身亡。",
        "sources": [
            {"source_type": "cn_wire", "publisher": "Al Jazeera All"},
            {"source_type": "cn_wire", "publisher": "France24"},
        ],
    }

    assert normalize_primary_geo("china", event=event) == "world"


def test_migrate_existing_event_geo_persists_stale_china_row(tmp_path):
    """geo 回填应修正库里仍存着的 stale china，而不只是读模型纠偏。"""
    import sqlite3

    from services.app.intelligence.geo import migrate_existing_event_geo
    from services.app.world_intelligence_ingest import init_world_intelligence_tables

    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)

    with sqlite3.connect(db_path) as conn:
        conn.execute(
            """
            INSERT INTO world_intel_events (
                event_id, run_id, story_key, window_start, window_end,
                title_cn, title_original, summary_cn, main_category,
                source_count, importance_judgement, continuity_state,
                classification_confidence, merge_confidence, rank_bucket, created_at, primary_geo
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "wi_e73283eafc50",
                "run-1",
                "story-1",
                "2026-04-26T00:00:00Z",
                "2026-04-27T00:00:00Z",
                "马里国防部长萨迪奥·卡马拉在协调袭击中身亡",
                "Mali Defence Minister killed in coordinated attacks",
                "马里多地发生协同攻击，国防部长在住所遭袭身亡。",
                "国际",
                2,
                "high",
                "new",
                0.9,
                0.1,
                "high",
                "2026-04-26T12:00:00Z",
                "china",
            ),
        )
        conn.execute(
            """
            INSERT INTO world_intel_event_sources (
                event_id, publisher, url, source_type, published_at, title_original
            )
            VALUES (?, ?, ?, ?, ?, ?), (?, ?, ?, ?, ?, ?)
            """,
            (
                "wi_e73283eafc50",
                "France24",
                "https://www.france24.com/example",
                "cn_wire",
                "2026-04-26T12:00:00Z",
                "Mali Defence Minister killed in al Qaeda-linked attack",
                "wi_e73283eafc50",
                "Al Jazeera All",
                "https://www.aljazeera.com/example",
                "cn_wire",
                "2026-04-26T12:05:00Z",
                "Mali's Defence Minister killed amid coordinated attacks",
            ),
        )
        conn.commit()

    stats = migrate_existing_event_geo(db_path)

    assert stats["changed"] == 1
    assert stats["removed_china"] == 1

    with sqlite3.connect(db_path) as conn:
        new_primary = conn.execute(
            "SELECT primary_geo FROM world_intel_events WHERE event_id = ?",
            ("wi_e73283eafc50",),
        ).fetchone()[0]

    assert new_primary == "world"


def test_china_keywords_include_hainan():
    """P2 扩充: 海南/青海/甘肃 等省份。"""
    from services.app.world_intelligence_geo import infer_geo_tags

    event = {
        "title_cn": "海南足协发布最新规定",
        "sources": [{"source_type": "cn_wire"}],
    }
    assert "china" in infer_geo_tags(event)


def test_china_keywords_include_jing_hu_shorthand():
    """P2 扩充: 京沪/长三角/粤港澳 等组合词（单字'京''沪'太泛不加）。"""
    from services.app.world_intelligence_geo import infer_geo_tags

    for title in ["京沪二手房价持续下滑", "长三角一体化进入新阶段", "粤港澳大湾区发布新政"]:
        event = {"title_cn": title, "sources": [{"source_type": "cn_wire"}]}
        assert "china" in infer_geo_tags(event), f"'{title}' 应被识别为中国事件"


def test_china_keywords_include_state_owned_enterprise_terms():
    """P2 扩充: 中资/国企/央企/国资 等国企术语。"""
    from services.app.world_intelligence_geo import infer_geo_tags

    for title in ["多家中资企业赴海外投资", "央企改革进入深水区", "国资委发布最新指导意见"]:
        event = {"title_cn": title, "sources": [{"source_type": "cn_wire"}]}
        assert "china" in infer_geo_tags(event), f"'{title}' 应被识别为中国事件"


def test_importance_gating_allows_authority_source():
    """Authority source events should pass importance gating even with 1 source."""
    from services.app.world_intelligence_build import _should_attempt_cloud_importance

    group = {
        "source_count": 1,
        "title_original": "贵州茅台2025年净利润同比降4.53%",
        "sources": [{"publisher": "财新网 最新", "url": "https://economy.caixin.com/x"}],
    }
    rule_result = {"importance_judgement": "low"}
    assert _should_attempt_cloud_importance(group=group, rule_result=rule_result), \
        "Authority source should pass importance gating with 1 source"


def test_importance_gating_blocks_non_authority_single_source():
    """Non-authority single-source events should still be blocked."""
    from services.app.world_intelligence_build import _should_attempt_cloud_importance

    group = {
        "source_count": 1,
        "title_original": "random blog post about something",
        "sources": [{"publisher": "random-blog", "url": "https://example.com/post"}],
    }
    rule_result = {"importance_judgement": "low"}
    assert not _should_attempt_cloud_importance(group=group, rule_result=rule_result), \
        "Non-authority single-source should not pass importance gating"
