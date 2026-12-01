"""交易日服务：交易日历、闭市端口、主体、机组与看板读侧（gridclear-11）。

闭市落关闭戳（closed_at/closed_by），供事故核对关闭戳与曲线版本；
看板读侧显式下放冻结标志，闭市日不得映成可编辑假通。
申报曲线写口在 bids_svc（分模块把守）。
"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException

from auth import AuthHeader, require_dispatcher, require_user
from contention_svc import bid_edit_lock_holder
from db import connect, now_iso, write_audit, write_history

router = APIRouter(tags=["market"])

DAY_CLOSED = "已关闭"


@router.get("/api/market/days")
def market_days(authorization: AuthHeader):
    require_user(authorization)
    with connect() as conn:
        rows = conn.execute(
            "SELECT * FROM market_days ORDER BY trade_date DESC"
        ).fetchall()
    return {"items": [dict(r) for r in rows]}


@router.post("/api/market/days/{trade_date}/close")
def close_market_day(trade_date: str, authorization: AuthHeader):
    """闭市端口：落关闭戳与同事务审计；已闭市则 409。"""
    user = require_dispatcher(authorization)
    conn = connect()
    try:
        conn.execute("BEGIN IMMEDIATE")
        day = conn.execute(
            "SELECT * FROM market_days WHERE trade_date=?", (trade_date,)
        ).fetchone()
        if not day:
            conn.rollback()
            raise HTTPException(404, "交易日不存在")
        if day["market_status"] == DAY_CLOSED:
            conn.rollback()
            raise HTTPException(409, "交易日已关闭")
        stamp = now_iso()
        conn.execute(
            "UPDATE market_days SET market_status=?, closed_at=?, closed_by=? WHERE id=?",
            (DAY_CLOSED, stamp, user, day["id"]),
        )
        write_history(
            conn, "market_days", day["id"], "market_status",
            day["market_status"], DAY_CLOSED, user,
        )
        write_audit(conn, user, "关闭交易日", f"day:{trade_date}", {"closed_at": stamp})
        conn.commit()
    finally:
        conn.close()
    return {
        "trade_date": trade_date,
        "market_status": DAY_CLOSED,
        "closed_at": stamp,
        "closed_by": user,
    }


@router.get("/api/market/periods")
def delivery_periods(authorization: AuthHeader):
    require_user(authorization)
    with connect() as conn:
        rows = conn.execute(
            """SELECT dp.*, md.trade_date, md.market_status
               FROM delivery_periods dp
               JOIN market_days md ON md.id=dp.market_day_id
               ORDER BY md.trade_date, dp.hour_start"""
        ).fetchall()
    return {"items": [dict(r) for r in rows]}


@router.get("/api/market/participants")
def participants(authorization: AuthHeader):
    require_user(authorization)
    with connect() as conn:
        rows = conn.execute(
            "SELECT * FROM participants ORDER BY participant_key"
        ).fetchall()
    return {"items": [dict(r) for r in rows]}


@router.get("/api/market/units")
def generating_units(authorization: AuthHeader):
    require_user(authorization)
    with connect() as conn:
        rows = conn.execute(
            """SELECT gu.*, p.participant_name AS owner_name
               FROM generating_units gu
               LEFT JOIN participants p ON p.participant_key=gu.owner_key
               ORDER BY gu.unit_code"""
        ).fetchall()
    return {"items": [dict(r) for r in rows]}


@router.get("/api/market/dashboard/{period_id}")
def period_dashboard(period_id: int, authorization: AuthHeader):
    require_user(authorization)
    with connect() as conn:
        per = conn.execute(
            """SELECT dp.*, md.trade_date, md.market_status
               FROM delivery_periods dp
               JOIN market_days md ON md.id=dp.market_day_id
               WHERE dp.id=?""",
            (period_id,),
        ).fetchone()
        if not per:
            raise HTTPException(404, "交割时段不存在")
        snap = conn.execute(
            """SELECT * FROM clearing_snapshots WHERE period_id=?
               ORDER BY id DESC LIMIT 1""",
            (period_id,),
        ).fetchone()
        gate = conn.execute(
            "SELECT state FROM gate_states WHERE period_id=?", (period_id,)
        ).fetchone()
        lock = conn.execute(
            "SELECT locked FROM congestion_locks WHERE period_id=?", (period_id,)
        ).fetchone()
        formal_sum = conn.execute(
            """SELECT COALESCE(SUM(energy_mwh),0) s FROM settlement_entries
               WHERE period_id=? AND entry_kind='formal'""",
            (period_id,),
        ).fetchone()["s"]
        day_closed = per["market_status"] == DAY_CLOSED
        gate_state = gate["state"] if gate else "open"
        bid_holder = bid_edit_lock_holder(conn)
    return {
        "period": dict(per),
        "trade_date": per["trade_date"],
        "market_status": per["market_status"],
        "day_closed": day_closed,
        "bid_editable": not day_closed and gate_state != "closed",
        "bid_lock_holder": bid_holder,
        "gate_state": gate_state,
        "congestion_locked": bool(lock and lock["locked"]),
        "latest_snapshot": dict(snap) if snap else None,
        "formal_settlement_mwh": formal_sum,
    }
