# -*- coding: utf-8 -*-
"""争用失败测：同胎双复检只一路。

双会话并发抢同一 uni_no 的复检写口，必须恰好一路成、一路拒；
影子票只落两轨一套，正式动平衡台账零改。
"""
from __future__ import annotations

import threading


def test_double_recheck_single_winner(lab):
    from services import balances_svc, unifys_svc

    barrier = threading.Barrier(2)
    results: list[tuple[str, str]] = []

    def worker(tag: str) -> None:
        barrier.wait()
        try:
            unifys_svc.recheck_intent("UNI_-06", tag)
            results.append((tag, "ok"))
        except ValueError as e:
            results.append((tag, str(e)))

    threads = [threading.Thread(target=worker, args=(f"racer-{i}",)) for i in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    # 只一路：恰好一成一拒
    wins = [r for r in results if r[1] == "ok"]
    losses = [r for r in results if r[1] != "ok"]
    assert len(wins) == 1, f"期望恰好一路成，实际: {results}"
    assert len(losses) == 1
    assert "同胎双复检只一路" in losses[0][1]

    # 影子票只此一套两轨，候审
    shadows = [s for s in unifys_svc.list_shadows() if s["batch_no"] == "BATC-06"]
    assert len(shadows) == 2
    assert {s["track"] for s in shadows} == {"影甲", "影乙"}
    assert len({s["intent_no"] for s in shadows}) == 1
    assert all(s["intent_state"] == "候审" for s in shadows)

    # 正式动平衡台账零改；未过态未清
    assert balances_svc.official_set_for_batch("BATC-06") == []
    uni = unifys_svc.latest_for_batch("BATC-06")
    assert uni["status"] == "待测"


def test_second_recheck_rejected_after_first_settles(lab):
    from services import unifys_svc

    unifys_svc.recheck_intent("UNI_-06", "first")
    try:
        unifys_svc.recheck_intent("UNI_-06", "second")
        raised = ""
    except ValueError as e:
        raised = str(e)
    assert "同胎双复检只一路" in raised
    shadows = [s for s in unifys_svc.list_shadows() if s["batch_no"] == "BATC-06"]
    assert len(shadows) == 2
