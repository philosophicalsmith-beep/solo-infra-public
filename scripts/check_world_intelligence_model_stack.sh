#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
export SOLO_INFRA_ENABLE_SHARED_ENV_FALLBACK="${SOLO_INFRA_ENABLE_SHARED_ENV_FALLBACK:-1}"

cd "${ROOT_DIR}"
PYTHONPATH=services/src:solo-agent/src uv run python - <<'PY'
from services.app.world_intelligence_inference import (
    _build_default_cloud_classifier,
    _build_default_cloud_importance,
    _build_default_embedding_vote_fn,
    _build_default_local_classifier,
    _load_world_intelligence_inference_config,
)

config = _load_world_intelligence_inference_config()
summary = {
    "cloud_configured": bool(config.get("cloud_api_key") and config.get("cloud_base_url") and config.get("cloud_model")),
    "local_configured": bool(config.get("local_base_url") and config.get("local_model")),
    "embedding_configured": bool(config.get("embedding_base_url") and config.get("embedding_model")),
    "embedding_vote_mode": str(config.get("embedding_vote_mode") or ""),
    "local_base_url": str(config.get("local_base_url") or ""),
    "local_model": str(config.get("local_model") or ""),
    "cloud_base_url": str(config.get("cloud_base_url") or ""),
    "cloud_model": str(config.get("cloud_model") or ""),
    "embedding_base_url": str(config.get("embedding_base_url") or ""),
    "embedding_model": str(config.get("embedding_model") or ""),
}

event = {
    "title_original": "OpenAI launches new agent tooling for developers",
    "snippet_original": "The release expands agent workflow tooling and platform support.",
}
candidate = {
    "main_category": "科技",
    "topic_tags": ["AI"],
    "classification_confidence": 0.62,
    "title_cn": "OpenAI launches new agent tooling for developers",
    "summary_cn": "The release expands agent workflow tooling and platform support.",
}
group = {
    "title_original": event["title_original"],
    "snippet_original": event["snippet_original"],
    "source_count": 3,
    "sources": [{"publisher": "Reuters"}, {"publisher": "BBC"}],
}

if summary["local_configured"]:
    local_runner = _build_default_local_classifier(config)
    assert local_runner is not None
    try:
        local_result = dict(local_runner(event, candidate))
        assert local_result.get("main_category"), local_result
        assert local_result.get("summary_cn") is not None, local_result
        summary["local_status"] = "ok"
    except Exception as exc:
        summary["local_status"] = f"error:{type(exc).__name__}"
else:
    summary["local_status"] = "disabled"

if summary["embedding_configured"]:
    embedding_runner = _build_default_embedding_vote_fn(config)
    if embedding_runner is not None:
        try:
            embedding_result = dict(embedding_runner(event))
            assert embedding_result.get("main_category"), embedding_result
            summary["embedding_status"] = "ok"
        except Exception as exc:
            summary["embedding_status"] = f"error:{type(exc).__name__}"
    else:
        summary["embedding_status"] = "disabled"
else:
    summary["embedding_status"] = "disabled"

if summary["cloud_configured"]:
    cloud_runner = _build_default_cloud_classifier(config)
    importance_runner = _build_default_cloud_importance(config)
    assert cloud_runner is not None
    assert importance_runner is not None
    try:
        cloud_result = dict(cloud_runner(event, candidate))
        importance_result = dict(importance_runner(group, {"importance_judgement": "medium", "why_included": "", "summary_cn": ""}))
        assert cloud_result.get("main_category"), cloud_result
        assert importance_result.get("importance_judgement"), importance_result
        summary["cloud_status"] = "ok"
    except Exception as exc:
        summary["cloud_status"] = f"error:{type(exc).__name__}"
else:
    summary["cloud_status"] = "disabled"

print(summary)
if summary["embedding_configured"] and summary["embedding_status"] != "ok":
    raise SystemExit(1)
if summary["cloud_configured"] and summary["cloud_status"] != "ok":
    raise SystemExit(1)
if summary["local_configured"] and summary["local_status"] != "ok":
    raise SystemExit(1)
PY
