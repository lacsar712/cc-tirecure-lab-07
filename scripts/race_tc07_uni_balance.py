#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""并发双会话抢复检：同胎双复检只一路。

做法：先以 dispatcher 造一条未过均匀记录（全新 uni_no/batch_no，保证可重复跑），
再用两个独立会话（两个 token）同一时刻抢 POST /api/unifys/recheck。
判据：恰好一路 2xx，另一路 4xx 且拒因含「同胎双复检只一路」；正式动平衡台账零改。

用法：
  python3 scripts/race_tc07_uni_balance.py --base-url http://127.0.0.1:14406
"""
from __future__ import annotations

import argparse
import json
import threading
import time
import urllib.error
import urllib.request


def _post(base: str, path: str, body: dict, token: str | None = None) -> tuple[int, dict]:
    headers = {"Content-Type": "application/json"}
    if token:
        headers["X-Tirecure-Token"] = token
    req = urllib.request.Request(
        base + path, data=json.dumps(body).encode("utf-8"), headers=headers, method="POST"
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            return r.status, json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        try:
            payload = json.loads(e.read().decode("utf-8"))
        except Exception:
            payload = {}
        return e.code, payload


def _get(base: str, path: str, token: str) -> tuple[int, dict]:
    req = urllib.request.Request(base + path, headers={"X-Tirecure-Token": token}, method="GET")
    with urllib.request.urlopen(req, timeout=15) as r:
        return r.status, json.loads(r.read().decode("utf-8"))


def login(base: str, username: str, password: str) -> str:
    st, payload = _post(base, "/api/login", {"username": username, "password": password})
    if st != 200 or not payload.get("token"):
        raise SystemExit(f"登录失败: HTTP {st} {payload}")
    return payload["token"]


def main() -> int:
    ap = argparse.ArgumentParser(description="同胎双复检并发争用探针")
    ap.add_argument("--base-url", default="http://127.0.0.1:14406")
    ap.add_argument("--username", default="dispatcher")
    ap.add_argument("--password", default="tirecure")
    args = ap.parse_args()
    base = args.base_url.rstrip("/")

    # 双会话（两个独立 token）
    tokens = [login(base, args.username, args.password) for _ in range(2)]

    # 造一条全新未过均匀记录，保证脚本可重复执行
    stamp = str(int(time.time() * 1000))[-9:]
    uni_no = f"UNI-RACE-{stamp}"
    batch_no = f"BATC-RACE-{stamp}"
    st, payload = _post(
        base,
        "/api/unifys",
        {"uni_no": uni_no, "batch_no": batch_no, "rfv": "99.9", "status": "待测", "note": "race-probe"},
        tokens[0],
    )
    if st != 200:
        print(f"造未过均匀记录失败: HTTP {st} {payload}")
        return 1
    print(f"事故记录就位: {uni_no} / {batch_no} / 待测")

    barrier = threading.Barrier(2)
    results: list[tuple[str, int, dict]] = []

    def worker(tag: str, token: str) -> None:
        barrier.wait()
        st2, body = _post(base, "/api/unifys/recheck", {"uni_no": uni_no, "gram_mm": "6.6"}, token)
        results.append((tag, st2, body))

    threads = [threading.Thread(target=worker, args=(f"session-{i + 1}", tokens[i])) for i in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    for tag, st2, body in sorted(results):
        print(f"{tag}: HTTP {st2} {json.dumps(body, ensure_ascii=False)}")

    wins = [r for r in results if 200 <= r[1] < 300]
    losses = [r for r in results if r[1] >= 400]
    ok = len(wins) == 1 and len(losses) == 1 and "同胎双复检只一路" in json.dumps(losses[0][2], ensure_ascii=False)

    # 正式动平衡台账零改核对
    _, bal = _get(base, "/api/balances", tokens[0])
    leaked = [b for b in bal.get("items", []) if b.get("batch_no") == batch_no]
    # 影子票只此一套两轨
    _, sh = _get(base, "/api/unifys/shadows", tokens[0])
    mine = [s for s in sh.get("items", []) if s.get("batch_no") == batch_no]
    tracks = {s.get("track") for s in mine}
    print(f"正式动平衡台账该批记录: {len(leaked)} 行（期望 0）")
    print(f"影子票: {len(mine)} 张 轨={sorted(tracks)}（期望 2 张 影甲/影乙）")
    ok = ok and not leaked and len(mine) == 2 and tracks == {"影甲", "影乙"}

    print("PASS: 同胎双复检只一路，正式台账零改" if ok else "FAIL: 争用门闩失守")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
