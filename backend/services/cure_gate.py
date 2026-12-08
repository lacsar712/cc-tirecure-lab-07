# -*- coding: utf-8 -*-
"""联读门闩 · 轮胎硫化台。"""
from __future__ import annotations
from typing import Any
from db import connect


def _recon_checks(conn, ref: str = "") -> list[dict[str, Any]]:
    """账实同源对账：挂靠边跨表联查双写、签发候审窗、凭证旁路影子票。"""
    from services.rules import CERT_SIGNED_STATUSES, UNI_PASSED_STATUSES
    checks: list[dict[str, Any]] = []

    # 1) 均匀↔动平衡挂靠边对账：正式主行必须配过关边，且均匀仍在过关档
    rows = conn.execute(
        "SELECT b.bal_no AS bal_no, b.batch_no AS batch_no, e.edge_state AS edge_state, u.status AS uni_status"
        " FROM balance_recheck b"
        " LEFT JOIN uni_balance_edge e ON e.bal_no = b.bal_no"
        " LEFT JOIN uniformity_check u ON u.uni_no = e.uni_no"
    ).fetchall()
    bad = [
        dict(r) for r in rows
        if r["edge_state"] != "过关" or r["uni_status"] not in UNI_PASSED_STATUSES
    ]
    detail = f"挂靠边双写对账：正式动平衡{len(rows)}行，失配{len(bad)}行"
    if bad:
        names = "、".join(str(b["bal_no"]) for b in bad[:3])
        detail += f"（{names}；如 {bad[0]['bal_no']}@{bad[0]['batch_no']} 边={bad[0]['edge_state'] or '缺'} 均匀={bad[0]['uni_status'] or '缺'}）"
    else:
        detail += "，账实一致"
    checks.append({"title": "uni_bal_edge", "ok": not bad, "detail": detail + (f" · 引用={ref}" if ref else "")})

    # 2) 签发候审窗对账：签发档记录必须有均匀过关+正式动平衡 backing
    certs = conn.execute("SELECT cert_no, batch_no, status FROM cure_cert").fetchall()
    viol: list[str] = []
    pending = 0
    for c in certs:
        uni = conn.execute(
            "SELECT status FROM uniformity_check WHERE batch_no=? ORDER BY id DESC LIMIT 1",
            (c["batch_no"],),
        ).fetchone()
        bal_n = conn.execute(
            "SELECT COUNT(*) AS c FROM balance_recheck WHERE batch_no=?",
            (c["batch_no"],),
        ).fetchone()["c"]
        backed = bool(uni and uni["status"] in UNI_PASSED_STATUSES and bal_n > 0)
        if c["status"] in CERT_SIGNED_STATUSES:
            if not backed:
                viol.append(str(c["cert_no"]))
        elif not backed:
            pending += 1
    detail2 = f"签发候审对账：签发档失保{len(viol)}张，候审缺保{pending}张"
    if viol:
        detail2 += f"（{', '.join(viol[:3])}）"
    checks.append({"title": "cert_sign", "ok": not viol, "detail": detail2 + (f" · 引用={ref}" if ref else "")})

    # 3) 凭证旁路影子票对账：候审票永不计入正式台账
    sh = conn.execute(
        "SELECT COUNT(*) AS c FROM balance_shadow_ticket WHERE intent_state='候审'"
    ).fetchone()["c"]
    checks.append({
        "title": "shadow_track",
        "ok": True,
        "detail": f"凭证旁路影子票候审{sh}张，沉只读归档，不计入正式台账" + (f" · 引用={ref}" if ref else ""),
    })
    return checks


def snapshot(ref: str = "") -> dict[str, Any]:
    with connect() as conn:
        packs = {
        "greens": conn.execute("SELECT * FROM green_tire ORDER BY id DESC LIMIT 8").fetchall(),
        "batches": conn.execute("SELECT * FROM cure_batch ORDER BY id DESC LIMIT 8").fetchall(),
        "curves": conn.execute("SELECT * FROM press_curve ORDER BY id DESC LIMIT 8").fetchall(),
        "rheos": conn.execute("SELECT * FROM rheometer_point ORDER BY id DESC LIMIT 8").fetchall(),
        "cools": conn.execute("SELECT * FROM demold_cool ORDER BY id DESC LIMIT 8").fetchall(),
        "unifys": conn.execute("SELECT * FROM uniformity_check ORDER BY id DESC LIMIT 8").fetchall(),
        "balances": conn.execute("SELECT * FROM balance_recheck ORDER BY id DESC LIMIT 8").fetchall(),
        "certs": conn.execute("SELECT * FROM cure_cert ORDER BY id DESC LIMIT 8").fetchall(),
        }
        recon = _recon_checks(conn, ref)
    out = {k: [dict(r) for r in rows] for k, rows in packs.items()}
    checks = []
    for k, rows in out.items():
        ok = bool(rows)
        checks.append({
            "title": k,
            "ok": ok,
            "detail": ("已有记录" if ok else "尚无记录") + (f" · 引用={ref}" if ref else ""),
        })
    checks.extend(recon)
    from services.rules import rules_bundle
    return {
        "ref": ref,
        "pages": out,
        "rules": rules_bundle(),
        "readiness": {
            "summary_zh": "联读齐套概览：均匀未过禁开动平衡写口，签发候审只读均匀过关集合（账实同源对账）",
            "checks": checks,
        },
    }


def triage() -> dict[str, Any]:
    items = []
    snap = snapshot()
    for c in snap["readiness"]["checks"]:
        if not c["ok"]:
            items.append({"kind": "缺册", "ref": c["title"], "text": c["detail"]})
    from services.rules import all_rule_entries
    for e in all_rule_entries():
        if e.get("status") in {"草稿", "试硫", "试排", "试压", "试灰", "试酸", "失败"}:
            items.append({"kind": "规则提示", "ref": e["slug"], "text": e["hint"]})
    return {"count": len(items), "items": items}


def board() -> dict[str, Any]:
    t = triage()
    from services.rules import rules_bundle
    return {"title": '轮胎硫化台', "triage": t, "chain": '生胎入模 → 硫化批 → 温压曲线 → 硫变仪读点 → 出模冷却 → 均匀性测 → 动平衡复检 → 出厂硫化签', "rules": rules_bundle()}
