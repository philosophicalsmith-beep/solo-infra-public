"""Shared helpers for world intelligence V1."""

from __future__ import annotations

from datetime import UTC, datetime
import hashlib
import json
import re
from urllib.parse import urlparse

from services.app.world_intelligence_config import ROUGH_AUTHORITY_PUBLISHERS

_STOPWORDS = {
    "a",
    "an",
    "and",
    "are",
    "as",
    "at",
    "be",
    "by",
    "for",
    "from",
    "in",
    "into",
    "is",
    "it",
    "of",
    "on",
    "or",
    "that",
    "the",
    "to",
    "with",
}
_CJK_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff]+")
_GENERIC_TITLE_TOKENS = {
    "article",
    "articles",
    "articleshow",
    "breaking",
    "cms",
    "detail",
    "details",
    "exclusive",
    "headline",
    "htm",
    "html",
    "index",
    "latest",
    "live",
    "news",
    "php",
    "post",
    "story",
    "stories",
    "update",
    "updates",
    "video",
    "watch",
}
_URL_WRAPPER_PREFIX_TOKENS = {
    "article",
    "articles",
    "detail",
    "details",
    "news",
    "post",
    "story",
    "stories",
}
_URL_WRAPPER_SUFFIX_TOKENS = {
    "amp",
    "articleshow",
    "cms",
    "htm",
    "html",
    "index",
    "php",
}
_GENERIC_CJK_TITLE_SUFFIXES = (
    "文章",
    "报道",
    "消息",
    "档案",
    "存档",
    "前线",
)
_CJK_TIME_ONLY_RE = re.compile(
    r"^(?:(?:\d{2,4}年)?(?:\d{1,2}月)?(?:\d{1,2}[日号])?|今天|今日|昨日|昨夜|昨晚|今晨|今晚|本周|上周|周[一二三四五六日天]|星期[一二三四五六日天])"
    r"(?:凌晨|清晨|早间|上午|中午|午后|下午|傍晚|晚间|晚上|夜间|深夜)?$"
)
_GENERIC_CJK_TITLE_RE = re.compile(
    r"^(?:突发|快讯|最新|刚刚|重磅|详情|现场|视频|图集|新闻|消息|通报|通知|回应|声明|情况)"
    r"(?:消息|新闻|通报|通知|回应|声明|情况|详情|画面|来了|发布|公布)?$"
)
_TEASER_LEAD_PHRASES = {
    ("know", "ahead"),
}
# P1 防 LLM 幻觉: 以介词/连词/关系代词起首的英文标题，通常是 URL slug 截断产生的碎片
# （如 "than ngos and civil society groups" 实为 "...more than ngos..." 截断）。
# 这类碎片缺失主语，LLM 会基于 CAMEO actor/geo 信息幻觉翻译。不允许进入 frontdoor。
_FRAGMENT_LEAD_TOKENS = {
    "than",
    "as",
    "at",
    "with",
    "for",
    "from",
    "on",
    "in",
    "of",
    "by",
    "that",
    "which",
    "who",
    "whose",
    "whom",
    "but",
    "or",
    "and",
    "nor",
    "yet",
    "so",
}


def utc_now(now: datetime | str | None = None) -> datetime:
    if now is None:
        return datetime.now(UTC)
    if isinstance(now, str):
        return parse_dt(now)
    if now.tzinfo is None:
        return now.replace(tzinfo=UTC)
    return now.astimezone(UTC)


def format_dt(dt: datetime | str | None = None) -> str:
    target = utc_now(dt)
    return target.strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_dt(value: str | None, *, fallback: datetime | None = None) -> datetime:
    raw = str(value or "").strip()
    if not raw:
        return utc_now(fallback)
    if raw.endswith("Z"):
        if "T" in raw and "-" in raw:
            return datetime.fromisoformat(raw.replace("Z", "+00:00")).astimezone(UTC)
        if len(raw) == 16 and raw[8] == "T":
            return datetime.strptime(raw, "%Y%m%dT%H%M%SZ").replace(tzinfo=UTC)
    return datetime.fromisoformat(raw).astimezone(UTC)


def normalize_text(value: str | None) -> str:
    return re.sub(r"\s+", " ", str(value or "").strip())


def normalize_title(value: str | None) -> str:
    return normalize_text(value).lower()


def sanitize_url_title_tokens(tokens: list[str] | tuple[str, ...]) -> list[str]:
    cleaned = [str(token or "").strip().lower() for token in list(tokens or []) if str(token or "").strip()]
    while cleaned and cleaned[0] in _URL_WRAPPER_PREFIX_TOKENS:
        cleaned.pop(0)
    while cleaned and cleaned[-1] in _URL_WRAPPER_SUFFIX_TOKENS:
        cleaned.pop()
    return cleaned


def clean_display_title(value: str | None) -> str:
    raw = normalize_text(value)
    if not raw:
        return ""
    if _CJK_RE.search(raw):
        return raw
    ascii_tokens = re.findall(r"[a-z0-9]+", raw.lower())
    if not ascii_tokens:
        return raw
    cleaned_tokens = sanitize_url_title_tokens(ascii_tokens)
    if not cleaned_tokens:
        return raw
    if cleaned_tokens == ascii_tokens:
        return raw
    return normalize_text(" ".join(cleaned_tokens))


def assess_title_signal(value: str | None) -> dict[str, object]:
    raw = clean_display_title(value)
    normalized = raw.lower()
    tokens = re.findall(r"[a-z0-9]+", normalized)
    cjk_tokens = _extract_cjk_keyword_tokens(normalized)
    meaningful_tokens = [
        token
        for token in tokens
        if token not in _STOPWORDS and token not in _GENERIC_TITLE_TOKENS and not token.isdigit()
    ]
    generic_tokens = [token for token in tokens if token in _GENERIC_TITLE_TOKENS]
    uppercase_tokens = re.findall(r"\b[A-Z]{3,}\b", raw)
    has_event_code = bool(re.search(r"\b\d{3}\b", raw))
    has_hexish = any(len(token) >= 6 and re.fullmatch(r"[a-f0-9]+", token) for token in tokens)
    has_url_residue = any(token in {"articleshow", "cms", "htm", "html", "php"} for token in tokens)
    has_timestamp_slug = any(re.search(r"[a-z]{2,}\d{8,}", token) for token in tokens)
    has_generic_cjk_suffix = any(normalized.endswith(token) for token in _GENERIC_CJK_TITLE_SUFFIXES)
    has_time_only_cjk_title = _is_cjk_time_only_title(raw)
    has_generic_cjk_title = _is_generic_cjk_title(raw)
    has_teaser_lead = len(tokens) >= 2 and tuple(tokens[:2]) in _TEASER_LEAD_PHRASES
    # 介词/连词起首的英文碎片（URL slug 截断残留），无 CJK 且 ≥ 3 tokens 时视为碎片
    has_fragment_lead = (
        len(tokens) >= 3
        and not cjk_tokens
        and bool(tokens) and tokens[0] in _FRAGMENT_LEAD_TOKENS
    )
    short_generic = len(tokens) <= 2 and bool(generic_tokens) and len(meaningful_tokens) <= 1 and not cjk_tokens
    machine_like = has_event_code and len(tokens) <= 14 and len(uppercase_tokens) >= 1
    opaque_slug = has_hexish and len(meaningful_tokens) <= 1 and not cjk_tokens
    if not normalized:
        level = "reject"
        reason = "empty_title"
    elif has_time_only_cjk_title:
        level = "reject"
        reason = "time_only_title"
    elif has_generic_cjk_title:
        level = "reject"
        reason = "generic_cjk_title"
    elif short_generic:
        level = "reject"
        reason = "generic_placeholder"
    elif has_teaser_lead:
        level = "reject"
        reason = "teaser_lead"
    elif has_fragment_lead:
        level = "reject"
        reason = "fragment_lead"
    elif has_timestamp_slug:
        level = "reject"
        reason = "timestamp_slug"
    elif opaque_slug:
        level = "reject"
        reason = "opaque_slug"
    elif machine_like and not cjk_tokens:
        level = "reject"
        reason = "machine_structured_title"
    elif len(meaningful_tokens) + len(cjk_tokens) <= 1 and not cjk_tokens:
        level = "reject"
        reason = "single_token_title"
    elif _is_low_info_density(meaningful_tokens, generic_tokens, cjk_tokens):
        level = "reject"
        reason = "low_info_density"
    elif len(meaningful_tokens) + len(cjk_tokens) <= 2 and bool(generic_tokens):
        level = "weak"
        reason = "generic_low_information"
    elif bool(generic_tokens) and len(meaningful_tokens) <= 4 and not cjk_tokens:
        level = "weak"
        reason = "generic_suffix_noise"
    elif has_generic_cjk_suffix and len(cjk_tokens) <= 6:
        level = "weak"
        reason = "generic_cjk_suffix"
    elif has_url_residue and not cjk_tokens:
        level = "reject"
        reason = "url_residue"
    elif len(meaningful_tokens) + len(cjk_tokens) <= 2:
        level = "weak"
        reason = "thin_title"
    else:
        level = "strong"
        reason = "usable_title"
    return {
        "level": level,
        "reason": reason,
        "normalized": normalized,
        "tokens": list(tokens),
        "meaningful_token_count": len(meaningful_tokens),
        "cjk_token_count": len(cjk_tokens),
        "has_event_code": has_event_code,
    }


def extract_keywords(value: str | None, *, limit: int = 8) -> list[str]:
    normalized = normalize_title(value)
    ascii_tokens: list[str] = []
    for token in re.findall(r"[a-z0-9]+", normalized):
        if len(token) <= 1 or token in _STOPWORDS:
            continue
        if token not in ascii_tokens:
            ascii_tokens.append(token)
    cjk_tokens = _extract_cjk_keyword_tokens(normalized)
    filtered: list[str] = []
    token_groups = [ascii_tokens, cjk_tokens]
    group_indexes = [0, 0]
    while len(filtered) < limit:
        advanced = False
        for group_index, tokens in enumerate(token_groups):
            while group_indexes[group_index] < len(tokens):
                token = tokens[group_indexes[group_index]]
                group_indexes[group_index] += 1
                advanced = True
                if token in filtered:
                    continue
                filtered.append(token)
                break
            if len(filtered) >= limit:
                break
        if not advanced:
            break
    if filtered:
        return sorted(filtered)
    return ["misc"]


def canonical_domain(url: str | None, *, publisher: str | None = None) -> str:
    hostname = urlparse(str(url or "").strip()).hostname or ""
    if hostname:
        return hostname.lower().removeprefix("www.")
    fallback = normalize_text(publisher)
    return fallback.lower().removeprefix("www.")


def canonical_url(url: str | None) -> str:
    raw = str(url or "").strip()
    if not raw:
        return ""
    parsed = urlparse(raw)
    normalized_path = parsed.path or "/"
    return f"{parsed.scheme.lower()}://{(parsed.netloc or '').lower()}{normalized_path}"


def stable_source_item_id(source_type: str, url: str | None, title: str | None, published_at: str | None) -> str:
    seed = "|".join(
        [
            str(source_type or "").strip(),
            canonical_url(url),
            normalize_title(title),
            str(published_at or "").strip(),
        ]
    )
    return hashlib.sha1(seed.encode("utf-8")).hexdigest()[:16]


def stable_event_id(story_key: str, *, bucket_hint: str | None = None) -> str:
    month_hint = month_bucket(bucket_hint) if str(bucket_hint or "").strip() else ""
    seed = f"{story_key}|{month_hint}" if month_hint else str(story_key or "")
    digest = hashlib.sha1(seed.encode("utf-8")).hexdigest()[:12]
    return f"wi_{digest}"


def dumps_json(payload: object) -> str:
    return json.dumps(payload, ensure_ascii=False, sort_keys=True)


def build_story_key(
    *,
    title: str | None,
    url: str | None,
    published_at: str | None,
    publisher: str | None = None,
    raw_payload: dict[str, object] | None = None,
) -> str:
    cluster_signature = _build_cluster_hint_signature(raw_payload, published_at=published_at)
    if cluster_signature:
        return cluster_signature
    structured_row_signature = _build_structured_row_story_signature(
        raw_payload,
        published_at=published_at,
        title=title,
    )
    if structured_row_signature:
        return structured_row_signature
    keywords = "|".join(extract_keywords(title, limit=4))
    return keywords or "misc"


def _extract_cjk_keyword_tokens(value: str) -> list[str]:
    tokens: list[str] = []
    for segment in _CJK_RE.findall(value):
        if len(segment) <= 2:
            if segment not in tokens:
                tokens.append(segment)
            continue
        for index in range(len(segment) - 1):
            token = segment[index : index + 2]
            if token not in tokens:
                tokens.append(token)
    return tokens


def _is_cjk_time_only_title(value: str) -> bool:
    compact = re.sub(r"[\s,，。.!！?？:：;；\-_/|（）()【】\[\]]+", "", str(value or ""))
    if not compact:
        return False
    if not re.search(r"\d|今天|今日|昨日|昨夜|昨晚|今晨|今晚|本周|上周|周[一二三四五六日天]|星期[一二三四五六日天]|凌晨|清晨|早间|上午|中午|午后|下午|傍晚|晚间|晚上|夜间|深夜", compact):
        return False
    return bool(_CJK_TIME_ONLY_RE.fullmatch(compact))


def _is_generic_cjk_title(value: str) -> bool:
    compact = re.sub(r"[\s,，。.!！?？:：;；\-_/|（）()【】\[\]]+", "", str(value or ""))
    if not compact:
        return False
    return bool(_GENERIC_CJK_TITLE_RE.fullmatch(compact))


def iso_week_bucket(value: str | datetime) -> str:
    dt = parse_dt(value) if isinstance(value, str) else utc_now(value)
    iso = dt.isocalendar()
    return f"{iso.year}-W{iso.week:02d}"


def month_bucket(value: str | datetime) -> str:
    dt = parse_dt(value) if isinstance(value, str) else utc_now(value)
    return dt.strftime("%Y-%m")


def day_bucket(value: str | datetime) -> str:
    dt = parse_dt(value) if isinstance(value, str) else utc_now(value)
    return dt.strftime("%Y-%m-%d")


def canonical_authority_identity(*, publisher: str | None = None, url: str | None = None) -> str:
    normalized_config = {normalize_text(item).lower().removeprefix("www.") for item in ROUGH_AUTHORITY_PUBLISHERS}
    authority_aliases = {
        "reuters": "reuters",
        "reuters.com": "reuters",
        "associated press": "associated_press",
        "ap": "associated_press",
        "apnews.com": "associated_press",
        "bbc": "bbc",
        "bbc.com": "bbc",
        "bbc.co.uk": "bbc",
        "nytimes.com": "new york times",
        # Chinese authoritative sources — domain aliases
        "chinanews.com.cn": "中国新闻网",
        "zaobao.com": "联合早报",
        "caixin.com": "财新网",
        "thepaper.cn": "澎湃新闻",
        "people.com.cn": "人民网",
        "xinhuanet.com": "新华网",
        "36kr.com": "36kr",
        "ithome.com": "it之家",
        "sina.com.cn": "新浪新闻",
        "finance.sina.com.cn": "新浪新闻",
        "qq.com": "腾讯新闻",
        "new.qq.com": "腾讯新闻",
    }
    candidates = {
        normalize_text(publisher).lower().removeprefix("www."),
        canonical_domain(url, publisher=publisher),
        canonical_domain(publisher, publisher=publisher),
    }
    for item in {value for value in candidates if value}:
        alias = authority_aliases.get(item)
        if alias:
            return alias
        if item in normalized_config:
            return item
        # Subdomain match: "economy.caixin.com" matches alias "caixin.com"
        for alias_key, alias_val in authority_aliases.items():
            if "." in alias_key and item.endswith("." + alias_key):
                return alias_val
    # Prefix match for publisher names with suffixes (e.g. "中国新闻网 国际" → "中国新闻网")
    pub_normalized = normalize_text(publisher).lower().removeprefix("www.")
    if pub_normalized:
        for config_item in normalized_config:
            if pub_normalized.startswith(config_item) and len(config_item) >= 2:
                return config_item
    return ""


def is_rough_authority_source(*, publisher: str | None = None, url: str | None = None) -> bool:
    return bool(canonical_authority_identity(publisher=publisher, url=url))


def _build_structured_row_story_signature(
    raw_payload: dict[str, object] | None,
    *,
    published_at: str | None = None,
    title: str | None = None,
) -> str:
    payload = dict(raw_payload or {})
    export_row = payload.get("export_row")
    if not isinstance(export_row, list):
        return ""
    event_code = _pick_first_nonempty_from_row(export_row, 26, 27, 28)
    # Legacy structured rows may carry a detailed event code; collapse to the
    # root code so nearby variants can still share a story_key.
    root_code = re.sub(r"\D", "", str(event_code or ""))[:2]
    actor1 = _pick_preferred_label_from_row(export_row, 6, 7, 5)
    actor2 = _pick_preferred_label_from_row(export_row, 18, 17, 16)
    # 分别提取每个 actor 的 top-1 关键词，保留 actor 区分度；去掉 geo（信息过碎）
    signature_parts = [root_code] if root_code else []
    actor_parts_count = 0
    for fragment in (actor1, actor2):
        kw = "|".join(extract_keywords(fragment, limit=1))
        if kw and kw != "misc":
            signature_parts.append(kw)
            actor_parts_count += 1
    # P0 防过合并: 当 actor 维度参与度 < 2（actor2 缺失或退化为停用词），
    # 同 root_code + 同 actor1 + 同日的不同主题事件会被压成同一 story_key
    # (线上样本: actor1=AUSTRALIAN + root=04 + day=2026-04-17 把 6 篇不相关股市文章合并)。
    # 在此情况下追加标题 top-2 关键词作为指纹，恢复区分度。
    if actor_parts_count < 2:
        title_kw = "|".join(extract_keywords(title, limit=2))
        if title_kw and title_kw != "misc":
            signature_parts.append(title_kw)
    # 追加日桶防止同 actor 对跨日事件被过合并
    if str(published_at or "").strip():
        signature_parts.append(day_bucket(published_at))
    return ":".join(part for part in signature_parts if part)


def _build_cluster_hint_signature(
    raw_payload: dict[str, object] | None,
    *,
    published_at: str | None = None,
) -> str:
    payload = dict(raw_payload or {})
    raw_hints = payload.get("cluster_hints")
    if isinstance(raw_hints, str):
        hint_values = [raw_hints]
    else:
        hint_values = [str(item) for item in list(raw_hints or []) if str(item).strip()]
    normalized_hints: list[str] = []
    for item in hint_values:
        normalized = normalize_text(item).replace("|", " ").replace(":", " ").strip()
        if normalized and normalized not in normalized_hints:
            normalized_hints.append(normalized)
    if not normalized_hints:
        return ""
    signature_parts = normalized_hints[:3]
    if str(published_at or "").strip():
        signature_parts.append(day_bucket(published_at))
    return "cluster:" + "|".join(signature_parts)


def _pick_first_nonempty_from_row(row: list[object], *indexes: int) -> str:
    for index in indexes:
        if 0 <= index < len(row):
            value = normalize_text(row[index])
            if value:
                return value
    return ""


_IMPORTANCE_LABEL_MAP: dict[str, str] = {
    "high": "high",
    "medium": "medium",
    "low": "low",
    "critical": "critical",
    "高": "high",
    "中": "medium",
    "低": "low",
    "极高": "critical",
    "较高": "high",
    "较低": "low",
    "重要": "high",
    "一般": "medium",
    "不重要": "low",
}

_LANG_CODES_2CHAR = {
    "en", "fr", "de", "es", "it", "pt", "ru", "zh", "ja", "ko", "ar", "hi",
    "nl", "sv", "no", "da", "fi", "pl", "tr", "th", "vi", "id", "ms", "uk",
}


def normalize_importance_label(value: object) -> str:
    """将各种 importance 标签归一化为标准英文值。"""
    raw = str(value or "").strip().lower()
    return _IMPORTANCE_LABEL_MAP.get(raw, "low")


def _is_low_info_density(
    meaningful_tokens: list[str],
    generic_tokens: list[str],
    cjk_tokens: list[str],
) -> bool:
    """检测低信息密度标题（如 URL 碎片拼接的垃圾标题）。"""
    if cjk_tokens:
        return False
    if not meaningful_tokens:
        return bool(generic_tokens)
    # 所有 meaningful token 都 ≤3 字符且存在 generic token → 垃圾
    all_short = all(len(token) <= 3 for token in meaningful_tokens)
    if all_short and generic_tokens:
        return True
    # 语言代码 + articles/article 模式
    has_lang_code = any(token in _LANG_CODES_2CHAR for token in meaningful_tokens)
    has_article_generic = any(token in {"article", "articles"} for token in generic_tokens)
    if has_lang_code and has_article_generic and len(meaningful_tokens) <= 3:
        return True
    return False


def _pick_preferred_label_from_row(row: list[object], *indexes: int) -> str:
    candidates = [_pick_first_nonempty_from_row(row, index) for index in indexes]
    filtered = [value for value in candidates if value]
    if not filtered:
        return ""
    for value in filtered:
        if not re.fullmatch(r"[A-Z]{2,3}", value):
            return value
    return filtered[0]
