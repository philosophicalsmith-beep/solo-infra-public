"""判断回溯 Service — 定期检查到期待回溯的 judgment_log 条目，验证当初的判断是否准确。

MVP 阶段的回溯策略：
1. 查询到期待回溯的记录（review_after 已到，status = pending）
2. 对每条记录：从 ingested_articles 获取原文标题
3. 查 event_clusters 表中最近 3 天是否有标题相似的新事件
4. 如果有 → confirmed；如果没有 → no_followup
5. 写回结果
"""

import sqlite3
from pathlib import Path


def _normalized_tokens(text: str) -> set[str]:
    import re

    text = text.lower()
    tokens = set(re.split(r"[\s/，。！？、：；\"'()（）\[\]{}/\\|·\-]+", text))
    tokens.discard("")
    stop = {"the", "a", "an", "of", "in", "to", "for", "is", "on", "at", "and", "with", "by"}
    return tokens - stop


def _set_jaccard(a: set, b: set) -> float:
    if not a and not b:
        return 0.0
    return len(a & b) / max(len(a | b), 1)


_SIMILARITY_THRESHOLD = 0.6


def _load_fact_db_path() -> str:
    """从环境变量加载事实数据库路径，与主 runtime 配置保持一致。

    主配置使用 ~/.solo-infra/fact/solo_agent.db（见 config.py）。
    """
    import os
    from pathlib import Path

    default_path = str(Path.home() / ".solo-infra" / "fact" / "solo_agent.db")
    return os.getenv("SOLO_AGENT_FACT_DB", default_path)


def _get_article_title(db_path: str, entity_id: str) -> str:
    """从 ingested_articles 获取文章标题。"""
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    row = conn.execute(
        "SELECT title FROM ingested_articles WHERE article_id = ?",
        (entity_id,),
    ).fetchone()
    conn.close()
    return row["title"] if row and row["title"] else ""


def _check_followup_exists(db_path: str, title: str) -> tuple[bool, str]:
    """查 event_clusters 表中最近 3 天是否有标题相似的新事件。"""
    target_tokens = _normalized_tokens(title)
    if not target_tokens:
        return False, ""

    conn = sqlite3.connect(db_path)
    rows = conn.execute(
        "SELECT title FROM event_clusters "
        "WHERE created_at >= datetime('now', '-3 days') AND title != ?",
        (title,),
    ).fetchall()
    conn.close()

    for row in rows:
        t = row[0] if isinstance(row, (list, tuple)) else row["title"]
        if t == title:
            continue
        sim = _set_jaccard(target_tokens, _normalized_tokens(t))
        if sim >= _SIMILARITY_THRESHOLD:
            return True, f"找到相似事件: {t} (相似度: {sim:.2f})"
    return False, "最近 3 天无相关后续报道"


def get_pending_judgment_reviews(db_path: str) -> list[dict]:
    """查询到期待回溯的记录（review_after 已到 + status = pending）。"""
    conn = sqlite3.connect(str(Path(db_path).expanduser()))
    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        "SELECT id, entity_type, entity_id, judgment, score, review_after "
        "FROM judgment_log WHERE status = 'pending' AND review_after <= datetime('now') "
        "ORDER BY review_after ASC LIMIT 50"
    ).fetchall()
    results = [dict(row) for row in rows]
    conn.close()
    return results


def update_judgment_review(db_path: str, judgment_id: int, result: str, note: str) -> None:
    """写回回溯结果。"""
    conn = sqlite3.connect(str(Path(db_path).expanduser()))
    conn.execute(
        "UPDATE judgment_log SET review_result = ?, review_note = ?, "
        "reviewed_at = datetime('now'), status = 'reviewed' "
        "WHERE id = ?",
        (result, note, judgment_id),
    )
    conn.commit()
    conn.close()


def execute(db_path: str | None = None) -> dict:
    """执行回溯检查。

    返回:
        {
            "total_reviewed": int,
            "confirmed": int,
            "no_followup": int,
            "results": [{"id": int, "entity_id": str, "score": float, "result": str, "note": str}, ...]
        }
    """
    if db_path is None:
        db_path = _load_fact_db_path()

    pending = get_pending_judgment_reviews(db_path)
    if not pending:
        return {"total_reviewed": 0, "confirmed": 0, "no_followup": 0, "results": []}

    results = []
    confirmed_count = 0
    no_followup_count = 0

    for entry in pending:
        entity_id = entry["entity_id"]
        title = _get_article_title(db_path, entity_id)
        if not title:
            update_judgment_review(db_path, entry["id"], "no_followup", "文章标题缺失")
            results.append({"id": entry["id"], "entity_id": entity_id, "result": "no_followup", "note": "文章标题缺失"})
            no_followup_count += 1
            continue

        has_followup, note = _check_followup_exists(db_path, title)
        result = "confirmed" if has_followup else "no_followup"
        update_judgment_review(db_path, entry["id"], result, note)
        results.append({
            "id": entry["id"],
            "entity_id": entity_id,
            "score": entry.get("score"),
            "result": result,
            "note": note,
        })
        if result == "confirmed":
            confirmed_count += 1
        else:
            no_followup_count += 1

    return {
        "total_reviewed": len(results),
        "confirmed": confirmed_count,
        "no_followup": no_followup_count,
        "results": results,
    }


if __name__ == "__main__":
    import json

    print(f"[judgment_review] 启动回溯检查 ({Path(__file__).name})")
    db_path = _load_fact_db_path()
    print(f"[judgment_review] 数据库路径: {db_path}")
    result = execute(db_path)
    print(f"[judgment_review] 回溯结果: {json.dumps(result, ensure_ascii=False)}")

    if result["total_reviewed"] > 0:
        accuracy = f"{result['confirmed']}/{result['total_reviewed']} ({100 * result['confirmed'] / result['total_reviewed']:.0f}%)" if result['total_reviewed'] > 0 else "N/A"
        print(f"[judgment_review] 判断准确率: {accuracy}")
    else:
        print("[judgment_review] 无到期待回溯的记录")
