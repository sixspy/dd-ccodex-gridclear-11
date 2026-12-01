"""race_gc_f11_bid_lock — 并发双请求抢「闭市改点互斥」（gridclear-11）。

同一交割时段、同一时刻双发申报改点：
无互斥则双成（事故形态）；有互斥则一路落正式曲线、另一路只记争用痕。

线上用法：
    python3 scripts/race_gc_f11_bid_lock.py --base http://127.0.0.1:8000

pytest 内复用：from race_gc_f11_bid_lock import race_bid_pair
"""
from __future__ import annotations

import argparse
import json
import sys
import threading
from dataclasses import dataclass
from typing import Any, Callable


@dataclass
class Shot:
    status: int
    body: dict[str, Any]


def race_bid_pair(post: Callable[[dict], Any], shots: list[dict]) -> list:
    """两线程同一屏障后齐发 post(shots[i])，返回两路结果（顺序同入参）。"""
    if len(shots) != 2:
        raise ValueError("race_bid_pair 需要恰好两路请求")
    barrier = threading.Barrier(2)
    out: list = [None, None]

    def _worker(i: int) -> None:
        barrier.wait(timeout=10)
        out[i] = post(shots[i])

    threads = [threading.Thread(target=_worker, args=(i,), daemon=True) for i in (0, 1)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)
    if any(o is None for o in out):
        raise TimeoutError("并发改点未在限时内完成")
    return out


def summarize(results: list[Shot]) -> dict:
    statuses = sorted(s.status for s in results)
    return {
        "statuses": statuses,
        "single_winner": statuses == [200, 409],
        "bodies": [s.body for s in results],
    }


def _login(client, username: str, password: str) -> dict:
    r = client.post("/api/login", json={"username": username, "password": password})
    r.raise_for_status()
    return {"Authorization": "Bearer " + r.json()["token"]}


def main() -> int:
    parser = argparse.ArgumentParser(description="并发双请求抢「闭市改点互斥」")
    parser.add_argument("--base", default="http://127.0.0.1:8000")
    args = parser.parse_args()

    import httpx

    with httpx.Client(base_url=args.base, timeout=15) as c:
        trader_h = _login(c, "trader", "bid123")
        disp_h = _login(c, "dispatcher", "grid123")
        days = c.get("/api/market/days", headers=disp_h).json()["items"]
        open_dates = {d["trade_date"] for d in days if d["market_status"] != "已关闭"}
        periods = c.get("/api/market/periods", headers=disp_h).json()["items"]
        period = next(
            p
            for p in periods
            if p["trade_date"] in open_dates and p["gate_state"] == "open"
        )
        pid = period["id"]

    shots = [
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
            "headers": disp_h,
            "json": {
                "period_id": pid,
                "unit_code": "U-GAS-04",
                "segment_no": 5,
                "price_yuan_mwh": 344.0,
                "quantity_mwh": 30.0,
            },
        },
    ]

    def _post(shot: dict) -> Shot:
        import httpx

        with httpx.Client(base_url=args.base, timeout=15) as c:
            r = c.post("/api/market/bids", json=shot["json"], headers=shot["headers"])
            try:
                body = r.json()
            except json.JSONDecodeError:
                body = {"raw": r.text}
            return Shot(r.status_code, body)

    results = race_bid_pair(_post, shots)
    summary = summarize(results)
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    if not summary["single_winner"]:
        print("争用失败：双请求抢互斥无锁双成", file=sys.stderr)
        return 1
    print("互斥生效：一路落正式曲线，另一路仅争用痕")
    return 0


if __name__ == "__main__":
    sys.exit(main())
