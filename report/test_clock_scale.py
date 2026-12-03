#!/usr/bin/env python3
"""report/test_clock_scale.py - the leakage scaled by the clock, the orders against the dynamic one."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "report"))
import clock_scale as cs  # noqa: E402

# Two designs: A spends less dynamic energy but runs twice the cycles, so it leaks twice B's.
A = {"group": "k", "id": "a", "dyn": 100.0, "leak_design": 120.0, "fixed_dyn": 10.0, "leak_fixed": 40.0}
B = {"group": "k", "id": "b", "dyn": 130.0, "leak_design": 60.0, "fixed_dyn": 5.0, "leak_fixed": 20.0}


def close(a: float, b: float) -> bool:
    return abs(a - b) <= 1e-9 * max(1.0, abs(b))


def test_energy_scales_the_leakage_only():
    assert close(cs.energy(A, "design", 10.0), 220.0)
    assert close(cs.energy(A, "design", 2.0), 100.0 + 24.0)
    assert close(cs.energy(A, "total", 2.0), 124.0 + 10.0 + 8.0)


def test_group_flips_back_at_a_faster_clock():
    g = cs.group([A, B])
    assert g["top_dynamic"] == ["a"]
    assert g["clocks"]["10"]["design"]["top"] == ["b"] and g["clocks"]["10"]["design"]["tau"] == -1.0
    assert g["clocks"]["2"]["design"]["top"] == ["a"] and g["clocks"]["2"]["design"]["tau"] == 1.0
    assert close(g["clocks"]["2"]["leak_over_dyn"][1], 24.0 / 100.0)


def test_energy_with_a_correction():
    k = {"leak_design": 1.15, "leak_fixed": 1.06, "dyn_design": 1.0, "dyn_fixed": 1.04}
    assert close(cs.energy(A, "design", 2.0, k), 100.0 + 24.0 * 1.15)
    assert close(cs.energy(A, "total", 2.0, k), 100.0 + 24.0 * 1.15 + 10.0 * 1.04 + 8.0 * 1.06)
    g = cs.group([A, B], {"10": cs.ONE, "2": k})
    assert g["clocks"]["2"]["design_k"]["top"] == ["a"] and g["clocks"]["10"]["design_k"] == g["clocks"]["10"]["design"]


def test_committed_report():
    p = ROOT / "results" / "cluster" / "nangate45" / "clock_scale.json"
    if not p.is_file():
        return
    rep = json.loads(p.read_text())
    assert rep["clocks"] == list(cs.CLOCKS) and rep["netlist"]
    for g in rep["netlist"].values():
        lo10, hi10 = g["clocks"]["10"]["leak_over_dyn"]
        lo2, hi2 = g["clocks"]["2"]["leak_over_dyn"]
        assert close(lo2, lo10 / 5) and close(hi2, hi10 / 5)
    k = rep["correction"]["k"]
    assert k["10"] == cs.ONE
    if k["2"] != cs.ONE:      # the 512 array at 2 ns: bigger cells leak more, the dynamic energy barely moves
        assert 1.0 < k["2"]["leak_design"] < 1.3 and abs(k["2"]["dyn_design"] - 1) < 0.05


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print("ok", name)
