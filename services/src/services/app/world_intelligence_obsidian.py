"""Obsidian weekly/monthly/yearly export for World Intelligence events.

Generates Markdown index pages suitable for Obsidian vault and AI consumption.
Hierarchy: master index → yearly → monthly → weekly.
Each level links to children via [[wikilinks]].
Events include full details: title, importance, geo, summary, source URLs.
"""

from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
import sqlite3
from typing import Any

from services.app.world_intelligence_ingest import (
    connect_world_intelligence_db,
    init_world_intelligence_tables,
)


_GEO_LABELS = {"china": "中国", "wuxi": "无锡"}
_IMPORTANCE_SORT = {"critical": 0, "high": 1, "medium": 2, "low": 3}
_IMPORTANCE_EMOJI = {"critical": "🔴", "high": "🟠", "medium": "🟡", "low": "⚪"}


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def export_master_index(
    db_path: str,
    *,
    now: datetime | None = None,
) -> str:
    """Generate the top-level master index listing all years with data."""
    now = now or datetime.now(timezone.utc)
    init_world_intelligence_tables(db_path)
    years = _load_distinct_years(db_path)
    lines = [
        "# 世界情报总索引",
        "",
        f"> 生成时间: {now.strftime('%Y-%m-%d %H:%M UTC')}",
        "",
    ]
    if not years:
        lines.append("暂无数据。")
        return "\n".join(lines)
    total = _count_all_events(db_path)
    lines.append(f"累计 {total} 个事件，覆盖 {len(years)} 个年度。")
    lines.append("")
    lines.append("## 年度索引")
    lines.append("")
    for y in sorted(years, reverse=True):
        count = _count_events_for_year(db_path, y)
        lines.append(f"- [[{y}年世界情报]] ({count} 个事件)")
    lines.append("")
    lines.append("## 标签索引")
    lines.append("")
    lines.append("→ [[标签总览]]")
    lines.append("")
    lines.append("## 实体索引")
    lines.append("")
    lines.append("→ [[实体总览]]")
    lines.append("")
    return "\n".join(lines)


def export_tags_overview(
    db_path: str,
    *,
    now: datetime | None = None,
) -> str:
    """Generate an overview page listing all topic tags with event counts."""
    now = now or datetime.now(timezone.utc)
    init_world_intelligence_tables(db_path)
    tag_counts = _load_all_tag_counts(db_path)
    lines = [
        "# 标签总览",
        "",
        f"> 生成时间: {now.strftime('%Y-%m-%d %H:%M UTC')}",
        "",
        "← [[世界情报总索引]]",
        "",
    ]
    if not tag_counts:
        lines.append("暂无标签数据。")
        return "\n".join(lines)
    lines.append(f"共 {len(tag_counts)} 个标签。")
    lines.append("")
    for tag, count in sorted(tag_counts.items(), key=lambda x: x[1], reverse=True):
        lines.append(f"- [[标签:{tag}]] ({count} 个事件)")
    lines.append("")
    return "\n".join(lines)


def export_tag_index(
    db_path: str,
    *,
    tag: str,
    now: datetime | None = None,
) -> str:
    """Generate an index page for a specific topic tag, listing all related events."""
    now = now or datetime.now(timezone.utc)
    init_world_intelligence_tables(db_path)
    events = _load_events_by_tag(db_path, tag)
    lines = [
        f"# 标签:{tag}",
        "",
        f"> 生成时间: {now.strftime('%Y-%m-%d %H:%M UTC')}",
        "",
        "← [[标签总览]]",
        "",
    ]
    if not events:
        lines.append(f"暂无与「{tag}」相关的事件。")
        return "\n".join(lines)
    lines.append(f"共 {len(events)} 个事件包含此标签。")
    lines.append("")
    by_month: dict[str, list[dict]] = {}
    for ev in events:
        month = str(ev.get("window_bucket_month") or "未知")
        by_month.setdefault(month, []).append(ev)
    for month_key in sorted(by_month, reverse=True):
        month_events = by_month[month_key]
        lines.append(f"## {month_key}")
        lines.append("")
        for ev in month_events:
            title = str(ev.get("title_cn") or ev.get("title_original") or "")
            importance = str(ev.get("importance_judgement") or "low")
            emoji = _IMPORTANCE_EMOJI.get(importance, "")
            geo = _GEO_LABELS.get(str(ev.get("primary_geo") or ""), "")
            first_seen = str(ev.get("first_seen_at") or "")[:10]
            geo_str = f" | {geo}" if geo else ""
            lines.append(f"- {emoji} **{title}** ({first_seen}{geo_str})")
        lines.append("")
    return "\n".join(lines)


def export_entity_overview(
    db_path: str,
    *,
    now: datetime | None = None,
) -> str:
    """Generate an overview page listing all entities grouped by type."""
    from services.app.world_intelligence_entities import init_entity_tables, list_top_entities

    now = now or datetime.now(timezone.utc)
    init_entity_tables(db_path)
    lines = [
        "# 实体总览",
        "",
        f"> 生成时间: {now.strftime('%Y-%m-%d %H:%M UTC')}",
        "",
        "← [[世界情报总索引]]",
        "",
    ]
    _TYPE_LABELS = {"person": "👤 人物", "organization": "🏛️ 组织", "place": "📍 地点"}
    for etype in ("person", "organization", "place"):
        entities = list_top_entities(db_path, entity_type=etype, limit=200)
        label = _TYPE_LABELS.get(etype, etype)
        lines.append(f"## {label} ({len(entities)})")
        lines.append("")
        if not entities:
            lines.append("暂无。")
            lines.append("")
            continue
        for ent in entities:
            name = str(ent.get("name") or "")
            mentions = ent.get("mention_count", 0)
            lines.append(f"- [[实体:{name}]] ({mentions} 次提及)")
        lines.append("")
    return "\n".join(lines)


def export_entity_page(
    db_path: str,
    *,
    entity_name: str,
    now: datetime | None = None,
) -> str:
    """Generate a wiki page for a specific entity, listing all linked events."""
    from services.app.world_intelligence_entities import (
        init_entity_tables,
        search_events_by_entity,
    )
    from services.app.world_intelligence_ingest import connect_world_intelligence_db

    now = now or datetime.now(timezone.utc)
    init_entity_tables(db_path)

    # Look up entity metadata
    with connect_world_intelligence_db(db_path) as conn:
        ent_row = conn.execute(
            """
            SELECT entity_id, name_canonical, entity_type, mention_count,
                   first_seen_at, last_seen_at
            FROM world_intel_entities
            WHERE name_canonical = ?
            """,
            (entity_name,),
        ).fetchone()

    lines = [
        f"# 实体:{entity_name}",
        "",
        f"> 生成时间: {now.strftime('%Y-%m-%d %H:%M UTC')}",
        "",
        "← [[实体总览]]",
        "",
    ]
    if not ent_row:
        lines.append(f"未找到实体「{entity_name}」。")
        return "\n".join(lines)

    _TYPE_LABELS = {"person": "👤 人物", "organization": "🏛️ 组织", "place": "📍 地点"}
    etype = str(ent_row[2] or "unknown")
    mention_count = ent_row[3] or 0
    first_seen = str(ent_row[4] or "")[:10]
    last_seen = str(ent_row[5] or "")[:10]

    lines.append(f"**类型**: {_TYPE_LABELS.get(etype, etype)}")
    lines.append(f"**提及次数**: {mention_count}")
    lines.append(f"**首次出现**: {first_seen}")
    lines.append(f"**最后出现**: {last_seen}")
    lines.append("")

    # Get linked events
    result = search_events_by_entity(db_path, entity_name=entity_name, limit=100)
    events = result.get("events") or []
    if not events:
        lines.append("暂无关联事件。")
        return "\n".join(lines)

    lines.append(f"## 关联事件 ({len(events)})")
    lines.append("")
    for ev in events:
        title = str(ev.get("title_cn") or "")
        importance = str(ev.get("importance") or ev.get("importance_judgement") or "low")
        emoji = _IMPORTANCE_EMOJI.get(importance, "")
        geo = _GEO_LABELS.get(str(ev.get("primary_geo") or ""), "")
        first_seen_at = str(ev.get("first_seen_at") or "")[:10]
        geo_str = f" | {geo}" if geo else ""
        lines.append(f"- {emoji} **{title}** ({first_seen_at}{geo_str})")
    lines.append("")
    return "\n".join(lines)


def export_yearly_index(
    db_path: str,
    *,
    year: int,
    now: datetime | None = None,
) -> str:
    """Generate a yearly index page with monthly summaries."""
    now = now or datetime.now(timezone.utc)
    init_world_intelligence_tables(db_path)
    months = _load_months_for_year(db_path, year)
    lines = [
        f"# {year}年世界情报",
        "",
        f"> 生成时间: {now.strftime('%Y-%m-%d %H:%M UTC')}",
        "",
        "← [[世界情报总索引]]",
        "",
    ]
    if not months:
        lines.append("本年暂无事件记录。")
        return "\n".join(lines)
    total = _count_events_for_year(db_path, year)
    importance_dist = _load_importance_distribution(db_path, year=year)
    lines.append(f"共 {total} 个事件。")
    lines.append("")
    # Importance overview
    if importance_dist:
        lines.append("### 重要性分布")
        lines.append("")
        for imp in ("critical", "high", "medium", "low"):
            count = importance_dist.get(imp, 0)
            if count:
                lines.append(f"- {_IMPORTANCE_EMOJI.get(imp, '')} {imp}: {count}")
        lines.append("")
    # Monthly links
    lines.append("### 月度索引")
    lines.append("")
    for m in sorted(months):
        month_label = f"{year}年{m}月"
        count = _count_events_for_month(db_path, year, m)
        lines.append(f"- [[{month_label}事件汇总]] ({count} 个事件)")
    lines.append("")
    # Top events of the year (critical)
    top = _load_top_events(db_path, year=year, limit=10)
    if top:
        lines.append("### 年度重要事件")
        lines.append("")
        for ev in top:
            title = str(ev.get("title_cn") or ev.get("title_original") or "")
            imp = str(ev.get("importance_judgement") or "")
            emoji = _IMPORTANCE_EMOJI.get(imp, "")
            lines.append(f"- {emoji} **{title}**")
        lines.append("")
    return "\n".join(lines)


def export_monthly_index(
    db_path: str,
    *,
    year: int,
    month: int,
    now: datetime | None = None,
) -> str:
    """Generate a monthly index page."""
    now = now or datetime.now(timezone.utc)
    month_label = f"{year}年{month}月"
    init_world_intelligence_tables(db_path)
    events = _load_events_for_month(db_path, year=year, month=month)
    # Navigation
    prev_y, prev_m = (year, month - 1) if month > 1 else (year - 1, 12)
    next_y, next_m = (year, month + 1) if month < 12 else (year + 1, 1)
    prev_label = f"{prev_y}年{prev_m}月事件汇总"
    next_label = f"{next_y}年{next_m}月事件汇总"
    lines = [
        f"# {month_label}事件汇总",
        "",
        f"> 生成时间: {now.strftime('%Y-%m-%d %H:%M UTC')}",
        "",
        f"← [[{prev_label}]] | [[{year}年世界情报]] | [[{next_label}]] →",
        "",
    ]
    if not events:
        lines.append("本月暂无事件记录。")
        return "\n".join(lines)
    by_category: dict[str, list[dict]] = {}
    by_importance: dict[str, int] = {}
    for ev in events:
        cat = str(ev.get("main_category") or "未分类")
        by_category.setdefault(cat, []).append(ev)
        imp = str(ev.get("importance_judgement") or "low")
        by_importance[imp] = by_importance.get(imp, 0) + 1
    lines.append(f"共 {len(events)} 个事件，涵盖 {len(by_category)} 个栏目。")
    lines.append("")
    # Importance distribution
    lines.append("### 重要性分布")
    lines.append("")
    for imp in ("critical", "high", "medium", "low"):
        count = by_importance.get(imp, 0)
        if count:
            lines.append(f"- {_IMPORTANCE_EMOJI.get(imp, '')} {imp}: {count}")
    lines.append("")
    # Weekly cross-references
    weeks_in_month = _iso_weeks_in_month(year, month)
    if weeks_in_month:
        lines.append("### 周报链接")
        lines.append("")
        for iso_year, w in weeks_in_month:
            week_label = f"{iso_year}年第{w}周事件汇总"
            lines.append(f"- [[{week_label}]]")
        lines.append("")
    # Top events (critical + high)
    top_events = [
        ev for ev in events
        if str(ev.get("importance_judgement") or "") in ("critical", "high")
    ]
    if top_events:
        top_events.sort(
            key=lambda e: _IMPORTANCE_SORT.get(str(e.get("importance_judgement") or "low"), 3),
        )
        lines.append("### 重要事件")
        lines.append("")
        for ev in top_events[:20]:
            title = str(ev.get("title_cn") or ev.get("title_original") or "")
            imp = str(ev.get("importance_judgement") or "")
            emoji = _IMPORTANCE_EMOJI.get(imp, "")
            lines.append(f"- {emoji} **{title}**")
        lines.append("")
    # Category summary
    lines.append("### 栏目统计")
    lines.append("")
    for cat in sorted(by_category, key=lambda c: len(by_category[c]), reverse=True):
        lines.append(f"- {cat}: {len(by_category[cat])} 个事件")
    lines.append("")
    return "\n".join(lines)


def export_daily_index(
    db_path: str,
    *,
    day: str,
    now: datetime | None = None,
) -> str:
    """Generate a daily read-only structured event view."""
    now = now or datetime.now(timezone.utc)
    normalized_day = _normalize_day_key(day, now=now)
    init_world_intelligence_tables(db_path)
    events = _load_events_for_day(db_path, day=normalized_day)
    lines = [
        f"# {normalized_day} 事件视图",
        "",
        f"> 生成时间: {now.strftime('%Y-%m-%d %H:%M UTC')}",
        "",
    ]
    if not events:
        lines.append("本日暂无事件记录。")
        return "\n".join(lines)
    by_category = _distribution(events, "main_category", default="未分类")
    by_importance = _distribution(events, "importance_judgement", default="low")
    lines.append(f"共 {len(events)} 个事件，涵盖 {len(by_category)} 个栏目。")
    lines.extend(["", "### 重要性分布", ""])
    for imp in ("critical", "high", "medium", "low"):
        count = by_importance.get(imp, 0)
        if count:
            lines.append(f"- {_IMPORTANCE_EMOJI.get(imp, '')} {imp}: {count}")
    lines.extend(["", "### 栏目统计", ""])
    for category, count in sorted(by_category.items(), key=lambda item: (-item[1], item[0])):
        lines.append(f"- {category}: {count} 个事件")
    lines.extend(["", "### 事件", ""])
    for ev in _rank_period_events(events):
        title = str(ev.get("title_cn") or ev.get("title_original") or ev.get("event_id") or "")
        importance = str(ev.get("importance_judgement") or "low")
        summary = str(ev.get("summary_cn") or "").strip()
        line = f"- {_IMPORTANCE_EMOJI.get(importance, '')} **{title}**"
        if summary:
            line += f"：{summary[:200]}"
        lines.append(line)
    return "\n".join(lines)


def build_world_intelligence_period_views_bundle(
    db_path: str,
    *,
    period: str = "daily",
    date_key: str = "",
    year: int | None = None,
    week: int | None = None,
    month: int | None = None,
    limit: int = 20,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Return daily/weekly/monthly read-only structured views for Hermes."""
    current = now or datetime.now(timezone.utc)
    normalized_period = str(period or "daily").strip().lower()
    resolved_db_path = Path(str(db_path or "").strip()).expanduser() if str(db_path or "").strip() else None
    if normalized_period not in {"daily", "weekly", "monthly"}:
        return {
            "status": "invalid_input",
            "surface": "world_intelligence_period_views",
            "write_mode": "read_only",
            "generated_at": current.isoformat(),
            "reason": "period_must_be_daily_weekly_or_monthly",
            "period": normalized_period,
            "period_key": "",
            "event_count": 0,
            "importance_distribution": {},
            "category_distribution": {},
            "top_events": [],
            "markdown_summary": "",
        }
    if resolved_db_path is None or not resolved_db_path.exists() or not resolved_db_path.is_file():
        return _period_views_degraded_payload(
            generated_at=current,
            period=normalized_period,
            period_key="",
            reason="world_intelligence_db_not_initialized",
        )

    normalized_limit = max(int(limit or 20), 1)
    try:
        if normalized_period == "daily":
            period_key = _normalize_day_key(date_key, now=current)
            events = _load_events_for_day(str(resolved_db_path), day=period_key, read_only=True)
            markdown = _render_daily_index(day=period_key, events=events, now=current)
        elif normalized_period == "weekly":
            effective_year, effective_week = _resolve_week_key(date_key=date_key, year=year, week=week, now=current)
            period_key = f"{effective_year}-W{effective_week:02d}"
            events = _load_events_for_week(str(resolved_db_path), year=effective_year, week=effective_week, read_only=True)
            sources_map = _load_sources_for_events(
                str(resolved_db_path),
                [str(ev.get("event_id") or "") for ev in events if str(ev.get("event_id") or "").strip()],
                read_only=True,
            )
            markdown = _render_weekly_index(
                year=effective_year,
                week=effective_week,
                events=events,
                sources_map=sources_map,
                now=current,
            )
        else:
            effective_year, effective_month = _resolve_month_key(date_key=date_key, year=year, month=month, now=current)
            period_key = f"{effective_year}-{effective_month:02d}"
            events = _load_events_for_month(str(resolved_db_path), year=effective_year, month=effective_month, read_only=True)
            markdown = _render_monthly_index(year=effective_year, month=effective_month, events=events, now=current)
    except sqlite3.OperationalError as exc:
        return _period_views_degraded_payload(
            generated_at=current,
            period=normalized_period,
            period_key=locals().get("period_key", ""),
            reason="world_intelligence_schema_not_ready",
            detail=str(exc),
        )

    return {
        "status": "ok",
        "surface": "world_intelligence_period_views",
        "write_mode": "read_only",
        "generated_at": current.isoformat(),
        "period": normalized_period,
        "period_key": period_key,
        "event_count": len(events),
        "importance_distribution": _distribution(events, "importance_judgement", default="low"),
        "category_distribution": _distribution(events, "main_category", default="未分类"),
        "top_events": [_project_period_event(ev) for ev in _rank_period_events(events)[:normalized_limit]],
        "markdown_summary": _truncate_markdown_summary(markdown),
    }


def _period_views_degraded_payload(
    *,
    generated_at: datetime,
    period: str,
    period_key: str,
    reason: str,
    detail: str = "",
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "status": "degraded",
        "surface": "world_intelligence_period_views",
        "write_mode": "read_only",
        "generated_at": generated_at.isoformat(),
        "reason": reason,
        "period": period,
        "period_key": period_key,
        "event_count": 0,
        "importance_distribution": {},
        "category_distribution": {},
        "top_events": [],
        "markdown_summary": "",
    }
    if detail:
        payload["detail"] = detail
    return payload


def _render_daily_index(*, day: str, events: list[dict[str, Any]], now: datetime) -> str:
    lines = [
        f"# {day} 事件视图",
        "",
        f"> 生成时间: {now.strftime('%Y-%m-%d %H:%M UTC')}",
        "",
    ]
    if not events:
        lines.append("本日暂无事件记录。")
        return "\n".join(lines)
    by_category = _distribution(events, "main_category", default="未分类")
    by_importance = _distribution(events, "importance_judgement", default="low")
    lines.append(f"共 {len(events)} 个事件，涵盖 {len(by_category)} 个栏目。")
    lines.extend(["", "### 重要性分布", ""])
    for imp in ("critical", "high", "medium", "low"):
        count = by_importance.get(imp, 0)
        if count:
            lines.append(f"- {_IMPORTANCE_EMOJI.get(imp, '')} {imp}: {count}")
    lines.extend(["", "### 栏目统计", ""])
    for category, count in sorted(by_category.items(), key=lambda item: (-item[1], item[0])):
        lines.append(f"- {category}: {count} 个事件")
    lines.extend(["", "### 事件", ""])
    for ev in _rank_period_events(events):
        title = str(ev.get("title_cn") or ev.get("title_original") or ev.get("event_id") or "")
        importance = str(ev.get("importance_judgement") or "low")
        summary = str(ev.get("summary_cn") or "").strip()
        line = f"- {_IMPORTANCE_EMOJI.get(importance, '')} **{title}**"
        if summary:
            line += f"：{summary[:200]}"
        lines.append(line)
    return "\n".join(lines)


def _render_monthly_index(*, year: int, month: int, events: list[dict[str, Any]], now: datetime) -> str:
    month_label = f"{year}年{month}月"
    prev_y, prev_m = (year, month - 1) if month > 1 else (year - 1, 12)
    next_y, next_m = (year, month + 1) if month < 12 else (year + 1, 1)
    prev_label = f"{prev_y}年{prev_m}月事件汇总"
    next_label = f"{next_y}年{next_m}月事件汇总"
    lines = [
        f"# {month_label}事件汇总",
        "",
        f"> 生成时间: {now.strftime('%Y-%m-%d %H:%M UTC')}",
        "",
        f"← [[{prev_label}]] | [[{year}年世界情报]] | [[{next_label}]] →",
        "",
    ]
    if not events:
        lines.append("本月暂无事件记录。")
        return "\n".join(lines)
    by_category: dict[str, list[dict]] = {}
    by_importance: dict[str, int] = {}
    for ev in events:
        cat = str(ev.get("main_category") or "未分类")
        by_category.setdefault(cat, []).append(ev)
        imp = str(ev.get("importance_judgement") or "low")
        by_importance[imp] = by_importance.get(imp, 0) + 1
    lines.append(f"共 {len(events)} 个事件，涵盖 {len(by_category)} 个栏目。")
    lines.extend(["", "### 重要性分布", ""])
    for imp in ("critical", "high", "medium", "low"):
        count = by_importance.get(imp, 0)
        if count:
            lines.append(f"- {_IMPORTANCE_EMOJI.get(imp, '')} {imp}: {count}")
    lines.append("")
    weeks_in_month = _iso_weeks_in_month(year, month)
    if weeks_in_month:
        lines.extend(["### 周报链接", ""])
        for iso_year, w in weeks_in_month:
            week_label = f"{iso_year}年第{w}周事件汇总"
            lines.append(f"- [[{week_label}]]")
        lines.append("")
    top_events = [
        ev for ev in events
        if str(ev.get("importance_judgement") or "") in ("critical", "high")
    ]
    if top_events:
        top_events.sort(key=lambda e: _IMPORTANCE_SORT.get(str(e.get("importance_judgement") or "low"), 3))
        lines.extend(["### 重要事件", ""])
        for ev in top_events[:20]:
            title = str(ev.get("title_cn") or ev.get("title_original") or "")
            imp = str(ev.get("importance_judgement") or "")
            emoji = _IMPORTANCE_EMOJI.get(imp, "")
            lines.append(f"- {emoji} **{title}**")
        lines.append("")
    lines.extend(["### 栏目统计", ""])
    for cat in sorted(by_category, key=lambda c: len(by_category[c]), reverse=True):
        lines.append(f"- {cat}: {len(by_category[cat])} 个事件")
    lines.append("")
    return "\n".join(lines)


def _render_weekly_index(
    *,
    year: int,
    week: int,
    events: list[dict[str, Any]],
    sources_map: dict[str, list[dict]],
    now: datetime,
) -> str:
    week_label = f"{year}年第{week}周"
    prev_y, prev_w = _adjacent_week(year, week, -1)
    next_y, next_w = _adjacent_week(year, week, 1)
    prev_label = f"{prev_y}年第{prev_w}周事件汇总"
    next_label = f"{next_y}年第{next_w}周事件汇总"
    thu = datetime.fromisocalendar(year, week, 4)
    parent_month_label = f"{thu.year}年{thu.month}月事件汇总"
    lines = [
        f"# {week_label}事件汇总",
        "",
        f"> 生成时间: {now.strftime('%Y-%m-%d %H:%M UTC')}",
        "",
        f"← [[{prev_label}]] | [[{parent_month_label}]] | [[{next_label}]] →",
        "",
    ]
    if not events:
        lines.append("本周暂无事件记录。")
        return "\n".join(lines)
    by_category: dict[str, list[dict]] = {}
    for ev in events:
        cat = str(ev.get("main_category") or "未分类")
        by_category.setdefault(cat, []).append(ev)
    lines.append(f"共 {len(events)} 个事件，涵盖 {len(by_category)} 个栏目。")
    lines.append("")
    for cat in sorted(by_category):
        cat_events = sorted(
            by_category[cat],
            key=lambda e: _IMPORTANCE_SORT.get(str(e.get("importance_judgement") or "low"), 3),
        )
        lines.append(f"## {cat}")
        lines.append("")
        for ev in cat_events:
            _render_event_entry(lines, ev, sources_map, year, week)
    return "\n".join(lines)


def export_weekly_index(
    db_path: str,
    *,
    year: int,
    week: int,
    now: datetime | None = None,
) -> str:
    """Generate a weekly index page with full event details and source URLs."""
    now = now or datetime.now(timezone.utc)
    week_label = f"{year}年第{week}周"
    init_world_intelligence_tables(db_path)
    events = _load_events_for_week(db_path, year=year, week=week)
    # Navigation
    prev_y, prev_w = _adjacent_week(year, week, -1)
    next_y, next_w = _adjacent_week(year, week, 1)
    prev_label = f"{prev_y}年第{prev_w}周事件汇总"
    next_label = f"{next_y}年第{next_w}周事件汇总"
    # Determine parent month from the Thursday of this ISO week
    thu = datetime.fromisocalendar(year, week, 4)
    parent_month_label = f"{thu.year}年{thu.month}月事件汇总"
    lines = [
        f"# {week_label}事件汇总",
        "",
        f"> 生成时间: {now.strftime('%Y-%m-%d %H:%M UTC')}",
        "",
        f"← [[{prev_label}]] | [[{parent_month_label}]] | [[{next_label}]] →",
        "",
    ]
    if not events:
        lines.append("本周暂无事件记录。")
        return "\n".join(lines)
    # Load source URLs for all events
    event_ids = [ev["event_id"] for ev in events]
    sources_map = _load_sources_for_events(db_path, event_ids)
    by_category: dict[str, list[dict]] = {}
    for ev in events:
        cat = str(ev.get("main_category") or "未分类")
        by_category.setdefault(cat, []).append(ev)
    lines.append(f"共 {len(events)} 个事件，涵盖 {len(by_category)} 个栏目。")
    lines.append("")
    for cat in sorted(by_category):
        cat_events = sorted(
            by_category[cat],
            key=lambda e: _IMPORTANCE_SORT.get(str(e.get("importance_judgement") or "low"), 3),
        )
        lines.append(f"## {cat}")
        lines.append("")
        for ev in cat_events:
            _render_event_entry(lines, ev, sources_map, year, week)
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Event rendering
# ---------------------------------------------------------------------------


def _normalize_day_key(value: str, *, now: datetime) -> str:
    raw = str(value or "").strip()
    if raw:
        try:
            return date.fromisoformat(raw[:10]).isoformat()
        except ValueError:
            return raw[:10]
    return now.date().isoformat()


def _resolve_week_key(*, date_key: str, year: int | None, week: int | None, now: datetime) -> tuple[int, int]:
    raw = str(date_key or "").strip()
    if raw:
        if "-W" in raw:
            parsed_year, parsed_week = _parse_week_label(raw)
            if parsed_year and parsed_week:
                return parsed_year, parsed_week
        try:
            iso = date.fromisoformat(raw[:10]).isocalendar()
            return int(iso.year), int(iso.week)
        except ValueError:
            pass
    current_iso = now.isocalendar()
    return int(year or current_iso.year), int(week or current_iso.week)


def _resolve_month_key(*, date_key: str, year: int | None, month: int | None, now: datetime) -> tuple[int, int]:
    raw = str(date_key or "").strip()
    if raw:
        try:
            parsed = date.fromisoformat(raw[:10])
            return parsed.year, parsed.month
        except ValueError:
            if len(raw) >= 7 and raw[4:5] == "-":
                try:
                    return int(raw[:4]), int(raw[5:7])
                except ValueError:
                    pass
    return int(year or now.year), int(month or now.month)


def _distribution(events: list[dict[str, Any]], field: str, *, default: str) -> dict[str, int]:
    result: dict[str, int] = {}
    for ev in events:
        value = str(ev.get(field) or default)
        result[value] = result.get(value, 0) + 1
    return result


def _rank_period_events(events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return sorted(
        events,
        key=lambda ev: (
            _IMPORTANCE_SORT.get(str(ev.get("importance_judgement") or "low"), 3),
            str(ev.get("last_seen_at") or ev.get("first_seen_at") or ""),
        ),
    )


def _project_period_event(ev: dict[str, Any]) -> dict[str, Any]:
    return {
        "event_id": str(ev.get("event_id") or ""),
        "title": str(ev.get("title_cn") or ev.get("title_original") or ""),
        "summary": str(ev.get("summary_cn") or ""),
        "main_category": str(ev.get("main_category") or "未分类"),
        "importance_judgement": str(ev.get("importance_judgement") or "low"),
        "continuity_state": str(ev.get("continuity_state") or ""),
        "first_seen_at": str(ev.get("first_seen_at") or ""),
        "last_seen_at": str(ev.get("last_seen_at") or ""),
        "source_count": int(ev.get("source_count") or 0),
        "topic_tags": list(ev.get("topic_tags") or []),
    }


def _truncate_markdown_summary(markdown: str, *, char_limit: int = 4000) -> str:
    return str(markdown or "").strip()[: max(int(char_limit), 1)]


def _render_event_entry(
    lines: list[str],
    ev: dict,
    sources_map: dict[str, list[dict]],
    year: int,
    week: int,
) -> None:
    """Render a single event entry with full details."""
    title = str(ev.get("title_cn") or ev.get("title_original") or ev.get("event_id"))
    importance = str(ev.get("importance_judgement") or "low")
    geo = _GEO_LABELS.get(str(ev.get("primary_geo") or ""), "")
    summary = str(ev.get("summary_cn") or "")
    first_seen = str(ev.get("first_seen_at") or "")[:16].replace("T", " ")
    last_seen = str(ev.get("last_seen_at") or "")[:16].replace("T", " ")
    continuity = str(ev.get("continuity_state") or "")
    emoji = _IMPORTANCE_EMOJI.get(importance, "")
    # Title line
    lines.append(f"### {emoji} {title}")
    lines.append("")
    # Metadata line
    meta_parts = [f"**重要性**: {importance}"]
    if geo:
        meta_parts.append(f"**地理**: {geo}")
    if first_seen:
        time_range = first_seen
        if last_seen and last_seen != first_seen:
            time_range += f" ~ {last_seen}"
        meta_parts.append(f"**时间**: {time_range}")
    lines.append(" | ".join(meta_parts))
    lines.append("")
    # Summary
    if summary:
        lines.append(f"> {summary[:300]}")
        lines.append("")
    # Cross-week links
    if continuity == "continuing":
        cross_weeks = _find_cross_week_labels(ev, year, week)
        if cross_weeks:
            cross_links = ", ".join(
                f"[[{y}年第{w}周事件汇总]]"
                for label in cross_weeks
                for y, w in [_parse_week_label(label)]
                if y > 0
            )
            if cross_links:
                lines.append(f"📎 跨周关联: {cross_links}")
                lines.append("")
    # Source URLs
    event_id = str(ev.get("event_id") or "")
    event_sources = sources_map.get(event_id, [])
    if event_sources:
        lines.append("**来源:**")
        seen_urls: set[str] = set()
        for src in event_sources[:10]:
            url = str(src.get("url") or "")
            if not url or url in seen_urls:
                continue
            seen_urls.add(url)
            publisher = str(src.get("publisher") or "未知来源")
            src_title = str(src.get("title_original") or "")[:60]
            if src_title:
                lines.append(f"- [{publisher}: {src_title}]({url})")
            else:
                lines.append(f"- [{publisher}]({url})")
        lines.append("")
    # Topic tag wikilinks (W4 bidirectional links)
    tags = ev.get("topic_tags") or []
    if tags:
        tag_links = " ".join(f"[[标签:{t}]]" for t in tags)
        lines.append(f"🏷️ {tag_links}")
        lines.append("")
    lines.append("---")
    lines.append("")
# ---------------------------------------------------------------------------


def _load_events_for_week(
    db_path: str, *, year: int, week: int, read_only: bool = False
) -> list[dict[str, Any]]:
    bucket = f"{year}-W{week:02d}"
    with connect_world_intelligence_db(db_path, read_only=read_only) as conn:
        rows = conn.execute(
            """
            SELECT event_id, title_cn, title_original, summary_cn,
                   main_category, importance_judgement, continuity_state,
                   first_seen_at, last_seen_at, source_count,
                   COALESCE(primary_geo, '') as primary_geo,
                   window_bucket_week, topic_tags_json
            FROM world_intel_events
            WHERE window_bucket_week = ?
            ORDER BY first_seen_at ASC
            """,
            (bucket,),
        ).fetchall()
    return [
        {
            "event_id": r[0],
            "title_cn": r[1],
            "title_original": r[2],
            "summary_cn": r[3],
            "main_category": r[4],
            "importance_judgement": r[5],
            "continuity_state": r[6],
            "first_seen_at": r[7],
            "last_seen_at": r[8],
            "source_count": r[9],
            "primary_geo": r[10],
            "window_bucket_week": r[11],
            "topic_tags": _parse_tags(r[12]),
        }
        for r in rows
    ]


def _load_events_for_day(db_path: str, *, day: str, read_only: bool = False) -> list[dict[str, Any]]:
    with connect_world_intelligence_db(db_path, read_only=read_only) as conn:
        rows = conn.execute(
            """
            SELECT event_id, title_cn, title_original, summary_cn,
                   main_category, importance_judgement, continuity_state,
                   first_seen_at, last_seen_at, source_count,
                   COALESCE(primary_geo, '') as primary_geo,
                   window_bucket_week, topic_tags_json
            FROM world_intel_events
            WHERE window_bucket_day = ?
            ORDER BY first_seen_at ASC
            """,
            (day,),
        ).fetchall()
    return [
        {
            "event_id": r[0],
            "title_cn": r[1],
            "title_original": r[2],
            "summary_cn": r[3],
            "main_category": r[4],
            "importance_judgement": r[5],
            "continuity_state": r[6],
            "first_seen_at": r[7],
            "last_seen_at": r[8],
            "source_count": r[9],
            "primary_geo": r[10],
            "window_bucket_week": r[11],
            "topic_tags": _parse_tags(r[12]),
        }
        for r in rows
    ]


def _load_events_for_month(
    db_path: str, *, year: int, month: int, read_only: bool = False
) -> list[dict[str, Any]]:
    bucket = f"{year}-{month:02d}"
    with connect_world_intelligence_db(db_path, read_only=read_only) as conn:
        rows = conn.execute(
            """
            SELECT event_id, title_cn, title_original, summary_cn,
                   main_category, importance_judgement, continuity_state,
                   first_seen_at, last_seen_at, source_count,
                   COALESCE(primary_geo, '') as primary_geo,
                   window_bucket_week, topic_tags_json
            FROM world_intel_events
            WHERE window_bucket_month = ?
            ORDER BY first_seen_at ASC
            """,
            (bucket,),
        ).fetchall()
    return [
        {
            "event_id": r[0],
            "title_cn": r[1],
            "title_original": r[2],
            "summary_cn": r[3],
            "main_category": r[4],
            "importance_judgement": r[5],
            "continuity_state": r[6],
            "first_seen_at": r[7],
            "last_seen_at": r[8],
            "source_count": r[9],
            "primary_geo": r[10],
            "window_bucket_week": r[11],
            "topic_tags": _parse_tags(r[12]),
        }
        for r in rows
    ]


def _load_sources_for_events(
    db_path: str, event_ids: list[str], *, read_only: bool = False
) -> dict[str, list[dict]]:
    """Load source URLs from event_updates for a batch of events.

    Returns {event_id: [{url, publisher, title_original, source_type}, ...]}.
    """
    if not event_ids:
        return {}
    result: dict[str, list[dict]] = {}
    with connect_world_intelligence_db(db_path, read_only=read_only) as conn:
        placeholders = ",".join("?" for _ in event_ids)
        rows = conn.execute(
            f"""
            SELECT event_id, sources_json
            FROM world_intel_event_updates
            WHERE event_id IN ({placeholders})
            ORDER BY created_at ASC
            """,
            event_ids,
        ).fetchall()
    for event_id, sources_json_str in rows:
        try:
            sources = json.loads(sources_json_str or "[]")
        except (json.JSONDecodeError, TypeError):
            continue
        if not isinstance(sources, list):
            continue
        existing = result.setdefault(event_id, [])
        for src in sources:
            if isinstance(src, dict) and src.get("url"):
                existing.append(src)
    return result


def _load_distinct_years(db_path: str) -> list[int]:
    with connect_world_intelligence_db(db_path) as conn:
        rows = conn.execute(
            """
            SELECT DISTINCT CAST(SUBSTR(window_bucket_month, 1, 4) AS INTEGER) as y
            FROM world_intel_events
            WHERE window_bucket_month IS NOT NULL AND window_bucket_month != ''
            ORDER BY y
            """
        ).fetchall()
    return [r[0] for r in rows if r[0]]


def _load_months_for_year(db_path: str, year: int) -> list[int]:
    prefix = f"{year}-"
    with connect_world_intelligence_db(db_path) as conn:
        rows = conn.execute(
            """
            SELECT DISTINCT CAST(SUBSTR(window_bucket_month, 6, 2) AS INTEGER) as m
            FROM world_intel_events
            WHERE window_bucket_month LIKE ?
            ORDER BY m
            """,
            (prefix + "%",),
        ).fetchall()
    return [r[0] for r in rows if r[0]]


def _count_all_events(db_path: str) -> int:
    with connect_world_intelligence_db(db_path) as conn:
        return conn.execute("SELECT COUNT(*) FROM world_intel_events").fetchone()[0]


def _count_events_for_year(db_path: str, year: int) -> int:
    prefix = f"{year}-"
    with connect_world_intelligence_db(db_path) as conn:
        return conn.execute(
            "SELECT COUNT(*) FROM world_intel_events WHERE window_bucket_month LIKE ?",
            (prefix + "%",),
        ).fetchone()[0]


def _count_events_for_month(db_path: str, year: int, month: int) -> int:
    bucket = f"{year}-{month:02d}"
    with connect_world_intelligence_db(db_path) as conn:
        return conn.execute(
            "SELECT COUNT(*) FROM world_intel_events WHERE window_bucket_month = ?",
            (bucket,),
        ).fetchone()[0]


def _load_importance_distribution(
    db_path: str, *, year: int
) -> dict[str, int]:
    prefix = f"{year}-"
    with connect_world_intelligence_db(db_path) as conn:
        rows = conn.execute(
            """
            SELECT importance_judgement, COUNT(*) c
            FROM world_intel_events
            WHERE window_bucket_month LIKE ?
            GROUP BY importance_judgement
            """,
            (prefix + "%",),
        ).fetchall()
    return {r[0]: r[1] for r in rows if r[0]}


def _load_top_events(
    db_path: str, *, year: int, limit: int = 10
) -> list[dict[str, Any]]:
    prefix = f"{year}-"
    with connect_world_intelligence_db(db_path) as conn:
        rows = conn.execute(
            """
            SELECT event_id, title_cn, title_original, importance_judgement
            FROM world_intel_events
            WHERE window_bucket_month LIKE ?
              AND importance_judgement IN ('critical', 'high')
            ORDER BY
              CASE importance_judgement
                WHEN 'critical' THEN 0
                WHEN 'high' THEN 1
                ELSE 2
              END,
              first_seen_at DESC
            LIMIT ?
            """,
            (prefix + "%", limit),
        ).fetchall()
    return [
        {
            "event_id": r[0],
            "title_cn": r[1],
            "title_original": r[2],
            "importance_judgement": r[3],
        }
        for r in rows
    ]


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _find_cross_week_labels(event: dict, current_year: int, current_week: int) -> list[str]:
    """Find other week labels for events that span multiple weeks."""
    first_seen = str(event.get("first_seen_at") or "")
    last_seen = str(event.get("last_seen_at") or "")
    if not first_seen or not last_seen:
        return []
    try:
        first_dt = datetime.fromisoformat(first_seen.replace("Z", "+00:00"))
        last_dt = datetime.fromisoformat(last_seen.replace("Z", "+00:00"))
    except (ValueError, TypeError):
        return []
    labels = []
    dt = first_dt
    while dt <= last_dt:
        iso_year, iso_week, _ = dt.isocalendar()
        if (iso_year, iso_week) != (current_year, current_week):
            label = f"{iso_year}-W{iso_week:02d}"
            if label not in labels:
                labels.append(label)
        dt += timedelta(days=7)
    return labels


def _parse_week_label(label: str) -> tuple[int, int]:
    """Parse '2026-W16' into (2026, 16). Returns (0, 0) on failure."""
    try:
        parts = label.split("-W")
        return int(parts[0]), int(parts[1])
    except (IndexError, ValueError):
        return 0, 0


def _adjacent_week(year: int, week: int, delta: int) -> tuple[int, int]:
    """Get the adjacent ISO week (delta = -1 for prev, +1 for next)."""
    try:
        thu = datetime.fromisocalendar(year, week, 4)
        adj = thu + timedelta(weeks=delta)
        iso_year, iso_week, _ = adj.isocalendar()
        return iso_year, iso_week
    except ValueError:
        return year, max(1, week + delta)


def _iso_weeks_in_month(year: int, month: int) -> list[tuple[int, int]]:
    """Return sorted list of (iso_year, iso_week) tuples that overlap with the given month."""
    weeks: set[tuple[int, int]] = set()
    dt = datetime(year, month, 1)
    while dt.month == month:
        iso_year, w, _ = dt.isocalendar()
        weeks.add((iso_year, w))
        dt += timedelta(days=1)
    return sorted(weeks)


def _parse_tags(raw: str | None) -> list[str]:
    """Parse topic_tags_json into a list of strings."""
    if not raw:
        return []
    try:
        tags = json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return []
    if isinstance(tags, list):
        return [str(t) for t in tags if t]
    return []


def _load_all_tag_counts(db_path: str) -> dict[str, int]:
    """Load all topic tags and their event counts."""
    with connect_world_intelligence_db(db_path) as conn:
        rows = conn.execute(
            """
            SELECT topic_tags_json
            FROM world_intel_events
            WHERE topic_tags_json IS NOT NULL AND topic_tags_json != '[]' AND topic_tags_json != ''
            """
        ).fetchall()
    counts: dict[str, int] = {}
    for (raw,) in rows:
        for tag in _parse_tags(raw):
            counts[tag] = counts.get(tag, 0) + 1
    return counts


def _load_events_by_tag(db_path: str, tag: str) -> list[dict[str, Any]]:
    """Load all events containing a specific topic tag."""
    with connect_world_intelligence_db(db_path) as conn:
        rows = conn.execute(
            """
            SELECT event_id, title_cn, title_original, summary_cn,
                   main_category, importance_judgement, primary_geo,
                   first_seen_at, window_bucket_month, topic_tags_json
            FROM world_intel_events
            WHERE topic_tags_json LIKE ?
            ORDER BY first_seen_at DESC
            """,
            (f"%{tag}%",),
        ).fetchall()
    result = []
    for r in rows:
        tags = _parse_tags(r[9])
        if tag in tags:
            result.append({
                "event_id": r[0],
                "title_cn": r[1],
                "title_original": r[2],
                "summary_cn": r[3],
                "main_category": r[4],
                "importance_judgement": r[5],
                "primary_geo": r[6],
                "first_seen_at": r[7],
                "window_bucket_month": r[8],
                "topic_tags": tags,
            })
    return result
