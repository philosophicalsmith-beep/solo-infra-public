"""Shared schemas for topic research integration."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field


def relevance_label(score: int) -> str:
    normalized = int(score or 0)
    if normalized >= 85:
        return "high"
    if normalized >= 70:
        return "medium"
    if normalized >= 50:
        return "watch"
    return "low"


@dataclass
class ResearchFinding:
    finding_id: str
    run_id: str
    topic: str
    locale: str
    platform: str
    title: str
    summary: str
    url: str
    score: int
    source: str
    author: str = ""
    published_at: str = ""
    relevance: str = ""
    rank_index: int = 0
    evidence: dict = field(default_factory=dict)
    raw_item: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        payload = asdict(self)
        payload["score"] = int(payload.get("score", 0) or 0)
        payload["rank_index"] = int(payload.get("rank_index", 0) or 0)
        payload["relevance"] = payload.get("relevance") or relevance_label(payload["score"])
        return payload


@dataclass
class ResearchBundle:
    run_id: str
    parent_run_id: str
    topic: str
    locale: str
    run_type: str
    watchlist_set: str
    window_days: int
    depth: str
    delivery_mode: str
    status: str
    engine_reports: list[dict] = field(default_factory=list)
    findings: list[dict] = field(default_factory=list)
    summary: dict = field(default_factory=dict)
    report_json: dict = field(default_factory=dict)
    report_markdown: str = ""
    kb_candidates: list[dict] = field(default_factory=list)
    source_run_ids: list[str] = field(default_factory=list)
    published_message_count: int = 0

    def to_run_record(self) -> dict:
        return {
            "run_id": self.run_id,
            "parent_run_id": self.parent_run_id,
            "topic": self.topic,
            "locale": self.locale,
            "run_type": self.run_type,
            "watchlist_set": self.watchlist_set,
            "window_days": int(self.window_days or 30),
            "depth": self.depth,
            "delivery_mode": self.delivery_mode,
            "status": self.status,
            "engine_reports": list(self.engine_reports or []),
            "summary": dict(self.summary or {}),
            "report_json": dict(self.report_json or {}),
            "report_markdown": str(self.report_markdown or ""),
            "finding_count": len(self.findings or []),
            "kb_candidate_count": len(self.kb_candidates or []),
            "published_message_count": int(self.published_message_count or 0),
            "source_run_ids": list(self.source_run_ids or []),
        }
