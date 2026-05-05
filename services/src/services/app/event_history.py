"""跨日期事件追踪 Service — 查询已推送的历史事件中与当前标题相似的记录。

event_id 的 hash 部分基于单次 run 的代表文章生成，不能精确匹配。
因此使用标题字符级相似度做模糊匹配。
"""

import sqlite3
from datetime import datetime, timedelta
from pathlib import Path
import re


WORD_RE = re.compile(r"[a-z0-9_]+")
CJK_RE = re.compile(r"[\u4e00-\u9fff]+")


def _normalized_tokens(text: str) -> set[str]:
    """简单分词：英文按单词，中文按双字片段切分，并去除常见停用词。"""
    text = text.lower()
    tokens = set(WORD_RE.findall(text))
    for chunk in CJK_RE.findall(text):
        if len(chunk) == 1:
            tokens.add(chunk)
            continue
        tokens.update(chunk[index : index + 2] for index in range(len(chunk) - 1))
    stop = {"the", "a", "an", "of", "in", "to", "for", "is", "on", "at", "and", "with", "by"}
    return tokens - stop


def _set_jaccard(a: set, b: set) -> float:
    if not a and not b:
        return 0.0
    return len(a & b) / max(len(a | b), 1)


_SIMILARITY_THRESHOLD = 0.4


def find_related_historical_events(
    db_path: str,
    event_titles: list[str],
    exclude_run_id: str,
    lookback_days: int = 14,
    now: datetime | None = None,
) -> dict[str, list[dict]]:
    """查找与给定标题相似的历史事件。

    参数:
        db_path: fact_store 数据库路径
        event_titles: 当前待发布文章的事件标题列表
        exclude_run_id: 当前 run_id（排除本次 run 的记录）
        lookback_days: 回溯天数
        now: 当前时间（测试注入用），默认 datetime.now()

    返回:
        {event_title: [{"title": ..., "created_at": ..., "run_id": ...}, ...]}
    """
    path = Path(db_path).expanduser()
    if not path.exists():
        return {title: [] for title in event_titles}

    if now is None:
        now = datetime.now(tz=None)
    cutoff = (now - timedelta(days=lookback_days)).strftime("%Y-%m-%d %H:%M:%S")

    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(
            "SELECT event_id, title, created_at, run_id "
            "FROM event_clusters "
            "WHERE pushed_at != '' AND pushed_at IS NOT NULL "
            "AND run_id != ? AND created_at >= ? "
            "ORDER BY created_at ASC",
            (exclude_run_id, cutoff),
        ).fetchall()
    finally:
        conn.close()

    # 去重：同一 event_id 只保留一条（最早推送）
    events_by_id: dict[str, dict] = {}
    for row in rows:
        eid = row["event_id"]
        if eid not in events_by_id:
            events_by_id[eid] = {
                "title": row["title"],
                "created_at": row["created_at"],
                "run_id": row["run_id"],
            }

    unique_events = list(events_by_id.values())

    result: dict[str, list[dict]] = {}
    for title in event_titles:
        title_tokens = _normalized_tokens(title)
        matches = []
        for event in unique_events:
            similarity = _set_jaccard(title_tokens, _normalized_tokens(event["title"]))
            if similarity >= _SIMILARITY_THRESHOLD and title != event["title"]:
                event_with_score = dict(event)
                event_with_score["similarity"] = round(similarity, 3)
                matches.append(event_with_score)
        # 按时间倒序（最近的在前），取前 5 条
        matches.sort(key=lambda x: x["created_at"], reverse=True)
        result[title] = matches[:5]

    return result
