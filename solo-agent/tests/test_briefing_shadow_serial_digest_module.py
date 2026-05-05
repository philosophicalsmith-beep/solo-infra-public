"""Compatibility checks for extracted shadow serial digest helpers."""

from solo_agent.tools import briefing_shadow
from solo_agent.tools import briefing_shadow_serial_digest


def test_briefing_shadow_serial_digest_module_exports_core_helpers():
    assert callable(briefing_shadow_serial_digest._build_serial_batch_digest)
    assert callable(briefing_shadow_serial_digest._classify_serial_handoff_overlap)
    assert callable(briefing_shadow_serial_digest._event_excerpt)


def test_briefing_shadow_serial_digest_preserves_possible_follow_up_status():
    status, titles = briefing_shadow_serial_digest._classify_serial_handoff_overlap(
        "OpenAI Sora 视频模型向更多用户开放",
        [{"items": [{"title": "OpenAI 发布 Sora 视频模型"}]}],
        normalize_soft_merge_title=lambda text: text.lower(),
        extract_soft_merge_anchor_tokens=lambda text: {token for token in text.lower().split() if token},
        distinct_soft_merge_anchor_count=lambda tokens: len(set(tokens)),
        substantive_soft_merge_anchor_count=lambda tokens: len(set(tokens)),
        soft_merge_title_similarity=lambda left, right: 0.6 if left != right else 1.0,
    )

    assert status == "possible_follow_up"
    assert titles == ["OpenAI 发布 Sora 视频模型"]


def test_briefing_shadow_delegates_serial_digest_helpers_to_module(monkeypatch):
    captured = {}

    def fake_build_serial_batch_digest(
        cluster,
        representative,
        has_alerted_member,
        source_count,
        serial_handoff_history,
        *,
        classify_serial_handoff_overlap=None,
        event_excerpt=None,
    ):
        captured["build"] = {
            "cluster": dict(cluster),
            "representative": dict(representative),
            "has_alerted_member": has_alerted_member,
            "source_count": source_count,
            "serial_handoff_history": list(serial_handoff_history),
            "classify_serial_handoff_overlap": classify_serial_handoff_overlap,
            "event_excerpt": event_excerpt,
        }
        return {"event_priority_hint": "test"}

    def fake_classify_serial_handoff_overlap(
        event_title,
        serial_handoff_history,
        *,
        normalize_soft_merge_title=None,
        extract_soft_merge_anchor_tokens=None,
        distinct_soft_merge_anchor_count=None,
        substantive_soft_merge_anchor_count=None,
        soft_merge_title_similarity=None,
    ):
        captured["classify"] = {
            "event_title": event_title,
            "serial_handoff_history": list(serial_handoff_history),
            "normalize_soft_merge_title": normalize_soft_merge_title,
            "extract_soft_merge_anchor_tokens": extract_soft_merge_anchor_tokens,
            "distinct_soft_merge_anchor_count": distinct_soft_merge_anchor_count,
            "substantive_soft_merge_anchor_count": substantive_soft_merge_anchor_count,
            "soft_merge_title_similarity": soft_merge_title_similarity,
        }
        return ("new_event", [])

    monkeypatch.setattr(
        briefing_shadow_serial_digest,
        "_build_serial_batch_digest",
        fake_build_serial_batch_digest,
    )
    monkeypatch.setattr(
        briefing_shadow_serial_digest,
        "_classify_serial_handoff_overlap",
        fake_classify_serial_handoff_overlap,
    )

    digest = briefing_shadow._build_serial_batch_digest(
        {"title": "event-1"},
        {"title": "article-1"},
        True,
        2,
        [{"items": []}],
    )
    handoff = briefing_shadow._classify_serial_handoff_overlap(
        "event-1",
        [{"items": []}],
    )

    assert digest == {"event_priority_hint": "test"}
    assert handoff == ("new_event", [])
    assert callable(captured["build"]["classify_serial_handoff_overlap"])
    assert callable(captured["build"]["event_excerpt"])
    assert callable(captured["classify"]["normalize_soft_merge_title"])
    assert callable(captured["classify"]["extract_soft_merge_anchor_tokens"])
