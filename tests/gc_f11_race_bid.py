"""gridclear-11 争用失败测：双请求抢「闭市改点互斥」，无锁则双成。

并发脚本 race_gc_f11_bid_lock 同刻双发申报改点：
有互斥则一路落正式曲线、另一路只记争用痕（409），正式曲线栏禁落第二路。
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from fastapi.testclient import TestClient  # noqa: E402

from app import app  # noqa: E402
from conftest import gc_login, open_period_id  # noqa: E402
from db import connect  # noqa: E402
from race_gc_f11_bid_lock import race_bid_pair  # noqa: E402

LOCK_KEY = "闭市改点互斥"


def _post_shot(shot: dict):
    """每线程独立客户端发一路改点，返回 (status, body)。"""
    client = TestClient(app)
    r = client.post("/api/market/bids", json=shot["json"], headers=shot["headers"])
    return r.status_code, r.json()


def _race_shots(pid: int, trader_h: dict, dispatcher_h: dict) -> list[dict]:
    return [
        {
            "headers": trader_h,
            "json": {
                "period_id": pid,
                "unit_code": "U-TH-02",
                "segment_no": 5,
                "price_yuan_mwh": 333.0,
                "quantity_mwh": 25.0,
            },
        },
        {
            "headers": dispatcher_h,
            "json": {
                "period_id": pid,
                "unit_code": "U-GAS-04",
                "segment_no": 5,
                "price_yuan_mwh": 344.0,
                "quantity_mwh": 30.0,
            },
        },
    ]


def _bid_rows(period_id: int) -> list[dict]:
    with connect() as conn:
        rows = conn.execute(
            "SELECT unit_code,segment_no FROM bid_segments WHERE period_id=? AND segment_no=5",
            (period_id,),
        ).fetchall()
    return [dict(r) for r in rows]


def test_concurrent_bid_pair_exactly_one_winner(gc_db):
    """双请求同刻抢改点：恰一路 200 落正式曲线，另一路 409 只记争用痕。"""
    client = TestClient(app)
    trader_h = gc_login(client, "trader", "bid123")
    dispatcher_h = gc_login(client, "dispatcher", "grid123")
    pid = open_period_id(client, dispatcher_h)

    results = race_bid_pair(_post_shot, _race_shots(pid, trader_h, dispatcher_h))
    statuses = sorted(s for s, _ in results)
    assert statuses == [200, 409], f"无锁双成或双败: {statuses}"

    loser_body = next(b for s, b in results if s == 409)
    assert "互斥" in loser_body["detail"]

    # 正式曲线栏只落一路（第二路禁落）
    winners = _bid_rows(pid)
    assert len(winners) == 1

    # 第二路只记争用痕，键即「闭市改点互斥」
    with connect() as conn:
        row = conn.execute(
            "SELECT * FROM audit_logs WHERE action='争用失败' AND target=?", (LOCK_KEY,)
        ).fetchone()
    assert row is not None


def test_sequential_second_writer_blocked(gc_db):
    """互斥痕常驻：他人持锁期间，第二路顺序改点同样只配 409。"""
    client = TestClient(app)
    trader_h = gc_login(client, "trader", "bid123")
    dispatcher_h = gc_login(client, "dispatcher", "grid123")
    pid = open_period_id(client, dispatcher_h)

    first = client.post(
        "/api/market/bids",
        headers=trader_h,
        json={
            "period_id": pid,
            "unit_code": "U-TH-02",
            "segment_no": 5,
            "price_yuan_mwh": 333.0,
            "quantity_mwh": 25.0,
        },
    )
    assert first.status_code == 200
    second = client.post(
        "/api/market/bids",
        headers=dispatcher_h,
        json={
            "period_id": pid,
            "unit_code": "U-GAS-04",
            "segment_no": 5,
            "price_yuan_mwh": 344.0,
            "quantity_mwh": 30.0,
        },
    )
    assert second.status_code == 409
    assert "互斥" in second.json()["detail"]
    assert len(_bid_rows(pid)) == 1
