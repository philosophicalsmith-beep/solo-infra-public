"""Natural-language quick capture helpers for TaskForge."""

from __future__ import annotations

from datetime import datetime, timedelta
import re

from services.taskforge.store import create_inbox_item, create_project, create_task


def parse_capture_input(text: str, *, now: datetime | None = None, default_kind: str = "task") -> dict:
    """Parse a short natural-language capture input into structured fields."""
    normalized = str(text or "").strip()
    if not normalized:
        raise ValueError("capture 文本不能为空")
    current = (now or datetime.now().astimezone()).replace(microsecond=0)
    kind = _detect_kind(normalized, default_kind=default_kind)
    priority = _extract_priority(normalized)
    due_date = _extract_due_date(normalized, now=current)
    project_hint = _extract_project_hint(normalized)
    tags = _extract_tags(normalized)
    cleaned = _strip_capture_markers(normalized)
    title = cleaned
    if project_hint:
        title = title.replace(f"@{project_hint}", "").strip()
    if not title:
        raise ValueError("capture 解析后标题为空")
    return {
        "kind": kind,
        "title": title,
        "priority": priority,
        "due_date": due_date,
        "project_hint": project_hint,
        "tags": tags,
        "raw_text": normalized,
    }


def execute_capture(
    db_path: str,
    *,
    text: str,
    default_kind: str = "task",
    now: datetime | None = None,
) -> dict:
    """Parse and execute one capture input."""
    parsed = parse_capture_input(text, now=now, default_kind=default_kind)
    kind = parsed["kind"]
    if kind == "project":
        created = create_project(
            db_path,
            name=parsed["title"],
            priority=parsed["priority"],
            target_date=parsed["due_date"] or None,
            description=f"来自 quick capture: {parsed['raw_text']}",
            now=now,
        )
        return {"kind": kind, "parsed": parsed, "project": created}
    if kind == "inbox":
        created_inbox = create_inbox_item(
            db_path,
            title=parsed["title"],
            priority=parsed["priority"],
            project_hint=parsed["project_hint"],
            source_type="quick_capture",
            source_ref=parsed["raw_text"],
            now=now,
        )
        return {"kind": kind, "parsed": parsed, "inbox_item": created_inbox}
    created_task = create_task(
        db_path,
        title=parsed["title"],
        priority=parsed["priority"],
        due_date=parsed["due_date"] or None,
        tags=parsed.get("tags", ""),
        source_type="quick_capture",
        source_ref=parsed["raw_text"],
        now=now,
    )
    return {"kind": kind, "parsed": parsed, "task": created_task}


def _detect_kind(text: str, *, default_kind: str) -> str:
    lowered = text.lower()
    if lowered.startswith("项目:") or lowered.startswith("项目："):
        return "project"
    if lowered.startswith("收件箱:") or lowered.startswith("收件箱：") or lowered.startswith("inbox:"):
        return "inbox"
    if lowered.startswith("任务:") or lowered.startswith("任务：") or lowered.startswith("task:"):
        return "task"
    return str(default_kind or "task").strip() or "task"


def _extract_priority(text: str) -> str:
    match = re.search(r"\b(P[0-3])\b", text, flags=re.IGNORECASE)
    if match:
        return match.group(1).upper()
    if any(word in text for word in ("紧急", "马上", "立刻")):
        return "P0"
    if any(word in text for word in ("高优先级", "优先", "重点")):
        return "P1"
    if "低优先级" in text:
        return "P3"
    return "P2"


def _extract_due_date(text: str, *, now: datetime) -> str:
    explicit = re.search(r"\b(\d{4}-\d{2}-\d{2})\b", text)
    if explicit:
        return explicit.group(1)
    current_date = now.date()
    if "今天" in text:
        return current_date.isoformat()
    if "明天" in text:
        return (current_date + timedelta(days=1)).isoformat()
    if "后天" in text:
        return (current_date + timedelta(days=2)).isoformat()
    weekday_match = re.search(r"下周([一二三四五六日天])", text)
    if weekday_match:
        weekday_map = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "日": 7, "天": 7}
        target = weekday_map[weekday_match.group(1)]
        base = current_date + timedelta(days=(7 - current_date.isoweekday()) + target)
        return base.isoformat()
    return ""


def _extract_project_hint(text: str) -> str:
    match = re.search(r"@([^\s]+)", text)
    return match.group(1).strip() if match else ""


def _extract_tags(text: str) -> str:
    """从文本中提取 #tag 标签，返回逗号分隔字符串。"""
    matches = re.findall(r"#([^\s#]+)", text)
    return ",".join(t.strip() for t in matches if t.strip())


def _strip_capture_markers(text: str) -> str:
    cleaned = re.sub(r"^(任务|项目|收件箱|inbox|task)[:：]\s*", "", text, flags=re.IGNORECASE)
    cleaned = re.sub(r"\bP[0-3]\b", "", cleaned, flags=re.IGNORECASE)
    cleaned = cleaned.replace("今天", "").replace("明天", "").replace("后天", "")
    cleaned = re.sub(r"下周[一二三四五六日天]", "", cleaned)
    cleaned = re.sub(r"\b\d{4}-\d{2}-\d{2}\b", "", cleaned)
    # 清除 #tag 标记
    cleaned = re.sub(r"#[^\s#]+", "", cleaned)
    return " ".join(cleaned.split()).strip(" ：:,-")
