"""Geo tagging for world intelligence events.

HC-1: ``world`` / ``unknown`` 只允许出现在 ``primary_geo``，不进入 ``geo_tag``。
- geo_tag values: 'china', 'wuxi' only (NO 'global')
- primary_geo values: 'wuxi', 'china', 'world', 'unknown'
- 总览是 view，不是 geo_tag；中国 / 无锡板块仍只依赖 china/wuxi 窄标签
"""

from __future__ import annotations

import re
from typing import Any

from services.sqlite_runtime import connect_sqlite

_WUXI_PATTERN = re.compile(r"无锡|wuxi|Wuxi|WUXI", re.IGNORECASE)
_CHINA_KEYWORDS_PATTERN = re.compile(
    # "国内" 已移除 — 在外国新闻中文标题中频繁出现（如"西班牙首相的国内政治"），误报率高
    r"中国|中华|中共|我国"
    r"|北京|上海|广州|深圳|天津|重庆|成都|武汉|杭州|南京|西安|长沙|郑州|济南|青岛|厦门|大连|沈阳|哈尔滨|苏州|无锡|宁波|合肥"
    r"|广东|广西|福建|贵州|山东|山西|河南|河北|湖南|湖北|四川|江苏|浙江|安徽|辽宁|吉林|云南|陕西|新疆|西藏|台湾|香港|澳门"
    r"|海南|青海|甘肃|宁夏|江西|内蒙古|黑龙江"
    r"|国务院|全国人大|A股|港股|人民币|沪深|沪股|京沪|长三角|珠三角|粤港澳|雄安|港府|港交所|香港特区|特区政府|HKSAR"
    r"|党委|党组|省委|市委|县委|区委|总书记|政协|中纪委|纪委|落马|被查|人大常委"
    r"|发改委|外交部(?!长)|国防部(?!长)|公安部(?!长)|教育部(?!长)|工信部(?!长)|药监局|证监会|银保监"
    r"|中资|国企|央企|国资|国资委|工行|建行|农行|中行|华为|阿里|腾讯|百度|小米|京东|比亚迪|习近平|李强|王毅|何立峰"
    r"|台积电|联发科|富士康|中芯国际"
    r"|一线城市|二线城市|楼市|房贷|公积金|社保"
    r"|China|Beijing|Shanghai|Guangzhou|Shenzhen|Huawei|Alibaba|Tencent|BYD|TSMC",
    re.IGNORECASE,
)

# 外国国家/地区关键词 — 当标题主要涉及外国时，抑制弱中国关键词匹配
_FOREIGN_CONTEXT_PATTERN = re.compile(
    r"西班牙|法国|德国|英国|意大利|葡萄牙|荷兰|比利时|瑞士|瑞典|挪威|丹麦|芬兰|波兰|乌克兰|捷克|匈牙利|罗马尼亚|希腊|土耳其"
    r"|美国|加拿大|墨西哥|巴西|阿根廷|智利|哥伦比亚|委内瑞拉|秘鲁"
    r"|日本|韩国|朝鲜|印度|印尼|印度尼西亚|越南|泰国|菲律宾|马来西亚|新加坡|缅甸|柬埔寨|孟加拉"
    r"|俄罗斯|伊朗|伊拉克|叙利亚|沙特|阿联酋|以色列|巴基斯坦|阿富汗"
    r"|埃及|南非|尼日利亚|肯尼亚|埃塞俄比亚|马里"
    r"|澳大利亚|新西兰"
    r"|马六甲|霍尔木兹|苏伊士|北约|NATO|欧盟|EU"
    r"|Spain|France|Germany|UK|Italy|Russia|Iran|Iraq|Israel|India|Japan|Korea|Mali",
    re.IGNORECASE,
)

# 强中国关键词 — 这些即使有外国上下文也仍然标为中国相关
_STRONG_CHINA_PATTERN = re.compile(
    r"中国|中华|中共|我国"
    r"|北京|上海|广州|深圳|天津|重庆|成都|武汉|杭州|南京|西安|长沙|郑州|济南|青岛|厦门|苏州|无锡|合肥"
    r"|国务院|全国人大|总书记|政协|中纪委|纪委|落马|被查|港府|港交所|香港特区|特区政府|HKSAR"
    r"|华为|阿里|腾讯|百度|小米|京东|比亚迪|台积电|中芯国际|习近平|李强|王毅|何立峰"
    r"|China|Beijing|Shanghai|Huawei|Alibaba|Tencent|BYD|TSMC",
    re.IGNORECASE,
)

# Known Wuxi-specific publishers — items from these feeds auto-tag wuxi
_WUXI_PUBLISHERS: set[str] = {
    "无锡发布", "玩转无锡", "无锡日报", "江南晚报", "无锡新传媒",
    "无锡博报", "无锡eTV", "太湖明珠网", "二泉网",
}


def infer_geo_tags(event: dict[str, Any]) -> list[str]:
    """Infer geo tags for an event based on its sources and content.

    Returns a list of geo_tag strings. An empty list means the event
    appears only in 总览 (Overview). HC-1 compliant: no 'global' tag.
    """
    tags: set[str] = set()

    source_types = _collect_source_types(event)
    sources = list(event.get("sources") or [])

    # cn_wire / cn_hotlist → content-based detection (不再盲标 china)
    # 线上样本: cn_hotlist 发的"美以军事行动第49天"、"伊朗击落美军 C-130"
    # 这些是中国聚合器发的国际新闻，出现在「中国」板块会误导用户
    # Chinese sources report on international events too (e.g. 联合早报 国际).
    if "cn_wire" in source_types or "cn_hotlist" in source_types:
        if _any_source_is_wuxi_publisher(sources) or _text_mentions_wuxi(event) or _any_source_mentions_wuxi(sources):
            tags.add("china")
            tags.add("wuxi")
        elif _text_mentions_china(event):
            tags.add("china")
        # If no China/Wuxi mention → tags stay empty → event appears in 总览 only

    # Fallback: check title/summary for China/Wuxi keywords
    if not tags:
        if _any_source_is_wuxi_publisher(sources) or _text_mentions_wuxi(event):
            tags.add("china")
            tags.add("wuxi")
        elif _text_mentions_china(event):
            tags.add("china")

    return sorted(tags)


def select_primary_geo(geo_tags: list[str], *, event: dict[str, Any] | None = None) -> str:
    """Select the most specific geo tag as primary.

    Priority: wuxi > china > world > unknown.
    """
    if "wuxi" in geo_tags:
        return "wuxi"
    if "china" in geo_tags:
        return "china"
    if _has_world_signal(event):
        return "world"
    return "unknown"


def normalize_primary_geo(primary_geo: str, *, event: dict[str, Any] | None = None) -> str:
    normalized = str(primary_geo or "").strip().lower()
    if normalized not in {"wuxi", "china", "world", "unknown"}:
        return select_primary_geo(infer_geo_tags(dict(event or {})), event=event)
    if normalized not in {"wuxi", "china"} or not event:
        return normalized
    payload = dict(event or {})
    inferred_tags = infer_geo_tags(payload)
    if normalized == "wuxi" and "wuxi" in inferred_tags:
        return normalized
    if normalized == "china" and "china" in inferred_tags:
        return normalized
    return select_primary_geo(inferred_tags, event=payload)


def persist_event_geo(conn, event_id: str, geo_tags: list[str], primary_geo: str) -> None:
    """Write geo tags for an event into the DB. Idempotent."""
    conn.execute("DELETE FROM world_intel_event_geo WHERE event_id = ?", (event_id,))
    for tag in geo_tags:
        conn.execute(
            "INSERT OR IGNORE INTO world_intel_event_geo (event_id, geo_tag) VALUES (?, ?)",
            (event_id, tag),
        )
    conn.execute(
        "UPDATE world_intel_events SET primary_geo = ? WHERE event_id = ?",
        (primary_geo, event_id),
    )


# --- Internal helpers ---

def _collect_source_types(event: dict[str, Any]) -> set[str]:
    types: set[str] = set()
    for s in list(event.get("sources") or []):
        st = str(s.get("source_type") or "").strip()
        if st:
            types.add(st)
    source_mix = event.get("source_mix") or event.get("source_mix_json") or []
    if isinstance(source_mix, str):
        try:
            import json
            source_mix = json.loads(source_mix)
        except Exception:
            source_mix = []
    for item in list(source_mix or []):
        if isinstance(item, dict):
            st = str(item.get("source_type") or "").strip()
            if st:
                types.add(st)
        elif isinstance(item, str) and item.strip():
            types.add(item.strip())
    return types


def _has_world_signal(event: dict[str, Any] | None) -> bool:
    payload = dict(event or {})
    for field in ("title_cn", "title_original", "summary_cn", "why_included"):
        if str(payload.get(field) or "").strip():
            return True
    if _collect_source_types(payload):
        return True
    for source in list(payload.get("sources") or []):
        if any(str(source.get(field) or "").strip() for field in ("publisher", "url", "title_original")):
            return True
    return False


def _any_source_mentions_wuxi(sources: list[dict[str, Any]]) -> bool:
    for s in sources:
        for field in ("publisher", "url", "title_original"):
            val = str(s.get(field) or "")
            if _WUXI_PATTERN.search(val):
                return True
    return False


def _any_source_is_wuxi_publisher(sources: list[dict[str, Any]]) -> bool:
    """Check if any source publisher is a known Wuxi-local outlet."""
    for s in sources:
        publisher = str(s.get("publisher") or "").strip()
        if publisher and publisher in _WUXI_PUBLISHERS:
            return True
    return False


def _text_mentions_wuxi(event: dict[str, Any]) -> bool:
    # Title-only: summary_cn often contains contextual geo mentions that mislead
    for field in ("title_cn", "title_original"):
        val = str(event.get(field) or "")
        if _WUXI_PATTERN.search(val):
            return True
    return False


def _text_mentions_china(event: dict[str, Any]) -> bool:
    # Title-only: cn_wire summary_cn regularly mentions China for international events
    text_parts: list[str] = []
    for field in ("title_cn", "title_original"):
        val = str(event.get(field) or "")
        if val:
            text_parts.append(val)
    combined = " ".join(text_parts)
    if not combined:
        return False
    if not _CHINA_KEYWORDS_PATTERN.search(combined):
        return False
    # 如果外国上下文明显，且中国关键词只是弱匹配（如"对华", "A股"等间接词），
    # 则不标记为中国事件
    if _FOREIGN_CONTEXT_PATTERN.search(combined) and not _STRONG_CHINA_PATTERN.search(combined):
        return False
    return True
def migrate_existing_event_geo(db_path: str) -> dict[str, int]:
    """Re-evaluate geo tags for all existing events using current logic.

    Returns stats: {total, changed, removed_china, added_china, ...}.
    Call this after updating keyword patterns or geo logic.
    """
    import json
    conn = connect_sqlite(
        db_path,
        row_factory=True,
        busy_timeout_ms=5000,
    )
    stats = {"total": 0, "changed": 0, "removed_china": 0, "added_china": 0}

    rows = conn.execute(
        "SELECT event_id, title_cn, title_original, summary_cn, "
        "source_mix_json, primary_geo FROM world_intel_events"
    ).fetchall()

    for row in rows:
        stats["total"] += 1
        event_id = row["event_id"]

        source_mix_raw = row["source_mix_json"] or "[]"
        try:
            source_mix = json.loads(source_mix_raw)
        except Exception:
            source_mix = []

        # Fetch source details from event_sources table
        sources = [
            dict(s) for s in conn.execute(
                "SELECT publisher, url, source_type, title_original "
                "FROM world_intel_event_sources WHERE event_id = ?",
                (event_id,),
            ).fetchall()
        ]

        event_dict = {
            "event_id": event_id,
            "title_cn": row["title_cn"],
            "title_original": row["title_original"],
            "summary_cn": row["summary_cn"],
            "source_mix": source_mix,
            "sources": sources,
        }
        stored_primary = str(row["primary_geo"] or "").strip()

        new_tags = infer_geo_tags(event_dict)
        new_primary = select_primary_geo(new_tags, event=event_dict)

        if new_primary != stored_primary:
            stats["changed"] += 1
            if stored_primary == "china" and new_primary != "china":
                stats["removed_china"] += 1
            elif stored_primary != "china" and new_primary == "china":
                stats["added_china"] += 1
            persist_event_geo(conn, event_id, new_tags, new_primary)

    conn.commit()
    conn.close()
    return stats
