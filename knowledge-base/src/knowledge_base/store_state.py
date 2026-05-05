"""知识库存储：外部轮询状态 helper。"""

import sqlite3

def get_telegram_state(conn: sqlite3.Connection, key: str) -> str | None:
    """
    读取 Telegram 轮询状态。

    参数：
        conn: SQLite 连接
        key: 状态键名

    返回：
        状态值，不存在则返回 None
    """
    cursor = conn.execute("SELECT value FROM telegram_state WHERE key = ?", (key,))
    row = cursor.fetchone()
    return row[0] if row else None

def set_telegram_state(conn: sqlite3.Connection, key: str, value: str) -> None:
    """
    写入 Telegram 轮询状态。

    参数：
        conn: SQLite 连接
        key: 状态键名
        value: 状态值
    """
    conn.execute(
        "INSERT OR REPLACE INTO telegram_state (key, value) VALUES (?, ?)",
        (key, value),
    )
    conn.commit()

def get_freshrss_state(conn: sqlite3.Connection, key: str) -> str | None:
    """读取 FreshRSS 轮询状态。"""
    cursor = conn.execute("SELECT value FROM freshrss_state WHERE key = ?", (key,))
    row = cursor.fetchone()
    return row[0] if row else None

def set_freshrss_state(conn: sqlite3.Connection, key: str, value: str) -> None:
    """写入 FreshRSS 轮询状态。"""
    conn.execute(
        "INSERT OR REPLACE INTO freshrss_state (key, value) VALUES (?, ?)",
        (key, value),
    )
    conn.commit()

__all__ = ['get_telegram_state', 'set_telegram_state', 'get_freshrss_state', 'set_freshrss_state']
