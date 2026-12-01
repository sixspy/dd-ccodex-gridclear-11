"""申报曲线服务：曲线查询与唯一改点写口（gridclear-11 甲路）。

正确性口径（甲路，不混用乙路影子匣）：
闭市态校验与曲线改点同事务；交易日已关闭则整笔失败回滚，
正式曲线点零增、审计与曲线版本零残留。曲线班禁旁门写口。
"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from auth import AuthHeader, require_trader_or_dispatcher, require_user
from contention_svc import bid_edit_lock_holder, ensure_bid_edit_mutex
from db import connect, now_iso, write_audit, write_history

router = APIRouter(tags=["bids"])

DAY_CLOSED = "已关闭"


class BidSegmentIn(BaseModel):
    period_id: int
    unit_code: str
    segment_no: int
    price_yuan_mwh: float
    quantity_mwh: float


def _period_day(conn, period_id: int):
    return conn.execute(
        """SELECT dp.id, md.trade_date, md.market_status
           FROM delivery_periods dp
           JOIN market_days md ON md.id=dp.market_day_id
           WHERE dp.id=?""",
        (period_id,),
    ).fetchone()


@router.get("/api/market/bids/{period_id}")
def bids_for_period(period_id: int, authorization: AuthHeader):
    require_user(authorization)
    with connect() as conn:
        per = _period_day(conn, period_id)
        if not per:
            raise HTTPException(404, "交割时段不存在")
        rows = conn.execute(
            """SELECT bs.*, gu.unit_name, gu.fuel_type
               FROM bid_segments bs
               JOIN generating_units gu ON gu.unit_code=bs.unit_code
               WHERE bs.period_id=?
               ORDER BY bs.unit_code, bs.segment_no""",
            (period_id,),
        ).fetchall()
        gate = conn.execute(
            "SELECT state FROM gate_states WHERE period_id=?", (period_id,)
        ).fetchone()
        day_closed = per["market_status"] == DAY_CLOSED
        gate_closed = bool(gate and gate["state"] == "closed")
    return {
        "period_id": period_id,
        "trade_date": per["trade_date"],
        "market_status": per["market_status"],
        "day_closed": day_closed,
        "bid_editable": not day_closed and not gate_closed,
        "items": [dict(r) for r in rows],
    }


@router.post("/api/market/bids")
def submit_bid(body: BidSegmentIn, authorization: AuthHeader):
    """曲线唯一改点写口：闭市校验、改点互斥、闸门校验与落点同事务。"""
    user = require_trader_or_dispatcher(authorization)
    conn = connect()
    try:
        conn.execute("BEGIN IMMEDIATE")
        per = _period_day(conn, body.period_id)
        if not per:
            conn.rollback()
            raise HTTPException(404, "交割时段不存在")
        if per["market_status"] == DAY_CLOSED:
            conn.rollback()  # 甲路：整笔回滚，正式曲线点零增
            raise HTTPException(409, "交易日已关闭，禁改申报曲线")
        ensure_bid_edit_mutex(conn, user, body.period_id)  # 败者只记争用痕
        gate = conn.execute(
            "SELECT state FROM gate_states WHERE period_id=?", (body.period_id,)
        ).fetchone()
        if gate and gate["state"] == "closed":
            conn.rollback()
            raise HTTPException(409, "申报闸已关，不可再报")
        old = conn.execute(
            """SELECT id, price_yuan_mwh, quantity_mwh FROM bid_segments
               WHERE period_id=? AND unit_code=? AND segment_no=?""",
            (body.period_id, body.unit_code, body.segment_no),
        ).fetchone()
        conn.execute(
            """INSERT INTO bid_segments(period_id,unit_code,segment_no,price_yuan_mwh,
               quantity_mwh,bid_status,submitted_by,submitted_at)
               VALUES (?,?,?,?,?,?,?,?)
               ON CONFLICT(period_id,unit_code,segment_no) DO UPDATE SET
                 price_yuan_mwh=excluded.price_yuan_mwh,
                 quantity_mwh=excluded.quantity_mwh,
                 submitted_by=excluded.submitted_by,
                 submitted_at=excluded.submitted_at""",
            (
                body.period_id,
                body.unit_code,
                body.segment_no,
                body.price_yuan_mwh,
                body.quantity_mwh,
                "submitted",
                user,
                now_iso(),
            ),
        )
        row_id = conn.execute(
            """SELECT id FROM bid_segments
               WHERE period_id=? AND unit_code=? AND segment_no=?""",
            (body.period_id, body.unit_code, body.segment_no),
        ).fetchone()["id"]
        old_point = (
            f"{old['price_yuan_mwh']}/{old['quantity_mwh']}" if old else None
        )
        write_history(
            conn,
            "bid_segments",
            row_id,
            "curve_point",
            old_point,
            f"{body.price_yuan_mwh}/{body.quantity_mwh}",
            user,
        )
        write_audit(conn, user, "提交报价段", body.unit_code, body.model_dump())
        conn.commit()
    finally:
        conn.close()
    return {"saved": True, "lock_holder": user}


@router.get("/api/market/bid_lock")
def bid_lock_status(authorization: AuthHeader):
    require_user(authorization)
    with connect() as conn:
        holder = bid_edit_lock_holder(conn)
    return {"lock_key": "闭市改点互斥", "holder": holder}
