# -*- coding: utf-8 -*-
"""pytest 公共夹具：backend 上 sys.path；lab = 全新临时库 + 种子事故现场。"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1] / "backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))


@pytest.fixture()
def lab(tmp_path, monkeypatch):
    """每个用例一座独立临时库，并播下种子（含 UNI_-06 待测 的事故现场）。"""
    monkeypatch.setenv("TIRECURE_DATA", str(tmp_path))
    monkeypatch.setenv("LAB_FRONTEND", str(Path(__file__).resolve().parents[1] / "frontend"))
    from seed import seed_data
    seed_data()
    return tmp_path
