"""WealthPulse 简报持仓标记辅助。

先保持职责克制：
1. 从 shared fact DB 读取 active holdings
2. 为文章列表补充持仓命中字段
3. 不直接改 briefing 主流程
"""

from __future__ import annotations

from services.wealthpulse.news_linker import annotate_article_holding_mentions
from services.wealthpulse.store import list_holdings


def annotate_articles_with_portfolio_mentions(
    db_path: str,
    articles: list[dict],
    *,
    account: str = "",
    status: str = "active",
) -> list[dict]:
    """为文章列表补充 portfolio mention 字段。"""
    holdings = list_holdings(db_path, status=status, account=account, limit=max(len(articles) * 5, 20))
    enriched: list[dict] = []
    for article in articles:
        enriched.append(annotate_article_holding_mentions(article, holdings))
    return enriched
