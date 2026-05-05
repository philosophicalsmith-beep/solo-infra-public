"""TaskForge rendering / notification / write artifacts.

This module centralizes all **non-read-model** side effects:
- Markdown artifact generation and file I/O
- Telegram notifications
- Human-notes layer writes
- Run-record persistence (``record_task_run``)

Pure read-only models (dashboard/review/memory/control) return
structured ``dict`` payloads and **never** touch disk, send messages,
or mutate databases from within their core ``execute`` path.

Callers that need the old "write-and-return" behaviour should:
1. Call the read-model ``execute(..., write_artifact=False)``.
2. Invoke the corresponding ``write_..._artifact`` helper here when
   the user / orchestrator explicitly requests persistence.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

from services.app.task_publish import write_taskforge_artifact
from services.taskforge.store import record_task_run
from services.telegram.sender import send_message

# Render functions stay in their original read-model modules;
# ``task_artifacts`` re-exports them so MCP / CLI callers have
# one place to import rendering without pulling in read models.
from services.app.task_dashboard import render_task_dashboard  # noqa: F401
from services.app.task_review import render_task_review  # noqa: F401
from services.app.task_control_history import render_control_history  # noqa: F401
from services.app.task_control_actions import render_control_actions  # noqa: F401
from services.app.project_review import render_project_review  # noqa: F401


# ---------------------------------------------------------------------------
# Artifact writing helpers
# ---------------------------------------------------------------------------

def write_dashboard_artifact(
    *,
    human_notes_path: str,
    stem: str,
    content: str,
) -> Path:
    """Write a dashboard artifact to the human-notes layer."""
    return write_taskforge_artifact(
        human_notes_path=human_notes_path,
        artifact_type="dashboard",
        stem=stem,
        content=content,
    )


def write_review_artifact(
    *,
    human_notes_path: str,
    stem: str,
    content: str,
) -> Path:
    """Write a daily review artifact to the human-notes layer."""
    return write_taskforge_artifact(
        human_notes_path=human_notes_path,
        artifact_type="daily",
        stem=stem,
        content=content,
    )


def write_project_review_artifact(
    *,
    human_notes_path: str,
    project_id: str,
    content: str,
) -> Path:
    """Write a per-project review artifact to the human-notes layer."""
    return write_taskforge_artifact(
        human_notes_path=human_notes_path,
        artifact_type="project_review",
        stem=project_id,
        content=content,
    )


# ---------------------------------------------------------------------------
# Notification
# ---------------------------------------------------------------------------

def publish_task_review(
    *,
    bot_token: str,
    chat_id: str,
    review: dict,
) -> dict:
    """Send one task review message to Telegram."""
    message = str(review.get("message", "") or "").strip()
    if not message:
        return {"notified": False, "reason": "empty_message"}
    send_message(bot_token, chat_id, message)
    return {"notified": True, "message": message}


# ---------------------------------------------------------------------------
# Run-record persistence (used by dashboard read-path caller)
# ---------------------------------------------------------------------------

def record_dashboard_run(
    db_path: str,
    *,
    run_id: str,
    trigger_source: str = "cli",
    governance_score: int = 0,
    queue_count: int = 0,
    blocked_count: int = 0,
    alert_count: int = 0,
    feedback_count: int = 0,
    batch_accept_count: int = 0,
    action_count: int = 0,
    remediation_count: int = 0,
    output_path: str = "",
    project_item_ids: list[str] | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Record one dashboard run in the ``task_runs`` table."""
    current = now or datetime.now().astimezone()
    summary = {
        "governance_score": governance_score,
        "queue_count": queue_count,
        "blocked_count": blocked_count,
        "alert_count": alert_count,
        "feedback_count": feedback_count,
        "batch_accept_count": batch_accept_count,
        "action_count": action_count,
        "remediation_count": remediation_count,
        "output_path": output_path,
    }
    return record_task_run(
        db_path,
        run_id=run_id,
        run_type="task_dashboard",
        trigger_source=trigger_source,
        status="success",
        summary=summary,
        item_ids=list(project_item_ids or []),
        item_type="project",
        now=current,
    )
