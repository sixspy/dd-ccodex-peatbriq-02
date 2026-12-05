"""pb_f02 · 争用测：双会话抢盖不得「双成」。

并发段单独成文件、单独脚本（scripts/duel_pb_f02_heat.py）。

锁面：**送检合格章锁**（锁名 ``送检合格章锁:<shift_id>``，落在既有 mutex 表上）。
硬保证：``ship_stamps`` 对批次 ``shift_id`` 唯一 —— 即使两个会话同时穿过锁的
协作窗口，章表也只许一行；落败会话得到 409/争用错误，不得产生第二张正式章。

覆盖：
- 服务层双工号会话（各自独立 SQLite 连接 + 独立登录令牌）屏障齐发，连打 3 轮；
  每轮恰好一成一败、章表一行、锁痕迹挂在「送检合格章锁」上、锁持有者最终清空；
- HTTP 层同一会话顺序双盖：首盖 200、次盖 409、章表一行。
"""
from __future__ import annotations

import threading
import uuid

import pytest

from backend import calorific_flow, cut_flow, dry_flow, identity, press_batch_flow, store

LOCK_PREFIX = "送检合格章锁"


def _tag() -> str:
    return uuid.uuid4().hex[:8]


def _bootstrap_duel_db(tmp_path):
    db_path = tmp_path / "race_heat.db"
    conn = store.bootstrap(db_path)
    # 两个独立工号会话（令牌机制原样复用 identity）
    for name in ("duel_a", "duel_b"):
        conn.execute(
            "INSERT INTO staff_accounts(login_name, pass_hash, display, role_code) VALUES (?,?,?,?)",
            (name, identity.hash_pass("peat-demo"), f"决斗工 {name}", "briquer"),
        )
    conn.commit()
    conn.close()
    return db_path


def _build_ready_batch(db_path, tag: str) -> int:
    """服务层直接造一条「结批 + 正式合格证 + 送检 + 回执齐」的批次。"""
    conn = store.open_db(db_path)
    try:
        ledger = cut_flow.register_cut(
            conn,
            ledger_code=f"CL-RACE-{tag}",
            pit_id=2,
            wet_tons=10.0,
            fibre_grade="藓丘",
            actor="setup",
        )
        rack = dry_flow.open_rack(
            conn,
            rack_code=f"DR-RACE-{tag}",
            drying_mode="露天条架",
            ledger_ids=[ledger["id"]],
            note="race",
            actor="setup",
        )
        dry_flow.capture_moisture(
            conn, rack_id=rack["id"], moisture_pct=24.0, use_stub=False, actor="setup"
        )
        dry_flow.close_rack(conn, rack["id"], "setup")
        shift = press_batch_flow.open_shift(
            conn,
            shift_code=f"SH-RACE-{tag}",
            machine_id=1,
            rack_ids=[rack["id"]],
            brick_plan=300,
            note="",
            actor="setup",
        )
        sid = shift["id"]
        press_batch_flow.record_bricks(conn, sid, 320, "setup")
        press_batch_flow.close_batch(conn, sid, "setup")
        calorific_flow.capture_sample(
            conn,
            shift_id=sid,
            mj_per_kg=18.6,
            moisture_pct=22.0,
            use_stub=False,
            actor="setup",
        )
        calorific_flow.issue_cert(
            conn,
            cert_code=f"CF-RACE-{tag}",
            shift_id=sid,
            as_shadow=False,
            actor="setup",
        )
        from backend import heat_submit_flow

        sub = heat_submit_flow.register_submission(
            conn,
            submission_code=f"SJ-RACE-{tag}",
            shift_id=sid,
            bag_code=f"BAG-RACE-{tag}",
            note="",
            actor="setup",
        )
        heat_submit_flow.register_receipt(
            conn,
            receipt_code=f"HS-RACE-{tag}",
            submission_id=sub["id"],
            lab_name="竞速实验室",
            actor="setup",
        )
        return sid
    finally:
        conn.close()


def _duel_round(db_path, shift_id: int, tag: str, actors=("duel_a", "duel_b")) -> list[dict]:
    """两个独立会话、独立连接，屏障后同时抢盖同一批次。"""
    from backend import ship_stamp_flow

    barrier = threading.Barrier(len(actors))
    results: list[dict] = []
    results_lock = threading.Lock()

    def worker(actor: str) -> None:
        conn = store.open_db(db_path)
        try:
            token = identity.login(conn, actor, "peat-demo")["token"]
            user = identity.require(token, write=True)
            barrier.wait(timeout=15)
            try:
                row = ship_stamp_flow.stamp_heat_qualified(
                    conn,
                    stamp_code=f"ST-RACE-{tag}-{actor}",
                    shift_id=shift_id,
                    actor=user["login_name"],
                )
                with results_lock:
                    results.append({"actor": actor, "ok": True, "stamp_code": row["stamp_code"]})
            except Exception as exc:  # 落败方必须被拒，而不是双成
                with results_lock:
                    results.append(
                        {
                            "actor": actor,
                            "ok": False,
                            "exc": type(exc).__name__,
                            "status": getattr(exc, "status_code", None),
                            "detail": str(exc),
                        }
                    )
        finally:
            conn.close()

    threads = [threading.Thread(target=worker, args=(a,), name=f"duel-{a}") for a in actors]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=40)
        assert not t.is_alive(), "决斗线程超时未结束"
    return results


@pytest.mark.parametrize("round_idx", [1, 2, 3])
def test_dual_sessions_race_stamp_never_double_win(tmp_path, round_idx):
    db_path = _bootstrap_duel_db(tmp_path / f"r{round_idx}")
    tag = f"{_tag()}{round_idx}"
    shift_id = _build_ready_batch(db_path, tag)

    results = _duel_round(db_path, shift_id, tag)
    assert len(results) == 2, results

    winners = [r for r in results if r["ok"]]
    losers = [r for r in results if not r["ok"]]
    # 争用测核心断言：双会话抢盖不得双成
    assert len(winners) == 1, f"出现 {len(winners)} 个成功盖章（双成）：{results}"
    assert len(losers) == 1, results
    assert losers[0]["status"] in (409, 400), losers[0]
    assert "合格章" in losers[0]["detail"] or "锁" in losers[0]["detail"] or "占用" in losers[0]["detail"]

    # 章表硬约束：该批次恰好一行正式章
    checker = store.open_db(db_path)
    try:
        n = store.fetchone(checker, "SELECT COUNT(*) AS n FROM ship_stamps WHERE shift_id=?", (shift_id,))["n"]
        assert n == 1, f"章表出现 {n} 行（应为 1）"
        total = store.fetchone(checker, "SELECT COUNT(*) AS n FROM ship_stamps")["n"]
        assert total == 1
        stamp = store.fetchone(checker, "SELECT * FROM ship_stamps WHERE shift_id=?", (shift_id,))
        assert stamp["status"] == "正式"
        assert stamp["stamp_code"] == winners[0]["stamp_code"]
        assert LOCK_PREFIX in stamp["lock_name"]

        # 锁面痕迹：两个会话都在「送检合格章锁」上留痕（won/lost）
        traces = store.fetchall(
            checker,
            "SELECT actor, outcome FROM mutex_traces WHERE lock_name=? ORDER BY id",
            (f"{LOCK_PREFIX}:{shift_id}",),
        )
        assert len(traces) >= 2, traces
        actors_traced = {t["actor"] for t in traces}
        assert {"duel_a", "duel_b"} <= actors_traced, traces
        outcomes = {t["outcome"] for t in traces}
        assert outcomes <= {"won", "lost"} and outcomes
        # 决斗结束后锁持有者必须清空（finally 释放）
        holders = store.fetchall(checker, "SELECT * FROM mutex_holders WHERE lock_name=?",
                                 (f"{LOCK_PREFIX}:{shift_id}",))
        assert holders == [], holders
    finally:
        checker.close()


def test_http_sequential_double_stamp_conflicts(client, auth):
    """HTTP 双会话/重复盖章顺序场景：首盖成功，次盖 409，章表一行。"""
    tag = _tag()
    # 复用 mirage 风格的 API 链路造齐套批次
    ledger = client.post(
        "/api/ledgers", headers=auth,
        json={"ledger_code": f"CL-RACEHTTP-{tag}", "pit_id": 2, "wet_tons": 10.0},
    )
    assert ledger.status_code == 200, ledger.text
    rack = client.post(
        "/api/racks", headers=auth,
        json={"rack_code": f"DR-RACEHTTP-{tag}", "ledger_ids": [ledger.json()["id"]]},
    )
    assert rack.status_code == 200, rack.text
    rid = rack.json()["id"]
    client.post("/api/dry-readings", headers=auth, json={"rack_id": rid, "moisture_pct": 24.0})
    client.post(f"/api/racks/{rid}/close", headers=auth)
    shift = client.post(
        "/api/shifts", headers=auth,
        json={"shift_code": f"SH-RACEHTTP-{tag}", "machine_id": 1, "rack_ids": [rid], "brick_plan": 200},
    )
    sid = shift.json()["id"]
    client.patch(f"/api/shifts/{sid}/bricks", headers=auth, json={"brick_count": 200})
    client.post(f"/api/shifts/{sid}/batch", headers=auth)
    client.post(
        "/api/cal-samples", headers=auth,
        json={"shift_id": sid, "moisture_pct": 22.0, "mj_per_kg": 18.8},
    )
    cert = client.post(
        "/api/certs", headers=auth,
        json={"cert_code": f"CF-RACEHTTP-{tag}", "shift_id": sid},
    )
    assert cert.status_code == 200, cert.text
    sub = client.post(
        "/api/heat/submissions", headers=auth,
        json={"submission_code": f"SJ-RACEHTTP-{tag}", "shift_id": sid, "bag_code": f"BAG-{tag}"},
    )
    assert sub.status_code == 200, sub.text
    rec = client.post(
        "/api/heat/receipts", headers=auth,
        json={"receipt_code": f"HS-RACEHTTP-{tag}", "submission_id": sub.json()["id"]},
    )
    assert rec.status_code == 200, rec.text

    first = client.post(
        "/api/ship/stamps", headers=auth,
        json={"stamp_code": f"ST-RACEHTTP-{tag}-1", "shift_id": sid},
    )
    assert first.status_code == 200, first.text
    second = client.post(
        "/api/ship/stamps", headers=auth,
        json={"stamp_code": f"ST-RACEHTTP-{tag}-2", "shift_id": sid},
    )
    assert second.status_code == 409, second.text

    import app as app_mod

    n = store.fetchone(
        app_mod.db(), "SELECT COUNT(*) AS n FROM ship_stamps WHERE shift_id=?", (sid,)
    )["n"]
    assert n == 1


def test_lock_surface_is_named_heat_stamp_lock(client, auth):
    """锁面名称必须是「送检合格章锁」，并可在 /api/mutex 痕迹中看到。"""
    tag = _tag()
    # 造一个无回执批次触发一次被拒盖章（acquire 之前的业务校验不会碰锁；
    # 齐套批次的成功盖章会在锁面留 won 痕迹）。
    ledger = client.post(
        "/api/ledgers", headers=auth,
        json={"ledger_code": f"CL-LOCK-{tag}", "pit_id": 2, "wet_tons": 8.0},
    )
    rack = client.post(
        "/api/racks", headers=auth,
        json={"rack_code": f"DR-LOCK-{tag}", "ledger_ids": [ledger.json()["id"]]},
    )
    rid = rack.json()["id"]
    client.post("/api/dry-readings", headers=auth, json={"rack_id": rid, "moisture_pct": 23.0})
    client.post(f"/api/racks/{rid}/close", headers=auth)
    shift = client.post(
        "/api/shifts", headers=auth,
        json={"shift_code": f"SH-LOCK-{tag}", "machine_id": 2, "rack_ids": [rid], "brick_plan": 180},
    )
    sid = shift.json()["id"]
    client.patch(f"/api/shifts/{sid}/bricks", headers=auth, json={"brick_count": 180})
    client.post(f"/api/shifts/{sid}/batch", headers=auth)
    client.post(
        "/api/cal-samples", headers=auth,
        json={"shift_id": sid, "moisture_pct": 23.0, "mj_per_kg": 18.2},
    )
    client.post(
        "/api/certs", headers=auth,
        json={"cert_code": f"CF-LOCK-{tag}", "shift_id": sid},
    )
    sub = client.post(
        "/api/heat/submissions", headers=auth,
        json={"submission_code": f"SJ-LOCK-{tag}", "shift_id": sid, "bag_code": f"BAGL-{tag}"},
    )
    client.post(
        "/api/heat/receipts", headers=auth,
        json={"receipt_code": f"HS-LOCK-{tag}", "submission_id": sub.json()["id"]},
    )
    r = client.post(
        "/api/ship/stamps", headers=auth,
        json={"stamp_code": f"ST-LOCK-{tag}", "shift_id": sid},
    )
    assert r.status_code == 200, r.text

    mutex_state = client.get("/api/mutex", headers=auth).json()
    lock_traces = [t for t in mutex_state["traces"] if t["lock_name"].startswith(LOCK_PREFIX)]
    assert lock_traces, mutex_state
    assert any(t["outcome"] == "won" for t in lock_traces)
    # 盖章完成后锁已释放，holders 中不应残留该锁
    assert not [h for h in mutex_state["holders"] if h["lock_name"].startswith(LOCK_PREFIX)]
