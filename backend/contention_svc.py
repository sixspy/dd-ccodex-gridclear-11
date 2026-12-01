"""争用段：闭市改点互斥（gridclear-11）。

曲线班唯一写口入场锁。抢到者才许落正式曲线；
第二路（抢锁失败者）只记争用痕，正式曲线栏禁落。
"""
from __future__ import annotations

import sqlite3

from fastapi import HTTPException

from db import now_iso, write_audit

BID_EDIT_LOCK_KEY = "闭市改点互斥"
BID_EDIT_LOCK_TTL = 300


def ensure_bid_edit_mutex(conn: sqlite3.Connection, user: str, period_id: int) -> None:
    """在调用方事务内抢占「闭市改点互斥」。

    锁被他人持有：只写争用痕并提交（正式曲线栏禁落），随即 409。
    锁空闲或自持：落锁/续期，随调用方事务一并提交。
    """
    row = conn.execute(
        "SELECT holder FROM row_locks WHERE lock_key=?", (BID_EDIT_LOCK_KEY,)
    ).fetchone()
    if row and row["holder"] != user:
        write_audit(
            conn,
            user,
            "争用失败",
            BID_EDIT_LOCK_KEY,
            {"holder": row["holder"], "period_id": period_id},
        )
        conn.commit()  # 只落争用痕
        raise HTTPException(409, "闭市改点互斥：他人正在改点，本次只记争用痕")
    conn.execute(
        """INSERT INTO row_locks(lock_key,holder,acquired_at,ttl_seconds)
           VALUES (?,?,?,?)
           ON CONFLICT(lock_key) DO UPDATE SET holder=excluded.holder,
             acquired_at=excluded.acquired_at, ttl_seconds=excluded.ttl_seconds""",
        (BID_EDIT_LOCK_KEY, user, now_iso(), BID_EDIT_LOCK_TTL),
    )


def bid_edit_lock_holder(conn: sqlite3.Connection) -> str | None:
    row = conn.execute(
        "SELECT holder FROM row_locks WHERE lock_key=?", (BID_EDIT_LOCK_KEY,)
    ).fetchone()
    return row["holder"] if row else None
