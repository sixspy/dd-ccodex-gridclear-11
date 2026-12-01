# 电力现货出清台（22-gridclear）

- **所属领域**：其它垂类行业  
- **子方向**：电力现货市场出清与结算  
- **端口**：`12540:8000`（`docker compose up -d --build`）

## 骨架一句话

交易日申报截止后须先封存边际出清快照，才能回写正式结算电量；未封存出清快照则正式结算电量零增；阻塞管理锁定后才能入账偏差考核；交易日闭市后申报曲线冻结，改点须持「闭市改点互斥」单写口。

## gridclear-11 闭市改点事故修复

- **事故**：交易日已关闭后申报曲线仍被改点，出清结果跟着漂。
- **正确性口径（择一，选定甲路）**：闭市态校验与曲线改点同事务，已关闭则整笔失败回滚、正式曲线点零增；不建乙路影子改点匣。
- **分模块落点**：交易日服务 `market_svc`（闭市端口+关闭戳、看板读侧冻结标志）· 申报曲线服务 `bids_svc`（唯一改点写口，同事务校验）· 争用段 `contention_svc`（键「闭市改点互斥」，第二路只记争用痕、正式曲线栏禁落）。
- **复现与验证**：夹具「已关闭交易日仍改申报点」（`tests/conftest.py`）；红灯测试 `tests/gc_f11_closed_bid.py`（测甲）、`tests/gc_f11_mirage_bid.py`（测乙假通）、`tests/gc_f11_race_bid.py`（争用）；并发脚本 `python3 scripts/race_gc_f11_bid_lock.py --base http://127.0.0.1:8000`。

## H3 备择写路径

| 链路 | 路径甲 | 路径乙 |
| --- | --- | --- |
| 出清快照→结算 | 未封存整笔拒写正式结算 | 影子结算草案待封存后原子升正 |
| 阻塞锁→偏差考核 | 缺阻塞锁整笔拒写考核 | 影子考核草案 |
| 闸门→出清演算 | 未关闸禁跑正式出清 | 试算出清不落正式封存链 |

## 账号

| 用户名 | 密码 | 角色 |
| --- | --- | --- |
| dispatcher | grid123 | 出清调度 |
| trader | bid123 | 申报员 |
| viewer | view123 | 只读 |

## 一键起栈

```bash
cd projects/22-gridclear
docker compose up -d --build
# 浏览器 http://127.0.0.1:12521
```

## 本地开发

```bash
cd projects/22-gridclear
pip install -r requirements.txt
python -m uvicorn app:app --app-dir backend --reload --port 8000
pytest
python scripts/count_loc.py
```

## 业务模块（后端）

`clearing_engine` · `gates_svc` · `clearing_svc` · `snapshots_svc` · `settlements_svc` · `congestion_svc` · `imbalance_svc` · `market_svc` · `audit_svc` · `locks_svc` · `stubs_scada` · `stubs_cim`

## 前端视图

出清看板 · 申报曲线 · 结算流水 · 阻塞锁 · 偏差考核 · 交易日历 · 机组 · 主体 · 空桩桥 · 操作审计