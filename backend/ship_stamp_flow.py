"""发运盖章服务：发运合格章的唯一正式写口（peatbriq-02 · 路径一）。

故障形态：热值样袋还在路上（无送检、无回执），发运合格章却已盖上。

正确落库（本切口选定路径一，路径二草稿袋永久关闭）：

1. 盖章前按 ``heat_submit_flow.package_status`` 做台账齐套判定
   （结批 + 正式合格热值证 + 送检袋回执齐），缺失即抛业务错；
2. 进入锁面「送检合格章锁:<shift_id>」（``backend.mutex``），
   同批次并发抢盖先在协作锁上 fast-fail 并留 won/lost 痕迹；
3. 锁内复读齐套状态后，在**同一事务**写入 ``ship_stamps`` 正式章行并记流水，
   任一校验/约束失败即回滚 —— 回执缺失则章表零新增；
4. ``ship_stamps.shift_id UNIQUE`` 是跨连接真实争用的最终硬保证：
   双会话同时穿过锁窗口时，第二个 INSERT 触发 IntegrityError，
   转 409 争用落败，章表永远只有一行。
"""
from __future__ import annotations

import sqlite3
from datetime import datetime, timezone

from fastapi import HTTPException

from backend import heat_submit_flow, mutex, press_batch_flow, store
from backend.policy import PolicyError


def list_stamps(conn) -> list[dict]:
    return store.fetchall(
        conn,
        """
        SELECT st.*, s.shift_code, m.machine_code
        FROM ship_stamps st
        JOIN press_shifts s ON s.id = st.shift_id
        LEFT JOIN press_machines m ON m.id = s.machine_id
        ORDER BY st.id DESC
        """,
    )


def get_stamp(conn, stamp_id: int) -> dict | None:
    return store.fetchone(conn, "SELECT * FROM ship_stamps WHERE id=?", (stamp_id,))


def stamp_heat_qualified(
    conn,
    *,
    stamp_code: str,
    shift_id: int,
    actor: str,
    receipt_code: str | None = None,
) -> dict:
    """对指定批次盖「发运合格章」。不满足送检闸门时拒写（章表零新增）。"""
    code = (stamp_code or "").strip()
    if not code:
        raise PolicyError("合格章号不能为空")

    shift = press_batch_flow.get_shift(conn, int(shift_id))
    if not shift:
        raise LookupError("批次（压砖机次）不存在")

    # ---- 事务前只读闸门：给出精确拒因（甲测/乙测的验红口径）----
    status = heat_submit_flow.package_status(conn, shift)
    if status["stamp"] is not None:
        raise HTTPException(
            status_code=409,
            detail=(
                f"批次 {shift['shift_code']} 已盖正式合格章 "
                f"{status['stamp']['stamp_code']}，禁止重复盖章"
            ),
        )
    if not status["batched"]:
        raise PolicyError("压砖机次未结批，批次台账未齐套，禁止写发运合格章")
    if not status["qualified_cert"]:
        raise PolicyError("无正式合格热值证（优燃/合格档），禁止盖发运合格章")
    if not status["submitted"]:
        # 主链路不变量的核心拒因，文案保留「未送检」原词以便晨会核对
        raise PolicyError("热值样未送检：无送检回执，禁止写发运合格章")
    if not status["receipts_complete"]:
        raise PolicyError("热值送检回执未到齐，正式章栏禁止落笔")
    if receipt_code and receipt_code not in status["receipt_codes"]:
        raise PolicyError(f"绑定的送检回执 {receipt_code} 不存在或不属于该批次")

    lock_name = mutex.heat_stamp_lock_name(shift["id"])

    # ---- 并发段：锁面「送检合格章锁」----
    mutex.acquire(conn, lock_name, actor)  # 他人持锁且未过期 → 409 并记 lost 痕迹
    try:
        mutex.require_holder(conn, lock_name, actor)

        # 锁内复读：等待锁期间状态可能已被其他会话改变
        shift_locked = press_batch_flow.get_shift(conn, shift["id"])
        status_locked = heat_submit_flow.package_status(conn, shift_locked)
        if status_locked["stamp"] is not None:
            raise HTTPException(
                status_code=409,
                detail=f"批次 {shift_locked['shift_code']} 已被另一会话盖正式合格章",
            )
        if not (
            status_locked["batched"]
            and status_locked["qualified_cert"]
            and status_locked["submitted"]
            and status_locked["receipts_complete"]
        ):
            raise PolicyError("送检回执齐套状态已变化，禁止写发运合格章")

        now = datetime.now(timezone.utc).isoformat()
        try:
            cur = conn.execute(
                """
                INSERT INTO ship_stamps(
                    stamp_code, shift_id, submission_codes, receipt_codes, grade,
                    status, lock_name, actor, created_at
                ) VALUES (?,?,?,?,?,'正式',?,?,?)
                """,
                (
                    code,
                    shift["id"],
                    ",".join(status_locked["submission_codes"]),
                    ",".join(status_locked["receipt_codes"]),
                    status_locked["grade"] or "",
                    lock_name,
                    actor,
                    now,
                ),
            )
        except sqlite3.IntegrityError as exc:
            # 双会话同时穿过协作锁窗口时，shift_id UNIQUE 兜底：章表只许一行
            conn.rollback()
            raise HTTPException(
                status_code=409,
                detail="送检合格章争用落败：同批次正式章已由另一会话落库，章表仅许一行",
            ) from exc

        stamp_id = cur.lastrowid
        store.write_journal(
            conn,
            actor,
            "ship.stamp",
            f"stamp:{stamp_id}",
            {
                "stamp_code": code,
                "shift_id": shift["id"],
                "submission_codes": status_locked["submission_codes"],
                "receipt_codes": status_locked["receipt_codes"],
                "lock": lock_name,
            },
        )
        conn.commit()
        return get_stamp(conn, stamp_id)
    finally:
        # 条件释放：争用中锁可能已被他人接管，不抛 403 污染已提交结果
        mutex.release_if_holder(conn, lock_name, actor)


def stamp_board(conn) -> dict:
    stamps = list_stamps(conn)
    return {"recent": stamps[:12], "stamp_count": len(stamps)}
