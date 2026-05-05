"""Signal extraction and lexical utilities for shadow event clustering."""

from __future__ import annotations

import re

from . import event_cluster_lexical as _lexical
from . import event_cluster_entities as _entities
from . import template_news_classifier as _template


NON_WORD_RE = re.compile(r"[\W_]+", re.UNICODE)
WORD_RE = re.compile(r"[A-Za-z0-9]+")
CJK_RE = re.compile(r"[\u4e00-\u9fff]+")
MODEL_HINT_TOKEN_RE = re.compile(r"^[a-z]{0,6}\d{1,4}[a-z0-9-]*$", re.IGNORECASE)
LEADING_BRACKET_TAG_RE = re.compile(r"^(?:【[^】]{1,12}】|\[[^\]]{1,12}\]|\([^)]{1,12}\))\s*")
LEADING_GENERIC_LABEL_RE = re.compile(
    r"^(?:快讯|快评|简讯|突发|直播|图解|视频|专访|专栏|评论|分析|观察|"
    r"市场动态|华尔街原声|财联社|消息面|更新|早报|午报|晚报)[：:|｜]\s*"
)
LEADING_REPORTED_PREFIX_RE = re.compile(r"^(?:消息称|报道称|外媒称|据报道|据悉)\s*")
ROUNDUP_SEPARATOR_RE = re.compile(r"[;；]|(?<!\s)[/／](?!\s)")
ROUNDUP_HINT_RE = re.compile(r"(?:周报|早报|午报|晚报|日报|快报|月报|简报|digest|roundup)", re.IGNORECASE)
EXPLAINER_HINT_RE = re.compile(r"(?:^why\b|^how\b|^what\b|what\s+to\s+know|visual\s+guide|分析|观察|解读|explainer)", re.IGNORECASE)
FEATURE_HINT_RE = re.compile(
    r"(?:^men\s+of\s+the\b|^it['’]s\s+not\b|sleepless\s+nights|deserve\b.*\brespect\b)",
    re.IGNORECASE,
)
CONTENT_COMPARE_LIMIT = 240
CLUSTER_MATCH_THRESHOLD = 0.6
ACTION_HINT_RULES = (
    ("finance_results", ("财报", "业绩", "净利润", "营收", "收入", "年报", "季报", "earnings", "revenue", "profit")),
    ("launch", ("发布", "上市", "预售", "开售", "推出", "开放", "上线", "发布会", "release", "launch", "rollout")),
    ("investment", ("入股", "投资", "参股", "stake", "backs")),
    ("incorporation", ("成立", "设立", "注册", "incorporat", "founded")),
    ("hiring", ("招聘", "招募", "hire", "hiring", "recruit")),
    ("layoff", ("裁员", "layoff", "job cuts")),
    ("response", ("回应", "澄清", "确认", "否认", "说明", "承认", "clarifies", "denies", "responds", "confirms", "admits")),
    ("partnership", ("合作", "签约", "联手", "partnership", "deal", "agreement")),
    ("award", ("award", "awards", "music awards", "颁奖", "获奖")),
    ("pricing", ("涨价", "降价", "定价", "price", "pricing")),
    ("litigation", ("起诉", "诉讼", "调查", "禁令", "lawsuit", "probe", "investigation", "injunction")),
    ("recall", ("停售", "召回", "recall", "halt sales", "停售")),
)
TOPIC_HINT_RULES = (
    ("sports", ("world cup", "league", "qualify", "比赛", "联赛", "世界杯", "体育", "晋级", "nfl", "nhl", "nba", "mlb", "wnba", "grand prix", "formula 1", "f1", "practice", "qualifying", "pole", "sweet 16", "elite eight", "elite 8")),
    ("entertainment", ("music", "awards", "celebrity", "concert", "iheartradio", "late night", "歌手", "艺人", "演唱会")),
    ("geopolitics", ("war", "conflict", "saudi", "iran", "middle east", "中东", "战事", "外交", "粮食安全")),
    ("finance_results", ("财报", "业绩", "净利润", "营收", "收入", "年报", "季报", "earnings", "revenue", "profit")),
    ("markets_capital", ("融资", "ipo", "股价", "估值", "融资额", "注册资本", "投资", "融资再担保", "capital", "currency", "货币", "纸币", "美元")),
    ("consumer_device", ("iphone", "ios", "手机", "芯片", "骁龙", "平板", "电脑", "耳机", "笔记本", "处理器", "显卡", "屏幕", "a6l", "e-tron")),
    ("ai_tech", ("openai", "sora", "ai", "模型", "大模型", "llm", "机器人", "optimus", "agent", "glm", "coding plan")),
    ("policy_regulation", ("法案", "监管", "条例", "政策", "议会", "欧盟", "立法")),
    ("science_research", ("study", "paper", "research", "journal", "论文", "研究", "学者")),
)
DETAIL_HINT_TERMS = (
    "回应",
    "澄清",
    "确认",
    "否认",
    "说明",
    "进展",
    "最新",
    "更新",
    "开放",
    "上线",
    "签约",
    "合作",
    "售价",
    "价格",
    "亿元",
    "%",
    "clarifies",
    "confirms",
    "denies",
    "update",
    "latest",
    "price",
    "pricing",
    "revenue",
    "profit",
)
INCREMENTAL_GENERIC_FOCUS_HINTS = {
    "latest",
    "update",
    "video",
    "中国",
    "公司",
    "手机",
    "系列",
    "版本",
    "产品",
}
SUBJECT_SPLIT_RE = re.compile(r"^([^：:|｜]{2,20})[：:|｜]")
FINANCE_SUBJECT_PREFIX_RE = re.compile(
    r"^([A-Za-z\u4e00-\u9fff][A-Za-z0-9\u4e00-\u9fff·&\-\s]{1,24}?)\s*20\d{2}\s*年(?:营收|收入|净利润|归母净利润|归母净利|业绩|年报|季报)"
)
SUBJECT_TEMPLATE_RULES = (
    (
        "registered_capital_change",
        re.compile(r"^(.{2,30}?)注册资本增至"),
    ),
    (
        "share_reduction_announcement",
        re.compile(
            r"^(.{2,20}?)[：:|｜](?:特定)?(?:股东|董事|监事|高管)[^：:|｜]{0,12}?拟(?:合计)?减持不超"
        ),
    ),
    (
        "hk_listing_application",
        re.compile(r"^(.{2,40}?)(?:向港交所提交上市申请|向港交所递交上市申请|申请在香港联合交易所有限公司上市|申请在香港联交所上市)"),
    ),
)
SUBJECT_COMPANY_SUFFIXES = (
    "股份有限公司",
    "有限责任公司",
    "有限公司",
    "控股集团",
    "集团股份",
    "集团有限",
    "集团",
    "控股",
    "公司",
)
LOCATION_CONTEXT_ANCHORS = {
    "strait",
    "hormuz",
    "gulf",
    "canal",
    "border",
    "sea",
    "maritime",
}
SPORTS_LEAGUE_RULES = (
    ("nhl", re.compile(r"\bnhl\b", re.IGNORECASE)),
    ("nfl", re.compile(r"\bnfl\b", re.IGNORECASE)),
    ("nba", re.compile(r"\bnba\b", re.IGNORECASE)),
    ("mlb", re.compile(r"\bmlb\b", re.IGNORECASE)),
    ("wnba", re.compile(r"\bwnba\b", re.IGNORECASE)),
)
SPORTS_THEME_RULES = (
    ("playoff_watch", re.compile(r"\bplayoff\s+watch\b", re.IGNORECASE)),
    ("power_rankings", re.compile(r"\bpower\s+rankings\b", re.IGNORECASE)),
    ("draft_buzz", re.compile(r"\bdraft\s+buzz\b", re.IGNORECASE)),
    ("draft_board", re.compile(r"\bdraft\s+board\b|\bmust-draft\s+board\b", re.IGNORECASE)),
    ("needs_preview", re.compile(r"\bbiggest\s+needs\b|\bprospect\s+fit\b", re.IGNORECASE)),
)
FINANCE_GENERIC_SUBJECT_HINTS = {
    "预计",
    "去年",
    "今年",
    "一季度",
    "上半年",
    "前三季度",
    "归母净利润",
    "净利润",
    "营业收入",
}
FINANCE_GENERIC_FOCUS_HINTS = {
    "净利润",
    "净利润同比增",
    "年归母净利润",
    "归母净利润",
    "同比增长",
    "营业收入",
    "业绩",
    "年业绩",
    "一季度",
    "去年",
}
GENERIC_WORD_TOKENS = {
    "the",
    "and",
    "for",
    "with",
    "from",
    "after",
    "amid",
    "into",
    "over",
    "under",
    "about",
    "what",
    "why",
    "how",
    "such",
    "mess",
    "pro",
    "swift",
    "this",
    "that",
    "will",
    "they",
    "their",
    "his",
    "her",
    "its",
    "world",
    "cup",
    "wins",
    "winning",
    "qualify",
    "record",
    "records",
    "report",
    "reports",
    "said",
    "says",
    "post",
    "created",
    "hacker",
    "news",
    "community",
    "includes",
    "short",
    "generic",
    "description",
    "same",
    "site",
    "teaser",
    "boilerplate",
    "not",
    "start",
    "league",
    "health",
    "africa",
    "billion",
    "dollar",
    "war",
    "could",
    "game",
    "games",
    "season",
    "team",
    "teams",
    "travel",
    "everyday",
    "life",
    "agent",
    "agents",
    "based",
    "benchmark",
    "control",
    "data",
    "efficient",
    "fine",
    "foundation",
    "graph",
    "graphs",
    "framework",
    "language",
    "large",
    "learning",
    "llm",
    "llms",
    "model",
    "models",
    "network",
    "networks",
    "neural",
    "reasoning",
    "reinforcement",
    "series",
    "time",
    "tuning",
    "using",
    "visual",
    "2025",
    "2026",
    "next",
}
WEAK_ENGLISH_CONTENT_CONTEXT_TOKENS = {
    "action",
    "attendee",
    "conference",
    "conservative",
    "desiree",
    "organizers",
    "political",
    "rios",
    "speaker",
    "speakers",
}
GENERIC_CJK_TOKENS = {
    "消息",
    "息称",
    "报道",
    "外媒",
    "据报",
    "据悉",
    "正式",
    "发布",
    "上市",
    "预售",
    "宣布",
    "同比",
    "比增",
    "增长",
    "净利",
    "利润",
    "年净",
    "发布了",
    "布了新",
    "天发布",
    "今天发",
    "发布年",
    "布年报",
    "年报利",
    "报利润",
    "利润增",
    "润增长",
    "同比增长",
    "年净利润",
    "调整净利",
    "整净利润",
    "经调整净",
    "年经调整",
    "亿元",
    "注册资",
    "册资本",
    "资本增",
    "本增至",
    "注册资本",
    "册资本增",
    "资本增至",
    "跑分",
    "分曝",
    "曝光",
    "芯片",
    "骁龙",
    "内存",
    "跑分曝光",
    "工商信",
    "商信息",
    "信息显",
    "息显示",
    "工商信息",
    "信息显示",
    "经营范",
    "营范围",
    "范围未",
    "围未变",
    "经营范围",
    "范围未变",
    "旗下公",
    "下公司",
    "旗下公司",
    "科技公",
    "技公司",
    "科技公司",
    "公司",
    "手机",
    "系列",
    "规格",
    "版本",
    "提供",
    "将提",
    "市场",
    "动态",
}
SHADOW_LEXICAL_WORD_STOPWORDS = {
    "the",
    "and",
    "for",
    "with",
    "from",
    "after",
    "amid",
    "into",
    "over",
    "under",
    "about",
    "what",
    "why",
    "how",
    "this",
    "that",
    "will",
    "they",
    "their",
    "his",
    "her",
    "its",
    "said",
    "says",
    "report",
    "reports",
    "news",
    "latest",
    "update",
}
SHADOW_LEXICAL_CJK_STOPWORDS = {
    "消息",
    "报道",
    "据报",
    "据悉",
    "外媒",
    "发布",
    "宣布",
    "正式",
    "今天",
    "市场",
    "动态",
    "公司",
    "集团",
    "同比",
    "增长",
    "亿元",
}
GENERIC_LOW_SIGNAL_SHARED_ANCHORS = {
    "best",
    "breach",
    "accused",
    "activist",
    "ever",
    "hackers",
    "man",
    "student",
    "suspect",
    "targeting",
    "tied",
    "victim",
    "woman",
}
RESEARCH_FIELD_SHARED_ANCHORS = {
    "armed",
    "bandits",
    "multi",
}
MODEL_HINT_EXCLUDE_TOKENS = {
    "int8",
    "int4",
    "fp16",
    "bf16",
    "rgb",
    "argb",
    "1st",
    "2nd",
    "3rd",
    "4th",
    "5th",
    "6th",
    "7th",
    "8th",
}
CONSUMER_DEVICE_GENERIC_TOKENS = {
    "5g",
    "galaxy",
    "手机",
    "手机发布",
    "手机曝光",
    "笔记本",
    "处理器",
    "显卡",
    "屏幕",
    "rtx",
    "ultra",
    "英特尔",
    "酷睿",
    "主摄",
    "单摄",
    "电池",
    "芯片",
    "像素",
    "曝光",
    "发布",
    "设计",
    "万主摄",
    "万像素单摄设",
}


def _strip_title_prefixes(title: str) -> str:
    return _lexical.strip_title_prefixes(title)


def _normalize_title(title: str) -> str:
    return _lexical.normalize_title(title)


def _normalize_content(content: str) -> str:
    return _lexical.normalize_content(content)


def _extract_title_tokens(text: str) -> set[str]:
    return _lexical.extract_title_tokens(text)


def _extract_anchor_tokens(text: str) -> set[str]:
    return _lexical.extract_anchor_tokens(text)


def _extract_content_tokens(text: str) -> set[str]:
    return _lexical.extract_content_tokens(text)


def _shadow_lexical_mode() -> str:
    return _lexical.shadow_lexical_mode()


def _extract_shadow_lexical_tokens(text: str) -> set[str]:
    return _lexical.extract_shadow_lexical_tokens(text)


def _cjk_bigrams(text: str) -> set[str]:
    return _lexical.cjk_bigrams(text)


def _cjk_ngrams(text: str, n: int) -> set[str]:
    return _lexical.cjk_ngrams(text, n)


def _token_similarity(left: set[str], right: set[str]) -> float:
    return _lexical.token_similarity(left, right)


def _anchor_tokens_should_collapse(left: str, right: str) -> bool:
    if left == right:
        return True
    if not (_is_cjk_token(left) and _is_cjk_token(right)):
        return False
    return _longest_common_substring_length(left, right) >= 3


def _is_cjk_token(token: str) -> bool:
    return _lexical.is_cjk_token(token)


def _has_substantive_cjk_content_overlap(shared_content_tokens: set[str]) -> bool:
    return sum(1 for token in shared_content_tokens if _is_cjk_token(token) and len(token) >= 3) >= 2


def _longest_common_substring_length(left: str, right: str) -> int:
    best = 0
    for left_index in range(len(left)):
        for right_index in range(len(right)):
            current = 0
            while (
                left_index + current < len(left)
                and right_index + current < len(right)
                and left[left_index + current] == right[right_index + current]
            ):
                current += 1
            if current > best:
                best = current
    return best


def _representative_priority(article: dict) -> tuple[int, int]:
    content_length = len(article.get("content", "") or "")
    transcript_length = len(article.get("transcript_text", "") or "")
    return (
        int(article.get("published", 0) or 0),
        max(content_length, transcript_length),
    )


def _prepare_article(article: dict) -> dict:
    prepared = dict(article)
    stripped_title = _strip_title_prefixes(article.get("title", ""))
    entity_hints = _extract_entity_hints(
        stripped_title,
        article.get("content", "") or article.get("transcript_text", ""),
    )
    prepared["_normalized_title"] = _normalize_title(article.get("title", ""))
    prepared["_normalized_content"] = _normalize_content(
        article.get("content", "") or article.get("transcript_text", "")
    )
    prepared["_title_tokens"] = _extract_title_tokens(article.get("title", ""))
    prepared["_anchor_tokens"] = _extract_anchor_tokens(article.get("title", ""))
    prepared["_content_tokens"] = _extract_content_tokens(
        article.get("content", "") or article.get("transcript_text", "")
    )
    prepared["_is_roundup_title"] = _is_roundup_title(stripped_title)
    prepared["_is_template_article"] = _template.is_template_news(stripped_title)
    prepared["_is_financial_result_title"] = _is_financial_result_title(stripped_title)
    prepared["_format_hint"] = _extract_format_hint(stripped_title)
    prepared["_action_hint"] = _extract_action_hint(
        stripped_title,
        article.get("content", "") or article.get("transcript_text", ""),
    )
    prepared["_topic_hint"] = _extract_topic_hint(
        stripped_title,
        article.get("content", "") or article.get("transcript_text", ""),
        prepared["_action_hint"],
    )
    prepared["_subject_hint"] = _extract_subject_hint(stripped_title)
    prepared["_subject_template_family"] = _extract_subject_template_family(stripped_title)
    prepared["_model_hints"] = _extract_model_hints(stripped_title)
    prepared["_focus_hints"] = _extract_focus_hints(stripped_title)
    prepared["_entity_hints"] = entity_hints
    prepared["_primary_entity"] = _primary_entity_from_hints(entity_hints)
    prepared["_sports_league_hint"] = _extract_sports_league_hint(stripped_title)
    prepared["_sports_theme_hint"] = _extract_sports_theme_hint(stripped_title)
    prepared["_numeric_hints"] = _extract_numeric_hints(
        f"{stripped_title} {article.get('content', '') or article.get('transcript_text', '')}"
    )
    prepared["_detail_hints"] = _extract_detail_hints(
        f"{stripped_title} {article.get('content', '') or article.get('transcript_text', '')}"
    )
    prepared["_representative_priority"] = _representative_priority(article)
    return prepared


def extract_event_quality_hints(title: str, content: str = "") -> dict:
    stripped_title = _strip_title_prefixes(title)
    action_hint = _extract_action_hint(stripped_title, content)
    entity_hints = _extract_entity_hints(stripped_title, content)
    return {
        "action_hint": action_hint,
        "topic_hint": _extract_topic_hint(stripped_title, content, action_hint),
        "format_hint": _extract_format_hint(stripped_title),
        "focus_hints": sorted(_extract_focus_hints(stripped_title)),
        "numeric_hints": sorted(_extract_numeric_hints(f"{stripped_title} {content}")),
        "detail_hints": sorted(_extract_detail_hints(f"{stripped_title} {content}")),
        "shadow_lexical_mode": _shadow_lexical_mode(),
        "shadow_lexical_tokens": sorted(_extract_shadow_lexical_tokens(stripped_title)),
        "entity_hints": entity_hints,
        "primary_entity": _primary_entity_from_hints(entity_hints),
    }


def _extract_entity_hints(title: str, content: str = "") -> dict[str, list[str]]:
    return _entities.extract_entity_hints(
        title=title,
        content=content,
        strip_title_prefixes=_strip_title_prefixes,
        content_compare_limit=CONTENT_COMPARE_LIMIT,
        extract_model_hints=_extract_model_hints,
        extract_shadow_lexical_tokens=_extract_shadow_lexical_tokens,
    )


def _primary_entity_from_hints(entity_hints: dict[str, list[str]]) -> str:
    return _entities.primary_entity_from_hints(entity_hints)


def _is_roundup_title(title: str) -> bool:
    segments = [segment.strip() for segment in ROUNDUP_SEPARATOR_RE.split(title or "") if segment.strip()]
    return len(segments) >= 2


def _is_financial_result_title(title: str) -> bool:
    normalized = (title or "").strip()
    if not normalized:
        return False
    has_year = bool(re.search(r"20\d{2}", normalized))
    has_metric = any(marker in normalized for marker in ("净利润", "营收", "收入", "归母净利", "归母净利润", "经调整净利润"))
    has_financial_shape = "同比" in normalized or "亿元" in normalized or "%" in normalized
    return has_year and has_metric and has_financial_shape


def _extract_format_hint(title: str) -> str:
    normalized = (title or "").strip()
    if _is_roundup_title(normalized) or ROUNDUP_HINT_RE.search(normalized):
        return "roundup"
    if FEATURE_HINT_RE.search(normalized):
        return "feature"
    if normalized.endswith("?") or normalized.endswith("？") or EXPLAINER_HINT_RE.search(normalized):
        return "explainer"
    return "straight"


def _extract_action_hint(title: str, content: str) -> str:
    haystack = f"{title} {content[:CONTENT_COMPARE_LIMIT]}".lower()
    for action, markers in ACTION_HINT_RULES:
        if any(_marker_in_haystack(haystack, marker) for marker in markers):
            return action
    return "generic"


def _extract_topic_hint(title: str, content: str, action_hint: str) -> str:
    if action_hint == "finance_results":
        return "finance_results"
    haystack = f"{title} {content[:CONTENT_COMPARE_LIMIT]}".lower()
    for topic, markers in TOPIC_HINT_RULES:
        if any(_marker_in_haystack(haystack, marker) for marker in markers):
            return topic
    return "other"


def _marker_in_haystack(haystack: str, marker: str) -> bool:
    marker = marker.lower()
    if any("\u4e00" <= ch <= "\u9fff" for ch in marker):
        return marker in haystack
    if " " in marker:
        return marker in haystack
    return bool(re.search(rf"\b{re.escape(marker)}\b", haystack, re.IGNORECASE))


def _extract_focus_hints(title: str) -> set[str]:
    focus_tokens = set()
    normalized = _strip_title_prefixes(title).lower()
    for token in WORD_RE.findall(normalized):
        if len(token) >= 3 and token not in GENERIC_WORD_TOKENS:
            focus_tokens.add(token)
    for chunk in CJK_RE.findall(normalized):
        if len(chunk) >= 3:
            focus_tokens.add(chunk[: min(6, len(chunk))])
    return focus_tokens


def _extract_model_hints(title: str) -> set[str]:
    normalized = _strip_title_prefixes(title).lower()
    return {
        token
        for token in WORD_RE.findall(normalized)
        if (
            len(token) >= 2
            and MODEL_HINT_TOKEN_RE.fullmatch(token)
            and token not in MODEL_HINT_EXCLUDE_TOKENS
            and not _is_numeric_magnitude_token(token)
            and not _is_consumer_device_spec_token(token)
        )
    }


def _is_numeric_magnitude_token(token: str) -> bool:
    return bool(re.fullmatch(r"\d+(?:\.\d+)?(?:m|mn|b|bn|k)", token, re.IGNORECASE))


def _is_consumer_device_spec_token(token: str) -> bool:
    normalized = (token or "").strip().lower()
    if not normalized:
        return False
    if normalized.isdigit():
        return True
    if re.fullmatch(r"\d+(?:mah|mp|hz|w|nm|h|p)", normalized):
        return True
    return bool(re.fullmatch(r"\d+g", normalized))


def _extract_subject_hint(title: str) -> str:
    normalized = _strip_title_prefixes(title).strip()
    match = SUBJECT_SPLIT_RE.match(normalized)
    if not match:
        finance_match = FINANCE_SUBJECT_PREFIX_RE.match(normalized)
        if finance_match:
            subject = _normalize_template_subject_hint(finance_match.group(1))
            if subject and subject not in FINANCE_GENERIC_SUBJECT_HINTS:
                return subject
        for _family, pattern in SUBJECT_TEMPLATE_RULES:
            template_match = pattern.match(normalized)
            if not template_match:
                continue
            subject = _normalize_template_subject_hint(template_match.group(1))
            if subject and subject not in FINANCE_GENERIC_SUBJECT_HINTS:
                return subject
        return ""
    subject = _normalize_template_subject_hint(match.group(1))
    if not subject or subject in FINANCE_GENERIC_SUBJECT_HINTS:
        return ""
    return subject


def _extract_subject_template_family(title: str) -> str:
    normalized = _strip_title_prefixes(title).strip()
    for family, pattern in SUBJECT_TEMPLATE_RULES:
        if pattern.match(normalized):
            return family
    return ""


def _normalize_template_subject_hint(subject: str) -> str:
    normalized = NON_WORD_RE.sub("", (subject or "").strip().lower())
    if not normalized:
        return ""
    changed = True
    while changed and normalized:
        changed = False
        for suffix in SUBJECT_COMPANY_SUFFIXES:
            suffix_normalized = NON_WORD_RE.sub("", suffix.lower())
            if suffix_normalized and normalized.endswith(suffix_normalized) and len(normalized) > len(suffix_normalized):
                normalized = normalized[: -len(suffix_normalized)].strip()
                changed = True
                break
    return normalized


def _extract_sports_league_hint(title: str) -> str:
    normalized = _strip_title_prefixes(title)
    for league, pattern in SPORTS_LEAGUE_RULES:
        if pattern.search(normalized):
            return league
    return ""


def _extract_sports_theme_hint(title: str) -> str:
    normalized = _strip_title_prefixes(title)
    for theme, pattern in SPORTS_THEME_RULES:
        if pattern.search(normalized):
            return theme
    return ""


def _extract_numeric_hints(text: str) -> set[str]:
    normalized = (text or "")[:CONTENT_COMPARE_LIMIT]
    return set(re.findall(r"\d+(?:\.\d+)?%?", normalized))


def _extract_detail_hints(text: str) -> set[str]:
    normalized = (text or "").lower()[:CONTENT_COMPARE_LIMIT]
    return {term for term in DETAIL_HINT_TERMS if term.lower() in normalized}


__all__ = [
    "CLUSTER_MATCH_THRESHOLD",
    "CONSUMER_DEVICE_GENERIC_TOKENS",
    "CONTENT_COMPARE_LIMIT",
    "FINANCE_GENERIC_FOCUS_HINTS",
    "GENERIC_LOW_SIGNAL_SHARED_ANCHORS",
    "INCREMENTAL_GENERIC_FOCUS_HINTS",
    "LOCATION_CONTEXT_ANCHORS",
    "WEAK_ENGLISH_CONTENT_CONTEXT_TOKENS",
    "extract_event_quality_hints",
]
