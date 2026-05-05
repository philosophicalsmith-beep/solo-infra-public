"""Services-owned facade for CKR wiki/view compilation helpers."""

from __future__ import annotations

from services.app.knowledge.view_factory import compile_registered_view, refresh_stale_views
from services.app.knowledge.wiki_bridge_adapter import bridge_intelligence_wiki_to_knowledge
from services.app.knowledge.wiki_compile import (
    build_wiki_from_ckr,
    compile_event_dossier,
    compile_period_index,
    compile_topic_chronicle,
    compile_wiki_from_ckr,
)

__all__ = [
    "bridge_intelligence_wiki_to_knowledge",
    "build_wiki_from_ckr",
    "compile_event_dossier",
    "compile_period_index",
    "compile_registered_view",
    "compile_topic_chronicle",
    "compile_wiki_from_ckr",
    "refresh_stale_views",
]
