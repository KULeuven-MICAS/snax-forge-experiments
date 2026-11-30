#!/usr/bin/env python3
"""report/ablation.py: each step adds only its term, re-pricing from the committed energy runs.

    pixi run python report/test_ablation.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "report")]
import ablation as ab  # noqa: E402
import model_fit as mf  # noqa: E402

REP = ab.report("nangate45")


def test_run_column_only_beside_the_base():
    """run is ge/<point>.json's program window when it is a run priced with the terms beside the base, else empty."""
    import tempfile  # noqa: PLC0415
    run = {"prices": {"r_strm": 0.1}, "windows": [{"mark": 1, "energy": {"parts": {"memory": 2.0, "dma": 1.0}}},
                                                  {"mark": 9, "energy": {"parts": {"memory": 5.0}}}]}
    with tempfile.TemporaryDirectory() as d:
        old = ab.ROOT, mf.ROOT
        ab.ROOT = mf.ROOT = Path(d)
        try:
            ge = Path(d) / "results" / "cluster" / "nangate45" / "ge"
            (ge / "csyn2").mkdir(parents=True)
            (ge / "p.json").write_text(json.dumps(run))
            assert ab.rerun_nj("nangate45", "p", {1}) is None          # ge/p.json is the base itself
            (ge / "csyn2" / "p.json").write_text(json.dumps({**run, "prices": {}}))
            assert ab.rerun_nj("nangate45", "p", {1}) == 3.0           # beside CSYN2's: the program window's parts
            assert ab.base_ge("nangate45", "p")["prices"] == {}
            (ge / "p.json").write_text(json.dumps({**run, "prices": {}}))
            assert ab.rerun_nj("nangate45", "p", {1}) is None          # not priced with the terms
            (ge / "p.json").unlink()
            assert ab.rerun_nj("nangate45", "p", {1}) is None          # no run
        finally:
            ab.ROOT, mf.ROOT = old


def test_committed_is_the_energy_run():
    en = json.loads((ROOT / "results" / "cluster" / "nangate45" / "energy.json").read_text())
    for pid, r in REP["rows"].items():
        if "committed" not in r["steps"]:
            continue
        ge = mf._ge("nangate45", f"{pid}_cg")
        marks = {w["mark"] for w in en[f"{pid}_cg"]["windows"]}
        want = sum(sum(w["energy"]["parts"].values()) for w in ge["windows"] if w["mark"] in marks)
        assert abs(r["steps"]["committed"]["nj"] - want) < 1e-6, pid


def test_steps_touch_their_parts():
    touches = {"refusals": {"streamers", "crossbar"}, "floor": {"streamers", "crossbar", "dma"},
               "transfers": {"memory", "dma"}, "copy": {"crossbar", "dma"}}
    for pid, r in REP["rows"].items():
        if len(r["steps"]) < len(ab.STEPS):
            continue
        for prev, step in zip(ab.STEPS, ab.STEPS[1:]):
            a, b = r["steps"][prev]["parts"], r["steps"][step]["parts"]
            moved = {p for p in a if abs(a[p] - b[p]) > 1e-9}
            assert moved <= touches[step], (pid, step, moved)


def test_pipelined_twins_transfer_alike():
    rows = REP["rows"]
    for a, b in (("mvt_column", "mvt_column_pipeline"), ("bicg_two_pass", "bicg_two_pass_pipeline")):
        da = rows[a]["steps"]["transfers"]["parts"]["memory"] - rows[a]["steps"]["floor"]["parts"]["memory"]
        db = rows[b]["steps"]["transfers"]["parts"]["memory"] - rows[b]["steps"]["floor"]["parts"]["memory"]
        assert da > 0 and abs(da - db) < 1e-9, (a, da, db)


def test_a_basis_priced_at_its_own_terms_is_the_last_step():
    fit = json.loads((ROOT / "results" / "cluster" / "nangate45" / "model_fit.json").read_text())
    for pid, r in REP["rows"].items():
        got = ab.price(r["basis"], fit)
        assert all(abs(got[p] - v) < 1e-9 for p, v in r["steps"]["copy"]["parts"].items()), pid


def test_the_criteria_hold():
    """Every tier A design within 10 % at the last step, each pair within 3 points, no pair ordered oppositely."""
    last = ab.STEPS[-1]
    assert all(abs(r["steps"][last]["ratio"] - 1) < 0.10 for r in REP["rows"].values() if r["set"] == "tier A")
    assert len(REP["pairs"]) == len(ab.PAIRS)
    assert all(abs(v[last] - v["netlist_pct"]) < 3 for v in REP["pairs"].values()), REP["pairs"]
    for k, v in REP["kernels"].items():
        assert set(v[last]["top1"]) <= set(v["netlist_top1"]), (k, v)


def test_leave_one_kernel_out():
    """Every kernel is left out once; its designs move by under 1 % against the fit on every point (X122)."""
    rows = REP["rows"]
    assert set(REP["loko"]) == {r["kernel"] for r in rows.values()}
    for k, v in REP["loko"].items():
        for pid, ratio in v["ratio"].items():
            assert abs(ratio / rows[pid]["steps"][ab.STEPS[-1]]["ratio"] - 1) < 0.01, (k, pid)


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print(f"ok {name}")
    print("report/test_ablation.py: all passed")
