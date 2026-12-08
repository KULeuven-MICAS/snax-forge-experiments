"""report/tier_check.py's ordering maths, and the committed CSYN2 points if snax-forge is beside this repo.

    pixi run python report/test_tier_check.py
"""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "report")]
import tier_check as tc  # noqa: E402


def test_kendall_with_ties():
    assert tc.kendall([1, 2, 3], [10, 20, 30]) == (1.0, [])
    t, disc = tc.kendall([1, 2, 3], [30, 20, 10])
    assert t == -1.0 and len(disc) == 3
    t, disc = tc.kendall([100, 100.5, 200], [1, 2, 3])        # the first pair is within 1 %: neither
    assert abs(t - 2 / 3) < 1e-12 and disc == []
    assert tc.kendall([1], [1]) == (None, [])


def test_kernel_of():
    assert [tc.kernel_of(i) for i in ("mlp_shared_w8", "m1_w64_rq4", "i2_32_32", "t2_4x8x8_w8", "sep_c32_dw8_pw8x8")] \
        == ["mlp", "mlp", "img", "enc", "kws"]


def test_best_keeps_ties():
    assert tc.best([10, 10.05, 12]) == [0, 1]
    assert tc.best([12, 10]) == [1]


def test_total_at_the_paper_clock():
    # the whole cluster at 2.5 ns: dynamic as is, leakage times 0.25, each side by its factor
    e = {"cycles": 10, "dyn_nj": {k: 1.0 for k in tc.DYN}, "leak_nj": 8.0, "fixed_leak_nj": 4.0, "idle_nj": 2.0,
         "fixed_nj": 6.0, "area_um2": {"datapath": 1.0}}
    g = {"cycles": 10, "dyn_nj": {k: 1.0 for k in tc.DYN},
         "background_nj": {"leak_design": 8.0, "leak_core": 1.0, "leak_rest": 3.0, "idle": 2.0}}
    n = {"cycles": 10, "dyn_nj": {**{k: 1.0 for k in tc.DYN}, "core": 0.5, "rest": 1.5},
         "leak_nj": {**{k: 8.0 / 6 for k in tc.DYN}, "core": 1.0, "rest": 3.0}, "area_um2": {"datapath": 1.0}}
    m = tc.metrics(e, g, n)
    for lv in tc.LEVELS:
        assert abs(m[lv]["total_paper"] - (6.0 + 2.0 + 0.25 * (8.0 + 4.0))) < 1e-9, lv
    k = {"leak_design": 2.0, "leak_fixed": 1.0, "dyn_design": 1.0, "dyn_fixed": 1.5}
    assert abs(tc.metrics(e, g, n, k)["netlist"]["total_paper"] - (6.0 + 3.0 + 0.25 * (16.0 + 4.0))) < 1e-9


def test_a_configuration_hides_behind_the_run_before_it():
    w = lambda k, c: {"kind": k, "cycles": c}  # noqa: E731
    ws = [w("dma_in", 300), w("streamer_config", 40), w("acc_config", 5), w("run", 1000),
          w("streamer_config", 40), w("acc_config", 7), w("run", 30), w("dma_in", 500),
          w("streamer_config", 45), w("acc_config", 9), w("run", 400), w("dma_out", 90)]
    assert tc.hidden_config(ws) == 47 + 30                       # the second run's 47 hide, the third's 54 only 30
    g = {"cycles": 100, "background_nj": {"leak_design": 10.0, "idle": 5.0}}
    tc.hide(g, 20, "gvsoc")
    assert g["cycles"] == 80 and g["background_nj"] == {"leak_design": 8.0, "idle": 4.0} and g["hidden_cycles"] == 20
    n = {"cycles": 100, "dyn_nj": {"datapath": 7.0, "core": 1.0, "rest": 3.0},
         "leak_nj": {"datapath": 2.0, "core": 1.0}, "leak_uw": {"datapath": 1000.0, "core": 500.0}}
    tc.hide(n, 20, "netlist", idle_pj_cycle=40.0)               # 0.8 nJ of idle floor, split 1 : 3
    assert n["cycles"] == 80 and n["dyn_nj"]["datapath"] == 7.0
    assert abs(n["dyn_nj"]["core"] - 0.8) < 1e-12 and abs(n["dyn_nj"]["rest"] - 2.4) < 1e-12
    assert abs(n["leak_nj"]["datapath"] - (2.0 - 1000 * 20 * 10e-6)) < 1e-12


def test_committed_points():
    if not (tc.FORGE / "paper" / "data" / "forms.csv").is_file():
        print("  (no snax-forge beside this repo: skipped)")
        return
    j = tc.check("nangate45")
    reps = tc.ROOT / "results" / "cluster" / "nangate45" / "power_reports"
    assert len(j["points"]) >= 14 and all(not (reps / f"{m}.zip").is_file() for m in j["missing"]), j["missing"]
    for r in j["points"]:                                       # the netlist's windows are the RTL's
        assert r["netlist"]["cycles"] == sum(r["netlist"]["windows"].values())
        assert set(r["gvsoc"]["windows"]) == set(r["netlist"]["windows"]), r["id"]
        if "run" in r:                                          # the run side: its windows alone, at both levels
            run = r["run"]
            assert {k for k, _ in run["netlist"]["kinds"].values()} <= set(tc.RUN_KINDS), r["id"]
            assert set(run["gvsoc"]["windows"]) == set(run["netlist"]["windows"]), r["id"]
            assert run["netlist"]["cycles"] <= r["netlist"]["cycles"], r["id"]
            assert run["netlist"].get("hidden_cycles", 0) < run["netlist"]["cycles"], r["id"]
    twins = {p["point"]: p["netlist_of"] for p in json.loads(tc.POINTS.read_text())["points"] if "netlist_of" in p}
    area = {r["point"]: r["netlist"]["area_um2"] for r in j["points"]}
    for point, twin in twins.items():                          # an adopted netlist has its twin's area
        if point in area and twin in area:
            assert area[point] == area[twin], point
    json.dumps(j, default=list)


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print(f"ok {name}")
