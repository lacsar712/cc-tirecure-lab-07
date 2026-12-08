# -*- coding: utf-8 -*-
"""乙路径：复检意图进凭证旁路表，双写两轨影子动平衡票。

失败测乙（事故原型）：签发候审席影子对账把未过复检刷成可签假绿。
要求：正式动平衡台账零改；升正后签发改读均匀过关集合；未过复检沉只读归档；
禁止未过均匀冒充可签读轨。
"""
from __future__ import annotations

import pytest


def test_recheck_intent_double_track_shadow_and_ledger_untouched(lab):
    from services import balances_svc, unifys_svc

    ledger_before = len(balances_svc.list_items(500))
    intent = unifys_svc.recheck_intent("UNI_-06", "tester", gram_mm=4.5)

    # 双写两轨影子动平衡票，候审
    assert intent["state"] == "候审"
    assert set(intent["tracks"]) == {"影甲", "影乙"}
    shadows = [s for s in unifys_svc.list_shadows() if s["batch_no"] == "BATC-06"]
    assert len(shadows) == 2
    assert {s["track"] for s in shadows} == {"影甲", "影乙"}
    assert all(s["intent_state"] == "候审" for s in shadows)
    assert all(s["intent_no"] == intent["intent_no"] for s in shadows)

    # 正式动平衡台账零改
    assert len(balances_svc.list_items(500)) == ledger_before
    assert balances_svc.official_set_for_batch("BATC-06") == []
    # 未过态未清
    uni = unifys_svc.latest_for_batch("BATC-06")
    assert uni["status"] == "待测"


def test_cert_pending_window_not_fooled_by_shadow(lab):
    """签发候审窗：影子票在档也不许刷成可签假绿；出厂签读动平衡集合空。"""
    from services import certs_svc, unifys_svc

    unifys_svc.recheck_intent("UNI_-06", "tester", gram_mm=4.5)

    with pytest.raises(ValueError) as ei:
        certs_svc.create_item(
            {"cert_no": "CERT-YI-01", "batch_no": "BATC-06", "sign_grade": 1.0, "status": "草稿"},
            "tester",
        )
    msg = str(ei.value)
    assert "均匀未过禁签发" in msg
    assert "动平衡集合空" in msg

    # 禁止未过均匀冒充可签读轨：种子草稿签 CERT-08 无Backing，翻已签发同拒
    seed_cert = [c for c in certs_svc.list_items() if c["cert_no"] == "CERT-08"][0]
    with pytest.raises(ValueError):
        certs_svc.update_status(seed_cert["id"], "已签发", "tester")


def test_promote_blocked_while_not_passed_then_sign_reads_passed_set(lab):
    from services import balances_svc, certs_svc, unifys_svc

    unifys_svc.recheck_intent("UNI_-06", "tester", gram_mm=4.5)

    # 未过复检沉只读归档：均匀未过，升正必拒，正式台账仍零
    with pytest.raises(ValueError) as ei:
        unifys_svc.promote_intent("UNI_-06", "tester")
    assert "禁止升正" in str(ei.value)
    assert balances_svc.official_set_for_batch("BATC-06") == []
    shadows = [s for s in unifys_svc.list_shadows() if s["batch_no"] == "BATC-06"]
    assert all(s["intent_state"] == "候审" for s in shadows)

    # 均匀过关 → 升正：影子票转正式主行 + 挂靠边过关
    uni = unifys_svc.latest_for_batch("BATC-06")
    unifys_svc.update_status(uni["id"], "已完成", "tester")
    out = unifys_svc.promote_intent("UNI_-06", "tester")
    assert out["state"] == "升正"
    official = balances_svc.official_set_for_batch("BATC-06")
    assert len(official) == 1
    assert official[0]["gram_mm"] == 4.5
    edges = unifys_svc.edges_for_batch("BATC-06")
    assert len(edges) == 1 and edges[0]["edge_state"] == "过关"
    shadows = [s for s in unifys_svc.list_shadows() if s["batch_no"] == "BATC-06"]
    assert all(s["intent_state"] == "升正" for s in shadows)

    # 升正后签发改读均匀过关集合：签发放行
    cert = certs_svc.create_item(
        {"cert_no": "CERT-YI-02", "batch_no": "BATC-06", "sign_grade": 1.0, "status": "草稿"},
        "tester",
    )
    assert cert["cert_no"] == "CERT-YI-02"
    signed = certs_svc.update_status(cert["id"], "已签发", "tester")
    assert signed["status"] == "已签发"


def test_recheck_rejected_when_uni_already_passed(lab):
    from services import unifys_svc

    uni = unifys_svc.latest_for_batch("BATC-06")
    unifys_svc.update_status(uni["id"], "已完成", "tester")
    with pytest.raises(ValueError) as ei:
        unifys_svc.recheck_intent("UNI_-06", "tester")
    assert "无需复检" in str(ei.value)
