#!/usr/bin/env python3
"""report/compare_e7.py: the pick takes the narrow forms where there are any, then the lowest energy within 1 % of the
fewest cycles; on the committed rows every kernel has its pick and three HLS cases, the best HLS case at 1.00.

    pixi run python report/test_compare_e7.py
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "report")]
import compare_e7 as ce  # noqa: E402


def cand(form, cycles, energy, status="ok"):
    return {"form": form, "cycles_ports": cycles, "energy_pj": energy, "status": status}


def test_pick():
    # the cheapest form is out on cycles, the 1 % window keeps 517 against 512, nm forms only
    cs = [cand("2nm", 1024, 10.0), cand("3", 512, 1.0), cand("3nm", 512, 5.0), cand("4nm", 517, 4.0),
          cand("5nm", 520, 1.0), cand("6nm", 512, 0.5, "fail")]
    best = ce.pick_forge(cs)
    assert best["form"] == "4nm", best
    assert [c["in_window"] for c in cs] == [False, False, True, True, False, False]


def test_names():
    assert ce.forge_form("done/dot/forge3nm_w8_i8_n4096") == "3nm"
    assert ce.forge_form("a/mvt/forge6_1nm_w8_i8_m64_n64") == "6_1nm"
    assert ce.forge_form("done/vecadd/forge_w8_i8_n4096") == ""
    assert ce.forge_form("untiered/matvec_row/forge3nm_w8_i8_m64_n64") == "3nm"
    assert ce.pipelined(514, 512) and ce.pipelined(526, 512) and not ce.pipelined(1024, 512)


def test_committed():
    picks = ce.picks(ce.points())
    kernels = [k for _, _, k, _ in ce.KERNELS]
    assert len(kernels) == 11 and kernels[5:7] == ["dot", "matvec_row"], kernels   # level 2: dot and matvec's row form
    assert [r["kernel"] for r in picks] == [k for k in kernels for _ in range(4)]
    for k in kernels:
        rows = [r for r in picks if r["kernel"] == k]
        assert rows[0]["case"] == "forge" and rows[0]["recipe"], rows[0]
        for m in ("area_x", "energy_x", "cycles_x"):
            assert abs(min(r[m] for r in rows[1:]) - 1.0) < 1e-12, (k, m)


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
    print("test_compare_e7: ok")
