"""Normalize collection reports into structured topic research records."""

from __future__ import annotations

from collections import Counter, defaultdict
import re
from urllib.parse import urlsplit, urlunsplit

from services.app.topic_research.schemas import ResearchFinding, relevance_label


ENGLISH_PLATFORM_FIELDS = (
    "reddit",
    "x",
    "web",
    "youtube",
    "tiktok",
    "instagram",
    "hackernews",
    "bluesky",
    "truthsocial",
    "polymarket",
)
CHINESE_PLATFORM_FIELDS = (
    "weibo",
    "xiaohongshu",
    "bilibili",
    "zhihu",
    "douyin",
    "wechat",
    "web",
    "baidu",
    "toutiao",
)

REPORT_FINDING_LIMIT = 10

REPORT_COPY = {
    "en": {
        "title_prefix": "Topic Research Report",
        "locale_label": "locale",
        "run_type_label": "run_type",
        "window_days_label": "window_days",
        "depth_label": "depth",
        "finding_count_label": "finding_count",
        "error_count_label": "error_count",
        "executive_heading": "Executive Summary",
        "landscape_heading": "Source Landscape",
        "actions_heading": "Operator Next Steps",
        "appendix_heading": "Source Appendix",
        "no_findings": "No usable findings were produced in this run.",
        "fallback_angle": "Top Signals",
        "score_label": "score",
        "source_label": "source",
        "platform_label": "platform",
        "published_at_label": "published_at",
        "url_label": "url",
        "english_focus_heading": "English Internet Signals",
        "chinese_focus_heading": "Chinese Internet Signals",
        "cross_locale_heading": "Cross-Locale Readout",
        "locale_names": {"en": "English internet", "cn": "Chinese internet", "dual": "dual"},
        "theme_labels": {
            "build": "Tooling and Product Builds",
            "workflow": "Workflow and Adoption Patterns",
            "risk": "Risk and Skepticism",
            "market": "Market and Competitive Framing",
            "learning": "Tutorials and Onboarding Content",
            "business": "Business and Office Scenarios",
            "other": "Miscellaneous Signals",
        },
    },
    "cn": {
        "title_prefix": "主题研究报告",
        "locale_label": "语言范围",
        "run_type_label": "运行类型",
        "window_days_label": "观察窗口",
        "depth_label": "深度模式",
        "finding_count_label": "信号数量",
        "error_count_label": "错误数量",
        "executive_heading": "执行摘要",
        "landscape_heading": "来源格局",
        "actions_heading": "下一步建议",
        "appendix_heading": "证据附录",
        "no_findings": "本次运行没有产出可用信号。",
        "fallback_angle": "重点信号",
        "score_label": "分数",
        "source_label": "来源",
        "platform_label": "平台",
        "published_at_label": "发布时间",
        "url_label": "链接",
        "english_focus_heading": "英文互联网信号",
        "chinese_focus_heading": "中文互联网信号",
        "cross_locale_heading": "中英文互联网对照",
        "locale_names": {"en": "英文互联网", "cn": "中文互联网", "dual": "双语"},
        "theme_labels": {
            "build": "工具与产品信号",
            "workflow": "使用方式与采用信号",
            "risk": "风险与反对意见",
            "market": "市场与竞争信号",
            "learning": "教程与上手路径",
            "business": "企业与办公场景",
            "other": "其他值得关注的信号",
        },
    },
    "dual": {
        "title_prefix": "主题研究报告",
        "locale_label": "语言范围",
        "run_type_label": "运行类型",
        "window_days_label": "观察窗口",
        "depth_label": "深度模式",
        "finding_count_label": "信号数量",
        "error_count_label": "错误数量",
        "executive_heading": "执行摘要",
        "landscape_heading": "来源格局",
        "actions_heading": "下一步建议",
        "appendix_heading": "证据附录",
        "no_findings": "本次运行没有产出可用信号。",
        "fallback_angle": "重点信号",
        "score_label": "分数",
        "source_label": "来源",
        "platform_label": "平台",
        "published_at_label": "发布时间",
        "url_label": "链接",
        "english_focus_heading": "英文互联网信号",
        "chinese_focus_heading": "中文互联网信号",
        "cross_locale_heading": "中英文互联网对照",
        "locale_names": {"en": "英文互联网", "cn": "中文互联网", "dual": "双语"},
        "theme_labels": {
            "build": "工具与产品信号",
            "workflow": "使用方式与采用信号",
            "risk": "风险与反对意见",
            "market": "市场与竞争信号",
            "learning": "教程与上手路径",
            "business": "企业与办公场景",
            "other": "其他值得关注的信号",
        },
    },
}

THEME_RULES = {
    "en": (
        ("build", ("show hn", "open source", "framework", "orchestrate", "stack", "context", "repo", "pipeline", "deploy", "verify", "worktree", "tooling", "open code")),
        ("workflow", ("workflow", "productivity", "psychosis", "using", "users", "crew", "burning money", "keep", "deploy from your iphone")),
        ("risk", ("risk", "vulnerab", "security", "failed", "uncomfortable", "skeptic", "burning money", "truth")),
        ("market", ("market", "best coding ai model", "coding arena", "company", "model end of april", "prediction")),
    ),
    "cn": (
        ("learning", ("入门", "指南", "零基础", "教程", "实战")),
        ("build", ("助手", "工具", "平台", "应用", "开发", "全栈", "qoder")),
        ("business", ("企业", "公文", "办公")),
        ("workflow", ("体验", "vibe", "编程", "上手")),
        ("risk", ("风险", "失败", "安全", "质疑", "成本")),
        ("market", ("趋势", "赛道", "融资", "市场", "竞争")),
    ),
}

PLATFORM_DISPLAY_NAMES = {
    "en": {
        "web": "Web",
        "baidu": "Chinese Web",
    },
    "cn": {
        "web": "中文网页",
        "baidu": "中文网页",
    },
    "dual": {
        "web": "中文网页",
        "baidu": "中文网页",
    },
}


def normalize_engine_reports(*, run_id: str, topic: str, engine_reports: list[dict]) -> dict:
    findings: list[dict] = []
    errors: list[dict] = []
    locale_counter: Counter[str] = Counter()

    for engine_report in engine_reports:
        locale = str(engine_report.get("locale", "") or "").strip()
        status = str(engine_report.get("status", "") or "ok")
        report = dict(engine_report.get("report") or {})
        if status != "ok":
            errors.append(
                {
                    "engine_name": str(engine_report.get("engine_name", "") or ""),
                    "locale": locale,
                    "status": status,
                    "error": str(engine_report.get("error", "") or ""),
                }
            )
            continue
        locale_counter[locale] += 1
        for rank_index, item in enumerate(_iter_report_items(report), start=1):
            finding = ResearchFinding(
                finding_id=f"{run_id}:{len(findings) + 1}",
                run_id=run_id,
                topic=topic,
                locale=locale or str(item.get("locale", "") or ""),
                platform=str(item.get("platform", "") or ""),
                title=_extract_title(item),
                summary=_extract_summary(item),
                url=_extract_url(item),
                score=int(item.get("score", 0) or 0),
                source=_extract_source(item),
                author=_extract_author(item),
                published_at=str(item.get("date", "") or "").strip(),
                relevance=relevance_label(int(item.get("score", 0) or 0)),
                rank_index=rank_index,
                evidence=_extract_evidence(item),
                raw_item=dict(item),
            ).to_dict()
            findings.append(finding)

    findings = sorted(
        findings,
        key=lambda item: (
            -(int(item.get("score", 0) or 0)),
            str(item.get("platform", "") or ""),
            str(item.get("title", "") or ""),
            str(item.get("url", "") or ""),
        ),
    )
    findings = _dedupe_findings(findings)

    platform_counter: Counter[str] = Counter()
    scores_by_platform: defaultdict[str, list[int]] = defaultdict(list)
    for index, item in enumerate(findings, start=1):
        item["finding_id"] = f"{run_id}:{index}"
        item["rank_index"] = index
        platform_counter[str(item.get("platform", "") or "")] += 1
        scores_by_platform[str(item.get("platform", "") or "")].append(int(item.get("score", 0) or 0))
    return {
        "findings": findings,
        "summary": build_summary(
            topic=topic,
            findings=findings,
            errors=errors,
            locale_counter=locale_counter,
            platform_counter=platform_counter,
            scores_by_platform=scores_by_platform,
        ),
    }


def build_summary(
    *,
    topic: str,
    findings: list[dict],
    errors: list[dict],
    locale_counter: Counter[str],
    platform_counter: Counter[str],
    scores_by_platform: dict[str, list[int]],
) -> dict:
    top_findings = [
        {
            "title": str(item.get("title", "") or ""),
            "platform": str(item.get("platform", "") or ""),
            "score": int(item.get("score", 0) or 0),
            "url": str(item.get("url", "") or ""),
        }
        for item in findings[:5]
    ]
    platform_summary = [
        {
            "platform": platform,
            "count": int(platform_counter.get(platform, 0) or 0),
            "max_score": max(scores_by_platform.get(platform, [0]) or [0]),
        }
        for platform in sorted(platform_counter)
    ]
    return {
        "topic": topic,
        "finding_count": len(findings),
        "error_count": len(errors),
        "locales": sorted(locale_counter),
        "top_findings": top_findings,
        "platform_summary": platform_summary,
        "errors": errors,
    }


def build_report_json(*, topic: str, locale: str, run_type: str, window_days: int, depth: str, delivery_mode: str, engine_reports: list[dict], findings: list[dict], summary: dict) -> dict:
    report_locale = _resolve_report_locale(locale=locale, findings=findings, summary=summary)
    sections = _build_report_sections(
        topic=topic,
        locale=locale,
        run_type=run_type,
        window_days=window_days,
        summary=summary,
        findings=findings,
        report_locale=report_locale,
    )
    return {
        "topic": topic,
        "locale": locale,
        "run_type": run_type,
        "window_days": int(window_days or 30),
        "depth": depth,
        "delivery_mode": delivery_mode,
        "summary": dict(summary or {}),
        "engine_reports": list(engine_reports or []),
        "findings": list(findings or []),
        "report_locale": report_locale,
        "sections": sections,
    }


def render_report_markdown(*, topic: str, locale: str, run_type: str, window_days: int, depth: str, summary: dict, findings: list[dict]) -> str:
    report_locale = _resolve_report_locale(locale=locale, findings=findings, summary=summary)
    copy = REPORT_COPY[report_locale]
    sections = _build_report_sections(
        topic=topic,
        locale=locale,
        run_type=run_type,
        window_days=window_days,
        summary=summary,
        findings=findings,
        report_locale=report_locale,
    )
    lines = [
        f"# {copy['title_prefix']}: {topic}",
        "",
        f"- {copy['locale_label']}: {locale}",
        f"- {copy['run_type_label']}: {run_type}",
        f"- {copy['window_days_label']}: {int(window_days or 30)}",
        f"- {copy['depth_label']}: {depth}",
        f"- {copy['finding_count_label']}: {int(dict(summary or {}).get('finding_count', 0) or 0)}",
        f"- {copy['error_count_label']}: {int(dict(summary or {}).get('error_count', 0) or 0)}",
        "",
    ]
    _append_bullet_section(lines, copy["executive_heading"], sections["executive_summary"])
    _append_bullet_section(lines, copy["landscape_heading"], sections["landscape"])
    for angle in sections["angles"]:
        _append_bullet_section(lines, angle["title"], angle["bullets"])
    if sections["cross_locale"]:
        _append_bullet_section(lines, copy["cross_locale_heading"], sections["cross_locale"])
    _append_bullet_section(lines, copy["actions_heading"], sections["actions"])
    _append_bullet_section(lines, copy["appendix_heading"], sections["citations"])
    return "\n".join(lines).strip() + "\n"


def _build_report_sections(*, topic: str, locale: str, run_type: str, window_days: int, summary: dict, findings: list[dict], report_locale: str) -> dict:
    annotated_findings = _annotate_findings(findings[:REPORT_FINDING_LIMIT])
    return {
        "executive_summary": _build_executive_summary(
            topic=topic,
            locale=locale,
            run_type=run_type,
            window_days=window_days,
            summary=summary,
            findings=annotated_findings,
            report_locale=report_locale,
        ),
        "landscape": _build_source_landscape(
            summary=summary,
            findings=annotated_findings,
            run_type=run_type,
            report_locale=report_locale,
        ),
        "angles": _build_angle_sections(
            findings=annotated_findings,
            report_locale=report_locale,
        ),
        "cross_locale": _build_cross_locale_readout(
            findings=annotated_findings,
            report_locale=report_locale,
        ),
        "actions": _build_operator_actions(
            summary=summary,
            findings=annotated_findings,
            report_locale=report_locale,
        ),
        "citations": _build_citation_entries(findings=annotated_findings, report_locale=report_locale),
    }


def _build_executive_summary(*, topic: str, locale: str, run_type: str, window_days: int, summary: dict, findings: list[dict], report_locale: str) -> list[str]:
    copy = REPORT_COPY[report_locale]
    if not findings:
        errors = list(dict(summary or {}).get("errors", []) or [])
        if errors:
            return [f"{copy['no_findings']} {errors[0].get('error', '')}".strip()]
        return [copy["no_findings"]]

    top_platforms = _top_platforms(dict(summary or {}).get("platform_summary", []), limit=3, report_locale=report_locale)
    if not top_platforms:
        top_platforms = [f"{name} ({count})" for name, count in _platform_counter_from_findings(findings, report_locale=report_locale).most_common(3)]
    top_sources = _top_sources(findings, limit=3)
    top_titles = "; ".join(str(item.get("title", "") or "") for item in findings[:3])
    top_refs = _refs(findings[:3])
    dominant_theme_key = _dominant_theme_key(findings, report_locale)
    dominant_theme = copy["theme_labels"].get(dominant_theme_key, copy["theme_labels"]["other"])

    if report_locale == "en":
        bullets = [
            f"Over the last {int(window_days or 30)} days, {topic} produced {len(findings)} ranked signals concentrated in {', '.join(top_platforms)}. {top_refs}".strip(),
            f"The highest-confidence evidence points to {top_titles}. This run is primarily about {dominant_theme}. {top_refs}".strip(),
            f"The strongest publishing surfaces are {', '.join(top_sources)}. Treat this as a research brief with durable citations, not a rolling news digest. {_refs(findings[:2])}".strip(),
        ]
        if run_type == "monthly_topic_landscape":
            bullets.append(f"Monthly watchlist aggregation favors synthesis over alerts: it is designed to answer what changed in the theme, not what just happened today. {_refs(findings[:2])}".strip())
        return bullets

    bullets = [
        f"过去 {int(window_days or 30)} 天，主题“{topic}”共沉淀 {len(findings)} 条可排序信号，主要集中在 {', '.join(top_platforms)}。{top_refs}".strip(),
        f"最高优先级证据围绕 {top_titles} 展开，说明这次研究的核心更偏向“{dominant_theme}”，而不是零散事件播报。{top_refs}".strip(),
        f"当前最活跃的来源面是 {', '.join(top_sources)}。这份输出应被视为专题研究简报，而不是 InfoStream 式即时简讯。{_refs(findings[:2])}".strip(),
    ]
    if run_type == "monthly_topic_landscape":
        bullets.append(f"月度模式优先回答“这个主题过去 30 天意味着什么”，而不是“今天刚发生了什么”。{_refs(findings[:2])}".strip())
    return bullets


def _build_source_landscape(*, summary: dict, findings: list[dict], run_type: str, report_locale: str) -> list[str]:
    platform_summary = list(dict(summary or {}).get("platform_summary", []) or [])
    top_platforms = _top_platforms(platform_summary, limit=5, report_locale=report_locale)
    if not top_platforms:
        top_platforms = [f"{name} ({count})" for name, count in _platform_counter_from_findings(findings, report_locale=report_locale).most_common(5)]
    top_sources = _top_sources(findings, limit=5)
    bullets: list[str] = []
    if report_locale == "en":
        if top_platforms:
            bullets.append(f"Platform mix: {', '.join(top_platforms)}.")
        if top_sources:
            bullets.append(f"Most repeated publishers / communities: {', '.join(top_sources)}.")
        if run_type == "monthly_topic_landscape":
            child_runs = list(dict(summary or {}).get("child_runs", []) or [])
            if child_runs:
                bullets.append(
                    "Watchlist coverage: "
                    + ", ".join(
                        f"{item.get('topic', '')} ({item.get('locale', '')}, {int(item.get('finding_count', 0) or 0)} findings)"
                        for item in child_runs
                    )
                    + "."
                )
        return bullets

    if top_platforms:
        bullets.append(f"平台分布：{', '.join(top_platforms)}。")
    if top_sources:
        bullets.append(f"重复出现最多的来源/社区：{', '.join(top_sources)}。")
    if run_type == "monthly_topic_landscape":
        child_runs = list(dict(summary or {}).get("child_runs", []) or [])
        if child_runs:
            bullets.append(
                "watchlist 覆盖："
                + "，".join(
                    f"{item.get('topic', '')}（{item.get('locale', '')}，{int(item.get('finding_count', 0) or 0)} 条）"
                    for item in child_runs
                )
                + "。"
            )
    return bullets


def _build_angle_sections(*, findings: list[dict], report_locale: str) -> list[dict]:
    if not findings:
        return []
    if report_locale == "dual":
        return _build_locale_focus_sections(findings, report_locale)
    return _build_thematic_sections(findings, report_locale)


def _build_thematic_sections(findings: list[dict], report_locale: str) -> list[dict]:
    copy = REPORT_COPY[report_locale]
    bucketed: defaultdict[str, list[dict]] = defaultdict(list)
    for finding in findings:
        bucketed[_theme_key_for_finding(finding, report_locale)].append(finding)

    ordered_bucket_keys = sorted(
        bucketed,
        key=lambda key: (
            -len(bucketed[key]),
            -max(int(item.get("score", 0) or 0) for item in bucketed[key]),
            key,
        ),
    )
    sections: list[dict] = []
    for bucket_key in ordered_bucket_keys[:3]:
        bullets = [_format_finding_brief(item, report_locale) for item in bucketed[bucket_key][:3]]
        sections.append(
            {
                "title": copy["theme_labels"].get(bucket_key, copy["fallback_angle"]),
                "bullets": bullets,
            }
        )
    if sections:
        return sections
    return [{"title": copy["fallback_angle"], "bullets": [_format_finding_brief(item, report_locale) for item in findings[:3]]}]


def _build_locale_focus_sections(findings: list[dict], report_locale: str) -> list[dict]:
    copy = REPORT_COPY[report_locale]
    sections: list[dict] = []
    for locale_code, heading_key in (("en", "english_focus_heading"), ("cn", "chinese_focus_heading")):
        subset = [item for item in findings if str(item.get("locale", "") or "") == locale_code]
        if not subset:
            continue
        dominant_theme = copy["theme_labels"].get(_dominant_theme_key(subset, locale_code), copy["theme_labels"]["other"])
        bullets = [
            (
                f"{copy['locale_names'][locale_code]}当前更偏向“{dominant_theme}”，"
                f"高分证据主要落在 {', '.join(_top_platform_names_from_findings(subset, limit=2))}。{_refs(subset[:2])}"
            ).strip()
        ]
        bullets.extend(_format_finding_brief(item, report_locale) for item in subset[:3])
        sections.append({"title": copy[heading_key], "bullets": bullets})
    return sections


def _build_cross_locale_readout(*, findings: list[dict], report_locale: str) -> list[str]:
    if report_locale != "dual":
        return []
    copy = REPORT_COPY["cn"]
    en_findings = [item for item in findings if str(item.get("locale", "") or "") == "en"]
    cn_findings = [item for item in findings if str(item.get("locale", "") or "") == "cn"]
    if not en_findings or not cn_findings:
        return []

    en_theme = copy["theme_labels"].get(_dominant_theme_key(en_findings, "en"), copy["theme_labels"]["other"])
    cn_theme = copy["theme_labels"].get(_dominant_theme_key(cn_findings, "cn"), copy["theme_labels"]["other"])
    return [
        f"英文互联网更偏向“{en_theme}”，高分信号主要落在 {', '.join(_top_platform_names_from_findings(en_findings, limit=2))}。{_refs(en_findings[:2])}".strip(),
        f"中文互联网更偏向“{cn_theme}”，高分信号主要落在 {', '.join(_top_platform_names_from_findings(cn_findings, limit=2))}。{_refs(cn_findings[:2])}".strip(),
        f"合并判断：当前更适合把英文侧当作产品/基础设施与风险前哨，把中文侧当作教程、上手体验和本地采用反馈面。{_refs([en_findings[0], cn_findings[0]])}".strip(),
    ]


def _build_operator_actions(*, summary: dict, findings: list[dict], report_locale: str) -> list[str]:
    copy = REPORT_COPY[report_locale]
    if not findings:
        return [copy["no_findings"]]

    dominant_platforms = _top_platform_names_from_findings(findings, limit=1, report_locale=report_locale)
    dominant_platform = dominant_platforms[0] if dominant_platforms else "unknown"
    high_confidence = [item for item in findings if int(item.get("score", 0) or 0) >= 70]
    risk_items = [item for item in findings if _theme_key_for_finding(item, "en" if str(item.get("locale", "") or "") == "en" else "cn") == "risk"]
    actions: list[str] = []

    if report_locale == "en":
        if high_confidence:
            actions.append(
                f"Promote the highest-confidence evidence into KB / follow-up tasks first: {', '.join(item.get('title', '') for item in high_confidence[:2])}. {_refs(high_confidence[:2])}".strip()
            )
        else:
            actions.append("No finding crossed the >=70 threshold in this window, so treat the current run as exploratory evidence rather than durable knowledge.")
        actions.append(
            f"Current coverage is platform-heavy around {dominant_platform}; if you need strategy-grade conviction, add at least one more non-{dominant_platform} source on the next run. {_refs(findings[:2])}".strip()
        )
        if risk_items:
            actions.append(f"Do not treat the current topic as settled: there are explicit risk / skepticism signals worth validating separately. {_refs(risk_items[:2])}".strip())
        return actions

    if high_confidence:
        actions.append(
            f"优先把高分证据转成 KB 卡片或后续任务：{', '.join(item.get('title', '') for item in high_confidence[:2])}。{_refs(high_confidence[:2])}".strip()
        )
    else:
        actions.append("本轮暂无 >=70 分的高置信证据，更适合作为探索性材料，而不是直接沉淀为长期知识卡片。")
    actions.append(
        f"当前覆盖明显偏向 {dominant_platform}；如果需要形成策略判断，下次应补更多非 {dominant_platform} 来源。{_refs(findings[:2])}".strip()
    )
    if report_locale == "dual":
        actions.append("月度双语模式建议保留：英文侧负责产品/infra/风险前哨，中文侧负责上手反馈与本地采用观察。")
    elif risk_items:
        actions.append(f"不要把当前主题视为已定论，仍有风险/质疑信号需要单独验证。{_refs(risk_items[:2])}".strip())
    return actions


def _build_citation_entries(*, findings: list[dict], report_locale: str) -> list[str]:
    copy = REPORT_COPY[report_locale]
    entries: list[str] = []
    for item in findings:
        metadata = [
            f"{copy['source_label']}: {item.get('source', '') or item.get('platform', '')}",
            f"{copy['platform_label']}: {_display_platform_name(str(item.get('platform', '') or ''), report_locale)}",
            f"{copy['score_label']}: {int(item.get('score', 0) or 0)}",
            f"{copy['published_at_label']}: {item.get('published_at', '') or 'unknown'}",
        ]
        entry = (
            f"[{item['citation_id']}] {item.get('title', '')}\n"
            f"- {' | '.join(metadata)}\n"
            f"- {copy['url_label']}: {item.get('url', '')}\n"
        )
        entries.append(entry.strip())
    return entries


def _append_bullet_section(lines: list[str], heading: str, bullets: list[str]) -> None:
    if not bullets:
        return
    lines.extend([f"## {heading}", ""])
    for bullet in bullets:
        normalized = str(bullet or "").strip()
        if not normalized:
            continue
        if "\n" in normalized:
            first, *rest = normalized.splitlines()
            lines.append(f"- {first}")
            for extra in rest:
                lines.append(f"  {extra}")
        else:
            lines.append(f"- {normalized}")
    lines.append("")


def _annotate_findings(findings: list[dict]) -> list[dict]:
    annotated: list[dict] = []
    for index, item in enumerate(findings, start=1):
        payload = dict(item)
        payload["citation_id"] = f"F{index}"
        annotated.append(payload)
    return annotated


def _refs(items: list[dict]) -> str:
    seen: list[str] = []
    for item in items:
        citation_id = str(item.get("citation_id", "") or "").strip()
        if citation_id and citation_id not in seen:
            seen.append(citation_id)
    return "".join(f"[{citation_id}]" for citation_id in seen)


def _top_platforms(platform_summary: list[dict], limit: int = 3, report_locale: str = "dual") -> list[str]:
    items = [dict(item or {}) for item in list(platform_summary or [])]
    items = sorted(items, key=lambda item: (-int(item.get("count", 0) or 0), str(item.get("platform", "") or "")))
    return [
        f"{_display_platform_name(str(item.get('platform', '') or ''), report_locale)} ({int(item.get('count', 0) or 0)})"
        for item in items[:limit]
        if item.get("platform")
    ]


def _top_platform_names_from_findings(findings: list[dict], limit: int = 3, report_locale: str = "dual") -> list[str]:
    counter = _platform_counter_from_findings(findings, report_locale=report_locale)
    return [name for name, _count in counter.most_common(limit) if name]


def _platform_counter_from_findings(findings: list[dict], report_locale: str = "dual") -> Counter[str]:
    counter: Counter[str] = Counter()
    for item in findings:
        counter[_display_platform_name(str(item.get("platform", "") or ""), report_locale)] += 1
    return counter


def _top_sources(findings: list[dict], limit: int = 4) -> list[str]:
    counter: Counter[str] = Counter()
    for item in findings:
        name = str(item.get("source", "") or item.get("platform", "") or "").strip()
        if name:
            counter[name] += 1
    return [f"{name} ({count})" for name, count in counter.most_common(limit)]


def _format_finding_brief(item: dict, report_locale: str) -> str:
    title = str(item.get("title", "") or "").strip()
    summary = _condense_text(str(item.get("summary", "") or ""), max_chars=140 if report_locale == "en" else 70)
    source = str(item.get("source", "") or item.get("platform", "") or "").strip()
    platform = _display_platform_name(str(item.get("platform", "") or "").strip(), report_locale)
    score = int(item.get("score", 0) or 0)
    refs = _refs([item])
    if report_locale == "en":
        return f"{title} — {summary or 'No summary provided.'} ({source} / {platform}, score {score}). {refs}".strip()
    return f"{title}：{summary or '无摘要'}（{source} / {platform}，分数 {score}）。{refs}".strip()


def _condense_text(text: str, *, max_chars: int) -> str:
    normalized = re.sub(r"\s+", " ", str(text or "").strip())
    if len(normalized) <= max_chars:
        return normalized
    return normalized[: max_chars - 1].rstrip() + "…"


def _theme_key_for_finding(item: dict, locale_hint: str) -> str:
    text = " ".join(
        [
            str(item.get("title", "") or ""),
            str(item.get("summary", "") or ""),
            str(item.get("source", "") or ""),
        ]
    ).lower()
    rules = THEME_RULES["en" if locale_hint == "en" else "cn"]
    for key, keywords in rules:
        if any(keyword in text for keyword in keywords):
            return key
    return "other"


def _dominant_theme_key(findings: list[dict], locale_hint: str) -> str:
    counts: Counter[str] = Counter()
    for item in findings:
        effective_locale = locale_hint
        if locale_hint == "dual":
            finding_locale = str(item.get("locale", "") or "").strip().lower()
            effective_locale = finding_locale if finding_locale in {"en", "cn"} else "cn"
        counts[_theme_key_for_finding(item, effective_locale)] += 1
    if not counts:
        return "other"
    return counts.most_common(1)[0][0]


def _resolve_report_locale(*, locale: str, findings: list[dict], summary: dict) -> str:
    normalized = str(locale or "").strip().lower() or "dual"
    locales = {
        str(item.get("locale", "") or "").strip().lower()
        for item in list(findings or [])
        if str(item.get("locale", "") or "").strip()
    }
    locales.update(str(item or "").strip().lower() for item in list(dict(summary or {}).get("locales", []) or []) if str(item or "").strip())
    locales.discard("")
    if normalized == "en" and locales <= {"en"}:
        return "en"
    if normalized == "cn" and locales <= {"cn"}:
        return "cn"
    if normalized == "dual" or {"en", "cn"} <= locales:
        return "dual"
    if "cn" in locales:
        return "cn"
    return "en"


def _display_platform_name(platform: str, report_locale: str) -> str:
    normalized = str(platform or "").strip()
    if not normalized:
        return normalized
    locale_key = report_locale if report_locale in {"en", "cn", "dual"} else "dual"
    return PLATFORM_DISPLAY_NAMES.get(locale_key, {}).get(normalized, normalized)


def _dedupe_findings(findings: list[dict]) -> list[dict]:
    deduped: list[dict] = []
    seen: set[tuple[str, ...]] = set()
    for item in findings:
        key = _finding_dedupe_key(item)
        if key in seen:
            continue
        seen.add(key)
        deduped.append(item)
    return deduped


def _finding_dedupe_key(item: dict) -> tuple[str, ...]:
    canonical_url = _canonicalize_url(str(item.get("url", "") or ""))
    if canonical_url:
        return ("url", canonical_url)
    return (
        "fallback",
        str(item.get("locale", "") or "").strip().lower(),
        str(item.get("platform", "") or "").strip().lower(),
        _normalize_dedupe_text(str(item.get("source", "") or "")),
        _normalize_dedupe_text(str(item.get("title", "") or "")),
        str(item.get("published_at", "") or "").strip()[:10],
    )


def _canonicalize_url(value: str) -> str:
    text = str(value or "").strip()
    if not text:
        return ""
    try:
        parts = urlsplit(text)
    except ValueError:
        return text.lower()
    scheme = (parts.scheme or "https").lower()
    netloc = parts.netloc.lower()
    path = parts.path.rstrip("/")
    if not netloc:
        return text.lower()
    return urlunsplit((scheme, netloc, path, "", ""))


def _normalize_dedupe_text(value: str) -> str:
    normalized = re.sub(r"\s+", " ", str(value or "").strip().lower())
    return normalized[:240]


def _iter_report_items(report: dict):
    for platform in ENGLISH_PLATFORM_FIELDS + CHINESE_PLATFORM_FIELDS:
        for item in list(report.get(platform, []) or []):
            normalized = dict(item or {})
            normalized["platform"] = platform
            yield normalized


def _extract_title(item: dict) -> str:
    candidates = (
        item.get("title"),
        item.get("text"),
        item.get("snippet"),
        item.get("desc"),
        item.get("excerpt"),
        item.get("abstract"),
    )
    for candidate in candidates:
        value = str(candidate or "").strip()
        if value:
            return value[:280]
    return "未命名 finding"


def _extract_summary(item: dict) -> str:
    candidates = (
        item.get("why_relevant"),
        item.get("transcript_snippet"),
        item.get("snippet"),
        item.get("excerpt"),
        item.get("desc"),
        item.get("description"),
        item.get("abstract"),
        item.get("text"),
    )
    for candidate in candidates:
        value = str(candidate or "").strip()
        if value:
            return value[:1200]
    return ""


def _extract_url(item: dict) -> str:
    candidates = (
        item.get("url"),
        item.get("hn_url"),
        item.get("source_url"),
    )
    for candidate in candidates:
        value = str(candidate or "").strip()
        if value:
            return value
    return ""


def _extract_source(item: dict) -> str:
    candidates = (
        item.get("source_domain"),
        item.get("source_name"),
        item.get("subreddit"),
        item.get("channel_name"),
        item.get("author_handle"),
        item.get("author_name"),
        item.get("wechat_id"),
        item.get("platform"),
    )
    for candidate in candidates:
        value = str(candidate or "").strip()
        if value:
            return value[:120]
    return ""


def _extract_author(item: dict) -> str:
    candidates = (
        item.get("author_handle"),
        item.get("author_name"),
        item.get("author"),
        item.get("display_name"),
        item.get("source_name"),
    )
    for candidate in candidates:
        value = str(candidate or "").strip()
        if value:
            return value[:120]
    return ""


def _extract_evidence(item: dict) -> dict:
    return {
        "engagement": dict(item.get("engagement") or {}),
        "top_comments": list(item.get("top_comments", []) or []),
        "comment_insights": list(item.get("comment_insights", []) or []),
        "outcome_prices": list(item.get("outcome_prices", []) or []),
        "subs": dict(item.get("subs") or {}),
    }
