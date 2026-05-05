"""KB candidate building and staging for topic research."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
import re


FILENAME_RE = re.compile(r"[^A-Za-z0-9._-]+")


def build_topic_research_kb_candidates(*, run_id: str, topic: str, locale: str, findings: list[dict]) -> list[dict]:
    candidates: list[dict] = []
    for finding in findings:
        score = int(finding.get("score", 0) or 0)
        if score < 70:
            continue
        candidate_id = f"{run_id}:{finding['finding_id']}"
        candidates.append(
            {
                "candidate_id": candidate_id,
                "run_id": run_id,
                "finding_id": str(finding.get("finding_id", "") or ""),
                "topic": topic,
                "locale": locale,
                "title": str(finding.get("title", "") or ""),
                "summary": str(finding.get("summary", "") or ""),
                "url": str(finding.get("url", "") or ""),
                "status": "candidate",
                "payload": {
                    "source_type": "topic_research",
                    "platform": str(finding.get("platform", "") or ""),
                    "source": str(finding.get("source", "") or ""),
                    "author": str(finding.get("author", "") or ""),
                    "published_at": str(finding.get("published_at", "") or ""),
                    "score": score,
                    "relevance": str(finding.get("relevance", "") or ""),
                    "evidence": dict(finding.get("evidence") or {}),
                    "tags": [topic, locale, str(finding.get("platform", "") or ""), "topic-research"],
                },
            }
        )
    return candidates[:20]


def build_topic_research_report_artifact(
    *,
    run_id: str,
    topic: str,
    locale: str,
    run_type: str,
    report_markdown: str,
    report_json: dict | None = None,
    watchlist_set: str = "",
    source_run_ids: list[str] | None = None,
) -> dict:
    normalized_run_id = str(run_id or "").strip()
    normalized_topic = str(topic or "").strip()
    normalized_locale = str(locale or "").strip()
    normalized_run_type = str(run_type or "").strip()
    normalized_watchlist_set = str(watchlist_set or "").strip()
    normalized_source_run_ids = [
        str(item or "").strip()
        for item in list(source_run_ids or [])
        if str(item or "").strip()
    ]
    if not normalized_source_run_ids and normalized_run_id:
        normalized_source_run_ids = [normalized_run_id]
    normalized_report_json = dict(report_json or {})
    title = _extract_markdown_title(report_markdown) or f"Topic Research Report: {normalized_topic or normalized_run_id or 'unknown'}"
    tags = [
        item
        for item in [
            normalized_topic,
            normalized_locale,
            normalized_run_type,
            "topic-research",
            "durable-retrieval",
        ]
        if item
    ]
    return {
        "artifact_id": f"{normalized_run_id}:report",
        "run_id": normalized_run_id,
        "topic": normalized_topic,
        "locale": normalized_locale,
        "run_type": normalized_run_type,
        "watchlist_set": normalized_watchlist_set,
        "title": title,
        "source_type": "topic_research_report",
        "authority_level": "promoted",
        "promotion_status": "formalized",
        "source_run_ids": normalized_source_run_ids,
        "report_markdown": str(report_markdown or "").strip(),
        "payload": {
            "report_locale": str(normalized_report_json.get("report_locale", normalized_locale) or normalized_locale),
            "citation_count": len(list(normalized_report_json.get("citations", []) or [])),
            "source_run_ids": normalized_source_run_ids,
            "watchlist_set": normalized_watchlist_set,
            "tags": tags,
        },
    }


def stage_topic_research_kb_candidates(
    *,
    run_id: str,
    candidates: list[dict],
    staging_dir: str,
) -> list[dict]:
    base_dir = Path(staging_dir).expanduser()
    if not base_dir.exists() or not base_dir.is_dir():
        return [
            {
                **candidate,
                "status": "failed",
                "staging_path": str(base_dir / "inbox" / f"{_sanitize(candidate['candidate_id'])}.md"),
                "error_message": f"staging 根目录不存在: {base_dir}",
            }
            for candidate in candidates
        ]

    inbox_dir = base_dir / "inbox"
    inbox_dir.mkdir(parents=True, exist_ok=True)
    results: list[dict] = []
    for candidate in candidates:
        filename = f"{run_id}__{_sanitize(candidate['candidate_id'])}.md"
        target = inbox_dir / filename
        try:
            target.write_text(_render_candidate_markdown(candidate), encoding="utf-8")
            results.append(
                {
                    **candidate,
                    "status": "staged",
                    "staging_path": str(target),
                    "error_message": "",
                }
            )
        except Exception as exc:  # pragma: no cover
            results.append(
                {
                    **candidate,
                    "status": "failed",
                    "staging_path": str(target),
                    "error_message": str(exc),
                }
            )
    return results


def stage_topic_research_report_artifact(
    *,
    artifact: dict,
    staging_dir: str,
) -> dict:
    base_dir = Path(staging_dir).expanduser()
    if not base_dir.exists() or not base_dir.is_dir():
        return {
            **artifact,
            "status": "failed",
            "staging_path": str(base_dir / "inbox" / f"{_sanitize(artifact.get('artifact_id', 'report'))}.md"),
            "error_message": f"staging 根目录不存在: {base_dir}",
        }

    inbox_dir = base_dir / "inbox"
    inbox_dir.mkdir(parents=True, exist_ok=True)
    filename = f"{artifact.get('run_id', 'unknown-run')}__report__{_sanitize(artifact.get('topic', '') or artifact.get('title', 'report'))}.md"
    target = inbox_dir / filename
    try:
        target.write_text(_render_report_artifact_markdown(artifact), encoding="utf-8")
        return {
            **artifact,
            "status": "staged",
            "staging_path": str(target),
            "error_message": "",
        }
    except Exception as exc:  # pragma: no cover
        return {
            **artifact,
            "status": "failed",
            "staging_path": str(target),
            "error_message": str(exc),
        }


def _render_candidate_markdown(candidate: dict) -> str:
    payload = dict(candidate.get("payload") or {})
    now = datetime.now().astimezone().isoformat()
    tags = list(payload.get("tags", []) or [])
    lines = [
        "---",
        f'title: "{_escape(candidate.get("title", ""))}"',
        f'topic: "{_escape(candidate.get("topic", ""))}"',
        f'locale: "{_escape(candidate.get("locale", ""))}"',
        f'url: "{_escape(candidate.get("url", ""))}"',
        f'run_id: "{_escape(candidate.get("run_id", ""))}"',
        f'finding_id: "{_escape(candidate.get("finding_id", ""))}"',
        'source_type: "topic_research"',
        f'staged_at: "{_escape(now)}"',
        "tags:",
    ]
    for tag in tags:
        lines.append(f'  - "{_escape(tag)}"')
    lines.extend(
        [
            "---",
            "",
            f"# {candidate.get('title', '').strip() or '未命名研究结论'}",
            "",
            candidate.get("summary", "").strip() or "无摘要",
            "",
            "## Provenance",
            "",
            f"- topic: {candidate.get('topic', '')}",
            f"- locale: {candidate.get('locale', '')}",
            f"- url: {candidate.get('url', '')}",
            f"- source: {payload.get('source', '')}",
            f"- platform: {payload.get('platform', '')}",
            f"- score: {int(payload.get('score', 0) or 0)}",
            "",
        ]
    )
    return "\n".join(lines).strip() + "\n"


def _render_report_artifact_markdown(artifact: dict) -> str:
    payload = dict(artifact.get("payload") or {})
    now = datetime.now().astimezone().isoformat()
    tags = list(payload.get("tags", []) or [])
    source_run_ids = [
        str(item or "").strip()
        for item in list(artifact.get("source_run_ids", []) or [])
        if str(item or "").strip()
    ]
    lines = [
        "---",
        f'title: "{_escape(artifact.get("title", ""))}"',
        f'topic: "{_escape(artifact.get("topic", ""))}"',
        f'locale: "{_escape(artifact.get("locale", ""))}"',
        f'run_id: "{_escape(artifact.get("run_id", ""))}"',
        f'run_type: "{_escape(artifact.get("run_type", ""))}"',
        f'source_type: "{_escape(artifact.get("source_type", "topic_research_report"))}"',
        f'authority_level: "{_escape(artifact.get("authority_level", "promoted"))}"',
        f'promotion_status: "{_escape(artifact.get("promotion_status", "formalized"))}"',
        f'watchlist_set: "{_escape(artifact.get("watchlist_set", ""))}"',
        f'staged_at: "{_escape(now)}"',
        "source_run_ids:",
    ]
    for source_run_id in source_run_ids:
        lines.append(f'  - "{_escape(source_run_id)}"')
    lines.append("tags:")
    for tag in tags:
        lines.append(f'  - "{_escape(tag)}"')
    lines.extend(
        [
            "---",
            "",
            str(artifact.get("report_markdown", "") or "").strip(),
            "",
        ]
    )
    return "\n".join(lines).strip() + "\n"


def _extract_markdown_title(text: str) -> str:
    for line in str(text or "").splitlines():
        if line.startswith("# "):
            return line[2:].strip()
    return ""


def _escape(value: object) -> str:
    return str(value or "").replace("\\", "\\\\").replace('"', '\\"')


def _sanitize(value: str) -> str:
    sanitized = FILENAME_RE.sub("_", str(value or "")).strip("._")
    return sanitized or "candidate"
