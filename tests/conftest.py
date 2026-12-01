"""gridclear-11 共用夹具：隔离库、登录令牌与「已关闭交易日仍改申报点」。"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app import app
from db import connect, init_db, now_iso

CLOSED_TRADE_DATE = "2026-11-27"
OPEN_TRADE_DATE = "2026-11-30"


@pytest.fixture()
def gc_db(tmp_path, monkeypatch):
    """隔离临时库，不碰线上 data/gridclear.db。"""
    monkeypatch.setattr("db.DB_PATH", tmp_path / "t.db")
    init_db()
    yield


@pytest.fixture()
def gc_client(gc_db):
    return TestClient(app)


def gc_login(client: TestClient, username: str, password: str) -> dict:
    tok = client.post(
        "/api/login", json={"username": username, "password": password}
    ).json()["token"]
    return {"Authorization": "Bearer " + tok}


@pytest.fixture()
def dispatcher_h(gc_client) -> dict:
    return gc_login(gc_client, "dispatcher", "grid123")


@pytest.fixture()
def trader_h(gc_client) -> dict:
    return gc_login(gc_client, "trader", "bid123")


@pytest.fixture()
def viewer_h(gc_client) -> dict:
    return gc_login(gc_client, "viewer", "view123")


def open_period_id(client: TestClient, headers: dict, trade_date: str = OPEN_TRADE_DATE) -> int:
    """线上种子开放日（申报中、闸未关）的第一个时段。"""
    items = client.get("/api/market/periods", headers=headers).json()["items"]
    for p in items:
        if p["trade_date"] == trade_date and p["gate_state"] == "open":
            return p["id"]
    raise AssertionError(f"{trade_date} 无开放时段")


@pytest.fixture()
def closed_day_still_bids(gc_db):
    """夹具「已关闭交易日仍改申报点」（gridclear-11 事故现场）。

    线上库状态：交易日 2026-11-27 已闭市（market_status='已关闭'），
    其交割时段 P-1030 申报闸仍开、曲线上已有正式报价点 ——
    改点请求若照常落库，出清结果即跟着漂。
    """
    with connect() as conn:
        cur = conn.execute(
            """INSERT INTO market_days(trade_date,market_status,bid_deadline,remark,created_at)
               VALUES (?,?,?,?,?)""",
            (CLOSED_TRADE_DATE, "已关闭", "2026-11-26T16:00:00", "gridclear-11 事故日", now_iso()),
        )
        day_id = cur.lastrowid
        cur = conn.execute(
            """INSERT INTO delivery_periods(market_day_id,period_code,hour_start,hour_end,demand_mwh,gate_state)
               VALUES (?,?,?,?,?,?)""",
            (day_id, "P-1030", "10:30", "11:00", 300.0, "open"),
        )
        period_id = cur.lastrowid
        conn.execute(
            "INSERT INTO gate_states(period_id,state) VALUES (?,?)", (period_id, "open")
        )
        conn.execute(
            "INSERT INTO congestion_locks(period_id,locked) VALUES (?,0)", (period_id,)
        )
        conn.execute(
            """INSERT INTO bid_segments(period_id,unit_code,segment_no,price_yuan_mwh,quantity_mwh,
               bid_status,submitted_by,submitted_at)
               VALUES (?,?,?,?,?,?,?,?)""",
            (period_id, "U-TH-01", 1, 300.0, 55.0, "submitted", "trader", "2026-11-26T15:59:00"),
        )
        conn.commit()
    return {
        "trade_date": CLOSED_TRADE_DATE,
        "day_id": day_id,
        "period_id": period_id,
    }
