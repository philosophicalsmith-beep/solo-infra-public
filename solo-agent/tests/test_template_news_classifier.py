# -*- coding: utf-8 -*-
import pytest
from solo_agent.core.template_news_classifier import (
    classify_template,
    is_template_news,
)

@pytest.mark.parametrize("title", [
    "股东拟减持不超5%公司股份",
    "张三等股东拟减持不超3%公司股份",
    "某公司股东拟减持股份",
    "2024年净利润同比增长120%，营收达50亿元",
    "公司2024年营收同比增长50亿元",
    "2024年报：营业收入同比增长30%，净利润达10亿元",
    "2024年报营收同比增长20%",
])
def test_chinese_finance_templates_detected(title):
    assert is_template_news(title) is True

@pytest.mark.parametrize("title", [
    "Apple releases new iPhone with M3 chip",
    "Tesla股价因 Musk 言论大幅波动",
    "OpenAI发布Sora视频生成模型",
])
def test_normal_news_not_detected(title):
    assert is_template_news(title) is False

def test_empty_title_is_not_template():
    assert is_template_news("") is False
    assert is_template_news("   ") is False

def test_classify_template_returns_family():
    result = classify_template("股东拟减持不超5%公司股份")
    assert result["is_template"] is True
    assert len(result["template_family"]) > 0

def test_classify_template_normal_news():
    result = classify_template("OpenAI发布Sora视频生成模型")
    assert result["is_template"] is False
    assert result["template_family"] == ""
