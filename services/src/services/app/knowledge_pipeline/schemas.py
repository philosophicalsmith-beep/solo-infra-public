"""Structured output schemas for Wave 1 semantic triage."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field


class TriageCandidate(BaseModel):
    object_type: Literal["event", "topic", "claim", "procedure"]
    title: str
    canonical_text: str
    confidence: Literal["low", "mid", "high"] = "mid"
    facets: dict[str, Any] = Field(default_factory=dict)


class TriageResult(BaseModel):
    route: Literal["knowledge", "review", "outbox", "action", "archive_only"]
    primary_topic: str | None = None
    object_candidates: list[TriageCandidate] = Field(default_factory=list)


class TriageBatchItem(BaseModel):
    index: int
    result: TriageResult


class TriageBatchResult(BaseModel):
    items: list[TriageBatchItem] = Field(default_factory=list)
