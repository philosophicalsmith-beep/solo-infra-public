"""Tests for deterministic summary citation V1.1."""

from __future__ import annotations

from services.app.world_intelligence_summary_citations import (
    build_event_summary_claims,
    _split_claims,
    _tokenize,
)


def _src(title="", url="", publisher="", snippet="", title_cn=""):
    return {
        "title_original": title,
        "title_cn": title_cn,
        "url": url,
        "publisher": publisher,
        "snippet": snippet,
    }


def test_returns_empty_when_no_summary():
    assert build_event_summary_claims({}) == []
    assert build_event_summary_claims({"event_overview": "   "}) == []


def test_split_claims_caps_and_skips_short_fragments():
    text = "短。这是一段较长的中文摘要。再来一段较长的内容。第三段也足够长。第四段同样足够长。第五段会被舍弃。"
    pieces = _split_claims(text)
    assert "短" not in pieces  # below MIN_CLAIM_CHARS
    # build_event_summary_claims caps to 4
    event = {
        "event_overview": text,
        "summary_source_basis": [_src(title=t, publisher="新华社") for t in
                                 ["这是一段较长的中文摘要相关报道",
                                  "再来一段较长的内容跟进",
                                  "第三段也足够长的报道",
                                  "第四段同样足够长的事实",
                                  "第五段会被舍弃的内容"]],
    }
    claims = build_event_summary_claims(event)
    assert len(claims) <= 4


def test_matched_weak_unmatched_three_levels():
    event = {
        "event_overview": "美联储宣布加息二十五个基点。市场普遍预期不变。完全无关的随机内容散布。",
        "summary_source_basis": [
            _src(title="美联储宣布加息二十五个基点决定", publisher="WSJ"),
            _src(title="市场对加息保持稳定", publisher="路透"),
        ],
    }
    claims = build_event_summary_claims(event)
    # claim 0 has many overlaps with src 1 → matched
    assert any(c["confidence"] == "matched" for c in claims)
    # last claim has no overlap → unmatched
    assert any(c["confidence"] == "unmatched" for c in claims)


def test_source_refs_index_aligns_with_summary_source_basis():
    event = {
        "event_overview": "诺贝尔奖授予三位科学家。颁奖典礼在斯德哥尔摩举行。",
        "summary_source_basis": [
            _src(title="诺贝尔物理学奖授予三位科学家", publisher="新华社", url="https://x/1"),
            _src(title="颁奖典礼斯德哥尔摩举行", publisher="BBC", url="https://x/2"),
        ],
    }
    claims = build_event_summary_claims(event)
    assert claims
    refs = claims[0]["source_refs"]
    assert refs and 1 <= refs[0]["index"] <= 2


def test_updates_indices_continue_after_sources():
    event = {
        "event_overview": "增量更新提及新的细节进展。",
        "summary_source_basis": [
            _src(title="原始报道首次发布的细节", publisher="新华社"),
        ],
        "timeline_updates": [
            {"title_cn": "新的细节进展跟踪", "publisher": "财新", "url": "https://x/u1"},
        ],
    }
    claims = build_event_summary_claims(event)
    refs = claims[0]["source_refs"]
    assert any(r["index"] == 2 and r["kind"] == "update" for r in refs)


def test_tokenize_strips_stopword_chars_and_words():
    toks = _tokenize("the OpenAI 发布 了 新版本")
    # 'the' stopword removed, 'openai' kept
    assert "the" not in toks
    assert "openai" in toks
    # 中文停用字 '了' bigrams skipped
    assert "了 " not in toks


# ---- V1.1 hardening tests ---------------------------------------------------

def test_low_info_word_overlap_does_not_match():
    """只靠 表示/进行/相关/最新/报道/记者 这种低信息 bigram，不能让 claim 变 matched。"""
    event = {
        "event_overview": "记者表示相关进行最新报道。",  # 全是 stopword bigrams
        "summary_source_basis": [
            _src(
                title="记者进行相关最新报道",  # 同样全是 stopword
                publisher="新华社",
            ),
        ],
    }
    claims = build_event_summary_claims(event)
    # claim 只剩 stopword bigram → 整个 claim 没有 token，应被忽略；
    # 即使没忽略，confidence 不应是 matched。
    if claims:
        assert all(c["confidence"] != "matched" for c in claims)


def test_requires_two_distinct_content_tokens_for_matched():
    """单 token 重叠仅 weak，>=2 个不同实质 token 重叠才 matched。"""
    event = {
        "event_overview": "基点。",  # 太短，会被 _MIN_CLAIM_CHARS=6 过滤
        "summary_source_basis": [_src(title="美联储宣布加息二十五个基点")],
    }
    assert build_event_summary_claims(event) == []

    # 再做一个：claim 与 source 只共享 1 个实质 bigram
    event2 = {
        "event_overview": "国际能源价格出现波动迹象。",
        "summary_source_basis": [_src(title="今日蔬菜价格普遍上涨")],
    }
    claims = build_event_summary_claims(event2)
    # 只有 "价格" 一个共同 bigram → weak 或 unmatched，绝不能 matched
    assert claims
    assert all(c["confidence"] != "matched" for c in claims)


def test_weak_match_exposes_confidence_for_consumers():
    event = {
        "event_overview": "国际能源价格出现波动迹象。",
        "summary_source_basis": [
            _src(title="今日蔬菜价格普遍上涨", publisher="新华社", url="https://x/1"),
        ],
    }
    event["summary_claims"] = build_event_summary_claims(event)
    assert event["summary_claims"]
    assert all(claim["confidence"] in {"weak", "unmatched"} for claim in event["summary_claims"])


def test_max_two_refs_per_claim():
    """每个 claim 最多 2 个 ref，第三条来源即使重叠很高也不进 source_refs。"""
    event = {
        "event_overview": "美联储加息二十五个基点决议公布。",
        "summary_source_basis": [
            _src(title="美联储加息二十五个基点决议公布详细", publisher="A"),
            _src(title="美联储加息二十五个基点决议", publisher="B"),
            _src(title="美联储加息二十五个基点决议解读", publisher="C"),
        ],
    }
    claims = build_event_summary_claims(event)
    assert claims
    assert all(len(c["source_refs"]) <= 2 for c in claims)


def test_source_index_alignment_preserved_across_sources_and_updates():
    """ref index 必须仍与 summary_source_basis (前 8) + timeline_updates 顺序一致。"""
    event = {
        "event_overview": "重要消息：央行降息决定公布。后续追踪显示市场反应平稳。",
        "summary_source_basis": [
            _src(title="央行降息决定公布完整内容", publisher="X", url="https://x/1"),
            _src(title="央行降息决定影响评估", publisher="Y", url="https://x/2"),
        ],
        "timeline_updates": [
            {"title_cn": "市场反应平稳跟踪", "publisher": "Z", "url": "https://x/u"},
        ],
    }
    claims = build_event_summary_claims(event)
    assert claims
    # claim 0 → 来源在 index 1 / 2；claim 1 → update 在 index 3 (=2+1)
    seen = {(r["index"], r["kind"]) for c in claims for r in c["source_refs"]}
    # 至少看到 source 的 index 1 或 2，以及 update 的 index 3
    assert any(idx in {1, 2} and kind == "source" for idx, kind in seen)
    assert any(idx == 3 and kind == "update" for idx, kind in seen)


def test_unmatched_claim_remains_explicit_for_consumers():
    event = {
        "event_overview": "完全无关的随机段落。",
        "summary_source_basis": [_src(title="另一件不相关的事情", publisher="P")],
    }
    event["summary_claims"] = build_event_summary_claims(event)
    assert event["summary_claims"]
    assert all(claim["confidence"] == "unmatched" for claim in event["summary_claims"])
