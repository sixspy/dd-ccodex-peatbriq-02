"""热值送检服务：样袋送检登记、送检回执、批次台账齐套视图。

编号 peatbriq-02 切口。晨会故障：热值样袋还在路上，发运合格章却已盖上。
主链路不变量：**热值样未送检（无送检单 / 回执未齐套）禁止写发运合格章**。

路线抉择（本切口独核）：选定**路径一**——回执核验与合格章写入在
``ship_stamp_flow.stamp_heat_qualified`` 的同一事务边界内完成，由锁面
「送检合格章锁:<shift_id>」串行化；回执缺失即抛错回滚，``ship_stamps``
章表零新增。路径二（合格意向先记待核草稿袋、回执到齐后服务端整包迁入）
**永久关闭**：本模块不设草稿袋表、不提供草稿写口，正式章只有 ``正式`` 态。
"""
from __future__ import annotations

import sqlite3
from datetime import datetime, timezone

from backend import store
from backend import press_batch_flow
from backend.policy import PolicyError


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


# ---------------------------------------------------------------- 送检/回执

def list_submissions(conn, shift_id: int | None = None) -> list[dict]:
    """送检样袋（左联回执与批次号），最新在前。"""
    sql = """
        SELECT h.*, s.shift_code,
               r.id AS receipt_id, r.receipt_code, r.lab_name, r.received_at
        FROM heat_submissions h
        JOIN press_shifts s ON s.id = h.shift_id
        LEFT JOIN heat_receipts r ON r.submission_id = h.id
    """
    if shift_id is not None:
        return store.fetchall(
            conn, sql + " WHERE h.shift_id=? ORDER BY h.id DESC", (shift_id,)
        )
    return store.fetchall(conn, sql + " ORDER BY h.id DESC")


def list_receipts(conn) -> list[dict]:
    return store.fetchall(
        conn,
        """
        SELECT r.*, h.submission_code, h.bag_code, s.shift_code
        FROM heat_receipts r
        JOIN heat_submissions h ON h.id = r.submission_id
        JOIN press_shifts s ON s.id = r.shift_id
        ORDER BY r.id DESC
        """,
    )


def get_submission(conn, submission_id: int) -> dict | None:
    return store.fetchone(conn, "SELECT * FROM heat_submissions WHERE id=?", (submission_id,))


def register_submission(
    conn,
    *,
    submission_code: str,
    shift_id: int,
    bag_code: str = "",
    note: str = "",
    actor: str,
) -> dict:
    """登记一只送出的热值样袋（= 完成「送检」动作，尚无回执）。"""
    shift = press_batch_flow.get_shift(conn, int(shift_id))
    if not shift:
        raise LookupError("批次（压砖机次）不存在")
    code = (submission_code or "").strip()
    if not code:
        raise PolicyError("送检单号不能为空")
    now = _now()
    try:
        cur = conn.execute(
            """
            INSERT INTO heat_submissions(
                submission_code, bag_code, shift_id, status, sent_at, actor, note, created_at
            ) VALUES (?,?,?,'已送检',?,?,?,?)
            """,
            (code, (bag_code or "").strip(), shift["id"], now, actor, note or "", now),
        )
    except sqlite3.IntegrityError as exc:
        conn.rollback()
        raise PolicyError(f"送检单号已存在：{code}") from exc
    sub_id = cur.lastrowid
    store.write_journal(
        conn,
        actor,
        "heat.submit",
        f"submission:{sub_id}",
        {"submission_code": code, "shift_id": shift["id"], "bag_code": bag_code},
    )
    conn.commit()
    return next(r for r in list_submissions(conn, shift["id"]) if r["id"] == sub_id)


def register_receipt(
    conn,
    *,
    receipt_code: str,
    submission_id: int | None = None,
    submission_code: str | None = None,
    lab_name: str = "",
    actor: str,
) -> dict:
    """登记送检回执：每只样袋一张回执；回执到齐是盖章的前置条件。"""
    code = (receipt_code or "").strip()
    if not code:
        raise PolicyError("送检回执号不能为空")

    sub: dict | None = None
    if submission_id is not None:
        sub = get_submission(conn, int(submission_id))
    elif submission_code:
        sub = store.fetchone(
            conn, "SELECT * FROM heat_submissions WHERE submission_code=?", (submission_code,)
        )
    if not sub:
        raise LookupError("送检样袋不存在，无法登记回执")

    dup = store.fetchone(
        conn, "SELECT id FROM heat_receipts WHERE submission_id=?", (sub["id"],)
    )
    if dup:
        raise PolicyError("该样袋已有送检回执，禁止重复登记")

    now = _now()
    try:
        cur = conn.execute(
            """
            INSERT INTO heat_receipts(
                receipt_code, submission_id, shift_id, lab_name, received_at, actor, created_at
            ) VALUES (?,?,?,?,?,?,?)
            """,
            (code, sub["id"], sub["shift_id"], lab_name or "", now, actor, now),
        )
    except sqlite3.IntegrityError as exc:
        conn.rollback()
        raise PolicyError(f"回执号已存在或回执重复：{code}") from exc
    receipt_id = cur.lastrowid
    conn.execute("UPDATE heat_submissions SET status='已回执' WHERE id=?", (sub["id"],))
    store.write_journal(
        conn,
        actor,
        "heat.receipt",
        f"receipt:{receipt_id}",
        {
            "receipt_code": code,
            "submission_id": sub["id"],
            "shift_id": sub["shift_id"],
        },
    )
    conn.commit()
    return store.fetchone(
        conn,
        """
        SELECT r.*, h.submission_code, h.bag_code, s.shift_code
        FROM heat_receipts r
        JOIN heat_submissions h ON h.id = r.submission_id
        JOIN press_shifts s ON s.id = r.shift_id
        WHERE r.id=?
        """,
        (receipt_id,),
    )


# ------------------------------------------------------- 批次台账齐套读模型

def qualified_cert_for_shift(conn, shift_id: int) -> dict | None:
    """该批次最新一张正式且达合格档（优燃/合格）的热值证。"""
    return store.fetchone(
        conn,
        """
        SELECT c.* FROM calorific_certs c
        WHERE c.shift_id=?
          AND c.is_shadow=0 AND c.status='正式'
          AND c.grade IN ('优燃','合格')
        ORDER BY c.id DESC LIMIT 1
        """,
        (shift_id,),
    )


def package_status(conn, shift: dict) -> dict:
    """单批次台账齐套状态 —— 送检页、发运页、盖章服务共用的唯一判定口径。

    齐套（package_complete）= 机次已结批 + 有正式合格热值证 +
    至少一只送检样袋且每只样袋都有回执（回执到齐）。
    stampable = 齐套且尚无正式合格章。
    """
    shift_id = shift["id"]
    subs = store.fetchall(
        conn, "SELECT * FROM heat_submissions WHERE shift_id=? ORDER BY id", (shift_id,)
    )
    recs = store.fetchall(
        conn,
        """
        SELECT r.* FROM heat_receipts r
        JOIN heat_submissions h ON h.id = r.submission_id
        WHERE h.shift_id=? ORDER BY r.id
        """,
        (shift_id,),
    )
    cert = qualified_cert_for_shift(conn, shift_id)
    stamp = store.fetchone(conn, "SELECT * FROM ship_stamps WHERE shift_id=?", (shift_id,))

    sub_codes = [s["submission_code"] for s in subs]
    rec_codes = [r["receipt_code"] for r in recs]
    submitted = len(subs) > 0
    receipts_complete = submitted and len(recs) >= len(subs)
    qualified_cert = cert is not None
    batched = int(shift.get("batched") or 0)

    missing: list[str] = []
    if not batched:
        missing.append("压砖机次未结批，批次台账未齐套")
    if not qualified_cert:
        missing.append("无正式合格热值证（档位须为优燃/合格）")
    if not submitted:
        missing.append("热值样未送检：无送检单与送检回执，禁止写发运合格章")
    elif not receipts_complete:
        missing.append(f"送检回执未齐：{len(recs)}/{len(subs)} 只样袋回执到齐")

    package_complete = bool(batched and qualified_cert and receipts_complete)
    stampable = package_complete and stamp is None

    return {
        "shift_id": shift_id,
        "shift_code": shift["shift_code"],
        "batched": batched,
        "batch_token": shift.get("batch_token") or "",
        "cert_id": cert["id"] if cert else None,
        "cert_code": cert["cert_code"] if cert else None,
        "grade": cert["grade"] if cert else None,
        "cert_status": cert["status"] if cert else None,
        "submission_count": len(subs),
        "receipt_count": len(recs),
        "submission_codes": sub_codes,
        "receipt_codes": rec_codes,
        "submitted": submitted,
        "receipts_complete": receipts_complete,
        "qualified_cert": qualified_cert,
        "package_complete": package_complete,
        "stampable": stampable,
        "missing": missing,
        "stamp": dict(stamp) if stamp else None,
    }


def ledger_board(conn) -> dict:
    """批次台账：全部机次的齐套/章栏视图 + 汇总计数。"""
    shifts = press_batch_flow.list_shifts(conn)
    rows = [package_status(conn, s) for s in shifts]
    awaiting = store.fetchone(
        conn,
        """
        SELECT COUNT(*) AS n FROM heat_submissions h
        LEFT JOIN heat_receipts r ON r.submission_id = h.id
        WHERE r.id IS NULL
        """,
    )["n"]
    summary = {
        "shift_count": len(rows),
        "complete_batch_count": sum(1 for r in rows if r["package_complete"]),
        "stampable_count": sum(1 for r in rows if r["stampable"]),
        "stamped_count": sum(1 for r in rows if r["stamp"] is not None),
        "awaiting_receipt_count": int(awaiting),
    }
    return {"rows": rows, "summary": summary}


def heat_board(conn) -> dict:
    """总览/看板用送检闸门计数。"""
    submission_count = store.fetchone(
        conn, "SELECT COUNT(*) AS n FROM heat_submissions"
    )["n"]
    receipt_count = store.fetchone(conn, "SELECT COUNT(*) AS n FROM heat_receipts")["n"]
    awaiting = store.fetchone(
        conn,
        """
        SELECT COUNT(*) AS n FROM heat_submissions h
        LEFT JOIN heat_receipts r ON r.submission_id = h.id
        WHERE r.id IS NULL
        """,
    )["n"]
    ledger = ledger_board(conn)
    return {
        "submission_count": int(submission_count),
        "receipt_count": int(receipt_count),
        "awaiting_receipt_count": int(awaiting),
        "complete_batch_count": ledger["summary"]["complete_batch_count"],
        "stamped_count": ledger["summary"]["stamped_count"],
    }
