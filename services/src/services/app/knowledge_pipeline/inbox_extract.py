"""Async extract worker for knowledge_inbox items."""

from __future__ import annotations

import hashlib
import logging
import signal
import sqlite3
import threading
import time
from typing import Callable
from typing import Any
from urllib.parse import urlparse

from pydantic import BaseModel

from services.app.error_classification import classify_llm_error_kind
from services.app.knowledge.process import archive_material_document
from services.knowledge.extractor_api import extract_from_url
from services.knowledge.store_api import (
    claim_knowledge_inbox_items,
    mark_knowledge_inbox_extract_done,
    mark_knowledge_inbox_failed,
)

MAX_LOCALIZATION_BODY_CHARS = 15000
DEFAULT_ITEM_TIMEOUT_SECONDS = 45
LONGFORM_EMBEDDED_TEXT_SOURCE_TYPES = frozenset({"youtube_transcript", "podcast_transcript", "longform_transcript"})
logger = logging.getLogger(__name__)


class BlockedPageError(ValueError):
    """The extracted page is a verification wall or unusable shell page."""


class LongformTranscriptMissingError(ValueError):
    """The longform material lacks a trustworthy transcript body."""


class LongformBlockedError(ValueError):
    """The longform material is blocked by a challenge or wall page."""


class UnsupportedVisionExtractError(ValueError):
    """The material requires OCR/Vision but no extractor exists yet."""


def run_inbox_extract_worker(
    *,
    conn: sqlite3.Connection,
    runtime_config: dict[str, Any] | None = None,
    worker_name: str = "knowledge-extract-worker",
    limit: int = 20,
    retry_after_seconds: int = 120,
    timeout_retry_after_seconds: int = 900,
    rate_limit_retry_after_seconds: int = 1800,
    max_attempts: int = 3,
) -> dict[str, Any]:
    # Phase 1: interactive — Telegram / legacy webui / manual / cli messages get first access.
    # Cap interactive per-run so routine items are never fully starved.
    interactive_cap = max(1, min(limit, 10))
    claimed_items = claim_knowledge_inbox_items(
        conn,
        stage="extract",
        worker_name=worker_name,
        limit=interactive_cap,
        allowed_lanes=("interactive",),
        max_attempts=max_attempts,
    )
    # Phase 2: system_bridge
    remaining = max(int(limit or 0) - len(claimed_items), 0)
    if remaining:
        claimed_items.extend(
            claim_knowledge_inbox_items(
                conn,
                stage="extract",
                worker_name=worker_name,
                limit=remaining,
                allowed_lanes=("system_bridge",),
                max_attempts=max_attempts,
            )
        )
    # Phase 3: routine
    remaining = max(int(limit or 0) - len(claimed_items), 0)
    if remaining:
        claimed_items.extend(
            claim_knowledge_inbox_items(
                conn,
                stage="extract",
                worker_name=worker_name,
                limit=remaining,
                allowed_lanes=("routine",),
                max_attempts=max_attempts,
            )
        )
    # Phase 4: longform_video (only items with embedded transcript bodies)
    remaining = max(int(limit or 0) - len(claimed_items), 0)
    if remaining:
        claimed_items.extend(
            claim_knowledge_inbox_items(
                conn,
                stage="extract",
                worker_name=worker_name,
                limit=remaining,
                allowed_lanes=("longform_video",),
                extra_where_sql="source_type IN (?, ?, ?) AND COALESCE(raw_content, '') <> ''",
                extra_params=tuple(LONGFORM_EMBEDDED_TEXT_SOURCE_TYPES),
                max_attempts=max_attempts,
            )
        )
    report: dict[str, Any] = {
        "status": "ok",
        "claimed": len(claimed_items),
        "done": 0,
        "failed": 0,
        "dead_letter": 0,
        "duplicates": 0,
        "localized_count": 0,
        "item_timeout_seconds": _resolve_item_timeout_seconds(runtime_config),
        "results": [],
    }
    archive_path = str((runtime_config or {}).get("archive_documents_path", "") or "").strip()
    localize_runner = build_material_localization_runner(runtime_config)

    for item in claimed_items:
        inbox_id = str(item.get("id") or "").strip()
        source_type = str(item.get("source_type") or "").strip()
        lane = _resolve_inbox_lane(item)
        url = str(item.get("url") or "").strip()
        url_host = _truncated_url_host(url)
        t_start = time.monotonic()
        logger.info(
            "knowledge_extract_start inbox_id=%s source_type=%s lane=%s url_host=%s",
            inbox_id,
            source_type,
            lane,
            url_host,
        )
        try:
            extracted = _extract_inbox_item_with_timeout(
                timeout_seconds=int(report["item_timeout_seconds"]),
                conn=conn,
                inbox_item=item,
                archive_path=archive_path,
                localize_runner=localize_runner,
            )
            elapsed_ms = int((time.monotonic() - t_start) * 1000)
            mark_knowledge_inbox_extract_done(
                conn,
                inbox_id=inbox_id,
                document_id=str(extracted.get("document_id") or "").strip(),
                raw_content=str(extracted.get("raw_content") or ""),
                title=str(extracted.get("title") or "").strip(),
                url=str(extracted.get("url") or "").strip(),
                provenance_updates=dict(extracted.get("provenance_updates") or {}),
            )
            report["done"] += 1
            if extracted.get("status") == "duplicate":
                report["duplicates"] += 1
            if extracted.get("localized"):
                report["localized_count"] += 1
            logger.info(
                "knowledge_extract_done inbox_id=%s source_type=%s lane=%s url_host=%s elapsed_ms=%d status=%s",
                inbox_id,
                source_type,
                lane,
                url_host,
                elapsed_ms,
                str(extracted.get("status") or "created"),
            )
            report["results"].append({"inbox_id": inbox_id, **extracted})
        except Exception as exc:
            elapsed_ms = int((time.monotonic() - t_start) * 1000)
            failure_info = _classify_extract_failure(exc)
            error_kind = failure_info["error_kind"]
            error_category = failure_info["error_category"]
            resolved_retry_after_seconds = _resolve_retry_after_seconds(
                error_kind=error_kind,
                error_category=error_category,
                retry_after_seconds=retry_after_seconds,
                timeout_retry_after_seconds=timeout_retry_after_seconds,
                rate_limit_retry_after_seconds=rate_limit_retry_after_seconds,
            )
            resolved_max_attempts = _resolve_max_attempts(
                error_kind=error_kind,
                error_category=error_category,
                max_attempts=max_attempts,
            )
            logger.warning(
                "knowledge_extract_failed inbox_id=%s source_type=%s lane=%s url_host=%s elapsed_ms=%d error_kind=%s error_category=%s error=%s",
                inbox_id,
                source_type,
                lane,
                url_host,
                elapsed_ms,
                error_kind,
                error_category,
                exc,
            )
            failure = mark_knowledge_inbox_failed(
                conn,
                inbox_id=inbox_id,
                stage="extract",
                error_message=str(exc),
                retry_after_seconds=resolved_retry_after_seconds,
                max_attempts=resolved_max_attempts,
                error_kind=error_kind,
                provenance_updates=_build_extract_failure_provenance_updates(
                    inbox_item=item,
                    error_kind=error_kind,
                    error_category=error_category,
                    retry_after_seconds=resolved_retry_after_seconds,
                    max_attempts=resolved_max_attempts,
                ),
            )
            report[str(failure.get("status") or "failed")] = int(
                report.get(str(failure.get("status") or "failed"), 0) or 0
            ) + 1
            report["results"].append(
                {
                    "inbox_id": inbox_id,
                    "status": str(failure.get("status") or "failed"),
                    "error": str(exc),
                    "error_kind": error_kind,
                    "error_category": error_category,
                    "retry_after_seconds": resolved_retry_after_seconds,
                    "max_attempts": resolved_max_attempts,
                }
            )

    if report["failed"] or report["dead_letter"]:
        report["status"] = "partial"
    return report


def _extract_inbox_item_with_timeout(
    *,
    timeout_seconds: int,
    conn: sqlite3.Connection,
    inbox_item: dict[str, Any],
    archive_path: str,
    localize_runner: Callable[..., dict[str, str]] | None,
) -> dict[str, Any]:
    return _run_with_timeout(
        timeout_seconds=timeout_seconds,
        operation=lambda: _extract_inbox_item(
            conn=conn,
            inbox_item=inbox_item,
            archive_path=archive_path,
            localize_runner=localize_runner,
        ),
    )


def _run_with_timeout(*, timeout_seconds: int, operation: Callable[[], dict[str, Any]]) -> dict[str, Any]:
    normalized_timeout = max(int(timeout_seconds or 0), 0)
    if normalized_timeout <= 0 or threading.current_thread() is not threading.main_thread():
        return operation()
    if not hasattr(signal, "SIGALRM"):
        return operation()

    def _handle_timeout(signum, frame):  # noqa: ANN001
        del signum
        del frame
        raise TimeoutError(f"knowledge extract item timed out after {normalized_timeout}s")

    previous_handler = signal.getsignal(signal.SIGALRM)
    signal.signal(signal.SIGALRM, _handle_timeout)
    previous_timer = signal.setitimer(signal.ITIMER_REAL, normalized_timeout)
    try:
        return operation()
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, previous_handler)
        if previous_timer[0] > 0:
            signal.setitimer(signal.ITIMER_REAL, previous_timer[0], previous_timer[1])


def _resolve_item_timeout_seconds(runtime_config: dict[str, Any] | None) -> int:
    config = dict(runtime_config or {})
    raw_value = (
        config.get("knowledge_extract_item_timeout_seconds")
        or config.get("KNOWLEDGE_EXTRACT_ITEM_TIMEOUT_SECONDS")
        or DEFAULT_ITEM_TIMEOUT_SECONDS
    )
    try:
        return max(int(raw_value), 0)
    except (TypeError, ValueError):
        return DEFAULT_ITEM_TIMEOUT_SECONDS


def _extract_inbox_item(
    *,
    conn: sqlite3.Connection,
    inbox_item: dict[str, Any],
    archive_path: str,
    localize_runner: Callable[..., dict[str, str]] | None,
) -> dict[str, Any]:
    source_type = str(inbox_item.get("source_type") or "").strip()
    original_title = str(inbox_item.get("title") or "").strip()
    title = original_title
    url = str(inbox_item.get("url") or "").strip()
    original_raw_content = str(inbox_item.get("raw_content") or "")
    raw_content = original_raw_content
    provenance = dict(inbox_item.get("provenance") or {})
    if _requires_vision_extract(inbox_item):
        raise UnsupportedVisionExtractError(
            "unsupported_vision_extract: vision extract not implemented for telegram image attachment"
        )
    prefer_embedded_content = _embedded_content_is_authoritative(inbox_item=inbox_item, provenance=provenance)
    lane = _resolve_inbox_lane(inbox_item)
    if _should_use_embedded_longform_body(inbox_item):
        raw_content = original_raw_content.strip()
        if not raw_content:
            raise LongformTranscriptMissingError("长视频材料缺少可用 transcript，无法归档 document")
        if lane == "longform_video":
            longform_detail_status = _assess_longform_detail_status(
                title=title or original_title,
                body=raw_content,
                url=url,
            )
            if longform_detail_status == "transcript_missing":
                raise LongformTranscriptMissingError("长视频材料缺少可信 transcript，当前正文仍是页壳或简介文案")
            if longform_detail_status == "longform_blocked":
                raise LongformBlockedError("长视频材料命中验证墙或站点阻断，当前正文不可归档")
            provenance["longform_detail_status"] = longform_detail_status
    elif prefer_embedded_content and original_raw_content.strip():
        raw_content = original_raw_content.strip()
        provenance["extraction_method"] = "embedded_content"
    elif url:
        extracted = extract_from_url(url)
        extracted_text = _sanitize_extracted_body(str(extracted.get("text") or "").strip(), url=url)
        if not extracted_text:
            logger.warning("knowledge_extract_empty_body url=%s", url)
            raise ValueError(f"URL 提取结果为空: {url}")
        extracted_title = str(extracted.get("title") or title or url).strip()
        blocked_reason = _detect_interactive_blocked_page(
            lane=lane,
            extracted_title=extracted_title,
            extracted_text=extracted_text,
            url=url,
        )
        if blocked_reason:
            logger.warning("knowledge_extract_blocked url=%s reason=%s", url, blocked_reason)
            raise BlockedPageError(blocked_reason)
        unusable_extract = _is_unusable_extracted_material(
            extracted_title=extracted_title,
            extracted_text=extracted_text,
            url=url,
        )
        if unusable_extract and not original_raw_content.strip():
            raise ValueError(f"URL 提取结果疑似脚本墙/聚合噪声页: {url}")
        keep_original_context = unusable_extract and bool(original_raw_content.strip())
        if not keep_original_context and _should_keep_original_material_context(
            original_title=original_title,
            original_raw_content=original_raw_content,
            extracted_title=extracted_title,
            extracted_text=extracted_text,
        ):
            keep_original_context = True
        if keep_original_context:
            raw_content = original_raw_content.strip()
            title = original_title or extracted_title or url
        else:
            raw_content = extracted_text
            title = extracted_title
        url = str(extracted.get("url") or url).strip()
        extraction_method = str(extracted.get("extraction_method") or "").strip()
        if extraction_method:
            provenance["extraction_method"] = extraction_method
        if lane == "longform_video":
            longform_detail_status = _assess_longform_detail_status(
                title=title or extracted_title or original_title,
                body=raw_content,
                url=url,
            )
            if longform_detail_status == "transcript_missing":
                raise LongformTranscriptMissingError("长视频材料缺少可信 transcript，当前正文仍是页壳或简介文案")
            if longform_detail_status == "longform_blocked":
                raise LongformBlockedError("长视频材料命中验证墙或站点阻断，当前正文不可归档")
            provenance["longform_detail_status"] = longform_detail_status
    else:
        raw_content = raw_content.strip()
        if not raw_content:
            raise ValueError("材料正文为空，无法归档 document")

    localized = False
    if localize_runner is not None and _needs_material_localization(title=title, body=raw_content):
        localized_result = localize_runner(
            title=title or "未命名材料",
            body=raw_content,
            source_type=source_type or "unknown",
        )
        localized_title = str(localized_result.get("title") or "").strip()
        localized_body = str(localized_result.get("body") or "").strip()
        if localized_title and localized_body:
            title = localized_title
            raw_content = localized_body
            localized = True

    content_hash = hashlib.sha256(raw_content.encode("utf-8")).hexdigest()
    archive_result = archive_material_document(
        conn=conn,
        title=title or "未命名材料",
        body=raw_content,
        source_type=source_type or "unknown",
        provenance={
            **provenance,
            "url": url,
        },
        archive_path=archive_path,
        document_id=str(((inbox_item.get("raw_payload") or {}).get("legacy_document_id") or "")).strip() or None,
        content_hash=content_hash,
        metadata_overrides={
            "material_lane": "knowledge_inbox",
            "promotion_status": "material_only",
            "archive_reason": f"{source_type or 'unknown'}_inbox_extract",
            "source_channel": str(inbox_item.get("source_channel") or "").strip(),
            "source_item_id": str(inbox_item.get("source_item_id") or "").strip(),
            "route_hint": str(inbox_item.get("route_hint") or "").strip(),
            "inbox_id": str(inbox_item.get("id") or "").strip(),
        },
    )
    return {
        "status": str(archive_result.get("status") or "created"),
        "document_id": str(archive_result.get("document_id") or "").strip(),
        "title": title or "未命名材料",
        "url": url,
        "raw_content": raw_content,
        "localized": localized,
        "provenance_updates": _build_extract_success_provenance_updates(lane=lane, provenance=provenance),
    }


def _should_keep_original_material_context(
    *,
    original_title: str,
    original_raw_content: str,
    extracted_title: str,
    extracted_text: str,
) -> bool:
    normalized_original_body = str(original_raw_content or "").strip()
    if not str(original_title or "").strip() and not normalized_original_body:
        return False
    normalized_extracted_title = str(extracted_title or "").strip().lower()
    normalized_extracted_text = str(extracted_text or "").strip().lower()
    low_quality_hints = (
        "example domain",
        "warning:",
        "url source:",
        "markdown content:",
        "404",
        "not found",
    )
    hint_hits = sum(1 for token in low_quality_hints if token in normalized_extracted_text)
    if normalized_extracted_title in {"example domain", "404 not found"}:
        return True
    if hint_hits >= 2:
        return True
    if _is_unusable_extracted_material(
        extracted_title=extracted_title,
        extracted_text=extracted_text,
        url="",
    ):
        return True
    return False


def _sanitize_extracted_body(body: str, *, url: str) -> str:
    text = str(body or "").strip()
    if not text:
        return ""
    trim_markers = (
        "\n广告声明：",
        "广告声明：",
        "\n原文链接",
        "原文链接",
        "\n8点1氪丨",
        "8点1氪丨",
        "\n推送和解读前沿、有料的科技创投资讯",
        "推送和解读前沿、有料的科技创投资讯",
        "\n聚焦全球优秀创业者，项目融资率接近97%，领跑行业",
        "聚焦全球优秀创业者，项目融资率接近97%，领跑行业",
    )
    for marker in trim_markers:
        idx = text.find(marker)
        if idx >= 0:
            candidate = text[:idx].strip()
            if candidate:
                text = candidate
                break
    parsed = urlparse(str(url or ""))
    hostname = str(parsed.netloc or "").lower()
    if hostname.endswith("36kr.com"):
        primary = text.split("\n", 1)[0].strip()
        if "。" in text and len(primary) < 12:
            text = text.split("。", 1)[0].strip() + "。"
    return text.strip()


def _is_unusable_extracted_material(*, extracted_title: str, extracted_text: str, url: str) -> bool:
    text = f"{str(extracted_title or '').strip()}\n{str(extracted_text or '').strip()}".lower()
    if not text.strip():
        return True
    parsed = urlparse(str(url or ""))
    hostname = str(parsed.netloc or "").lower()
    blocked_markers = (
        "javascript 不可用",
        "启用 javascript",
        "supported browser",
        "help center",
        "service terms",
        "cookie policy",
        "x corp",
    )
    if (hostname.endswith("x.com") or hostname.endswith("twitter.com")) and any(marker in text for marker in blocked_markers):
        return True
    noisy_page_markers = (
        "8点1氪丨",
        "推送和解读前沿、有料的科技创投资讯",
        "聚焦全球优秀创业者，项目融资率接近97%，领跑行业",
    )
    if hostname.endswith("36kr.com") and any(marker.lower() in text for marker in noisy_page_markers):
        return True
    return False


def _detect_interactive_blocked_page(*, lane: str, extracted_title: str, extracted_text: str, url: str) -> str | None:
    if lane != "interactive":
        return None
    combined = f"{str(extracted_title or '').strip()}\n{str(extracted_text or '').strip()}".lower()
    hostname = str(urlparse(str(url or "")).netloc or "").lower()
    if any(marker in combined for marker in ("环境异常", "去验证", "完成验证", "请在微信客户端打开链接", "微信公众平台")):
        return "interactive 材料命中微信验证页，不能视为成功抽取"
    if any(
        marker in combined
        for marker in (
            "just a moment",
            "verify you are human",
            "attention required",
            "checking if the site connection is secure",
            "enable javascript and cookies",
            "cloudflare",
            "challenge-platform",
        )
    ):
        return "interactive 材料命中 Cloudflare / JS challenge，不能视为成功抽取"
    if any(marker in combined for marker in ("登录", "sign in", "log in", "扫码", "受支持的浏览器")) and (
        hostname.endswith("x.com")
        or hostname.endswith("twitter.com")
        or "javascript 不可用" in combined
        or "cookie policy" in combined
    ):
        return "interactive 材料命中登录墙 / 验证墙，不能视为成功抽取"
    if _is_unusable_extracted_material(
        extracted_title=extracted_title,
        extracted_text=extracted_text,
        url=url,
    ) and _meaningful_text_length(extracted_text) < 120:
        return "interactive 材料正文过短且属于噪声页，不能视为成功抽取"
    return None


def _assess_longform_detail_status(*, title: str, body: str, url: str) -> str:
    combined = f"{str(title or '').strip()}\n{str(body or '').strip()}".lower()
    meaningful_length = _meaningful_text_length(body)
    newline_count = str(body or "").count("\n")
    sentence_count = sum(str(body or "").count(marker) for marker in ("。", ".", "!", "?", "！", "？"))
    if not str(body or "").strip():
        return "transcript_missing"
    if any(
        marker in combined
        for marker in (
            "just a moment",
            "verify you are human",
            "attention required",
            "checking if the site connection is secure",
            "cloudflare",
            "环境异常",
            "去验证",
        )
    ):
        return "longform_blocked"
    hostname = str(urlparse(str(url or "")).netloc or "").lower()
    shell_marker_hits = sum(
        1
        for marker in (
            "subscribe",
            "subscribers",
            "share",
            "save",
            "clips",
            "watch later",
            "privacy policy",
            "terms",
            "about press copyright contact us creators advertise developers",
            "about press copyright contact us creators",
            "home shorts subscriptions",
            "赞助",
            "分享",
            "稍后观看",
            "条款",
            "隐私",
            "关于 新闻 版权 与我们联系 创作者 广告 开发者",
            "youtube",
        )
        if marker in combined
    )
    if (hostname.endswith("youtube.com") or hostname.endswith("youtu.be")) and (
        shell_marker_hits >= 2
    ):
        return "transcript_missing"
    if hostname.endswith("youtube.com") or hostname.endswith("youtu.be"):
        description_marker_hits = sum(
            1
            for marker in (
                "点赞",
                "订阅",
                "小铃铛",
                "简介区",
                "description box",
                "in the description",
                "show notes",
                "timestamps below",
                "links below",
            )
            if marker in combined
        )
        # Description-only shells often mix CTA text with a couple of short lines.
        # Real transcripts may mention CTA/description once or twice, but they still
        # have enough sentence density to read like a spoken transcript.
        if (
            description_marker_hits >= 2
            and sentence_count <= 3
            and newline_count <= 2
            and meaningful_length < 160
        ):
            return "transcript_missing"
    if ("transcript" in combined or "字幕" in combined or "逐字稿" in combined) and meaningful_length >= 30:
        return "transcript_ready"
    if sentence_count >= 2 and meaningful_length >= 20:
        return "transcript_ready"
    if newline_count >= 2 and meaningful_length >= 30:
        return "transcript_ready"
    if meaningful_length < 80:
        return "transcript_missing"
    return "transcript_ready"


def _build_extract_success_provenance_updates(*, lane: str, provenance: dict[str, Any]) -> dict[str, Any]:
    updates: dict[str, Any] = {}
    extraction_method = str(provenance.get("extraction_method") or "").strip()
    if extraction_method:
        updates["extraction_method"] = extraction_method
    if lane == "longform_video":
        updates["longform_detail_status"] = str(provenance.get("longform_detail_status") or "transcript_ready").strip()
    return updates


def _embedded_content_is_authoritative(*, inbox_item: dict[str, Any], provenance: dict[str, Any]) -> bool:
    raw_payload = dict(inbox_item.get("raw_payload") or {})
    raw_payload_provenance = dict(raw_payload.get("provenance") or {})
    for payload in (provenance, raw_payload_provenance, raw_payload, inbox_item):
        for key in ("embedded_content_authoritative", "prefer_embedded_content"):
            if _is_truthy_marker(payload.get(key)):
                return True
    return False


def _is_truthy_marker(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value != 0
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "y", "on"}
    return False


def _truncated_url_host(url: str) -> str:
    """Return just the hostname of a URL for logging (no path, no credentials)."""
    if not url:
        return ""
    try:
        return urlparse(url).netloc or url[:30]
    except Exception:
        return url[:30]


def _build_extract_failure_provenance_updates(
    *,
    inbox_item: dict[str, Any],
    error_kind: str,
    error_category: str,
    retry_after_seconds: int,
    max_attempts: int,
) -> dict[str, Any]:
    updates: dict[str, Any] = {
        "last_error_kind": error_kind,
        "last_error_category": error_category,
        "extract_retry_after_seconds": max(int(retry_after_seconds or 0), 0),
        "extract_max_attempts": max(int(max_attempts or 1), 1),
    }
    if _resolve_inbox_lane(inbox_item) == "longform_video":
        if error_kind == "transcript_missing":
            updates["longform_detail_status"] = "transcript_missing"
        elif error_kind == "longform_blocked":
            updates["longform_detail_status"] = "longform_blocked"
    if _requires_vision_extract(inbox_item) and error_kind == "unsupported_vision_extract":
        updates["vision_extract_status"] = "unsupported"
    return updates


def _resolve_inbox_lane(inbox_item: dict[str, Any]) -> str:
    lane = str(inbox_item.get("lane") or "").strip()
    if lane:
        return lane
    source_type = str(inbox_item.get("source_type") or "").strip().lower()
    source_channel = str(inbox_item.get("source_channel") or "").strip().lower()
    url = str(inbox_item.get("url") or "").strip().lower()
    if source_type in LONGFORM_EMBEDDED_TEXT_SOURCE_TYPES or source_type in {
        "youtube_url",
        "longform_video",
        "podcast_audio",
    } or ("youtube.com/" in url or "youtu.be/" in url):
        return "longform_video"
    if source_type == "wiki_bridge":
        return "system_bridge"
    if source_type in {"telegram_url", "telegram_longtext", "telegram_note", "telegram_text", "telegram_image", "telegram_attachment"}:
        return "interactive"
    if source_channel in {"telegram", "webui", "manual", "cli"}:
        return "interactive"
    return "routine"


def _meaningful_text_length(text: str) -> int:
    return sum(1 for char in str(text or "") if not char.isspace() and char not in ",.?!;:，。！？；：-_/|()[]{}")


class LocalizedMaterial(BaseModel):
    title: str
    body: str


def build_material_localization_runner(
    runtime_config: dict[str, Any] | None,
) -> Callable[..., dict[str, str]] | None:
    from services.app.knowledge_pipeline.semantic_triage import (
        _build_structured_triage_runtime,
        _call_structured_triage_model,
    )

    config = dict(runtime_config or {})
    if not str(config.get("qwen_api_key", "") or "").strip():
        return None

    runtime = _build_structured_triage_runtime(config)

    def _runner(*, title: str, body: str, source_type: str) -> dict[str, str]:
        truncated_body = str(body or "")[:MAX_LOCALIZATION_BODY_CHARS]
        localized = _call_structured_triage_model(
            model_cls=LocalizedMaterial,
            schema_name="knowledge_material_localization",
            messages=[
                {
                    "role": "system",
                    "content": (
                        "你是 Solo-Infra 的知识材料本地化器。"
                        "你只做一件事：把材料标题与正文改写成简体中文，保持语义不变。"
                        "专有名词可保留必要英文 token，但整体必须以中文表达。"
                        "输出必须严格符合 JSON schema。"
                    ),
                },
                {
                    "role": "user",
                    "content": (
                        f"source_type: {source_type}\n"
                        f"title: {title}\n"
                        f"body:\n{truncated_body}\n\n"
                        "要求：\n"
                        "1. title 与 body 都输出简体中文。\n"
                        "2. 不要新增事实，不要省略关键约束。\n"
                        "3. 如果原文已经是中文，也按原意平滑整理为中文。"
                    ),
                },
            ],
            runtime=runtime,
        )
        return {
            "title": str(localized.title or "").strip(),
            "body": str(localized.body or "").strip(),
        }

    return _runner


def _needs_material_localization(*, title: str, body: str) -> bool:
    from services.app.knowledge_pipeline.semantic_triage import _text_needs_chinese_localization

    return _text_needs_chinese_localization(str(title or "")) or _text_needs_chinese_localization(
        str(body or "")
    )


def _should_use_embedded_longform_body(inbox_item: dict[str, Any]) -> bool:
    source_type = str(inbox_item.get("source_type") or "").strip().lower()
    raw_content = str(inbox_item.get("raw_content") or "").strip()
    if source_type in LONGFORM_EMBEDDED_TEXT_SOURCE_TYPES:
        return bool(raw_content)
    provenance = dict(inbox_item.get("provenance") or {})
    return bool(provenance.get("longform_input_ready")) and bool(raw_content)


def _requires_vision_extract(inbox_item: dict[str, Any]) -> bool:
    source_type = str(inbox_item.get("source_type") or "").strip().lower()
    if source_type in {"telegram_image", "telegram_attachment"}:
        return True
    provenance = dict(inbox_item.get("provenance") or {})
    return str(provenance.get("attachment_kind") or "").strip().lower() == "image"


def _classify_extract_failure(exc: Exception) -> dict[str, str]:
    extractor_category = str(getattr(exc, "category", "") or "").strip()
    if extractor_category in {"network_timeout", "source_timeout", "unsupported_content", "parser_error"}:
        return {"error_kind": extractor_category, "error_category": extractor_category}
    if isinstance(exc, UnsupportedVisionExtractError):
        return {"error_kind": "unsupported_vision_extract", "error_category": "unsupported_content"}
    if isinstance(exc, BlockedPageError):
        return {"error_kind": "blocked_page", "error_category": "unsupported_content"}
    if isinstance(exc, LongformTranscriptMissingError):
        return {"error_kind": "transcript_missing", "error_category": "unsupported_content"}
    if isinstance(exc, LongformBlockedError):
        return {"error_kind": "longform_blocked", "error_category": "unsupported_content"}

    llm_kind = classify_llm_error_kind(exc)
    if llm_kind in {"timeout", "rate_limit"}:
        category = "network_timeout" if llm_kind == "timeout" else "source_timeout"
        return {"error_kind": category if llm_kind == "timeout" else llm_kind, "error_category": category}

    text = str(exc or "").lower()
    if any(
        hint in text
        for hint in (
            "无法获取网页内容",
            "network error",
            "connection error",
            "connection reset",
            "temporary failure",
        )
    ):
        return {"error_kind": "source_timeout", "error_category": "source_timeout"}
    if any(
        hint in text
        for hint in (
            "unsupported_vision_extract",
            "vision extract not implemented",
            "无法从网页中提取正文",
            "url 提取结果为空",
            "提取结果为空",
            "parser",
            "parse",
            "脚本墙",
            "噪声页",
        )
    ):
        if "vision extract not implemented" in text or "unsupported_vision_extract" in text:
            return {"error_kind": "unsupported_vision_extract", "error_category": "unsupported_content"}
        return {"error_kind": "parser_error", "error_category": "parser_error"}
    if isinstance(exc, ValueError) and any(
        hint in text for hint in ("不支持", "unsupported", "正文为空", "缺少", "blocked", "验证墙")
    ):
        return {"error_kind": "unsupported_content", "error_category": "unsupported_content"}
    return {"error_kind": "worker_bug", "error_category": "worker_bug"}


def _classify_extract_error(exc: Exception) -> str:
    return _classify_extract_failure(exc)["error_kind"]


def _resolve_retry_after_seconds(
    *,
    error_kind: str,
    retry_after_seconds: int,
    timeout_retry_after_seconds: int,
    rate_limit_retry_after_seconds: int,
    error_category: str = "",
) -> int:
    base_retry = max(int(retry_after_seconds or 0), 0)
    if error_kind in {"timeout", "network_timeout", "source_timeout"} or error_category in {
        "network_timeout",
        "source_timeout",
    }:
        return max(base_retry, int(timeout_retry_after_seconds or 0), 1)
    if error_kind == "rate_limit":
        return max(base_retry, int(rate_limit_retry_after_seconds or 0), 1)
    return base_retry


def _resolve_max_attempts(*, error_kind: str, max_attempts: int, error_category: str = "") -> int:
    base_attempts = max(int(max_attempts or 1), 1)
    if error_kind == "unsupported_vision_extract":
        return 1
    if error_kind in {"timeout", "network_timeout", "source_timeout", "rate_limit"} or error_category in {
        "network_timeout",
        "source_timeout",
    }:
        return max(base_attempts, 8)
    if error_category in {"unsupported_content", "parser_error"}:
        return min(base_attempts, 2)
    return base_attempts
