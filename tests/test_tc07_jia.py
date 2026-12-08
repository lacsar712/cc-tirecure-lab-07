# -*- coding: utf-8 -*-
"""甲路径：均匀未过 → 同事务拒写动平衡主行与均匀挂靠边。

失败测甲（事故原型）：动平衡主行在而 RFV 仍红灯、均匀挂靠边未翻过关档。
过关四条之一/二/三：动平衡正式不增、拒因在均匀详情、未过态未清。
"""
from __future__ import annotations

import pytest

from db import connect, now_iso


def test_balance_write_rejected_when_uni_not_passed(lab):
    from services import balances_svc, unifys_svc

    # 事故现场：UNI_-06 / BATC-06 均匀性测仍 待测（RFV 未过线）
    uni0 = unifys_svc.latest_for_batch("BATC-06")
    assert uni0["uni_no"] == "UNI_-06"
    assert uni0["status"] == "待测"
    assert balances_svc.official_set_for_batch("BATC-06") == []

    # 动平衡台试图写下克毫米 → 写口必须拒
    with pytest.raises(ValueError) as ei:
        balances_svc.create_item(
            {"bal_no": "BAL-JIA-01", "batch_no": "BATC-06", "gram_mm": 3.2, "status": "已完成"},
            "tester",
        )
    assert "均匀未过禁开动平衡写口" in str(ei.value)

    # 过关一：动平衡正式不增
    assert balances_svc.official_set_for_batch("BATC-06") == []
    # 过关二：拒因在均匀详情
    uni1 = unifys_svc.latest_for_batch("BATC-06")
    assert "均匀未过禁开动平衡写口" in (uni1["note"] or "")
    # 过关三：未过态未清（均匀仍 待测，未被刷绿）
    assert uni1["status"] == "待测"
    # 均匀挂靠边同步未写（同事务同拒）
    assert unifys_svc.edges_for_batch("BATC-06") == []


def test_balance_write_without_uni_record_rejected(lab):
    from services import balances_svc

    with pytest.raises(ValueError) as ei:
        balances_svc.create_item(
            {"bal_no": "BAL-JIA-02", "batch_no": "BATC-NONE", "gram_mm": 1.0, "status": "已完成"},
            "tester",
        )
    assert "均匀未过禁开动平衡写口" in str(ei.value)
    assert balances_svc.official_set_for_batch("BATC-NONE") == []


def test_balance_write_ok_after_uni_passed_and_edge_flipped(lab):
    from services import balances_svc, unifys_svc

    uni = unifys_svc.latest_for_batch("BATC-06")
    unifys_svc.update_status(uni["id"], "已完成", "tester")

    item = balances_svc.create_item(
        {"bal_no": "BAL-JIA-03", "batch_no": "BATC-06", "gram_mm": 2.4, "status": "已完成"},
        "tester",
    )
    assert item["bal_no"] == "BAL-JIA-03"
    # 双写对账：主行 + 挂靠边同事务落库，边翻过关档
    edges = unifys_svc.edges_for_batch("BATC-06")
    assert len(edges) == 1
    assert edges[0]["edge_state"] == "过关"
    assert edges[0]["uni_no"] == "UNI_-06"
    assert edges[0]["bal_no"] == "BAL-JIA-03"


def test_recon_flags_rogue_balance_row_while_rfv_red(lab):
    """失败测甲：手工造事故——动平衡主行在、RFV 仍红、挂靠边未翻过关档 → 联读对账必须见红。"""
    uni_row_id = None
    with connect() as conn:
        uni_row_id = conn.execute(
            "SELECT id FROM uniformity_check WHERE uni_no='UNI_-06'"
        ).fetchone()["id"]
        conn.execute(
            "INSERT INTO balance_recheck(bal_no, batch_no, gram_mm, status, note, actor, created_at, updated_at)"
            " VALUES ('BAL-ROGUE', 'BATC-06', 9.9, '已完成', 'rogue', 'rogue', ?, ?)",
            (now_iso(), now_iso()),
        )
        conn.execute(
            "INSERT INTO uni_balance_edge(uni_no, bal_no, batch_no, edge_state, actor, created_at, updated_at)"
            " VALUES ('UNI_-06', 'BAL-ROGUE', 'BATC-06', '挂靠', 'rogue', ?, ?)",
            (now_iso(), now_iso()),
        )
        conn.commit()
    assert uni_row_id

    from services import cure_gate
    snap = cure_gate.snapshot("BATC-06")
    checks = {c["title"]: c for c in snap["readiness"]["checks"]}
    assert "uni_bal_edge" in checks
    assert checks["uni_bal_edge"]["ok"] is False
    assert "BAL-ROGUE" in checks["uni_bal_edge"]["detail"]
