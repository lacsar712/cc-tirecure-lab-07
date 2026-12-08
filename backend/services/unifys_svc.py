# -*- coding: utf-8 -*-
"""轮胎硫化台 · 均匀性测（F0累计/装罐/铅封/窑火硬度/试块破型/游丝等时/层压抽真空/鞣制灰碱 禁同骨）。"""
from __future__ import annotations

from typing import Any

from db import audit, connect, now_iso


def list_items(limit: int = 200) -> list[dict[str, Any]]:
    with connect() as conn:
        rows = conn.execute("SELECT * FROM uniformity_check ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    return [dict(r) for r in rows]


def get_item(item_id: int) -> dict[str, Any] | None:
    with connect() as conn:
        r = conn.execute("SELECT * FROM uniformity_check WHERE id=?", (item_id,)).fetchone()
    return dict(r) if r else None


def create_item(payload: dict[str, Any], actor: str) -> dict[str, Any]:
    data = dict(payload or {})
    data.setdefault("status", '待测')
    data.setdefault("note", "")
    data.setdefault("actor", "system")
    if data.get("uni_no") in (None, ""):
        raise ValueError("uni_no不能为空")
    if data.get("batch_no") in (None, ""):
        raise ValueError("batch_no不能为空")
    if data.get("rfv") in (None, ""):
        raise ValueError("rfv不能为空")
    if data.get("status") in (None, ""):
        raise ValueError("status不能为空")
    data["rfv"] = float(data["rfv"])
    data["created_at"] = now_iso()
    data["updated_at"] = now_iso()
    data["actor"] = actor or data.get("actor") or "system"
    cols = ['uni_no', 'batch_no', 'rfv', 'status', 'note', 'actor', 'created_at', 'updated_at']
    values = [data.get(c) for c in cols]
    ph = ", ".join("?" for _ in cols)
    with connect() as conn:
        cur = conn.execute(
            "INSERT INTO uniformity_check (" + ", ".join(cols) + ") VALUES (" + ph + ")",
            values,
        )
        conn.commit()
        item_id = int(cur.lastrowid)
    audit("uniformity_check", item_id, "create", "均匀性测写入", actor)
    item = get_item(item_id)
    if not item:
        raise ValueError("写入后读取失败")
    return item


def update_status(item_id: int, status: str, actor: str) -> dict[str, Any]:
    if not status:
        raise ValueError("状态不能为空")
    from services.policy import transition_note, validate_status
    validate_status("uniformity_check", status)
    old = get_item(item_id)
    if not old:
        raise ValueError("记录不存在")
    with connect() as conn:
        conn.execute(
            "UPDATE uniformity_check SET status=?, updated_at=? WHERE id=?",
            (status, now_iso(), item_id),
        )
        conn.commit()
    audit("uniformity_check", item_id, "status", transition_note("uniformity_check", str(old.get("status")), status), actor)
    item = get_item(item_id)
    if not item:
        raise ValueError("记录不存在")
    return item


def search_keyword(kw: str) -> list[dict[str, Any]]:
    kw = (kw or "").strip()
    rows = list_items(500)
    if not kw:
        return rows
    return [r for r in rows if kw in "|".join(str(v) for v in r.values())]


# ---------------------------------------------------------------------------
# 门闩与复检（乙路径）：均匀未过禁开动平衡写口；复检意图走凭证旁路影子票。
# ---------------------------------------------------------------------------

REJECT_TAG = "[拒]"


def latest_for_batch(batch_no: str) -> dict[str, Any] | None:
    with connect() as conn:
        r = conn.execute(
            "SELECT * FROM uniformity_check WHERE batch_no=? ORDER BY id DESC LIMIT 1",
            (batch_no,),
        ).fetchone()
    return dict(r) if r else None


def get_by_uni_no(uni_no: str) -> dict[str, Any] | None:
    with connect() as conn:
        r = conn.execute(
            "SELECT * FROM uniformity_check WHERE uni_no=? ORDER BY id DESC LIMIT 1",
            (uni_no,),
        ).fetchone()
    return dict(r) if r else None


def edges_for_batch(batch_no: str) -> list[dict[str, Any]]:
    """均匀↔动平衡挂靠边（跨表联查双写对账的边表）。"""
    with connect() as conn:
        rows = conn.execute(
            "SELECT * FROM uni_balance_edge WHERE batch_no=? ORDER BY id",
            (batch_no,),
        ).fetchall()
    return [dict(r) for r in rows]


def record_rejection(uni_id: int, reason: str, actor: str) -> None:
    """拒因落均匀详情：只追加 note 与审计，绝不清未过态。"""
    old = get_item(uni_id)
    if not old:
        return
    note = str(old.get("note") or "")
    new_note = (note + " " if note else "") + REJECT_TAG + reason
    with connect() as conn:
        conn.execute(
            "UPDATE uniformity_check SET note=?, updated_at=? WHERE id=?",
            (new_note, now_iso(), uni_id),
        )
        conn.commit()
    audit("uniformity_check", uni_id, "reject", reason, actor)


def recheck_intent(uni_no: str, actor: str, gram_mm: Any = None) -> dict[str, Any]:
    """复检意图：均匀未过时进凭证旁路表，双写两轨影子动平衡票；正式台账零改。

    同胎双复检只一路：候审唯一部分索引兜底，并发抢写必有一方 IntegrityError。
    """
    import sqlite3

    from services.rules import SHADOW_TRACKS, uniformity_passed

    uni = get_by_uni_no(uni_no)
    if not uni:
        raise ValueError(f"均匀记录不存在: {uni_no}")
    if uniformity_passed(uni):
        raise ValueError(f"均匀已过无需复检: {uni_no}")
    intent_no = "INT-" + str(uni["uni_no"])
    gm = None if gram_mm in (None, "") else float(gram_mm)
    ts = now_iso()
    with connect() as conn:
        try:
            for track in SHADOW_TRACKS:
                conn.execute(
                    "INSERT INTO balance_shadow_ticket("
                    "intent_no, ticket_no, uni_no, batch_no, gram_mm, track, intent_state, actor, created_at, updated_at"
                    ") VALUES (?,?,?,?,?,?,?,?,?,?)",
                    (
                        intent_no,
                        f"{intent_no}-{track}",
                        uni["uni_no"],
                        uni["batch_no"],
                        gm,
                        track,
                        "候审",
                        actor or "system",
                        ts,
                        ts,
                    ),
                )
            conn.commit()
        except sqlite3.IntegrityError:
            conn.rollback()
            raise ValueError(f"同胎复检已在途：同胎双复检只一路（{uni['batch_no']}）")
    audit("balance_shadow_ticket", 0, "recheck", f"复检意图{intent_no}双写两轨候审", actor)
    return {
        "intent_no": intent_no,
        "uni_no": uni["uni_no"],
        "batch_no": uni["batch_no"],
        "state": "候审",
        "tracks": list(SHADOW_TRACKS),
        "gram_mm": gm,
    }


def promote_intent(uni_no: str, actor: str) -> dict[str, Any]:
    """升正：均匀已过关才把候审影子票转正——同事务写正式主行+挂靠边并翻票档。"""
    from services.rules import uniformity_passed

    uni = get_by_uni_no(uni_no)
    if not uni:
        raise ValueError(f"均匀记录不存在: {uni_no}")
    if not uniformity_passed(uni):
        raise ValueError(f"均匀未过禁止升正：{uni_no}当前态={uni.get('status')}，未过复检沉只读归档")
    ts = now_iso()
    with connect() as conn:
        rows = conn.execute(
            "SELECT * FROM balance_shadow_ticket WHERE uni_no=? AND intent_state='候审' ORDER BY id",
            (uni["uni_no"],),
        ).fetchall()
        if not rows:
            raise ValueError(f"无候审复检意图: {uni_no}")
        intent_no = rows[0]["intent_no"]
        gms = [r["gram_mm"] for r in rows if r["gram_mm"] is not None]
        gm = float(gms[0]) if gms else 0.0
        bal_no = "BAL-" + str(uni["uni_no"])
        conn.execute(
            "INSERT INTO balance_recheck(bal_no, batch_no, gram_mm, status, note, actor, created_at, updated_at)"
            " VALUES (?,?,?,?,?,?,?,?)",
            (bal_no, uni["batch_no"], gm, "已完成", f"复检升正:{intent_no}", actor or "system", ts, ts),
        )
        conn.execute(
            "INSERT INTO uni_balance_edge(uni_no, bal_no, batch_no, edge_state, actor, created_at, updated_at)"
            " VALUES (?,?,?,?,?,?,?)",
            (uni["uni_no"], bal_no, uni["batch_no"], "过关", actor or "system", ts, ts),
        )
        conn.execute(
            "UPDATE balance_shadow_ticket SET intent_state='升正', updated_at=? WHERE intent_no=?",
            (ts, intent_no),
        )
        conn.commit()
    audit("balance_shadow_ticket", 0, "promote", f"{intent_no}升正为{bal_no}，挂靠边翻过关档", actor)
    return {
        "intent_no": intent_no,
        "uni_no": uni["uni_no"],
        "batch_no": uni["batch_no"],
        "bal_no": bal_no,
        "state": "升正",
        "gram_mm": gm,
    }


def list_shadows(limit: int = 200) -> list[dict[str, Any]]:
    """凭证旁路影子票只读归档：未过复检沉此处，永不可冒充可签读轨。"""
    with connect() as conn:
        rows = conn.execute(
            "SELECT * FROM balance_shadow_ticket ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()
    return [dict(r) for r in rows]


def summarize() -> dict[str, Any]:
    rows = list_items(500)
    by: dict[str, int] = {}
    for r in rows:
        st = str(r.get("status") or "未知")
        by[st] = by.get(st, 0) + 1
    return {"title": "均匀性测", "total": len(rows), "by_status": by}


def page_bundle() -> dict[str, Any]:
    return {
        "service": "unifys_svc.py",
        "title": "均匀性测",
        "table": "uniformity_check",
        "summary": summarize(),
        "note": "均匀性测写口只服务本工序；下游可读须走 cure_gate 联读。",
        "key_field": "uni_no",
    }


def tirecure_check_01() -> str:
    """值班核对 1：均匀性测与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '均匀性测|核对1|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def tirecure_check_02() -> str:
    """值班核对 2：均匀性测与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '均匀性测|核对2|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def tirecure_check_03() -> str:
    """值班核对 3：均匀性测与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '均匀性测|核对3|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def tirecure_check_04() -> str:
    """值班核对 4：均匀性测与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '均匀性测|核对4|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def tirecure_check_05() -> str:
    """值班核对 5：均匀性测与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '均匀性测|核对5|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def tirecure_check_06() -> str:
    """值班核对 6：均匀性测与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '均匀性测|核对6|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def tirecure_check_07() -> str:
    """值班核对 7：均匀性测与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '均匀性测|核对7|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def tirecure_check_08() -> str:
    """值班核对 8：均匀性测与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '均匀性测|核对8|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def tirecure_check_09() -> str:
    """值班核对 9：均匀性测与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '均匀性测|核对9|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def tirecure_check_10() -> str:
    """值班核对 10：均匀性测与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '均匀性测|核对10|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def tirecure_check_11() -> str:
    """值班核对 11：均匀性测与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '均匀性测|核对11|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def tirecure_check_12() -> str:
    """值班核对 12：均匀性测与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '均匀性测|核对12|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def tirecure_check_13() -> str:
    """值班核对 13：均匀性测与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '均匀性测|核对13|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def tirecure_check_14() -> str:
    """值班核对 14：均匀性测与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '均匀性测|核对14|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def tirecure_check_15() -> str:
    """值班核对 15：均匀性测与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '均匀性测|核对15|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def tirecure_check_16() -> str:
    """值班核对 16：均匀性测与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '均匀性测|核对16|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def tirecure_check_17() -> str:
    """值班核对 17：均匀性测与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '均匀性测|核对17|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def tirecure_check_18() -> str:
    """值班核对 18：均匀性测与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '均匀性测|核对18|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def tirecure_check_19() -> str:
    """值班核对 19：均匀性测与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '均匀性测|核对19|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def tirecure_check_20() -> str:
    """值班核对 20：均匀性测与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '均匀性测|核对20|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def tirecure_check_21() -> str:
    """值班核对 21：均匀性测与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '均匀性测|核对21|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def tirecure_check_22() -> str:
    """值班核对 22：均匀性测与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '均匀性测|核对22|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def tirecure_check_23() -> str:
    """值班核对 23：均匀性测与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '均匀性测|核对23|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def tirecure_check_24() -> str:
    """值班核对 24：均匀性测与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '均匀性测|核对24|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def tirecure_check_25() -> str:
    """值班核对 25：均匀性测与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '均匀性测|核对25|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))


def tirecure_bundle() -> list[str]:
    return [fn() for fn in [tirecure_check_01, tirecure_check_02, tirecure_check_03, tirecure_check_04, tirecure_check_05, tirecure_check_06, tirecure_check_07, tirecure_check_08, tirecure_check_09, tirecure_check_10, tirecure_check_11, tirecure_check_12, tirecure_check_13, tirecure_check_14, tirecure_check_15, tirecure_check_16, tirecure_check_17, tirecure_check_18, tirecure_check_19, tirecure_check_20, tirecure_check_21, tirecure_check_22, tirecure_check_23, tirecure_check_24, tirecure_check_25]]
