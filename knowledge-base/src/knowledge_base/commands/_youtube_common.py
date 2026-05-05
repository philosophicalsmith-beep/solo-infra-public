"""Shared YouTube command helpers."""


def _coerce_metadata_int(value) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def _youtube_doc_matches(
    doc: dict,
    *,
    channel_name: str | None = None,
    video_id: str | None = None,
    discovery_source: str | None = None,
    time_sensitivity: str | None = None,
    event_entity: str | None = None,
    has_event_signal: bool = False,
    min_learning_value: int | None = None,
    min_archive_value: int | None = None,
    qwen_model: str | None = None,
    brief_generation_mode: str | None = None,
    brief_fallback_reason: str | None = None,
    fallback_only: bool = False,
) -> bool:
    metadata = doc.get("metadata", {}) or {}

    if channel_name and metadata.get("channel_name") != channel_name:
        return False

    if video_id and metadata.get("video_id") != video_id:
        return False

    if discovery_source and metadata.get("discovery_source") != discovery_source:
        return False

    if time_sensitivity and metadata.get("time_sensitivity") != time_sensitivity:
        return False

    if event_entity:
        entities = metadata.get("event_entities") or []
        if isinstance(entities, str):
            entities = [entities]
        if event_entity not in entities:
            return False

    if has_event_signal:
        has_signal = bool(str(metadata.get("event_signal_summary", "") or "").strip()) or bool(metadata.get("event_entities"))
        if not has_signal:
            return False

    if min_learning_value is not None:
        if _coerce_metadata_int(metadata.get("learning_value")) < int(min_learning_value):
            return False

    if min_archive_value is not None:
        if _coerce_metadata_int(metadata.get("archive_value")) < int(min_archive_value):
            return False

    if qwen_model and metadata.get("qwen_model") != qwen_model:
        return False

    if brief_generation_mode and metadata.get("brief_generation_mode") != brief_generation_mode:
        return False

    if brief_fallback_reason and metadata.get("brief_fallback_reason") != brief_fallback_reason:
        return False

    if fallback_only and metadata.get("brief_generation_mode") != "fallback":
        return False

    return True
