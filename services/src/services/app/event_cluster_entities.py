"""事件聚类中的实体别名与主实体提取 helper。"""

from __future__ import annotations

from collections.abc import Callable
import re


NON_WORD_RE = re.compile(r"[\W_]+", re.UNICODE)
ENTITY_ALIAS_MAP = {
    "苹果": ("ORG", "apple"),
    "apple": ("ORG", "apple"),
    "aapl": ("ORG", "apple"),
    "微软": ("ORG", "microsoft"),
    "microsoft": ("ORG", "microsoft"),
    "msft": ("ORG", "microsoft"),
    "索尼": ("ORG", "sony"),
    "sony": ("ORG", "sony"),
    "联想": ("ORG", "lenovo"),
    "lenovo": ("ORG", "lenovo"),
    "lg": ("ORG", "lg"),
    "european commission": ("ORG", "european_commission"),
    "kennedy center": ("ORG", "kennedy_center"),
    "new york city ballet": ("ORG", "new_york_city_ballet"),
    "olympic committee": ("ORG", "olympic_committee"),
    "ioc": ("ORG", "olympic_committee"),
    "openai": ("ORG", "openai"),
    "open ai": ("ORG", "openai"),
    "meta": ("ORG", "meta"),
    "youtube": ("ORG", "youtube"),
    "特斯拉": ("ORG", "tesla"),
    "tesla": ("ORG", "tesla"),
    "tsla": ("ORG", "tesla"),
    "中兴": ("ORG", "zte"),
    "中兴通讯": ("ORG", "zte"),
    "zte": ("ORG", "zte"),
    "传音": ("ORG", "transsion"),
    "transsion": ("ORG", "transsion"),
    "tecno": ("ORG", "tecno"),
    "一加": ("ORG", "oneplus"),
    "oneplus": ("ORG", "oneplus"),
    "阿里巴巴": ("ORG", "alibaba"),
    "阿里": ("ORG", "alibaba"),
    "alibaba": ("ORG", "alibaba"),
    "腾讯": ("ORG", "tencent"),
    "tencent": ("ORG", "tencent"),
    "谷歌": ("ORG", "google"),
    "google": ("ORG", "google"),
    "goog": ("ORG", "google"),
    "uber": ("ORG", "uber"),
    "verne": ("ORG", "verne"),
    "小马智行": ("ORG", "pony_ai"),
    "pony ai": ("ORG", "pony_ai"),
    "月之暗面": ("ORG", "moonshot_ai"),
    "odysslife": ("ORG", "odyss"),
    "odyss": ("ORG", "odyss"),
    "英伟达": ("ORG", "nvidia"),
    "nvidia": ("ORG", "nvidia"),
    "英特尔": ("PRODUCT", "intel"),
    "intel": ("PRODUCT", "intel"),
    "anthropic": ("ORG", "anthropic"),
    "小米": ("ORG", "xiaomi"),
    "xiaomi": ("ORG", "xiaomi"),
    "恒指": ("ORG", "hang_seng_market"),
    "恒生指数": ("ORG", "hang_seng_market"),
    "恒生科技": ("ORG", "hang_seng_market"),
    "恒生科技指数": ("ORG", "hang_seng_market"),
    "ps5": ("PRODUCT", "ps5"),
    "playstation 5": ("PRODUCT", "ps5"),
    "ps5 pro": ("PRODUCT", "ps5_pro"),
    "playstation 5 pro": ("PRODUCT", "ps5_pro"),
    "claude": ("PRODUCT", "claude"),
    "sora": ("PRODUCT", "sora"),
    "optimus": ("PRODUCT", "optimus"),
    "iphone": ("PRODUCT", "iphone"),
    "ipad": ("PRODUCT", "ipad"),
    "ios": ("PRODUCT", "ios"),
    "a6l": ("PRODUCT", "a6l"),
    "e-tron": ("PRODUCT", "e-tron"),
    "etron": ("PRODUCT", "e-tron"),
    "oppo": ("ORG", "oppo"),
    "华硕": ("ORG", "asus"),
    "asus": ("ORG", "asus"),
    "sharkoon": ("ORG", "sharkoon"),
    "uconn": ("ORG", "uconn"),
    "michigan state": ("ORG", "michigan_state"),
    "salah": ("PERSON", "mohamed_salah"),
    "sam altman": ("PERSON", "sam_altman"),
    "库克": ("PERSON", "tim_cook"),
    "tim cook": ("PERSON", "tim_cook"),
    "taylor swift": ("PERSON", "taylor_swift"),
    "travis kelce": ("PERSON", "travis_kelce"),
    "英国": ("COUNTRY_REGION", "uk"),
    "uk": ("COUNTRY_REGION", "uk"),
    "u.k.": ("COUNTRY_REGION", "uk"),
    "英伦": ("COUNTRY_REGION", "uk"),
    "中国": ("COUNTRY_REGION", "china"),
    "china": ("COUNTRY_REGION", "china"),
    "美国": ("COUNTRY_REGION", "us"),
    "usa": ("COUNTRY_REGION", "us"),
    "u.s.": ("COUNTRY_REGION", "us"),
    "伊朗": ("COUNTRY_REGION", "iran"),
    "iran": ("COUNTRY_REGION", "iran"),
    "沙特": ("COUNTRY_REGION", "saudi_arabia"),
    "saudi": ("COUNTRY_REGION", "saudi_arabia"),
}
ENTITY_ALIAS_KEYS = sorted(ENTITY_ALIAS_MAP, key=len, reverse=True)
ORG_SUFFIX_RE = re.compile(r"([\u4e00-\u9fffA-Za-z0-9]{2,24}(?:公司|集团|科技|能源|医药|汽车|银行|证券|软件))")
PERSON_NAME_RE = re.compile(r"([A-Z][a-z]+(?:\s+[A-Z][a-z]+)+)")
PERSON_NAME_EXCLUDE_TERMS = {"watch", "series", "mini", "pro", "max", "ultra", "store", "media", "judges", "verdict"}
PERSON_NAME_ROLE_PREFIXES = {"director", "president", "ceo", "chairman", "chairwoman", "governor", "senator"}
PERSON_NAME_LEADING_STOPWORDS = {"in", "the", "a", "an", "why", "what", "how", "these", "this", "that", "those", "we", "before", "for", "could"}
PERSON_NAME_TRAILING_STOPWORDS = {
    "is",
    "are",
    "was",
    "were",
    "returning",
    "returns",
    "return",
    "lawsuit",
    "pays",
    "victims",
}
PERSON_NAME_GENERIC_TOKENS = {
    "accused",
    "activist",
    "bid",
    "crash",
    "chaos",
    "clash",
    "coding",
    "continues",
    "could",
    "deadly",
    "deepens",
    "eight",
    "elite",
    "end",
    "extremists",
    "fund",
    "funding",
    "guardia",
    "grand",
    "house",
    "england",
    "latest",
    "most",
    "northern",
    "partial",
    "pay",
    "plan",
    "prolonging",
    "prix",
    "student",
    "senate",
    "sets",
    "social",
    "shutdown",
    "sweet",
    "targeting",
    "tied",
    "travel",
    "world",
    "cup",
    "ireland",
    "media",
    "vote",
    "votes",
    "vows",
    "white",
    "workers",
    "man",
    "lawsuit",
    "pays",
    "settle",
    "victims",
}
COUNTRY_REGION_TERMS = {
    "中国": "china",
    "英国": "uk",
    "美国": "us",
    "伊朗": "iran",
    "沙特": "saudi_arabia",
}
PRODUCT_PHRASE_PATTERNS = (
    (re.compile(r"\bapple\s+watch\b", re.IGNORECASE), "apple_watch"),
    (re.compile(r"\boppo\s+watch\b", re.IGNORECASE), "oppo_watch"),
    (re.compile(r"\bplaystation\s*5\b", re.IGNORECASE), "ps5"),
    (re.compile(r"\bps5\b", re.IGNORECASE), "ps5"),
    (re.compile(r"\bps5\s+pro\b", re.IGNORECASE), "ps5_pro"),
)
ENTITY_TITLE_VERB_MARKERS = {
    "入股",
    "投资",
    "成立",
    "发布",
    "回应",
    "起诉",
    "引入",
    "推出",
    "开启",
    "招聘",
    "裁员",
    "澄清",
    "开售",
    "上市",
    "预售",
    "验证",
}


def extract_entity_hints(
    title: str,
    content: str = "",
    *,
    strip_title_prefixes: Callable[[str], str],
    content_compare_limit: int,
    extract_model_hints: Callable[[str], set[str]],
    extract_shadow_lexical_tokens: Callable[[str], set[str]],
) -> dict[str, list[str]]:
    # 通过注入上层 helper 复用既有标题清洗与 token 规则，避免形成循环依赖。
    stripped_title = strip_title_prefixes(title)
    normalized = f"{stripped_title} {(content or '')[:content_compare_limit]}".lower()
    entities = {
        "orgs": set(),
        "persons": set(),
        "products": set(),
        "countries_regions": set(),
    }
    for key in ENTITY_ALIAS_KEYS:
        if _entity_alias_in_haystack(normalized, key):
            entity_type, value = ENTITY_ALIAS_MAP[key]
            if entity_type == "ORG":
                entities["orgs"].add(value)
            elif entity_type == "PERSON":
                entities["persons"].add(value)
            elif entity_type == "PRODUCT":
                entities["products"].add(value)
            elif entity_type == "COUNTRY_REGION":
                entities["countries_regions"].add(value)
    for match in ORG_SUFFIX_RE.findall(stripped_title):
        cleaned = match.strip().lower()
        if len(cleaned) >= 2 and len(cleaned) <= 12 and not any(marker in cleaned for marker in ENTITY_TITLE_VERB_MARKERS):
            entities["orgs"].add(cleaned)
    for match in PERSON_NAME_RE.findall(stripped_title):
        cleaned = _normalize_person_name_hint(match)
        if cleaned:
            entities["persons"].add(cleaned)
    for term, normalized_value in COUNTRY_REGION_TERMS.items():
        if term in stripped_title:
            entities["countries_regions"].add(normalized_value)
    model_hints = {hint for hint in extract_model_hints(stripped_title) if re.search(r"[a-z]", hint, re.IGNORECASE)}
    entities["products"].update(model_hints)
    for pattern, normalized_value in PRODUCT_PHRASE_PATTERNS:
        if pattern.search(stripped_title):
            entities["products"].add(normalized_value)
    lexical_tokens = extract_shadow_lexical_tokens(stripped_title)
    for token in lexical_tokens:
        if token in {"iphone", "ipad", "ios", "claude", "sora", "optimus", "a6l", "e-tron"}:
            entities["products"].add(token)
    return {
        "orgs": sorted(entities["orgs"]),
        "persons": sorted(entities["persons"]),
        "products": sorted(entities["products"]),
        "countries_regions": sorted(entities["countries_regions"]),
    }


def primary_entity_from_hints(entity_hints: dict[str, list[str]]) -> str:
    for key in ("orgs", "persons", "products", "countries_regions"):
        values = entity_hints.get(key, [])
        if values:
            return values[0]
    return ""


def _entity_alias_in_haystack(haystack: str, alias: str) -> bool:
    alias = alias.lower()
    if any("\u4e00" <= ch <= "\u9fff" for ch in alias):
        return alias in haystack
    if re.fullmatch(r"[a-z0-9-]+", alias):
        return bool(re.search(rf"(?<![a-z0-9]){re.escape(alias)}(?![a-z0-9])", haystack, re.IGNORECASE))
    if " " in alias:
        return bool(re.search(rf"(?<![a-z0-9]){re.escape(alias)}(?![a-z0-9])", haystack, re.IGNORECASE))
    return alias in haystack


def _normalize_person_name_hint(match: str) -> str:
    tokens = [token for token in NON_WORD_RE.sub(" ", match.lower()).split() if token]
    if not tokens or tokens[0] in PERSON_NAME_LEADING_STOPWORDS:
        return ""
    if len(tokens) >= 3 and tokens[0] in PERSON_NAME_ROLE_PREFIXES:
        tokens = tokens[1:]
    while tokens and tokens[-1] in PERSON_NAME_TRAILING_STOPWORDS:
        tokens.pop()
    if len(tokens) < 2 or len(tokens) > 3:
        return ""
    if any(term in tokens for term in PERSON_NAME_EXCLUDE_TERMS):
        return ""
    generic_token_count = sum(1 for token in tokens if token in PERSON_NAME_GENERIC_TOKENS)
    if generic_token_count >= min(len(tokens), 2):
        return ""
    return "_".join(tokens)


__all__ = ["extract_entity_hints", "primary_entity_from_hints"]
