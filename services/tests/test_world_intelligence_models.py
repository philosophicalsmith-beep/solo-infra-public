from __future__ import annotations

from services.app.world_intelligence_models import (
    assess_title_signal,
    build_story_key,
    extract_keywords,
    normalize_importance_label,
    stable_event_id,
)


def test_extract_keywords_supports_cjk_titles_without_falling_back_to_misc():
    keywords = extract_keywords("美联储宣布维持利率不变")

    assert "misc" not in keywords
    assert len(keywords) >= 2


def test_stable_event_id_changes_across_month_buckets():
    april_id = stable_event_id("example.com:fed|rates", bucket_hint="2026-04-15T01:00:00Z")
    may_id = stable_event_id("example.com:fed|rates", bucket_hint="2026-05-01T01:00:00Z")

    assert april_id != may_id


def test_build_story_key_is_source_neutral_for_same_story_material():
    legacy_key = build_story_key(
        title="OpenAI launches new agent tooling",
        url="https://example.com/agent-tooling",
        published_at="2026-04-14T00:00:00Z",
        publisher="Reuters",
        raw_payload={"source_type": "legacy_feed"},
    )
    cn_wire_key = build_story_key(
        title="OpenAI launches new agent tooling",
        url="https://example.com/agent-tooling",
        published_at="2026-04-14T00:00:00Z",
        publisher="Reuters",
        raw_payload={"source_type": "cn_wire"},
    )

    assert legacy_key == cn_wire_key


def test_assess_title_signal_downgrades_generic_archive_style_titles():
    signal = assess_title_signal("israel crime in israel article")

    assert signal["level"] == "weak"


def test_assess_title_signal_downgrades_cjk_generic_suffix_titles():
    signal = assess_title_signal("中东伊朗文章")

    assert signal["level"] == "weak"


def test_assess_title_signal_rejects_teaser_style_archive_titles():
    signal = assess_title_signal("articles know ahead corning earnings release")

    assert signal["level"] == "reject"


def test_assess_title_signal_rejects_timestamp_slug_titles():
    signal = assess_title_signal("cm vijayan on proposed delimitation bill20260415185643")

    assert signal["level"] == "reject"


# --- P0-1: structured-row story_key 粗化测试 ---

def test_build_story_key_structured_row_uses_root_cameo_code():
    """同一事件不同CAMEO编码应产生相同的根签名前缀。"""
    # CAMEO 042 vs 043，同一对 actor，应共享前缀
    export_row_042 = [""] * 60
    export_row_042[26] = "042"  # EventRootCode slot
    export_row_042[6] = "UNITED STATES"
    export_row_042[18] = "IRAN"

    export_row_043 = [""] * 60
    export_row_043[26] = "043"
    export_row_043[6] = "UNITED STATES"
    export_row_043[18] = "IRAN"

    key_042 = build_story_key(
        title="US Iran consult",
        url="http://example.com/a",
        published_at="2026-04-15T00:00:00Z",
        raw_payload={"export_row": export_row_042},
    )
    key_043 = build_story_key(
        title="US Iran consult",
        url="http://example.com/b",
        published_at="2026-04-15T00:00:00Z",
        raw_payload={"export_row": export_row_043},
    )
    # 两个 key 应该相同（因为根编码 "04" 和 actors 相同）
    assert key_042 == key_043


def test_build_story_key_structured_row_different_actors_different_key():
    """不同 actor 对应不同故事。"""
    export_a = [""] * 60
    export_a[26] = "042"
    export_a[6] = "UNITED STATES"
    export_a[18] = "IRAN"

    export_b = [""] * 60
    export_b[26] = "042"
    export_b[6] = "CHINA"
    export_b[18] = "JAPAN"

    key_a = build_story_key(
        title="test", url="http://a.com", published_at="2026-04-15T00:00:00Z",
        raw_payload={"export_row": export_a},
    )
    key_b = build_story_key(
        title="test", url="http://b.com", published_at="2026-04-15T00:00:00Z",
        raw_payload={"export_row": export_b},
    )
    assert key_a != key_b


def test_build_story_key_structured_row_same_actors_different_days_different_key():
    """同 actor 对 + 同 root code，但不同日期 → 不同 story_key（防过合并）。"""
    export_day1 = [""] * 60
    export_day1[26] = "042"
    export_day1[6] = "UNITED STATES"
    export_day1[18] = "IRAN"

    export_day2 = [""] * 60
    export_day2[26] = "043"
    export_day2[6] = "UNITED STATES"
    export_day2[18] = "IRAN"

    key_apr15 = build_story_key(
        title="US Iran sanctions talk",
        url="http://example.com/a",
        published_at="2026-04-15T10:00:00Z",
        raw_payload={"export_row": export_day1},
    )
    key_apr18 = build_story_key(
        title="US Iran military posture",
        url="http://example.com/b",
        published_at="2026-04-18T10:00:00Z",
        raw_payload={"export_row": export_day2},
    )
    # 不同日期的事件不应共享 key
    assert key_apr15 != key_apr18


def test_build_story_key_structured_row_same_day_same_actors_merges():
    """同 actor + 同 root code + 同日 → 应共享 story_key（这是合并的正常路径）。"""
    export_a = [""] * 60
    export_a[26] = "042"
    export_a[6] = "UNITED STATES"
    export_a[18] = "IRAN"

    export_b = [""] * 60
    export_b[26] = "043"
    export_b[6] = "UNITED STATES"
    export_b[18] = "IRAN"

    key_a = build_story_key(
        title="US Iran consult morning",
        url="http://example.com/a",
        published_at="2026-04-15T08:00:00Z",
        raw_payload={"export_row": export_a},
    )
    key_b = build_story_key(
        title="US Iran consult afternoon",
        url="http://example.com/b",
        published_at="2026-04-15T18:00:00Z",
        raw_payload={"export_row": export_b},
    )
    assert key_a == key_b


def test_build_story_key_structured_row_without_actor2_incorporates_title_fingerprint():
    """P0 回归: 当结构化事件行缺少 actor2 时，story_key 必须追加标题关键词指纹，
    防止同 root_code + 同 actor1 + 同日的不相关事件被过合并。

    线上曾出现: 6 条 actor1=AUSTRALIAN / actor2=空 / root=04 的不同股市分析
    全部被压成单一事件（story_key='04:australian:2026-04-17'）。
    """
    export_profit = [""] * 60
    export_profit[26] = "040"  # CAMEO 040 consult
    export_profit[6] = "AUS"
    export_profit[7] = "AUSTRALIAN"
    export_profit[18] = ""  # actor2 empty
    export_profit[17] = ""

    export_acquisition = [""] * 60
    export_acquisition[26] = "040"
    export_acquisition[6] = "AUS"
    export_acquisition[7] = "AUSTRALIAN"
    export_acquisition[18] = ""
    export_acquisition[17] = ""

    key_profit = build_story_key(
        title="profit taking cools rally and rsi",
        url="https://thebull.com.au/a",
        published_at="2026-04-17T08:00:00Z",
        raw_payload={"export_row": export_profit},
    )
    key_acquisition = build_story_key(
        title="as acquisition moved to phase review",
        url="https://thebull.com.au/b",
        published_at="2026-04-17T08:00:00Z",
        raw_payload={"export_row": export_acquisition},
    )

    # 两个完全不同的股市话题，不应共享 story_key
    assert key_profit != key_acquisition, (
        f"actor2 缺失时 story_key 被过合并: profit={key_profit} acquisition={key_acquisition}"
    )


def test_build_story_key_structured_row_without_actor2_same_title_still_merges():
    """反向测试: actor2 缺失但同标题仍应合并（避免指纹过严）。"""
    export_a = [""] * 60
    export_a[26] = "040"
    export_a[6] = "AUS"
    export_a[7] = "AUSTRALIAN"

    export_b = [""] * 60
    export_b[26] = "040"
    export_b[6] = "AUS"
    export_b[7] = "AUSTRALIAN"

    key_a = build_story_key(
        title="profit taking cools rally and rsi",
        url="https://a.example.com/a",
        published_at="2026-04-17T08:00:00Z",
        raw_payload={"export_row": export_a},
    )
    key_b = build_story_key(
        title="profit taking cools rally and rsi",
        url="https://b.example.com/b",
        published_at="2026-04-17T08:00:00Z",
        raw_payload={"export_row": export_b},
    )
    assert key_a == key_b


def test_assess_title_signal_rejects_preposition_lead_fragments():
    """P1 回归: 以介词/连词起首的标题碎片（URL slug 残留）应被拒绝，
    防止 LLM 基于碎片幻觉翻译。

    线上样本: 'than ngos and civil society groups' → 被翻译成'布基纳法索武装冲突升级'。
    """
    for title in [
        "than ngos and civil society groups",
        "as acquisition moved to phase review",
        "at as range trading hides rotation",
        "with many countries facing challenges",
    ]:
        signal = assess_title_signal(title)
        assert signal["level"] in ("reject", "weak"), (
            f"碎片标题未被降级: {title} → {signal['level']}"
        )


def test_build_story_key_cluster_hints_keep_juhe_titles_distinct_within_same_category():
    key_a = build_story_key(
        title="国务院部署稳就业新举措",
        url="https://example.cn/a",
        published_at="2026-04-16T10:30:00Z",
        raw_payload={"cluster_hints": ["国内", "国务院部署稳就业新举措"]},
    )
    key_b = build_story_key(
        title="多地推动以旧换新政策落地",
        url="https://example.cn/b",
        published_at="2026-04-16T10:40:00Z",
        raw_payload={"cluster_hints": ["国内", "多地推动以旧换新政策落地"]},
    )

    assert key_a != key_b


# --- P0-2: 垃圾标题检测测试 ---

def test_assess_title_signal_rejects_low_info_density_title():
    """全部 token ≤3字符且无CJK的标题应被拒绝。"""
    signal = assess_title_signal("en articles vsjo a16")
    assert signal["level"] == "reject"


def test_assess_title_signal_rejects_lang_code_articles_pattern():
    """语言代码 + articles + 随机碎片 应被拒绝。"""
    signal = assess_title_signal("fr articles xyz 2b")
    assert signal["level"] == "reject"


def test_assess_title_signal_keeps_real_short_titles():
    """短但有信息量的标题不应误杀。"""
    signal = assess_title_signal("Gaza ceasefire talks")
    assert signal["level"] in ("strong", "weak")


# --- P1-1: importance 归一化测试 ---

def test_normalize_importance_label_chinese():
    assert normalize_importance_label("高") == "high"
    assert normalize_importance_label("中") == "medium"
    assert normalize_importance_label("低") == "low"


def test_normalize_importance_label_english_case_insensitive():
    assert normalize_importance_label("High") == "high"
    assert normalize_importance_label("MEDIUM") == "medium"
    assert normalize_importance_label("Low") == "low"


def test_normalize_importance_label_passthrough_valid():
    assert normalize_importance_label("high") == "high"
    assert normalize_importance_label("medium") == "medium"
    assert normalize_importance_label("low") == "low"
    assert normalize_importance_label("critical") == "critical"


def test_normalize_importance_label_unknown_defaults_to_low():
    assert normalize_importance_label("unknown_value") == "low"
    assert normalize_importance_label("") == "low"
    assert normalize_importance_label(None) == "low"


def test_extract_keywords_keeps_more_cjk_tokens_for_long_titles():
    keywords = extract_keywords("中国央行发布绿色金融支持工具实施细则征求意见稿")

    assert "misc" not in keywords
    assert "绿色" in keywords
    assert len(keywords) >= 8


def test_extract_keywords_interleaves_ascii_and_cjk_when_limit_is_tight():
    keywords = extract_keywords("Apple 发布 M5 芯片", limit=2)

    assert "apple" in keywords
    assert any(token in keywords for token in {"发布", "芯片"})
