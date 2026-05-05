"""Public topic research service API."""

from services.app.topic_research.closeout import build_topic_research_closeout_bundle
from services.app.topic_research.kb_ingest import build_topic_research_kb_candidates, stage_topic_research_kb_candidates
from services.app.topic_research.monthly_watchlist import execute_monthly_topic_landscape, preview_monthly_topic_landscape
from services.app.topic_research.publish import (
    publish_topic_research_report,
    render_topic_research_message,
    render_topic_research_messages,
)
from services.app.topic_research.runner import execute_topic_research, preview_topic_research
from services.app.topic_research.storage import (
    fetch_kb_candidates as list_topic_research_kb_candidates,
    fetch_research_findings as list_topic_research_findings,
    fetch_research_history as list_topic_research_runs,
    fetch_research_run_detail as get_topic_research_run_detail,
    fetch_topic_watchlists as list_topic_watchlist,
    save_topic_watchlist as upsert_topic_watchlist,
)

__all__ = [
    "build_topic_research_closeout_bundle",
    "build_topic_research_kb_candidates",
    "execute_monthly_topic_landscape",
    "execute_topic_research",
    "get_topic_research_run_detail",
    "list_topic_research_findings",
    "list_topic_research_kb_candidates",
    "list_topic_research_runs",
    "list_topic_watchlist",
    "preview_monthly_topic_landscape",
    "preview_topic_research",
    "publish_topic_research_report",
    "render_topic_research_message",
    "render_topic_research_messages",
    "stage_topic_research_kb_candidates",
    "upsert_topic_watchlist",
]
