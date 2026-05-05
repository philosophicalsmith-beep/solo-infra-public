"""Deterministic, claim-level summary citation V1.

目标：把事件摘要切成 1-4 个 claim，对每个 claim 用关键词重叠匹配
event_sources 与 recent_updates 中的可见证据，给前台一个可核验的
"这一句来自哪个来源" 的低置信度引用层。

非目标：
- 不做 RAG / embedding / LLM；本模块完全 deterministic
- 不做 token 级 / 句子级精准对齐；只做粗粒度 keyword overlap
- 未匹配的 claim 必须明确显示 unmatched，不允许编造来源

输出：summary_claims = [
    {
        "text": str,
        "source_refs": [{"index": int (1-based), "kind": "source"|"update",
                          "url": str, "publisher": str, "title": str}],
        "confidence": "matched" | "weak" | "unmatched",
        "match_score": float,
    },
    ...
]

index 在 summary_source_basis（前 8 条来源）+ timeline_updates 的统一序号
中分配：sources 占 1..N，updates 接续 N+1..N+M。消费端可直接按
[n] 渲染脚标并在底部 list 上对应。
"""

from __future__ import annotations

import re
from typing import Any


_SENTENCE_SPLIT = re.compile(r"[。！？；;\n]+")
_MAX_CLAIMS = 4
_MIN_CLAIM_CHARS = 6
_STRONG_OVERLAP_THRESHOLD = 2  # >=2 distinct content tokens → matched
_WEAK_OVERLAP_THRESHOLD = 1


def build_event_summary_claims(event: dict[str, Any]) -> list[dict[str, Any]]:
    """从 event detail payload 构造 deterministic claim-level citations。"""
    summary = str(event.get("event_overview") or event.get("summary_cn") or "").strip()
    if not summary:
        return []

    sources = list(event.get("summary_source_basis") or event.get("sources") or [])[:8]
    updates = list(event.get("timeline_updates") or event.get("recent_updates") or [])

    indexed_evidence: list[dict[str, Any]] = []
    for i, src in enumerate(sources, start=1):
        text = " ".join(
            str(src.get(field) or "")
            for field in ("title_original", "title_cn", "snippet", "publisher", "url")
        )
        indexed_evidence.append(
            {
                "index": i,
                "kind": "source",
                "tokens": _tokenize(text),
                "url": str(src.get("url") or ""),
                "publisher": str(src.get("publisher") or ""),
                "title": str(src.get("title_original") or src.get("title_cn") or ""),
            }
        )
    base = len(sources)
    for j, upd in enumerate(updates, start=1):
        text = " ".join(
            str(upd.get(field) or "")
            for field in ("title_cn", "title_original", "summary_cn", "snippet", "publisher")
        )
        indexed_evidence.append(
            {
                "index": base + j,
                "kind": "update",
                "tokens": _tokenize(text),
                "url": str(upd.get("url") or ""),
                "publisher": str(upd.get("publisher") or ""),
                "title": str(upd.get("title_cn") or upd.get("title_original") or ""),
            }
        )

    claims: list[dict[str, Any]] = []
    for raw in _split_claims(summary):
        claim_tokens = _tokenize(raw)
        if not claim_tokens:
            continue
        scored = []
        for ev in indexed_evidence:
            overlap = claim_tokens & ev["tokens"]
            if overlap:
                scored.append((len(overlap), ev))
        scored.sort(key=lambda pair: (-pair[0], pair[1]["index"]))
        # Cap to 2 refs per claim — V1.1 keeps it conservative; extra hits are
        # still reflected in the footer via other claims.
        top = scored[:2]
        best_overlap = top[0][0] if top else 0
        if best_overlap >= _STRONG_OVERLAP_THRESHOLD:
            confidence = "matched"
        elif best_overlap >= _WEAK_OVERLAP_THRESHOLD:
            confidence = "weak"
        else:
            confidence = "unmatched"
        refs = [
            {
                "index": ev["index"],
                "kind": ev["kind"],
                "url": ev["url"],
                "publisher": ev["publisher"],
                "title": ev["title"],
                "overlap": int(score),
            }
            for score, ev in top
        ]
        claims.append(
            {
                "text": raw,
                "source_refs": refs,
                "confidence": confidence,
                "match_score": float(best_overlap),
            }
        )
        if len(claims) >= _MAX_CLAIMS:
            break
    return claims


def _split_claims(summary: str) -> list[str]:
    pieces = [piece.strip() for piece in _SENTENCE_SPLIT.split(summary)]
    return [p for p in pieces if len(p) >= _MIN_CLAIM_CHARS]


_CHINESE_RUN = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff]+")
_ASCII_WORD = re.compile(r"[A-Za-z0-9][A-Za-z0-9\-_.]{1,}")
_STOPWORDS_CHARS = set("的了和与及或而但是在为对于由从向到中外这那一些个种次年月日时分秒以及")
_STOPWORDS_WORDS = {
    "the", "a", "an", "of", "and", "or", "to", "in", "on", "for", "with", "by",
    "is", "are", "was", "were", "be", "been", "as", "at", "from", "this", "that",
    "it", "its", "but", "not",
}
# 中文常见低信息 bigram：动词/连接词/记者用语等，匹配它们不构成实质证据。
# 这些 bigram 在 _tokenize 中作为整体被剔除，不会污染 claim/source overlap。
_STOPWORDS_BIGRAMS = {
    "表示", "进行", "相关", "最新", "消息", "报道", "记者", "当地", "方面",
    "已经", "可能", "仍然", "继续", "宣布", "指出", "今日", "今天", "昨日",
    "明天", "目前", "近日", "据悉", "认为", "表态", "强调", "回应", "称为",
    "新的", "一个", "我们", "他们", "你们", "他说", "她说", "据称",
}


def _tokenize(text: str) -> set[str]:
    """生成低噪 keyword 集合：中文 bigram + 英数字 word，剔除常见停用。"""
    if not text:
        return set()
    out: set[str] = set()
    lowered = text.lower()
    for run in _CHINESE_RUN.findall(lowered):
        if len(run) <= 1:
            continue
        for i in range(len(run) - 1):
            bigram = run[i : i + 2]
            if bigram[0] in _STOPWORDS_CHARS or bigram[1] in _STOPWORDS_CHARS:
                continue
            if bigram in _STOPWORDS_BIGRAMS:
                continue
            out.add(bigram)
    for word in _ASCII_WORD.findall(lowered):
        if word in _STOPWORDS_WORDS:
            continue
        out.add(word)
    return out
