"""gridclear-11 测甲：交易日关闭后禁改申报曲线（闭市闸与曲线写口同事务）。

正确性口径（甲路，已选定，不混用乙路影子匣）：
正式区写库；交易日已关闭则整笔失败回滚 —— 正式曲线点零增、
审计与曲线版本零残留；关闭戳之后不得出现更新的曲线版本。
"""
from __future__ import annotations

from conftest import CLOSED_TRADE_DATE, OPEN_TRADE_DATE, open_period_id
from db import connect


def _bid_count(period_id: int) -> int:
    with connect() as conn:
        return conn.execute(
            "SELECT COUNT(*) c FROM bid_segments WHERE period_id=?", (period_id,)
        ).fetchone()["c"]


def test_close_day_endpoint_records_close_stamp(gc_client, dispatcher_h):
    """交易日服务：闭市须落关闭戳与闭市人，供事故核对锚定。"""
    r = gc_client.post(f"/api/market/days/{OPEN_TRADE_DATE}/close", headers=dispatcher_h)
    assert r.status_code == 200
    body = r.json()
    assert body["market_status"] == "已关闭"
    assert body["closed_at"]
    days = gc_client.get("/api/market/days", headers=dispatcher_h).json()["items"]
    row = next(d for d in days if d["trade_date"] == OPEN_TRADE_DATE)
    assert row["closed_at"] == body["closed_at"]
    assert row["closed_by"] == "dispatcher"
    with connect() as conn:
        assert conn.execute(
            "SELECT COUNT(*) c FROM audit_logs WHERE action='关闭交易日'"
        ).fetchone()["c"] == 1


def test_closed_day_bid_rejected_curve_frozen(gc_client, trader_h, closed_day_still_bids):
    """申报曲线服务：闭市改点整笔拒写，正式曲线点零增（同事务断言）。"""
    pid = closed_day_still_bids["period_id"]
    before = _bid_count(pid)
    r = gc_client.post(
        "/api/market/bids",
        headers=trader_h,
        json={
            "period_id": pid,
            "unit_code": "U-GAS-04",
            "segment_no": 3,
            "price_yuan_mwh": 100.0,
            "quantity_mwh": 500.0,
        },
    )
    assert r.status_code == 409
    assert "已关闭" in r.json()["detail"]
    assert _bid_count(pid) == before  # 正式曲线点零增
    with connect() as conn:
        # 同事务回滚：提交痕与曲线版本痕都不得残留
        assert conn.execute(
            "SELECT COUNT(*) c FROM audit_logs WHERE action='提交报价段' AND target='U-GAS-04'"
        ).fetchone()["c"] == 0
        assert conn.execute(
            "SELECT COUNT(*) c FROM change_history WHERE table_name='bid_segments'"
        ).fetchone()["c"] == 0


def test_closed_day_clearing_not_drifting(gc_client, dispatcher_h, closed_day_still_bids):
    """出清不漂：闭市改点被拒后，试算出清结果与改点前完全一致。"""
    pid = closed_day_still_bids["period_id"]

    def trial():
        return gc_client.post(
            "/api/clearings/run",
            headers=dispatcher_h,
            json={"period_id": pid, "run_mode": "trial"},
        ).json()

    before = trial()
    gc_client.post(
        "/api/market/bids",
        headers=dispatcher_h,
        json={
            "period_id": pid,
            "unit_code": "U-WD-03",
            "segment_no": 9,
            "price_yuan_mwh": 50.0,
            "quantity_mwh": 999.0,
        },
    )
    after = trial()
    assert after["marginal_price_yuan_mwh"] == before["marginal_price_yuan_mwh"]
    assert after["total_cleared_mwh"] == before["total_cleared_mwh"]


def test_close_stamp_vs_curve_versions(gc_client, dispatcher_h):
    """事故核对：关闭戳之后，该日任何时段不得出现更新的曲线版本。"""
    pid = open_period_id(gc_client, dispatcher_h)
    r = gc_client.post(f"/api/market/days/{OPEN_TRADE_DATE}/close", headers=dispatcher_h)
    assert r.status_code == 200
    closed_at = r.json()["closed_at"]
    dirty = gc_client.post(
        "/api/market/bids",
        headers=dispatcher_h,
        json={
            "period_id": pid,
            "unit_code": "U-TH-01",
            "segment_no": 7,
            "price_yuan_mwh": 88.0,
            "quantity_mwh": 500.0,
        },
    )
    assert dirty.status_code == 409
    with connect() as conn:
        v = conn.execute(
            """SELECT MAX(bs.submitted_at) v FROM bid_segments bs
               JOIN delivery_periods dp ON dp.id=bs.period_id
               JOIN market_days md ON md.id=dp.market_day_id
               WHERE md.trade_date=?""",
            (OPEN_TRADE_DATE,),
        ).fetchone()["v"]
    assert closed_at
    assert v is None or v <= closed_at


def test_closed_day_seed_fixture_is_closed(gc_client, viewer_h, closed_day_still_bids):
    """夹具自检：事故日在交易日历中确为已关闭。"""
    days = gc_client.get("/api/market/days", headers=viewer_h).json()["items"]
    row = next(d for d in days if d["trade_date"] == CLOSED_TRADE_DATE)
    assert row["market_status"] == "已关闭"
