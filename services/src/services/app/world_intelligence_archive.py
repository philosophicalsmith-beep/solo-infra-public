"""Week/month archive export hooks for world intelligence wiki sink."""

from __future__ import annotations


from services.app.world_intelligence_ingest import connect_world_intelligence_db, init_world_intelligence_tables
from services.app.world_intelligence_models import iso_week_bucket, month_bucket


def export_world_intelligence_archive(db_path: str, *, period_type: str, period_key: str) -> dict:
    init_world_intelligence_tables(db_path)
    with connect_world_intelligence_db(db_path) as conn:
        if period_type == "week":
            rows = conn.execute(
                """
                SELECT event_id, title_cn, main_category, importance_judgement, rank_tuple_json, why_included, window_end, window_bucket_week
                FROM world_intel_events
                WHERE window_bucket_week = ? OR COALESCE(window_bucket_week, '') = ''
                ORDER BY created_at DESC
                """,
                (period_key,),
            ).fetchall()
        elif period_type == "month":
            rows = conn.execute(
                """
                SELECT event_id, title_cn, main_category, importance_judgement, rank_tuple_json, why_included, window_end, window_bucket_month
                FROM world_intel_events
                WHERE window_bucket_month = ? OR COALESCE(window_bucket_month, '') = ''
                ORDER BY created_at DESC
                """,
                (period_key,),
            ).fetchall()
        else:
            raise ValueError("period_type must be week or month")
    events = [
        {
            "event_id": row[0],
            "title_cn": row[1],
            "main_category": row[2],
            "importance_judgement": row[3],
            "rank_tuple_json": row[4],
            "why_included": row[5],
        }
        for row in rows
        if _resolve_bucket(period_type=period_type, bucket_value=row[7], window_end=row[6]) == period_key
    ]
    category_counts: dict[str, int] = {}
    for event in events:
        category_counts[event["main_category"]] = category_counts.get(event["main_category"], 0) + 1
    return {
        "status": "ok",
        "period_type": period_type,
        "period_key": period_key,
        "top_events": events[:20],
        "category_counts": category_counts,
        "summary_hook": {
            "headline_candidates": [item["title_cn"] for item in events[:5]],
        },
    }


def _resolve_bucket(*, period_type: str, bucket_value: str, window_end: str) -> str:
    normalized_bucket = str(bucket_value or "").strip()
    if normalized_bucket:
        return normalized_bucket
    if period_type == "week":
        return iso_week_bucket(str(window_end or ""))
    return month_bucket(str(window_end or ""))
