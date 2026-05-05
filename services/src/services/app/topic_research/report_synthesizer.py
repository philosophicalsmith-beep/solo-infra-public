"""LLM-backed synthesis for topic research reports."""

from __future__ import annotations

import json
from collections import Counter
import re

from openai import OpenAI
from pydantic import BaseModel, Field, ValidationError

from services.app.llm_runtime_config import resolve_llm_runtime


DEFAULT_TIMEOUT_SECONDS = 250.0
MAX_TIMEOUT_SECONDS = 600.0
PLATFORM_DISPLAY_NAMES = {
    "en": {"web": "Chinese Web", "baidu": "Chinese Web"},
    "cn": {"web": "中文网页", "baidu": "中文网页"},
    "dual": {"web": "中文网页", "baidu": "中文网页"},
}


class SynthesizedTopicResearchReport(BaseModel):
    report_markdown: str = Field(min_length=80)


class TranslatedTopicResearchReport(BaseModel):
    report_markdown: str = Field(min_length=80)


def synthesize_topic_research_report(
    *,
    runtime_config: dict,
    topic: str,
    locale: str,
    run_type: str,
    window_days: int,
    depth: str,
    summary: dict,
    findings: list[dict],
) -> dict:
    llm_config = _require_llm_config(runtime_config)
    report_locale = _resolve_report_locale(locale=locale, findings=findings, summary=summary)
    client = OpenAI(
        api_key=llm_config["api_key"],
        base_url=llm_config["base_url"],
        timeout=llm_config["timeout_seconds"],
    )
    messages = _build_messages(
        topic=topic,
        locale=locale,
        run_type=run_type,
        window_days=window_days,
        depth=depth,
        summary=summary,
        findings=findings,
        report_locale=report_locale,
    )
    response = client.chat.completions.create(
        model=llm_config["model"],
        messages=messages,
        response_format={
            "type": "json_schema",
            "json_schema": {
                "name": "topic_research_report",
                "schema": SynthesizedTopicResearchReport.model_json_schema(),
                "strict": True,
            },
        },
        temperature=llm_config["temperature"],
        max_tokens=llm_config["max_tokens"],
    )
    message = response.choices[0].message if response.choices else None
    content = getattr(message, "content", None) or "{}"
    try:
        payload = SynthesizedTopicResearchReport.model_validate(json.loads(content))
    except (json.JSONDecodeError, ValidationError) as exc:
        raise ValueError(f"topic research LLM 返回了无效结构化结果: {exc}") from exc
    report_markdown = str(payload.report_markdown or "").strip()
    if not report_markdown:
        raise ValueError("topic research LLM 未返回 report_markdown")
    if report_locale == "en":
        report_markdown = _translate_english_report_to_chinese(
            client=client,
            llm_config=llm_config,
            topic=topic,
            report_markdown=report_markdown,
        )
    report_markdown = _sanitize_report_markdown(report_markdown)
    return {
        "report_locale": report_locale,
        "report_markdown": report_markdown + "\n",
        "llm": {
            "model": llm_config["model"],
            "base_url": llm_config["base_url"],
            "temperature": llm_config["temperature"],
            "max_tokens": llm_config["max_tokens"],
            "translated_to_chinese": report_locale == "en",
        },
        "citations": _build_citation_packets(findings, report_locale=report_locale),
    }


def _require_llm_config(runtime_config: dict) -> dict:
    resolved = resolve_llm_runtime("topic_research", runtime_config=runtime_config)
    api_key = str(resolved.get("api_key") or "").strip()
    base_url = str(resolved.get("base_url") or "").strip()
    model = str(resolved.get("model") or "").strip()
    if not api_key or not base_url or not model:
        raise ValueError(
            "Topic Research 报告生成强依赖 topic_research.llm_model（或全局 llm.model）以及对应 API 配置；当前未配置完整，请先重配 LLM API。"
        )
    timeout_seconds = float(resolved.get("timeout_seconds") or DEFAULT_TIMEOUT_SECONDS)
    max_tokens = int(resolved.get("max_tokens") or 4096)
    temperature = float(resolved.get("temperature") or 0.2)
    return {
        "api_key": api_key,
        "base_url": base_url,
        "model": model,
        "timeout_seconds": min(max(timeout_seconds, 5.0), MAX_TIMEOUT_SECONDS),
        "max_tokens": min(max(max_tokens, 512), 16000),
        "temperature": min(max(temperature, 0.0), 1.0),
    }


def _build_messages(
    *,
    topic: str,
    locale: str,
    run_type: str,
    window_days: int,
    depth: str,
    summary: dict,
    findings: list[dict],
    report_locale: str,
) -> list[dict[str, str]]:
    citations = _build_citation_packets(findings, report_locale=report_locale)
    summary_payload = _prepare_summary_payload(
        summary=summary,
        topic=topic,
        locale=locale,
        run_type=run_type,
        window_days=window_days,
        depth=depth,
        findings=findings,
        report_locale=report_locale,
    )
    heading_copy = _heading_copy(report_locale)
    report_contract = _report_contract(report_locale)
    return [
        {
            "role": "system",
            "content": (
                "你是 solo-infra 的资深互联网开源情报分析师（OSINT analyst），不是资讯摘要器。"
                "你的任务是基于给定证据写出一篇真正的专题研究报告，而不是 InfoStream 式摘要清单。"
                "你只能使用输入中出现的事实、标题、摘要、来源、平台、分数和链接。"
                "禁止补充外部知识，禁止脑补趋势，禁止虚构行业背景，禁止省略引用。"
                "所有实质性判断、对比、反证、建议都必须带 [F#] 引用。"
                "如果证据不足，就明确写“不确定”或“证据不足”，不要强行下结论。"
                "避免空泛措辞，例如“值得关注”“发展迅速”“行业普遍认为”这类无信息增量的话。"
                "输入里的 coverage_diagnostics、platform_summary、top_findings、solo_infra_action_catalog 只是内部分析辅助材料。"
                "最终报告禁止直接泄漏这些字段名、辅助标题或占位词。"
                "输出必须是 JSON，并且 report_markdown 必须是完整 markdown，不要加代码块。"
            ),
        },
        {
            "role": "user",
            "content": (
                f"请为主题“{topic}”生成一篇 {report_locale} 研究报告。\n\n"
                "请严格遵循以下研究工作流：\n"
                "1. 先识别一个最重要的核心判断，再判断它由哪些证据支撑。\n"
                "2. 把证据按主题聚类，而不是按时间流水账罗列。\n"
                "3. 在报告里强制输出四联结构：主判断 / 支撑证据 / 反证 / 未覆盖风险。\n"
                "4. 明确写出来源偏差、覆盖缺口和证据之间的张力。\n"
                "5. 把结论压缩成可执行动作，动作必须针对 solo-infra 的现有能力表面，而不是泛泛建议。\n"
                "6. 如果证据之间存在张力或冲突，必须点出来，不能只写单边叙事。\n\n"
                "硬性要求：\n"
                f"1. 标题必须是 `{heading_copy['title_prefix']}: {topic}`。\n"
                f"2. 元数据区必须包含：{heading_copy['meta_labels']}。\n"
                f"3. 必须包含章节：{heading_copy['required_sections']}。\n"
                f"4. 章节写作要求：\n{report_contract}\n"
                "5. `Executive Summary` 或 `执行摘要` 内必须显式包含四个带标签的小节或列表项："
                "`Main Judgment/主判断`、`Supporting Evidence/支撑证据`、`Counter-Evidence/反证`、`Uncovered Risks/未覆盖风险`。\n"
                "6. 保留输入中的原始链接，并在末尾做“证据附录 / Source Appendix”。\n"
                "7. 如果是 dual，整体外壳用中文，但英文侧和中文侧要分开展示并给出对照判断。\n"
                "8. 不允许说“根据常识”“行业普遍认为”这类脱离证据的话。\n"
                "9. 优先使用高分、高重复来源、跨平台出现的证据来支撑主判断。\n"
                "10. 最终报告禁止出现任何内部辅助字段或占位词，尤其不要直接输出："
                "`Coverage Diagnostics`、`Evidence List`、`Platform Summary`、`solo_infra_action_catalog`。\n\n"
                f"运行摘要:\n{json.dumps(summary_payload, ensure_ascii=False, indent=2)}\n\n"
                f"证据清单:\n{json.dumps(citations, ensure_ascii=False, indent=2)}"
            ),
        },
    ]


def _build_citation_packets(findings: list[dict], *, report_locale: str) -> list[dict]:
    packets: list[dict] = []
    for index, item in enumerate(list(findings or []), start=1):
        platform = _display_platform_name(str(item.get("platform", "") or ""), report_locale)
        source = str(item.get("source", "") or "").strip() or platform
        packets.append(
            {
                "citation_id": f"F{index}",
                "topic": str(item.get("topic", "") or ""),
                "locale": str(item.get("locale", "") or ""),
                "platform": platform,
                "source": source,
                "title": str(item.get("title", "") or ""),
                "summary": str(item.get("summary", "") or ""),
                "score": int(item.get("score", 0) or 0),
                "published_at": str(item.get("published_at", "") or ""),
                "url": str(item.get("url", "") or ""),
            }
        )
    return packets


def _translate_english_report_to_chinese(
    *,
    client: OpenAI,
    llm_config: dict,
    topic: str,
    report_markdown: str,
) -> str:
    messages = _build_translation_messages(topic=topic, report_markdown=report_markdown)
    response = client.chat.completions.create(
        model=llm_config["model"],
        messages=messages,
        response_format={
            "type": "json_schema",
            "json_schema": {
                "name": "topic_research_report_translation",
                "schema": TranslatedTopicResearchReport.model_json_schema(),
                "strict": True,
            },
        },
        temperature=0.0,
        max_tokens=llm_config["max_tokens"],
    )
    message = response.choices[0].message if response.choices else None
    content = getattr(message, "content", None) or "{}"
    try:
        payload = TranslatedTopicResearchReport.model_validate(json.loads(content))
    except (json.JSONDecodeError, ValidationError) as exc:
        raise ValueError(f"topic research 中文翻译返回了无效结构化结果: {exc}") from exc
    translated = str(payload.report_markdown or "").strip()
    if not translated:
        raise ValueError("topic research 中文翻译未返回 report_markdown")
    return _sanitize_report_markdown(translated)


def _build_translation_messages(*, topic: str, report_markdown: str) -> list[dict[str, str]]:
    return [
        {
            "role": "system",
            "content": (
                "你是 solo-infra 的研究报告中文翻译助手。"
                "请把输入的英文 markdown 研究报告忠实翻译成简体中文。"
                "必须保留原有 markdown 结构、引用编号、链接、表格结构。"
                "不要删减内容，不要新增分析，不要重写结论。"
                "专有名词、产品名、项目名、平台名在中文不自然时可保留英文。"
                "Source Appendix 中的标题可保留原文，链接必须原样保留。"
                "最终成稿必须是自然中文研究报告，不允许中英混合章节标签或模板占位词残留。"
                "禁止输出任何内部辅助标题或字段名，例如 Coverage Diagnostics、Evidence List、Platform Summary、solo_infra_action_catalog。"
                "输出必须是 JSON，字段只允许 report_markdown。"
            ),
        },
        {
            "role": "user",
            "content": (
                f"请把以下主题研究报告翻译为简体中文，主题是“{topic}”。\n\n"
                "翻译要求：\n"
                "1. 标题翻译为中文，例如 `Topic Research Report` 应译为 `主题研究报告`。\n"
                "2. 四联结构标签必须只保留中文，不允许双语并列或混合输出："
                "`Main Judgment`→`主判断`，`Supporting Evidence`→`支撑证据`，"
                "`Counter-Evidence`→`反证`，`Uncovered Risks`→`未覆盖风险`。\n"
                "3. 章节标题也要译成自然中文研究报告表达，例如 `Source Landscape` 应译为 `来源格局`，"
                "`Research Angles` 应译为 `研究角度`，`Operator Next Steps` 应译为 `下一步建议`。\n"
                "4. 来源格局部分不要写成生硬模板句，要保留研究员判断感，能读出来源集中度意味着什么、会造成什么偏差、还缺什么证据。\n"
                "5. 不要丢失任何 [F#] 引用。\n"
                "6. 不要修改链接、分数、表格列值。\n"
                "7. 不要把翻译变成摘要。\n"
                "8. 最终中文报告里禁止出现这些英文占位词或辅助标题：Coverage Diagnostics、Evidence List、Platform Summary、solo_infra_action_catalog。\n\n"
                f"{report_markdown}"
            ),
        },
    ]


def _build_coverage_diagnostics(findings: list[dict], summary: dict, *, report_locale: str) -> dict:
    platform_counter: Counter[str] = Counter()
    source_counter: Counter[str] = Counter()
    locale_counter: Counter[str] = Counter()
    high_confidence: list[str] = []
    for item in list(findings or []):
        platform = _display_platform_name(str(item.get("platform", "") or "").strip(), report_locale)
        source = str(item.get("source", "") or "").strip() or platform
        locale = str(item.get("locale", "") or "").strip()
        score = int(item.get("score", 0) or 0)
        title = str(item.get("title", "") or "").strip()
        if platform:
            platform_counter[platform] += 1
        if source:
            source_counter[source] += 1
        if locale:
            locale_counter[locale] += 1
        if score >= 80 and title:
            high_confidence.append(title)
    return {
        "platform_concentration": platform_counter.most_common(5),
        "source_concentration": source_counter.most_common(5),
        "locale_mix": locale_counter.most_common(3),
        "high_confidence_titles": high_confidence[:5],
        "error_count": int(dict(summary or {}).get("error_count", 0) or 0),
    }


def _prepare_summary_payload(
    *,
    summary: dict,
    topic: str,
    locale: str,
    run_type: str,
    window_days: int,
    depth: str,
    findings: list[dict],
    report_locale: str,
) -> dict:
    platform_summary: list[dict] = []
    for item in list(dict(summary or {}).get("platform_summary", []) or []):
        payload = dict(item or {})
        payload["platform"] = _display_platform_name(str(payload.get("platform", "") or ""), report_locale)
        platform_summary.append(payload)
    top_findings: list[dict] = []
    for item in list(dict(summary or {}).get("top_findings", []) or []):
        payload = dict(item or {})
        payload["platform"] = _display_platform_name(str(payload.get("platform", "") or ""), report_locale)
        top_findings.append(payload)
    return {
        "topic": topic,
        "locale": locale,
        "run_type": run_type,
        "window_days": int(window_days or 30),
        "depth": depth,
        "finding_count": int(dict(summary or {}).get("finding_count", len(findings)) or 0),
        "error_count": int(dict(summary or {}).get("error_count", 0) or 0),
        "platform_summary": platform_summary,
        "top_findings": top_findings,
        "child_runs": list(dict(summary or {}).get("child_runs", []) or []),
        "watchlist_set": str(dict(summary or {}).get("watchlist_set", "") or ""),
        "locales": list(dict(summary or {}).get("locales", []) or []),
        "coverage_diagnostics": _build_coverage_diagnostics(findings, summary, report_locale=report_locale),
        "solo_infra_action_catalog": _solo_infra_action_catalog(report_locale),
    }


def _resolve_report_locale(*, locale: str, findings: list[dict], summary: dict) -> str:
    normalized = str(locale or "").strip().lower() or "dual"
    locales = {
        str(item.get("locale", "") or "").strip().lower()
        for item in list(findings or [])
        if str(item.get("locale", "") or "").strip()
    }
    locales.update(
        str(item or "").strip().lower()
        for item in list(dict(summary or {}).get("locales", []) or [])
        if str(item or "").strip()
    )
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


def _heading_copy(report_locale: str) -> dict[str, str]:
    if report_locale == "en":
        return {
            "title_prefix": "Topic Research Report",
            "meta_labels": "locale, run_type, window_days, depth, finding_count, error_count",
            "required_sections": "Executive Summary, Source Landscape, Research Angles, Operator Next Steps, Source Appendix",
        }
    if report_locale == "cn":
        return {
            "title_prefix": "主题研究报告",
            "meta_labels": "语言范围、运行类型、观察窗口、深度模式、信号数量、错误数量",
            "required_sections": "执行摘要、来源格局、研究角度、下一步建议、证据附录",
        }
    return {
        "title_prefix": "主题研究报告",
        "meta_labels": "语言范围、运行类型、观察窗口、深度模式、信号数量、错误数量",
        "required_sections": "执行摘要、来源格局、英文互联网信号、中文互联网信号、中英文互联网对照、下一步建议、证据附录",
    }


def _report_contract(report_locale: str) -> str:
    if report_locale == "en":
        return (
            "- `Executive Summary`: must explicitly contain four labeled parts: `Main Judgment`, `Supporting Evidence`, `Counter-Evidence`, `Uncovered Risks`.\n"
            "- `Source Landscape`: make an analyst judgment about what the source concentration means, what it biases, which voices are overrepresented or absent, and why that matters for confidence. Do not merely restate platform counts.\n"
            "- `Research Angles`: provide at least 3 sub-angles; each angle should include a mini-claim plus supporting evidence references.\n"
            "- `Operator Next Steps`: provide 3-5 prioritized actions for solo-infra using existing action surfaces such as KB staging, watchlist updates, verification-chain hardening, cockpit controls, follow-up run planning, or evidence-gap tracking. Avoid generic engineering advice.\n"
            "- `Source Appendix`: preserve citation ids, titles, platform/source, and raw links."
        )
    if report_locale == "cn":
        return (
            "- `执行摘要`：必须显式包含四个带标签的小节或列表项：`主判断`、`支撑证据`、`反证`、`未覆盖风险`。\n"
            "- `来源格局`：必须写出研究员判断，说明证据集中在哪些平台/社区意味着什么，会放大哪些偏差、压低哪些声音、为什么会影响结论置信度；不要只复述平台数量。\n"
            "- `研究角度`：至少给出 3 个子角度；每个角度都要有小判断和对应证据引用。\n"
            "- `下一步建议`：给出 3-5 条按优先级排序的动作建议，且必须落到 solo-infra 的现有能力表面，例如 KB 落库、watchlist 调整、验证链补强、驾驶舱控制动作、后续重跑计划或证据缺口跟踪，避免通用工程建议。\n"
            "- `证据附录`：保留 citation id、标题、平台/来源和原始链接。"
        )
    return (
        "- `执行摘要`：必须显式包含四个带标签的小节或列表项：`主判断`、`支撑证据`、`反证`、`未覆盖风险`，并且要覆盖双语证据的张力。\n"
        "- `来源格局`：必须写出跨中英文来源分布对判断的影响，指出哪一侧声音过强、哪一侧缺口更大、这种失衡会如何扭曲结论；不要只罗列平台计数。\n"
        "- `英文互联网信号` 与 `中文互联网信号`：分别总结各自的主判断、代表证据和局限。\n"
        "- `中英文互联网对照`：明确写出共识、差异和哪个侧面更适合作为前哨信号。\n"
        "- `下一步建议`：给出 3-5 条针对 solo-infra 的优先级动作，且动作要和双语差异相关，优先考虑 KB 落库、watchlist 增删、验证链补强、驾驶舱控制动作和后续重跑计划。\n"
        "- `证据附录`：保留 citation id、标题、平台/来源和原始链接。"
    )


def _solo_infra_action_catalog(report_locale: str) -> list[str]:
    if report_locale == "en":
        return [
            "Promote high-confidence findings into KB cards or staging candidates",
            "Add, remove, or split watchlist topics/locales for the next monthly run",
            "Strengthen a verification chain for risky claims before promotion",
            "Trigger a follow-up cockpit/control-plane action instead of a vague recommendation",
            "Schedule a narrower rerun to close a specific evidence gap",
            "Record unresolved uncertainty as an explicit monitoring item",
        ]
    return [
        "把高置信证据推进为 KB 卡片或 staging candidate",
        "调整 watchlist 主题或语言范围，为下一次月报做准备",
        "对高风险结论补一条验证链后再晋升",
        "给出可在驾驶舱 / control-plane 执行的具体动作，而不是空泛建议",
        "围绕明确证据缺口安排一次更窄范围的重跑",
        "把未解决不确定性登记成持续监控项",
    ]


def _display_platform_name(platform: str, report_locale: str) -> str:
    normalized = str(platform or "").strip()
    if not normalized:
        return normalized
    locale_key = report_locale if report_locale in {"en", "cn", "dual"} else "dual"
    return PLATFORM_DISPLAY_NAMES.get(locale_key, {}).get(normalized, normalized)


def _sanitize_report_markdown(report_markdown: str) -> str:
    sanitized = str(report_markdown or "")
    replacements = {
        "[Platform Summary]": "",
        "Platform Summary": "",
        "Coverage Diagnostics": "",
        "Evidence List": "",
        "solo_infra_action_catalog": "",
    }
    for needle, replacement in replacements.items():
        sanitized = sanitized.replace(needle, replacement)
    sanitized = re.sub(r"[ \t]{2,}", " ", sanitized)
    sanitized = re.sub(r"\n{3,}", "\n\n", sanitized)
    return sanitized.strip()
