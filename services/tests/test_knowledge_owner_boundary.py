"""Knowledge layer owner-boundary tests."""

from __future__ import annotations

import inspect

import knowledge_base.commands.freshrss as freshrss_commands
import knowledge_base.commands.pipeline as pipeline_commands
import knowledge_base.commands.telegram as telegram_commands
from services.knowledge import pipeline_api


def test_services_knowledge_pipeline_api_exposes_worker_boundary() -> None:
    expected_worker_surface = {
        "enqueue_normalized_items_to_inbox",
        "run_inbox_extract_worker",
        "run_inbox_triage_worker",
        "run_inbox_write_worker",
        "sync_normalized_items_to_ckr",
    }

    assert expected_worker_surface.issubset(set(pipeline_api.__all__))
    for name in expected_worker_surface:
        assert hasattr(pipeline_api, name)


def test_knowledge_base_worker_commands_use_services_owned_pipeline_api() -> None:
    for module in (pipeline_commands, freshrss_commands, telegram_commands):
        source = inspect.getsource(module)
        assert "services.knowledge.pipeline_api" in source
        assert "services.app.knowledge_pipeline.inbox_" not in source
