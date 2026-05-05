"""Import staged markdown archives from NAS into the knowledge base."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import shutil
from typing import Any

import sqlite3

from knowledge_base.chunker import chunk_text
from knowledge_base.embedder import embed_texts, resolve_embedding_runtime_settings
from knowledge_base.store import document_exists, save_document


def poll_staging_import(
    conn: sqlite3.Connection,
    collection: Any,
    config: dict,
    *,
    inbox_path: str | None = None,
    processed_path: str | None = None,
    failed_path: str | None = None,
    metadata_overrides: dict | None = None,
    receipts_path: str | None = None,
) -> dict:
    """Scan the staging inbox and import markdown archives into the KB."""
    inbox_path = inbox_path or config.get("staging_inbox_path", "")
    if not inbox_path:
        print("[Staging] 未配置 staging inbox，跳过")
        return {"imported": 0, "skipped": 0, "failed": 0}

    inbox_dir = Path(inbox_path).expanduser()
    processed_dir = Path(processed_path or config["staging_processed_path"]).expanduser()
    failed_dir = Path(failed_path or config["staging_failed_path"]).expanduser()

    if not inbox_dir.exists():
        print(f"[Staging] Inbox 不存在，跳过: {inbox_dir}")
        return {"imported": 0, "skipped": 0, "failed": 0}

    processed_dir.mkdir(parents=True, exist_ok=True)
    failed_dir.mkdir(parents=True, exist_ok=True)
    receipt_dir = Path(receipts_path).expanduser() if receipts_path else None
    if receipt_dir:
        receipt_dir.mkdir(parents=True, exist_ok=True)

    imported = 0
    skipped = 0
    failed = 0
    per_run: dict[str, dict] = {}
    normalized_items: list[dict] = []

    for file_path in sorted(inbox_dir.glob("*.md")):
        metadata: dict = {}
        body = ""
        try:
            metadata, body = parse_staging_markdown(file_path)
            metadata = _merge_metadata(metadata, metadata_overrides or {})
            title = metadata.get("title") or file_path.stem
            url = metadata.get("url", "")
            tags = _normalize_tags(metadata.get("tags", []))
            content_hash = hashlib.sha256(body.encode("utf-8")).hexdigest()
            run_id = str(metadata.get("run_id", "") or "").strip()
            receipt_entry = _get_receipt_entry(per_run, run_id)
            normalized_item = _build_normalized_item(
                file_path=file_path,
                metadata=metadata,
                body=body,
                content_hash=content_hash,
            )

            if url and document_exists(conn, url=url):
                print(f"[Staging] URL 已存在，跳过: {url}")
                _move(file_path, processed_dir / file_path.name)
                skipped += 1
                normalized_item["status"] = "skipped"
                normalized_items.append(normalized_item)
                receipt_entry["skipped"] += 1
                receipt_entry["files"].append(file_path.name)
                continue

            if document_exists(conn, content_hash=content_hash):
                print(f"[Staging] 内容已存在，跳过: {file_path.name}")
                _move(file_path, processed_dir / file_path.name)
                skipped += 1
                normalized_item["status"] = "skipped"
                normalized_items.append(normalized_item)
                receipt_entry["skipped"] += 1
                receipt_entry["files"].append(file_path.name)
                continue

            chunks = chunk_text(body)
            if not chunks:
                raise ValueError("正文为空，无法分块")

            embedding_settings = resolve_embedding_runtime_settings(config)
            embeddings = embed_texts(
                chunks,
                api_key=embedding_settings["api_key"],
                model=embedding_settings["model"],
                base_url=embedding_settings["base_url"],
                provider=embedding_settings.get("provider"),
            )

            doc = {
                "title": title,
                "url": url,
                "source_type": str(metadata.get("source_type", "daily_briefing_archive") or "daily_briefing_archive"),
                "content_hash": content_hash,
                "tags": tags,
                "metadata": _build_document_metadata(metadata),
            }
            document_id = save_document(
                conn,
                collection,
                doc,
                chunks,
                embeddings,
                archive_path=config.get("archive_documents_path", ""),
                original_content=body,
            )
            _move(file_path, processed_dir / file_path.name)
            imported += 1
            normalized_item["status"] = "imported"
            normalized_item["document_id"] = document_id
            normalized_item["content"] = body
            normalized_item["metadata"] = dict(metadata)
            normalized_items.append(normalized_item)
            receipt_entry["imported"] += 1
            receipt_entry["files"].append(file_path.name)
        except Exception as exc:
            print(f"[Staging] 导入失败: {file_path.name} - {exc}")
            _move(file_path, failed_dir / file_path.name)
            failed += 1
            failed_hash = hashlib.sha256(body.encode("utf-8")).hexdigest() if body else ""
            normalized_items.append(
                _build_normalized_item(
                    file_path=file_path,
                    metadata=metadata,
                    body=body,
                    content_hash=failed_hash,
                    status="failed",
                )
            )
            run_id = str(metadata.get("run_id", "") or "").strip()
            receipt_entry = _get_receipt_entry(per_run, run_id)
            receipt_entry["failed"] += 1
            receipt_entry["files"].append(file_path.name)

    receipt_records = _write_import_receipts(receipt_dir, per_run)

    print(f"[Staging] 扫描完成 | 导入: {imported} | 跳过: {skipped} | 失败: {failed}")
    return {
        "imported": imported,
        "skipped": skipped,
        "failed": failed,
        "normalized_items": normalized_items,
        "receipt_count": len(receipt_records),
        "receipts": receipt_records,
    }


def parse_staging_markdown(file_path: str | Path) -> tuple[dict, str]:
    """Parse simple YAML-like frontmatter followed by markdown body."""
    text = Path(file_path).read_text(encoding="utf-8")
    if not text.startswith("---\n"):
        return {}, text

    end_marker = "\n---\n"
    end_index = text.find(end_marker, 4)
    if end_index == -1:
        return {}, text

    frontmatter = text[4:end_index]
    body = text[end_index + len(end_marker):].lstrip()
    metadata = _parse_frontmatter(frontmatter)
    return metadata, body


def _parse_frontmatter(frontmatter: str) -> dict:
    metadata: dict[str, object] = {}
    current_list_key: str | None = None

    for raw_line in frontmatter.splitlines():
        line = raw_line.rstrip()
        if not line:
            continue
        if line.startswith("  - ") and current_list_key:
            existing = metadata.get(current_list_key)
            if not isinstance(existing, list):
                existing = []
                metadata[current_list_key] = existing
            existing.append(_strip_scalar(line[4:]))
            continue

        current_list_key = None
        if ":" not in line:
            continue
        key, value = line.split(":", 1)
        key = key.strip()
        value = value.strip()
        if not value:
            metadata[key] = []
            current_list_key = key
            continue
        metadata[key] = _strip_scalar(value)

    return metadata


def _strip_scalar(value: str) -> str:
    stripped = value.strip()
    if stripped.startswith('"') and stripped.endswith('"'):
        stripped = stripped[1:-1].replace('\\"', '"').replace("\\\\", "\\")
    return stripped


def _normalize_tags(tags: list[str] | str) -> list[str]:
    if isinstance(tags, list):
        return [str(tag).strip() for tag in tags if str(tag).strip()]
    if isinstance(tags, str) and tags.strip():
        return [tags.strip()]
    return []


def _build_document_metadata(metadata: dict) -> dict:
    """提取 staging frontmatter 里的扩展元数据，落入 KB 元数据层。"""
    preserved_keys = (
        "score",
        "ai_category",
        "archive_reason",
        "authority_level",
        "source_skill",
        "source_type",
        "run_id",
        "source_run_ids",
        "promotion_status",
        "staging_lane",
        "watchlist_set",
        "page_slug",
        "channel_name",
        "channel_id",
        "discovery_source",
        "video_id",
        "transcript_language",
        "qwen_base_url",
        "qwen_model",
        "qwen_timeout_seconds",
        "learning_value",
        "archive_value",
        "brief_generation_mode",
        "brief_fallback_reason",
        "event_signal_summary",
        "time_sensitivity",
        "event_entities",
    )
    document_metadata = {
        "staging_title": metadata.get("title", ""),
        "staging_tags": _normalize_tags(metadata.get("tags", [])),
    }

    for key in preserved_keys:
        value = metadata.get(key)
        if value in (None, "", []):
            continue
        if key == "score":
            try:
                value = int(str(value))
            except (TypeError, ValueError):
                pass
        document_metadata[key] = value

    return document_metadata


def _merge_metadata(metadata: dict, overrides: dict) -> dict:
    merged = dict(metadata)
    for key, value in overrides.items():
        if value in (None, "", []):
            continue
        merged[key] = value
    return merged


def _build_normalized_item(
    *,
    file_path: Path,
    metadata: dict,
    body: str,
    content_hash: str,
    status: str = "normalized",
) -> dict:
    return {
        "title": str(metadata.get("title") or file_path.stem),
        "url": str(metadata.get("url", "") or ""),
        "source_type": str(metadata.get("source_type", "daily_briefing_archive") or "daily_briefing_archive"),
        "content_hash": str(content_hash or ""),
        "run_id": str(metadata.get("run_id", "") or ""),
        "body_chars": len(body or ""),
        "tags": _normalize_tags(metadata.get("tags", [])),
        "status": status,
        "provenance": {
            "file_name": file_path.name,
            "file_path": str(file_path),
        },
    }


def _get_receipt_entry(per_run: dict[str, dict], run_id: str) -> dict:
    normalized_run_id = run_id or "unknown-run"
    entry = per_run.setdefault(
        normalized_run_id,
        {
            "run_id": normalized_run_id,
            "imported": 0,
            "skipped": 0,
            "failed": 0,
            "files": [],
        },
    )
    return entry


def _write_import_receipts(receipt_dir: Path | None, per_run: dict[str, dict]) -> list[dict]:
    if receipt_dir is None:
        return []

    records: list[dict] = []
    for run_id, payload in sorted(per_run.items()):
        receipt_payload = {
            "run_id": run_id,
            "imported": int(payload.get("imported", 0) or 0),
            "skipped": int(payload.get("skipped", 0) or 0),
            "failed": int(payload.get("failed", 0) or 0),
            "file_count": len(payload.get("files", [])),
            "files": list(payload.get("files", [])),
        }
        receipt_path = receipt_dir / f"{run_id}.json"
        receipt_path.write_text(
            json.dumps(receipt_payload, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        records.append(
            {
                **receipt_payload,
                "receipt_path": str(receipt_path),
            }
        )
    return records


def _move(source: Path, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        target.unlink()
    shutil.move(str(source), str(target))
