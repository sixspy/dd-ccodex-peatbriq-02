"""pb_f02 · 乙测：页上「假可售」、章栏「假已盖」、台账「假齐套」分模块验红。

晨会点名场景：热值样袋还在路上，发运页却把未送检批次刷成可盖、章栏显示已盖、
批次台账显示齐套。三类幻觉必须分别在**发运页模块**、**章栏数据模块**、**台账模块**
被验红并消除：

- 假可售：未送检批次在 ``/api/heat/ledger`` 中 ``stampable=False``，盖章请求被拒，
  发运页脚本只对 ``stampable`` 行渲染盖章动作；
- 章栏假已盖：有正式热值证 ≠ 有发运合格章；章栏只认 ``ship_stamps`` 真实行；
- 台账假齐套：``package_complete`` 只在 结批 + 合格正式证 + 送检袋回执齐套 时为真；
- 五页核对：送检页（新增 heat.html，导航页序起手）、发运页、热值页、总览页、登录页。
"""
from __future__ import annotations

import re
import uuid
from pathlib import Path

from backend import store

ROOT = Path(__file__).resolve().parents[1]
FRONTEND = ROOT / "frontend"
APP_JS = (FRONTEND / "assets" / "app.js").read_text(encoding="utf-8")
VUE_SHELL = (FRONTEND / "assets" / "vue-shell.js").read_text(encoding="utf-8")


def _tag() -> str:
    return uuid.uuid4().hex[:8]


def _db_scalar(sql: str, args: tuple = ()):
    import app as app_mod

    row = store.fetchone(app_mod.db(), sql, args)
    return next(iter(row.values())) if row else 0


def _build_batch(client, auth, prefix: str, tag: str | None = None) -> dict:
    """造一个已结批 + 正式合格证的批次（不含送检）。"""
    tag = tag or _tag()
    ledger = client.post(
        "/api/ledgers",
        headers=auth,
        json={"ledger_code": f"CL-{prefix}-{tag}", "pit_id": 2, "wet_tons": 10.0},
    )
    assert ledger.status_code == 200, ledger.text
    rack = client.post(
        "/api/racks",
        headers=auth,
        json={
            "rack_code": f"DR-{prefix}-{tag}",
            "drying_mode": "露天条架",
            "ledger_ids": [ledger.json()["id"]],
        },
    )
    assert rack.status_code == 200, rack.text
    rid = rack.json()["id"]
    assert client.post(
        "/api/dry-readings",
        headers=auth,
        json={"rack_id": rid, "moisture_pct": 24.0, "use_stub": False},
    ).status_code == 200
    assert client.post(f"/api/racks/{rid}/close", headers=auth).status_code == 200
    shift = client.post(
        "/api/shifts",
        headers=auth,
        json={
            "shift_code": f"SH-{prefix}-{tag}",
            "machine_id": 1,
            "rack_ids": [rid],
            "brick_plan": 260,
        },
    )
    assert shift.status_code == 200, shift.text
    sid = shift.json()["id"]
    assert client.patch(
        f"/api/shifts/{sid}/bricks", headers=auth, json={"brick_count": 260}
    ).status_code == 200
    assert client.post(f"/api/shifts/{sid}/batch", headers=auth).status_code == 200
    assert client.post(
        "/api/cal-samples",
        headers=auth,
        json={"shift_id": sid, "moisture_pct": 22.0, "mj_per_kg": 18.8, "use_stub": False},
    ).status_code == 200
    cert = client.post(
        "/api/certs",
        headers=auth,
        json={"cert_code": f"CF-{prefix}-{tag}", "shift_id": sid, "as_shadow": False},
    )
    assert cert.status_code == 200, cert.text
    return {"tag": tag, "shift_id": sid, "cert_code": f"CF-{prefix}-{tag}"}


def _send_receipt(client, auth, batch: dict, prefix: str, *, receipt: bool = True):
    sub = client.post(
        "/api/heat/submissions",
        headers=auth,
        json={
            "submission_code": f"SJ-{prefix}-{batch['tag']}",
            "shift_id": batch["shift_id"],
            "bag_code": f"BAG-{batch['tag']}",
        },
    )
    assert sub.status_code == 200, sub.text
    rec = None
    if receipt:
        rec_r = client.post(
            "/api/heat/receipts",
            headers=auth,
            json={
                "receipt_code": f"HS-{prefix}-{batch['tag']}",
                "submission_id": sub.json()["id"],
            },
        )
        assert rec_r.status_code == 200, rec_r.text
        rec = rec_r.json()
    return sub.json(), rec


def _ledger_row(client, auth, shift_id: int) -> dict:
    rows = client.get("/api/heat/ledger", headers=auth).json()["rows"]
    return next(r for r in rows if r["shift_id"] == shift_id)


def _function_slice(source: str, name: str, next_name: str) -> str:
    def _pos(fn_name: str) -> int:
        for pattern in (f"async function {fn_name}", f"function {fn_name}"):
            idx = source.find(pattern)
            if idx != -1:
                return idx
        raise AssertionError(f"frontend app.js 中找不到函数 {fn_name}")

    start = _pos(name)
    end = _pos(next_name)
    return source[start:end]


# ---------------------------------------------------------------- 五页核对

def test_five_pages_served_and_submission_page_leads_nav(client):
    """送检页起手：heat.html 可访问，导航顺序 送检页 → 发运页/热值页，登录页在。"""
    heat = client.get("/heat.html")
    assert heat.status_code == 200
    assert "热值送检" in heat.text
    assert 'data-page="heat"' in heat.text

    ship = client.get("/ship.html")
    assert ship.status_code == 200
    assert 'data-page="ship"' in ship.text

    cal = client.get("/calorific.html")
    assert cal.status_code == 200
    assert 'data-page="calorific"' in cal.text

    home = client.get("/index.html")
    assert home.status_code == 200
    assert 'data-page="home"' in home.text

    login = client.get("/login.html")
    assert login.status_code == 200
    assert 'id="login-form"' in login.text

    # 导航项按数组顺序出现；送检页必须是第一项（页序送检页起手）
    hrefs = re.findall(r"\{h:'([^']+)',\s*t:'([^']+)'\}", VUE_SHELL)
    nav_hrefs = [h for h, _ in hrefs]
    assert nav_hrefs[0] == "/heat.html", nav_hrefs
    assert nav_hrefs.index("/heat.html") < nav_hrefs.index("/ship.html")
    assert nav_hrefs.index("/heat.html") < nav_hrefs.index("/calorific.html")
    labels = dict(hrefs)
    assert labels["/heat.html"] == "热值送检"


def test_new_apis_require_login(client):
    """新切口接口与既有接口一样受令牌保护。"""
    assert client.get("/api/heat/ledger").status_code == 401
    assert client.get("/api/ship/stamps").status_code == 401
    assert client.get("/api/heat/board").status_code == 401


# ------------------------------------------------------- 幻觉一：假可售（发运页模块）

def test_mirage_fake_sellable_ship_module_red(client, auth):
    """未送检批次不得被刷成可盖：台账 stampable=False、盖章 400、发运页只对 stampable 出按钮。"""
    bad = _build_batch(client, auth, "MSELL")
    good = _build_batch(client, auth, "MSELLOK")
    _send_receipt(client, auth, good, "MSELLOK")

    bad_row = _ledger_row(client, auth, bad["shift_id"])
    good_row = _ledger_row(client, auth, good["shift_id"])

    # 服务端资格判定：未送检 = 不可盖；齐套 = 可盖（尚未盖章）
    assert bad_row["stampable"] is False
    assert bad_row["package_complete"] is False
    assert any("未送检" in m for m in bad_row["missing"])
    assert good_row["stampable"] is True
    assert good_row["package_complete"] is True

    # 直接打盖章口：未送检被拒（旧实现/幻觉实现会 200 增章）
    r = client.post(
        "/api/ship/stamps",
        headers=auth,
        json={"stamp_code": f"ST-MSELL-{bad['tag']}", "shift_id": bad["shift_id"]},
    )
    assert r.status_code == 400
    assert "未送检" in r.json()["detail"]
    assert _db_scalar(
        "SELECT COUNT(*) AS n FROM ship_stamps WHERE shift_id=?", (bad["shift_id"],)
    ) == 0

    # 发运页模块源码：必须以服务端 stampable 为唯一盖章动作闸门
    ship_js = _function_slice(APP_JS, "renderShip", "renderStubs")
    assert "/api/heat/ledger" in ship_js
    assert "/api/ship/stamps" in ship_js
    assert "stampable" in ship_js
    assert "未送检" in ship_js or "回执" in ship_js


# ------------------------------------------------------- 幻觉二：章栏假已盖（章栏模块）

def test_mirage_stamp_column_fake_stamped_red(client, auth):
    """有正式热值证不等于发运合格章；章栏只认 ship_stamps 真实行。"""
    batch = _build_batch(client, auth, "MSTAMP")  # 有正式合格证，但未送检、无章

    row = _ledger_row(client, auth, batch["shift_id"])
    assert row["qualified_cert"] is True  # 合格证真实存在……
    assert row["cert_code"] == batch["cert_code"]
    assert row["stamp"] is None          # ……但章栏必须是空的（不得假已盖）

    stamps = client.get("/api/ship/stamps", headers=auth).json()
    assert all(s["shift_id"] != batch["shift_id"] for s in stamps)
    assert _db_scalar(
        "SELECT COUNT(*) AS n FROM ship_stamps WHERE shift_id=?", (batch["shift_id"],)
    ) == 0

    board = client.get("/api/heat/board", headers=auth).json()
    assert board["stamped_count"] == 0

    # 发运页章栏渲染必须取章数据（r.stamp / /api/ship/stamps），不得用热值证状态冒充
    ship_js = _function_slice(APP_JS, "renderShip", "renderStubs")
    assert "章栏" in ship_js
    assert "r.stamp" in ship_js or "row.stamp" in ship_js
    assert "/api/ship/stamps" in ship_js

    # 送检页台账同样以 stamp 字段渲染章栏
    heat_js = _function_slice(APP_JS, "renderHeat", "bindNav")
    assert "章" in heat_js
    assert "r.stamp" in heat_js or "row.stamp" in heat_js


# ------------------------------------------------------- 幻觉三：台账假齐套（台账模块）

def test_mirage_ledger_fake_complete_red(client, auth):
    """批次台账齐套必须三证俱全：结批 + 合格正式证 + 送检袋回执齐。"""
    no_send = _build_batch(client, auth, "MLED0")          # 完全未送检
    partial = _build_batch(client, auth, "MLED1")           # 送了一袋、无回执
    _send_receipt(client, auth, partial, "MLED1", receipt=False)
    full = _build_batch(client, auth, "MLED2")              # 送检 + 回执齐
    _send_receipt(client, auth, full, "MLED2", receipt=True)

    r0 = _ledger_row(client, auth, no_send["shift_id"])
    r1 = _ledger_row(client, auth, partial["shift_id"])
    r2 = _ledger_row(client, auth, full["shift_id"])

    assert r0["package_complete"] is False and r0["receipts_complete"] is False
    assert r1["submitted"] is True and r1["receipts_complete"] is False
    assert any("回执" in m for m in r1["missing"])
    assert r2["package_complete"] is True and r2["stampable"] is True

    ledger = client.get("/api/heat/ledger", headers=auth).json()
    summary = ledger["summary"]
    assert summary["complete_batch_count"] == 1
    assert summary["stamped_count"] == 0

    board = client.get("/api/heat/board", headers=auth).json()
    assert board["submission_count"] == 2
    assert board["receipt_count"] == 1
    assert board["awaiting_receipt_count"] == 1
    assert board["complete_batch_count"] == 1

    # 送检页模块：齐套徽标只由 package_complete 驱动，且具备送检/回执写口
    heat_js = _function_slice(APP_JS, "renderHeat", "bindNav")
    assert "/api/heat/submissions" in heat_js
    assert "/api/heat/receipts" in heat_js
    assert "package_complete" in heat_js
    assert "齐套" in heat_js

    # 总览页必须消费 heat 看板，不得用旧的 cert 计数冒充送检闸门
    home_js = _function_slice(APP_JS, "renderHome", "renderCut")
    assert "/api/dashboard" in home_js
    assert "heat" in home_js


def test_overview_dashboard_carries_heat_gate(client, auth):
    """总览 /api/dashboard 透出 heat 闸门计数，供总览页分模块验看。"""
    batch = _build_batch(client, auth, "MHOME")
    dash = client.get("/api/dashboard", headers=auth).json()
    assert "heat" in dash
    heat = dash["heat"]
    assert heat["stamped_count"] == 0
    assert heat["complete_batch_count"] >= 0
    row = next(r for r in client.get("/api/heat/ledger", headers=auth).json()["rows"]
               if r["shift_id"] == batch["shift_id"])
    assert row["package_complete"] is False
