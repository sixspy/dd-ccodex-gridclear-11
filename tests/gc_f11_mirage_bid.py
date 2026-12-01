"""gridclear-11 测乙：出清看板与申报查询不得把闭市改点映成可编辑假通。

闭市日后，看板与曲线查询必须显式下放冻结标志（day_closed / bid_editable），
前端据此刻冻结表单；读侧假通与写侧脏点分模块把守，互不代打。
"""
from __future__ import annotations

from conftest import open_period_id


def test_dashboard_marks_closed_day_not_editable(gc_client, viewer_h, closed_day_still_bids):
    """出清看板数据：闭市日时段必须显式标记禁改，不得映成可编辑假通。"""
    pid = closed_day_still_bids["period_id"]
    body = gc_client.get(f"/api/market/dashboard/{pid}", headers=viewer_h).json()
    assert body["market_status"] == "已关闭"
    assert body["day_closed"] is True
    assert body["bid_editable"] is False


def test_bids_query_marks_closed_day_frozen(gc_client, viewer_h, closed_day_still_bids):
    """申报曲线查询：闭市日曲线只读冻结，既有曲线点仍在但不可改。"""
    pid = closed_day_still_bids["period_id"]
    body = gc_client.get(f"/api/market/bids/{pid}", headers=viewer_h).json()
    assert body["market_status"] == "已关闭"
    assert body["day_closed"] is True
    assert body["bid_editable"] is False
    assert len(body["items"]) == 1  # 既有正式曲线点仍可见，仅冻结


def test_open_day_dashboard_still_editable(gc_client, viewer_h):
    """对照组：申报中交易日不受影响，看板仍放行改点。"""
    pid = open_period_id(gc_client, viewer_h)
    body = gc_client.get(f"/api/market/dashboard/{pid}", headers=viewer_h).json()
    assert body["day_closed"] is False
    assert body["bid_editable"] is True
    bids = gc_client.get(f"/api/market/bids/{pid}", headers=viewer_h).json()
    assert bids["bid_editable"] is True
    assert bids["day_closed"] is False
