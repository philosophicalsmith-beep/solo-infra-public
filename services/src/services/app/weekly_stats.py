"""周报统计查询 Service — 从 fact_store 聚合过去 N 天的 InfoStream 运行数据。"""

import sqlite3
from pathlib import Path


def get_judgment_stats(db_path: str, days: int = 7) -> dict:
    """从 fact_store_snapshot 模块导入以获取判断回溯统计。"""
    path = Path(db_path).expanduser()
    if not path.exists():
        return {}
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    try:
        row = conn.execute(
            "SELECT COUNT(*) AS total, "
            "COALESCE(SUM(CASE WHEN review_result = 'confirmed' THEN 1 ELSE 0 END), 0) AS confirmed, "
            "COALESCE(SUM(CASE WHEN review_result = 'overrated' THEN 1 ELSE 0 END), 0) AS overrated, "
            "COALESCE(SUM(CASE WHEN review_result = 'underrated' THEN 1 ELSE 0 END), 0) AS underrated, "
            "COALESCE(SUM(CASE WHEN review_result = 'no_followup' THEN 1 ELSE 0 END), 0) AS no_followup, "
            "COALESCE(SUM(CASE WHEN status = 'pending' AND review_after <= datetime('now') THEN 1 ELSE 0 END), 0) AS pending_overdue "
            "FROM judgment_log WHERE created_at >= datetime('now', ? || ' days')",
            (str(-days),),
        ).fetchone()
        return dict(row) if row else {}
    finally:
        conn.close()


def get_weekly_stats(db_path: str, days: int = 7) -> dict:
    """查询过去 N 天的 InfoStream 运行统计。

    返回:
        {
            "days": int,
            "briefing_runs": [{"skill": str, "count": int}, ...],
            "total_articles_pushed": int,
            "total_events": int,
            "top_events": [{"event_id": str, "title": str, "cluster_size": int, "created_at": str}, ...],
        }
    """
    path = Path(db_path).expanduser()
    if not path.exists():
        return {"days": days, "briefing_runs": [], "total_articles_pushed": 0, "total_events": 0, "top_events": []}

    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    try:
        # 简报运行次数（按 skill 分组）
        briefing_runs = [
            {"skill": row["skill"], "count": row["cnt"]}
            for row in conn.execute(
                "SELECT skill, COUNT(*) AS cnt FROM published_runs "
                "WHERE created_at >= datetime('now', ? || ' days') GROUP BY skill ORDER BY cnt DESC",
                (str(-days),),
            )
        ]

        # 推送文章总数（去重）
        row = conn.execute(
            "SELECT COUNT(DISTINCT article_id) AS cnt FROM pushed_articles "
            "WHERE pushed_at >= datetime('now', ? || ' days')",
            (str(-days),),
        ).fetchone()
        total_articles_pushed = row["cnt"] if row else 0

        # 事件总数 + Top 5
        row = conn.execute(
            "SELECT COUNT(DISTINCT event_id) AS cnt FROM event_clusters "
            "WHERE created_at >= datetime('now', ? || ' days')",
            (str(-days),),
        ).fetchone()
        total_events = row["cnt"] if row else 0

        top_events = [
            {
                "event_id": r["event_id"],
                "title": r["title"],
                "cluster_size": r["cluster_size"],
                "created_at": r["created_at"],
            }
            for r in conn.execute(
                "SELECT event_id, title, MAX(cluster_size) AS cluster_size, MIN(created_at) AS created_at "
                "FROM event_clusters WHERE created_at >= datetime('now', ? || ' days') "
                "GROUP BY title ORDER BY cluster_size DESC LIMIT 5",
                (str(-days),),
            )
        ]

        return {
            "days": days,
            "briefing_runs": briefing_runs,
            "total_articles_pushed": total_articles_pushed,
            "total_events": total_events,
            "top_events": top_events,
        }
    finally:
        conn.close()
