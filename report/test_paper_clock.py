#!/usr/bin/env python3
"""report/test_paper_clock.py - the paper's clock: the energy at a period, the correction adopted from a faster netlist."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "report"))
import paper_clock as pc  # noqa: E402


def close(a: float, b: float) -> bool:
    return abs(a - b) <= 1e-9 * max(1.0, abs(b))


def test_energy_at_a_period():
    # 10 ns energies: design dynamic 100, fixed dynamic 20, design leakage 40, fixed leakage 80
    assert close(pc.energy(100, 20, 40, 80, 10.0), 240.0)
    assert close(pc.energy(100, 20, 40, 80, 2.5), 120.0 + 0.25 * 120.0)
    k = {"leak_design": 1.15, "leak_fixed": 1.06, "dyn_design": 1.003, "dyn_fixed": 1.04}
    assert close(pc.energy(100, 20, 40, 80, 2.5, k), 100.3 + 20.8 + 0.25 * (46.0 + 84.8))


def test_points_and_keys():
    assert pc.key(10.0) == "10" and pc.key(2.5) == "2.5"
    assert pc.point(4.0) == "matmul_inner_512_c4_cg" and pc.point(2.5) == "matmul_inner_512_c2p5_cg"
    assert pc.PAPER_NS in pc.CLOCKS and pc.PAPER_NS in pc.ADOPT


def test_committed_correction():
    if not (ROOT / "results" / "cluster" / "nangate45" / "energy.json").is_file():
        return
    c = pc.correction("nangate45")
    k = c["k"]
    assert k["10"] == pc.ONE and set(k) == {pc.key(t) for t in pc.CLOCKS}
    if k["2"] != pc.ONE:     # the 2 ns netlist exists: the paper's clock takes its factors
        assert c["adopted"] == {"2.5": "2"} and k["2.5"] == k["2"]
        assert 1.0 < k["2.5"]["leak_design"] < 1.3 and abs(k["2.5"]["dyn_design"] - 1) < 0.05


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print("ok", name)
