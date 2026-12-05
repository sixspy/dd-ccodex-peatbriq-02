"""pb_f02 · 甲测：「样未送检却盖章」夹具。

主链路不变量（编号 peatbriq-02）：热值样未送检（无有效送检回执 / 回执未齐套），
禁止写发运合格章；正确落库只走**路径一**——回执核验与合格章写入绑成同一事务，
回执缺失则 ``ship_stamps`` 章表零新增。路径二（待核草稿袋 + 齐套整包迁入）永久关闭。

本文件覆盖：
- 甲-1：无回执仍尝试增正式章 → 必须 400 拒写，章表零新增、日志无 ship.stamp；
- 甲-2：服务层直调同一事务契约；
- 甲-3：两袋只回一袋（回执未齐）→ 拒写、零新增；
- 甲-4：回执齐套后盖章成功，章行绑定送检单/回执；
- 甲-5：同批次重复盖章 → 409，章表仍只有一行；
- 甲-6：路径二草稿袋表面永久不存在；
- 甲-7：只读账号不得盖章。
"""
from __future__ import annotations

import uuid
from pathlib import Path

from backend import store

ROOT = Path(__file__).resolve().parents[1]


def _tag() -> str:
    return uuid.uuid4().hex[:8]


def _db_scalar(sql: str, args: tuple = ()):
    import app as app_mod

    conn = app_mod.db()
    row = store.fetchone(conn, sql, args)
    if not row:
        return 0
    return next(iter(row.values()))


def _build_batched_formal_batch(client, auth, prefix: str, *, mj: float = 18.6, moist: float = 22.0) -> dict:
    """走主链路造出「已结批 + 正式合格热值证」的批次，但**不送检、无回执**。"""
    tag = _tag()
    ledger = client.post(
        "/api/ledgers",
        headers=auth,
        json={
            "ledger_code": f"CL-{prefix}-{tag}",
            "pit_id": 2,
            "wet_tons": 12.0,
            "fibre_grade": "藓丘",
        },
    )
    assert ledger.status_code == 200, ledger.text
    ledger_id = ledger.json()["id"]

    rack = client.post(
        "/api/racks",
        headers=auth,
        json={
            "rack_code": f"DR-{prefix}-{tag}",
            "drying_mode": "露天条架",
            "ledger_ids": [ledger_id],
            "note": "pb_f02 夹具",
        },
    )
    assert rack.status_code == 200, rack.text
    rack_id = rack.json()["id"]

    moist_r = client.post(
        "/api/dry-readings",
        headers=auth,
        json={"rack_id": rack_id, "moisture_pct": 24.0, "use_stub": False},
    )
    assert moist_r.status_code == 200, moist_r.text

    closed = client.post(f"/api/racks/{rack_id}/close", headers=auth)
    assert closed.status_code == 200, closed.text

    shift = client.post(
        "/api/shifts",
        headers=auth,
        json={
            "shift_code": f"SH-{prefix}-{tag}",
            "machine_id": 1,
            "rack_ids": [rack_id],
            "brick_plan": 300,
            "note": "",
        },
    )
    assert shift.status_code == 200, shift.text
    shift_id = shift.json()["id"]

    bricks = client.patch(
        f"/api/shifts/{shift_id}/bricks",
        headers=auth,
        json={"brick_count": 320},
    )
    assert bricks.status_code == 200, bricks.text

    batch = client.post(f"/api/shifts/{shift_id}/batch", headers=auth)
    assert batch.status_code == 200, batch.text
    assert batch.json()["batched"] == 1

    sample = client.post(
        "/api/cal-samples",
        headers=auth,
        json={
            "shift_id": shift_id,
            "moisture_pct": moist,
            "mj_per_kg": mj,
            "use_stub": False,
        },
    )
    assert sample.status_code == 200, sample.text

    cert = client.post(
        "/api/certs",
        headers=auth,
        json={"cert_code": f"CF-{prefix}-{tag}", "shift_id": shift_id, "as_shadow": False},
    )
    assert cert.status_code == 200, cert.text
    assert cert.json()["status"] == "正式"
    assert cert.json()["grade"] == "合格"

    return {
        "tag": tag,
        "shift_id": shift_id,
        "shift_code": f"SH-{prefix}-{tag}",
        "cert_id": cert.json()["id"],
        "cert_code": f"CF-{prefix}-{tag}",
    }


def _register_bag_and_receipt(client, auth, batch: dict, prefix: str, *, receipt: bool = True, bag_suffix: str = ""):
    """登记一只送检样袋；receipt=True 时再登记回执。返回 (submission, receipt|None)。"""
    tag = batch["tag"]
    sub = client.post(
        "/api/heat/submissions",
        headers=auth,
        json={
            "submission_code": f"SJ-{prefix}-{tag}{bag_suffix}",
            "shift_id": batch["shift_id"],
            "bag_code": f"BAG-{tag}{bag_suffix}",
            "note": "热值样袋送检",
        },
    )
    assert sub.status_code == 200, sub.text
    submission = sub.json()
    receipt_row = None
    if receipt:
        rec = client.post(
            "/api/heat/receipts",
            headers=auth,
            json={
                "receipt_code": f"HS-{prefix}-{tag}{bag_suffix}",
                "submission_id": submission["id"],
                "lab_name": "泥炭热值实验室",
            },
        )
        assert rec.status_code == 200, rec.text
        receipt_row = rec.json()
    return submission, receipt_row


def test_fixture_sample_not_submitted_is_red_ready(client, auth):
    """夹具自检：批次已结批、有正式合格证，但台账上送检/回执皆空。"""
    batch = _build_batched_formal_batch(client, auth, "FIX")
    led = client.get("/api/heat/ledger", headers=auth)
    assert led.status_code == 200, led.text
    row = next(r for r in led.json()["rows"] if r["shift_id"] == batch["shift_id"])
    assert row["batched"] == 1
    assert row["qualified_cert"] is True
    assert row["submitted"] is False
    assert row["receipts_complete"] is False
    assert row["package_complete"] is False
    assert row["stampable"] is False
    assert row["stamp"] is None


def test_a1_stamp_without_receipt_rejected_and_stamp_table_empty(client, auth):
    """甲测核心：无回执仍增正式章 —— 必须拒写，章表零新增。"""
    batch = _build_batched_formal_batch(client, auth, "A1")

    r = client.post(
        "/api/ship/stamps",
        headers=auth,
        json={"stamp_code": f"ST-A1-{batch['tag']}", "shift_id": batch["shift_id"]},
    )
    assert r.status_code == 400, r.text
    detail = r.json()["detail"]
    assert "未送检" in detail, detail
    assert "合格章" in detail, detail

    # 章表零新增（按批次计数）
    assert _db_scalar(
        "SELECT COUNT(*) AS n FROM ship_stamps WHERE shift_id=?",
        (batch["shift_id"],),
    ) == 0
    # 全局章表也不应出现本次章号
    stamps = client.get("/api/ship/stamps", headers=auth).json()
    assert all(s["stamp_code"] != f"ST-A1-{batch['tag']}" for s in stamps)
    # 台账章栏仍为空
    led = client.get("/api/heat/ledger", headers=auth).json()
    row = next(r for r in led["rows"] if r["shift_id"] == batch["shift_id"])
    assert row["stamp"] is None
    # 不得留下盖章流水
    assert _db_scalar("SELECT COUNT(*) AS n FROM event_journal WHERE verb='ship.stamp'") == 0


def test_a2_service_layer_transaction_contract_zero_rows(client, auth):
    """甲测服务层：直调盖章服务，无回执抛业务错且事务内不落章行。"""
    from backend import ship_stamp_flow

    batch = _build_batched_formal_batch(client, auth, "A2")
    conn = __import__("app").db()

    with __import__("pytest").raises(Exception) as ei:
        ship_stamp_flow.stamp_heat_qualified(
            conn,
            stamp_code=f"ST-A2-{batch['tag']}",
            shift_id=batch["shift_id"],
            actor="briquer",
        )
    assert "未送检" in str(ei.value)

    assert store.fetchone(
        conn, "SELECT COUNT(*) AS n FROM ship_stamps WHERE shift_id=?", (batch["shift_id"],)
    )["n"] == 0


def test_a3_receipts_incomplete_rejected_zero_rows(client, auth):
    """两袋样只回一袋（回执未齐套）→ 正式章栏禁落笔，章表零新增。"""
    batch = _build_batched_formal_batch(client, auth, "A3")
    _register_bag_and_receipt(client, auth, batch, "A3", receipt=True, bag_suffix="-1")
    _register_bag_and_receipt(client, auth, batch, "A3", receipt=False, bag_suffix="-2")

    led = client.get("/api/heat/ledger", headers=auth).json()
    row = next(r for r in led["rows"] if r["shift_id"] == batch["shift_id"])
    assert row["submission_count"] == 2
    assert row["receipt_count"] == 1
    assert row["receipts_complete"] is False
    assert any("回执" in m for m in row["missing"])

    r = client.post(
        "/api/ship/stamps",
        headers=auth,
        json={"stamp_code": f"ST-A3-{batch['tag']}", "shift_id": batch["shift_id"]},
    )
    assert r.status_code == 400, r.text
    assert "回执" in r.json()["detail"]
    assert _db_scalar(
        "SELECT COUNT(*) AS n FROM ship_stamps WHERE shift_id=?", (batch["shift_id"],)
    ) == 0


def test_a4_stamp_after_receipts_complete_binds_receipts(client, auth):
    """回执齐套 → 路径一放行：正式章落库，并绑定送检单号与回执号。"""
    batch = _build_batched_formal_batch(client, auth, "A4")
    sub, rec = _register_bag_and_receipt(client, auth, batch, "A4")

    r = client.post(
        "/api/ship/stamps",
        headers=auth,
        json={
            "stamp_code": f"ST-A4-{batch['tag']}",
            "shift_id": batch["shift_id"],
            "receipt_code": rec["receipt_code"],
        },
    )
    assert r.status_code == 200, r.text
    stamp = r.json()
    assert stamp["status"] == "正式"
    assert stamp["shift_id"] == batch["shift_id"]
    assert stamp["stamp_code"] == f"ST-A4-{batch['tag']}"
    assert rec["receipt_code"] in stamp["receipt_codes"]
    assert sub["submission_code"] in stamp["submission_codes"]
    assert "送检合格章锁" in stamp["lock_name"]

    assert _db_scalar(
        "SELECT COUNT(*) AS n FROM ship_stamps WHERE shift_id=?", (batch["shift_id"],)
    ) == 1

    led = client.get("/api/heat/ledger", headers=auth).json()
    row = next(r for r in led["rows"] if r["shift_id"] == batch["shift_id"])
    assert row["package_complete"] is True
    assert row["stampable"] is False  # 已盖章，不可再盖
    assert row["stamp"] and row["stamp"]["stamp_code"] == stamp["stamp_code"]


def test_a5_duplicate_stamp_same_batch_conflicts_single_row(client, auth):
    """同批次第二次抢盖（不同章号）→ 409，章表仍仅一行。"""
    batch = _build_batched_formal_batch(client, auth, "A5")
    _register_bag_and_receipt(client, auth, batch, "A5")

    first = client.post(
        "/api/ship/stamps",
        headers=auth,
        json={"stamp_code": f"ST-A5-{batch['tag']}-1", "shift_id": batch["shift_id"]},
    )
    assert first.status_code == 200, first.text

    second = client.post(
        "/api/ship/stamps",
        headers=auth,
        json={"stamp_code": f"ST-A5-{batch['tag']}-2", "shift_id": batch["shift_id"]},
    )
    assert second.status_code == 409, second.text
    assert "合格章" in second.json()["detail"]

    assert _db_scalar(
        "SELECT COUNT(*) AS n FROM ship_stamps WHERE shift_id=?", (batch["shift_id"],)
    ) == 1
    assert _db_scalar("SELECT COUNT(*) AS n FROM ship_stamps") == 1


def test_a6_path_two_draft_bag_is_permanently_closed(client, auth):
    """选定路径一后，路径二（待核草稿袋 / 草稿章栏 / 整包迁入）必须永久关闭。"""
    # 不存在草稿袋/草稿章 HTTP 表面
    for path in ("/api/heat/drafts", "/api/heat/draft-bags", "/api/ship/draft-stamps"):
        assert client.get(path, headers=auth).status_code == 404, path

    # 库中不允许出现草稿袋/草稿章表
    import app as app_mod

    tables = store.fetchall(
        app_mod.db(),
        "SELECT name FROM sqlite_master WHERE type='table'",
    )
    names = " ".join(t["name"] for t in tables).lower()
    assert "draft" not in names
    assert "草稿" not in names

    # 手册必须写明路径抉择与关闭声明（产品内可追溯）
    meta = client.get("/api/meta").json()
    handbook_text = "\n".join(b.get("title", "") + b.get("body", "") for b in meta["handbook"])
    assert "路径一" in handbook_text
    assert "永久关闭" in handbook_text


def test_a7_viewer_cannot_write_heat_stamp(client):
    """只读巡察不得盖章（令牌/角色机制保持原样，仍由 identity 把关）。"""
    login = client.post("/api/login", json={"login_name": "viewer", "password": "peat-demo"})
    assert login.status_code == 200
    h = {"Authorization": f"Bearer {login.json()['token']}"}
    r = client.post(
        "/api/ship/stamps",
        headers=h,
        json={"stamp_code": f"ST-VIEWER-{_tag()}", "shift_id": 1},
    )
    assert r.status_code == 401, r.text
