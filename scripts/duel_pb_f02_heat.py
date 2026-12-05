#!/usr/bin/env python3
"""duel_pb_f02_heat · peatbriq-02 切口决斗脚本。

场景：发运调度晨会点名 —— 热值样袋还在路上，合格章却已盖上。
本脚本对选定的**路径一**（送检回执核验与合格章写入共事务 + 锁面「送检合格章锁」）
做两段独立核验：

  1) 闸门探针：造一个「已结批 + 正式合格证」但**从未送检**的批次，
     尝试盖正式章 —— 必须被拒，且 ship_stamps 章表零新增；
  2) 争用决斗：同一齐套批次，两个独立工号会话（各自独立 SQLite 连接、
     各自登录令牌）在屏障后同时抢盖，连打 N 回合 —— 每回合必须
     恰好一成一败、章表恰好一行，锁痕迹挂在「送检合格章锁」。

用法：
    python scripts/duel_pb_f02_heat.py                # 临时库，3 回合
    python scripts/duel_pb_f02_heat.py --rounds 5
    python scripts/duel_pb_f02_heat.py --db /tmp/x.db

退出码 0 = 不变量成立（决斗通过）；非 0 = 出现「无回执落章」或「双成」。
"""
from __future__ import annotations

import argparse
import sys
import tempfile
import threading
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from backend import (  # noqa: E402
    calorific_flow,
    cut_flow,
    dry_flow,
    identity,
    press_batch_flow,
    store,
)

LOCK_PREFIX = "送检合格章锁"
GREEN = "\033[32m"
RED = "\033[31m"
YELLOW = "\033[33m"
RESET = "\033[0m"


def _tag() -> str:
    return uuid.uuid4().hex[:8]


def _log(kind: str, msg: str) -> None:
    color = {"PASS": GREEN, "FAIL": RED, "INFO": YELLOW, "DUEL": "\033[36m"}.get(kind, "")
    print(f"{color}[{kind}]{RESET} {msg}", flush=True)


def bootstrap_db(db_path: Path) -> None:
    conn = store.bootstrap(db_path)
    for name in ("duel_a", "duel_b"):
        conn.execute(
            "INSERT OR IGNORE INTO staff_accounts(login_name, pass_hash, display, role_code) "
            "VALUES (?,?,?,?)",
            (name, identity.hash_pass("peat-demo"), f"决斗工 {name}", "briquer"),
        )
    conn.commit()
    conn.close()


def build_batch(db_path: Path, tag: str, *, with_receipt: bool) -> int:
    """造批次主链路；with_receipt=False 时停在正式合格证（样袋未送检）。"""
    conn = store.open_db(db_path)
    try:
        ledger = cut_flow.register_cut(
            conn,
            ledger_code=f"CL-DUEL-{tag}",
            pit_id=2,
            wet_tons=10.0,
            fibre_grade="藓丘",
            actor="setup",
        )
        rack = dry_flow.open_rack(
            conn,
            rack_code=f"DR-DUEL-{tag}",
            drying_mode="露天条架",
            ledger_ids=[ledger["id"]],
            note="duel",
            actor="setup",
        )
        dry_flow.capture_moisture(
            conn, rack_id=rack["id"], moisture_pct=24.0, use_stub=False, actor="setup"
        )
        dry_flow.close_rack(conn, rack["id"], "setup")
        shift = press_batch_flow.open_shift(
            conn,
            shift_code=f"SH-DUEL-{tag}",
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
            cert_code=f"CF-DUEL-{tag}",
            shift_id=sid,
            as_shadow=False,
            actor="setup",
        )
        if with_receipt:
            from backend import heat_submit_flow

            sub = heat_submit_flow.register_submission(
                conn,
                submission_code=f"SJ-DUEL-{tag}",
                shift_id=sid,
                bag_code=f"BAG-DUEL-{tag}",
                note="样袋回执齐套",
                actor="setup",
            )
            heat_submit_flow.register_receipt(
                conn,
                receipt_code=f"HS-DUEL-{tag}",
                submission_id=sub["id"],
                lab_name="决斗热值实验室",
                actor="setup",
            )
        return sid
    finally:
        conn.close()


def stamp_count(db_path: Path, shift_id: int) -> int:
    conn = store.open_db(db_path)
    try:
        return store.fetchone(
            conn, "SELECT COUNT(*) AS n FROM ship_stamps WHERE shift_id=?", (shift_id,)
        )["n"]
    finally:
        conn.close()


def gate_probe(db_path: Path) -> bool:
    """甲测探针：未送检批次盖章必须被拒且章表零新增。"""
    from backend import ship_stamp_flow

    tag = f"GATE{_tag()}"
    sid = build_batch(db_path, tag, with_receipt=False)
    conn = store.open_db(db_path)
    rejected = False
    detail = ""
    try:
        try:
            ship_stamp_flow.stamp_heat_qualified(
                conn,
                stamp_code=f"ST-DUEL-GATE-{tag}",
                shift_id=sid,
                actor="duel_a",
            )
        except Exception as exc:  # noqa: BLE001
            rejected = True
            detail = f"{type(exc).__name__}: {exc}"
    finally:
        conn.close()
    rows = stamp_count(db_path, sid)
    ok = rejected and rows == 0 and "未送检" in detail
    if ok:
        _log("PASS", f"闸门探针：无回执盖章被拒（{detail}），章表新增 {rows} 行")
    else:
        _log("FAIL", f"闸门探针失守：rejected={rejected} rows={rows} detail={detail}")
    return ok


def duel_round(db_path: Path, round_idx: int) -> bool:
    """单回合双会话抢盖，返回该回合不变量是否成立。"""
    from backend import ship_stamp_flow

    tag = f"R{round_idx}{_tag()}"
    sid = build_batch(db_path, tag, with_receipt=True)
    barrier = threading.Barrier(2)
    results: list[dict] = []
    lock = threading.Lock()

    def worker(actor: str) -> None:
        conn = store.open_db(db_path)
        try:
            token = identity.login(conn, actor, "peat-demo")["token"]
            user = identity.require(token, write=True)
            barrier.wait(timeout=15)
            try:
                row = ship_stamp_flow.stamp_heat_qualified(
                    conn,
                    stamp_code=f"ST-DUEL-{tag}-{actor}",
                    shift_id=sid,
                    actor=user["login_name"],
                )
                with lock:
                    results.append({"actor": actor, "ok": True, "code": row["stamp_code"]})
            except Exception as exc:  # noqa: BLE001
                with lock:
                    results.append(
                        {
                            "actor": actor,
                            "ok": False,
                            "status": getattr(exc, "status_code", None),
                            "detail": str(exc),
                        }
                    )
        finally:
            conn.close()

    threads = [
        threading.Thread(target=worker, args=("duel_a",), name="session-duel_a"),
        threading.Thread(target=worker, args=("duel_b",), name="session-duel_b"),
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=40)
        if t.is_alive():
            _log("FAIL", f"回合 {round_idx}：线程 {t.name} 超时")
            return False

    winners = [r for r in results if r["ok"]]
    losers = [r for r in results if not r["ok"]]
    rows = stamp_count(db_path, sid)

    conn = store.open_db(db_path)
    try:
        traces = store.fetchall(
            conn,
            "SELECT actor, outcome FROM mutex_traces WHERE lock_name=?",
            (f"{LOCK_PREFIX}:{sid}",),
        )
        holders = store.fetchall(
            conn, "SELECT holder FROM mutex_holders WHERE lock_name=?", (f"{LOCK_PREFIX}:{sid}",)
        )
    finally:
        conn.close()

    ok = (
        len(results) == 2
        and len(winners) == 1
        and len(losers) == 1
        and losers[0].get("status") in (409, 400)
        and rows == 1
        and len(traces) >= 2
        and not holders
    )
    score = " | ".join(
        f"{r['actor']}={'成:' + r['code'] if r['ok'] else '败:' + str(r.get('status')) + ' ' + r.get('detail', '')[:48]}"
        for r in results
    )
    _log(
        "DUEL" if ok else "FAIL",
        f"回合 {round_idx} 批次 {sid}：{score} || 章表行数={rows} 锁痕迹={len(traces)} 残留持锁={len(holders)}",
    )
    return ok


def main() -> int:
    parser = argparse.ArgumentParser(description="peatbriq-02 热值样送检闸门双会话决斗")
    parser.add_argument("--db", default="", help="SQLite 路径（默认临时目录）")
    parser.add_argument("--rounds", type=int, default=3, help="争用回合数（默认 3）")
    args = parser.parse_args()

    if args.db:
        db_path = Path(args.db)
        db_path.parent.mkdir(parents=True, exist_ok=True)
        if db_path.exists():
            db_path.unlink()
    else:
        db_path = Path(tempfile.mkdtemp(prefix="duel_pb_f02_")) / "duel_heat.db"
    _log("INFO", f"库文件：{db_path}")
    bootstrap_db(db_path)

    gate_ok = gate_probe(db_path)
    round_oks = [duel_round(db_path, i + 1) for i in range(max(1, args.rounds))]
    all_ok = gate_ok and all(round_oks)

    print()
    if all_ok:
        _log("PASS", "决斗裁决：无回执零落章；双会话抢盖每回合一成一败、章表唯一；锁面「送检合格章锁」生效。")
        print(f"{GREEN}DUEL_pb_f02_heat = PASS{RESET}")
        return 0
    _log("FAIL", "决斗裁决：不变量被破坏（无回执落章或双成）。")
    print(f"{RED}DUEL_pb_f02_heat = FAIL{RESET}")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
