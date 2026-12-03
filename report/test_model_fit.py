#!/usr/bin/env python3
"""report/model_fit.py: the floor and e_l2 from every committed cluster netlist, the refusal fractions from the blocks.

    pixi run python report/test_model_fit.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "report")]
import model_fit as mf  # noqa: E402

REP = mf.report("nangate45")


def test_the_fit_set_is_x122s():
    """Fitted on X122's 32 netlists; every later point is held out (X127)."""
    en = json.loads((ROOT / "results" / "cluster" / "nangate45" / "energy.json").read_text())
    assert REP["calibration"] == list(mf.CALIBRATION) and len(mf.CALIBRATION) == 32
    assert REP["held_out"] == [pt for pt in en if pt not in mf.CALIBRATION]
    assert set(REP["floor"]["points"]) == {pt for pt in mf.CALIBRATION if mf.config_window(en, pt) is not None}
    assert mf.kernel("dot3_w8_cg") == mf.kernel("dot4_cg") == "dot" and mf.kernel("vsum_i8_cg") == "vsum"


def test_floor_fits_every_point():
    """The streamers and crossbar together within 10 % on every point and the DMA within 5 %; a small design's
    2-9 cycle window splits the two parts less well (X122), so each alone within 30 %."""
    fl = REP["floor"]
    assert 3.2 < fl["dma"]["pj"] < 3.5, fl["dma"]
    for pt, v in REP["check"]["floor"].items():
        if pt not in mf.CALIBRATION:
            continue
        fit = v["streamers"]["fitted"] + v["crossbar"]["fitted"]
        assert abs(fit / (v["streamers"]["measured"] + v["crossbar"]["measured"]) - 1) < 0.10, (pt, v)
        assert abs(v["dma"]["fitted"] / v["dma"]["measured"] - 1) < 0.05, (pt, v["dma"])
        for q in ("streamers", "crossbar"):
            assert abs(v[q]["fitted"] / v[q]["measured"] - 1) < 0.30, (pt, q, v[q])


def test_held_out_points():
    """The points added after X122, priced with its terms: the streamers and crossbar together within 20 %, the DMA
    within 5 %, every transfer within 15 % of e_l2 (X127). The crossbar alone is 46 % high on the 512 and outer
    arrays (43-50 inputs, inside the fit's 4-67) and the streamers 22 % low on the image stages, so the parts are
    not checked alone."""
    held = [pt for pt in REP["held_out"] if pt in REP["check"]["floor"]]
    assert len(held) >= 17, held
    for pt in held:
        v = REP["check"]["floor"][pt]
        fit = v["streamers"]["fitted"] + v["crossbar"]["fitted"]
        assert abs(fit / (v["streamers"]["measured"] + v["crossbar"]["measured"]) - 1) < 0.20, (pt, v)
        assert abs(v["dma"]["fitted"] / v["dma"]["measured"] - 1) < 0.05, (pt, v["dma"])
        l2 = REP["check"]["l2"].get(pt)
        if l2:
            assert abs(l2["pj"] / REP["l2"]["e_l2_pj"] - 1) < 0.15, (pt, l2["pj"])


def test_l2():
    """Pooled over every point's beats; the long transfers within 2 % of it, the short ones above (X122)."""
    l2 = REP["l2"]
    assert 54 < l2["e_l2_pj"] < 57, l2["e_l2_pj"]
    for pt, p in l2["points"].items():
        if p["beats"] >= 500:
            assert abs(p["pj"] / l2["e_l2_pj"] - 1) < 0.02, (pt, p)
        assert -0.02 < p["pj"] / l2["e_l2_pj"] - 1 < 0.40, (pt, p)


def test_beats_of_a_run_priced_with_the_terms():
    """A priced run's beats from its dma part: R9's relu moves 2 x 4 beats; bicg's padded twin the 552 its netlist's
    bank counts give."""
    for pt, want in (("relu_cg", 8), ("bicg_sequential_padded_w8_cg", 552)):
        assert abs(REP["l2"]["points"][pt]["beats"] - want) < 0.01, (pt, REP["l2"]["points"][pt])


def test_refusal():
    r = REP["refusal"]
    assert r["fit"]["grants"][0] == r["fit"]["grants"][1]
    assert r["fit"]["d_refusals"] > 20000, r["fit"]["d_refusals"]
    assert r["source"] == "blocks" and 0.1 < r["r_strm"] < 0.2, r["r_strm"]
    assert 0 <= r["r_xbar"] < 0.01 and abs(r["blocks"]["xbar"]["r_first"]) < 0.01, r["blocks"]
    assert r["blocks"]["strm"]["points"] == 168 and r["blocks"]["xbar"]["points"] == 35
    assert r["fit"]["parts"]["crossbar"]["raw"] < 0    # the mvt pair's own: a refusal costs the crossbar nothing
    # the pairs with the blocks' r, never fitted on them (the ablation checks them against the criteria)
    tot = {k: (sum(v["d_netlist_nj"] for v in r[k]["parts"].values()), sum(v["model_nj"] for v in r[k]["parts"].values()))
           for k in ("fit", "check")}
    assert abs(tot["fit"][1] / tot["fit"][0] - 1) < 0.35, tot      # mvt: 19.1 nJ at the netlist
    assert abs(tot["check"][1] - tot["check"][0]) < 3.0, tot       # bicg: -2.4 nJ


def test_copy_has_no_crossbar_access():
    for pt, v in REP["check"]["copy_crossbar"].items():
        assert abs(v["above_floor_pj_burst"]) < v["d184_pj_burst"] / 2, (pt, v)


def test_ge_order():
    """The runs as priced before the terms: CSYN2's tier A, GE1's dot3, else ge/ itself; a missing point fails."""
    import json  # noqa: PLC0415
    import tempfile  # noqa: PLC0415
    assert mf.GE_ORDER == ("csyn2", "ge1", "")
    assert mf.ge_path("nangate45", "mvt_column_cg").parent.name == "csyn2"
    assert mf.ge_path("nangate45", "dot3_w8_cg").parent.name == "ge1"
    with tempfile.TemporaryDirectory() as d:
        old, mf.ROOT = mf.ROOT, Path(d)
        try:
            ge = Path(d) / "results" / "cluster" / "nangate45" / "ge"
            for sub in ("", "ge1", "csyn2"):
                (ge / sub).mkdir(parents=True, exist_ok=True)
                (ge / sub / "p.json").write_text(json.dumps({"from": sub}))
                assert mf._ge("nangate45", "p") == {"from": sub}   # each folder added wins over the ones before
            try:
                mf.ge_path("nangate45", "q")
                raise AssertionError("no error for a missing point")
            except FileNotFoundError as e:
                assert "csyn2/" in str(e) and "ge1/" in str(e), e
        finally:
            mf.ROOT = old


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print(f"ok {name}")
    print("report/test_model_fit.py: all passed")
