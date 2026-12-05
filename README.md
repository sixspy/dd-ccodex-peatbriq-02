# peatbriq · 泥炭压砖燃料台

**所属领域**：其它垂类  
**子方向**：泥炭·压砖结批与热值检定发运

贯通湿基采掘登记 → 晾晒含水采集 → 压砖机次结批 → 热值检定出证 → 垛码入库 → 发运扣垛吨。

## 技术栈

- FastAPI + SQLite（环境变量 `PEATBRIQ_DB`，默认 `data/peatbriq.db`）
- Vue 3 CDN（顶栏导航）+ 静态多页 + 原生 JS 表单，泥炭褐/苔藓绿英雄区
- Docker 单服务，宿主机端口 **13440**

## 演示账号

| 工号 | 口令 | 角色 |
| --- | --- | --- |
| `briquer` | `peat-demo` | 压砖工（可写） |
| `viewer` | `peat-demo` | 只读巡察 |

## 一键起（交付）

```bash
cd projects/30-peatbriq
docker compose up -d --build
```

浏览器打开 http://localhost:13440/login.html

## 本机开发 / 测试

```bash
cd projects/30-peatbriq
pip install -r requirements.txt
uvicorn app:app --reload --port 13440
pytest -q
python scripts/loc_count.py
```

## 业务不变量

1. 采掘塘未核清湿吨 → 禁止挂晾晒架次  
2. 晾晒架未收杆 → 禁止接入压砖机次  
3. 机次未结批 → 禁止出具**正式**热值证（影子证可试算）  
4. 无合格正式热值证 → 禁止垛入库与发运扣吨  
5. 外置氧弹热量计 / 含水快测仪默认为空桩，须联机或手工录入并留痕
6. **（peatbriq-02）热值样未送检、送检回执未齐套 → 禁止写发运合格章**：章表 `ship_stamps` 对批次 `shift_id` 唯一，锁面「送检合格章锁」串行化抢盖

## peatbriq-02 切口：热值样送检闸门（样袋未回，章不许先落）

晨会点名故障：热值样袋还在路上，发运页合格章却已盖上。本切口独核「热值样未送检禁写发运合格章」。

**路线抉择（二选一，选定后另一条永久关闭）**：选定**路径一**——送检回执核验与合格章写入绑成同一事务边界，由锁面 `送检合格章锁:<shift_id>`（`backend/mutex.py`）串行化；回执缺失/未齐即抛错回滚，`ship_stamps` 章表零新增；`ship_stamps.shift_id UNIQUE` 作为双会话真实争用的最终硬保证（落败转 409，章表永远一行）。路径二（合格意向先进待核草稿袋、回执齐套后服务端整包迁入）**永久关闭**：不设草稿表、不提供草稿写口，作业手册已留痕。

跨模块联改送检与盖章两端：

- 送检端 `backend/heat_submit_flow.py`：样袋送检 `POST /api/heat/submissions`、送检回执 `POST /api/heat/receipts`、批次台账齐套 `GET /api/heat/ledger`、看板 `GET /api/heat/board`；
- 盖章端 `backend/ship_stamp_flow.py`：正式章唯一写口 `POST /api/ship/stamps`、章表 `GET /api/ship/stamps`；
- `backend/store.py` 新增 `heat_submissions` / `heat_receipts` / `ship_stamps` 三表（幂等建表）；令牌机制 `backend/identity.py` 与种子库 `data/peatbriq.db` 保持原样；
- 页面：新增**送检页** `frontend/heat.html`（导航第一项，页序送检页起手），联改发运页 `ship.html` 闸门面板、总览页 `index.html` 闸门卡；热值页 `calorific.html`、登录页 `login.html` 纳入五页核对。页面「假可售 / 章栏假已盖 / 台账假齐套」只认服务端 `stampable` / `stamp` / `package_complete`，不做乐观判定。

TDD 与核验：

```bash
pytest tests/pb_f02_heat_stamp.py    # 甲测：无回执仍增正式章 → 拒写、章表零新增
pytest tests/pb_f02_mirage_stamp.py # 乙测：假可售/章栏假已盖/台账假齐套分模块验红
pytest tests/pb_f02_race_heat.py     # 争用测：双会话屏障齐发 + HTTP 顺序双盖
pytest -q                            # 全量 24 项（pytest.ini 已纳管 pb_f02_*.py）
python scripts/duel_pb_f02_heat.py --rounds 5   # 闸门探针 + 双工号决斗，PASS 退出码 0
```

## 后端模块（≥5）

`cut_flow` `dry_flow` `press_batch_flow` `calorific_flow` `heat_submit_flow` `ship_stamp_flow` `stack_flow` `ship_flow`  
`calorimeter_stub` `moisture_stub` · `store` `identity` `mutex` `policy` · `peat_rules` `domain_ref`

## 前端视图（≥3）

总览、**热值送检（peatbriq-02 新增，导航首项）**、湿基采掘、晾晒含水、机次结批、热值检定、垛码入库、发运扣垛、外置空桩（9 页）