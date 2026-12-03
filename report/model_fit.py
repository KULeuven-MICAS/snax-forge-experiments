#!/usr/bin/env python3
"""report/model_fit.py - the cost model's terms fitted at gate level: the idle floor, L2 <-> L1 transfers, refusals.

    pixi run model-fit [--tech nangate45] [--md]

From committed results only, fitted on CALIBRATION, the 32 cluster netlists of X122; every later point of
energy.json is priced with those terms as a held-out check, never fitted on (X127). The idle floor (X112): each
point's configuration window (the accelerators and the DMA idle) per cycle against the design's shape: the streamers
k_s (movers + channels) by least squares through 0, the crossbar a_x + b_x inputs by least squares, the DMA's mean
f_dma. The transfers (X112): the dma group in the points' dma_in and dma_out windows less f_dma a cycle, pooled over
their beats: e_l2. A beat is a DMA access to the superbank's banks: in a run priced before the terms, the bank
accesses beyond its priced ones; in a run priced with them, its dma part less its floor and copies over its e_l2.
SNAX-GVSoC's runs are read from the first file of GE_ORDER that has the point: ge/csyn2/ (CSYN2's tier A), ge/ge1/
(GE1's dot3, the program their power runs used), then ge/ (the runs with the current prices).
Refusals (X121): from the blocks alone, results/strm/<tech>/refusal.json (report/refusal_fit.py): r_strm the
reader grid's mean (each reader's own in streamer.csv's r_refused), r_xbar the interconnect's refused-against-apart
r_more (a refused request's further cycles, as a stalled streamer's), clamped at 0. REF_PAIR's own fit (X111: the
netlist difference per part less the floor over the extra cycles, over SNAX-GVSoC's refusals at the granted price)
stays beside it as a check. Per point: the floor and e_l2 against the fit, both refusal pairs with the blocks' r,
and the copies' crossbar above its floor (X113). Writes results/cluster/<tech>/model_fit.json; --md prints tables.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "report")]
import dma_copy as dc  # noqa: E402
import tier_check as tc  # noqa: E402

GE_ORDER = ("csyn2", "ge1", "")  # ge/'s subfolders _ge reads a point's energy run from, first found
REF_PAIR = ("mvt_contiguous_w8_cg", "mvt_padded_w8_cg")  # one netlist, equal grants, refusals the difference
REF_CHECK = ("bicg_pipeline_contiguous_w8_cg", "bicg_sequential_contiguous_w8_cg")
FLOOR_GROUPS = {"streamers": "streamers", "crossbar": "tcdm_interconnect", "dma": "dma"}
TRANSFER = ("dma_in", "dma_out")
SUPERBANK = dc.DMA_BITS // 64  # banks a DMA beat reaches: the port over the L1 bank's width (sram_d512_w64), X96


CALIBRATION = (
    "dot3_w8_cg", "dot3_w2_cg", "dot3_w4_cg", "dot3_w16_cg", "dot3_w32_cg", "mvt_column_cg", "mvt_read_once_cg",
    "bicg_two_pass_cg", "bicg_read_once_cg", "atax_read_once_cg", "atax_column_shared_movers_cg",
    "gesummv_x_read_once_cg", "gesummv_factor_out_cg", "gesummv_literal_cg", "mvt_dma_copy_cg", "atax_dma_copy_cg",
    "mvt_contiguous_w8_cg", "mvt_padded_w8_cg", "bicg_sequential_contiguous_w8_cg", "mvt_column_pipeline_cg",
    "bicg_two_pass_pipeline_cg", "bicg_pipeline_contiguous_w8_cg", "bicg_sequential_padded_w8_cg",
    "gesummv_factor_out_pipeline_cg", "vecadd_cg", "axpy_cg", "relu_cg", "matadd_cg", "rowsum_cg", "vsum_i8_cg",
    "dot4_cg", "matvec_acc_cg",
)   # X122's fit set; points added later are held out (X127)


def _res(tech: str) -> Path:
    return ROOT / "results" / "cluster" / tech


def config_window(en: dict, pt: str) -> dict | None:
    """The point's first configuration window (energy.json's `run` names it), its groups in pJ a cycle; None for a
    pipelined program, whose one window is the program window (D202)."""
    name = en[pt]["run"][0]["idle_window"] if en[pt].get("run") else None
    return next((w for w in en[pt]["windows"] if w["name"] == name), None)


def shape(ge: dict) -> dict:
    """What the floor counts: the streamers' movers plus their channels (an address generator each, a FIFO each),
    and the crossbar's inputs (the run's input counters, one per input)."""
    mv = ge["prices"]["movers"]
    return {"streamer_units": len(mv) + sum(v["channels"] for v in mv.values()),
            "xbar_inputs": len(ge["windows"][0]["counters"]["inputs"])}


def kernel(pt: str) -> str:
    """The point's kernel: its recipe's name before the version (dot_v3 and dot_v4 are both dot)."""
    rec = {p["point"]: p["recipe"] for p in json.loads(tc.POINTS.read_text())["points"]}
    return rec[pt].split("_v")[0]


def fit_floor(en: dict, tech: str, points: list[str]) -> dict:
    """The floor's terms over the points with a configuration window."""
    pts = {}
    for pt in points:
        w = config_window(en, pt)
        if w is None:
            continue
        pts[pt] = {"shape": shape(_ge(tech, pt)), "cycles": w["cycles"],
                   "pj_cycle": {p: w["groups"][g] for p, g in FLOOR_GROUPS.items()}}
    n_s = [p["shape"]["streamer_units"] for p in pts.values()]
    f_s = [p["pj_cycle"]["streamers"] for p in pts.values()]
    n_x = [p["shape"]["xbar_inputs"] for p in pts.values()]
    f_x = [p["pj_cycle"]["crossbar"] for p in pts.values()]
    k_s = sum(n * f for n, f in zip(n_s, f_s)) / sum(n * n for n in n_s)
    mx, my = sum(n_x) / len(n_x), sum(f_x) / len(f_x)
    b_x = sum((n - mx) * (f - my) for n, f in zip(n_x, f_x)) / sum((n - mx) ** 2 for n in n_x)
    f_dma = sum(p["pj_cycle"]["dma"] for p in pts.values()) / len(pts)
    return {"streamers": {"k_pj": k_s}, "crossbar": {"a_pj": my - b_x * mx, "b_pj": b_x}, "dma": {"pj": f_dma},
            "points": pts}


def floor_pj(floor: dict, sh: dict) -> dict:
    """The floor's pJ a cycle per part for a design's shape."""
    return {"streamers": floor["streamers"]["k_pj"] * sh["streamer_units"],
            "crossbar": floor["crossbar"]["a_pj"] + floor["crossbar"]["b_pj"] * sh["xbar_inputs"],
            "dma": floor["dma"]["pj"]}


def l2_accesses(w: dict) -> tuple[int, int]:
    """A SNAX-GVSoC window's bank reads and writes beyond the ones it prices (the grants and the copies' beats): the
    DMA's L2 <-> L1 transfers."""
    banks = w["counters"]["banks"]
    rd = sum(b["reads"] for b in banks) - w["energy"]["counts"]["reads"]
    wr = sum(b["writes"] for b in banks) - w["energy"]["counts"]["writes"]
    return max(rd, 0), max(wr, 0)


def beats(w: dict, prices: dict) -> float:
    """A SNAX-GVSoC window's L2 <-> L1 beats. Priced before the terms: its unpriced bank accesses over the
    superbank. Priced with them (prices carry e_l2): its dma part less the floor and the copies' bursts, over e_l2,
    rounded to 1e-6 so the count does not move with the run's own e_l2."""
    if "e_l2" not in prices:
        return sum(l2_accesses(w)) / SUPERBANK
    bursts = w["counters"].get("copies", {"reads": 0})["reads"]
    dma_pj = w["energy"]["parts"].get("dma", 0.0) * 1e3 - prices["floor"]["dma"] * w["cycles"]
    return round(max(dma_pj - bursts * prices.get("e_dma_burst", 0.0), 0.0) / prices["e_l2"], 6)


def transfer_windows(en: dict, ge: dict, pt: str, f_dma: float) -> dict:
    """The point's dma_in and dma_out windows: beats and the dma group's nJ above f_dma."""
    gw = {w["mark"]: w for w in ge["windows"]}
    n = nj = 0.0
    for w in en[pt]["windows"]:
        if w["kind"] in TRANSFER:
            n += beats(gw[w["mark"]], ge["prices"])
            nj += (w["groups"]["dma"] - f_dma) * w["cycles"] / 1e3
    return {"beats": n, "dma_above_floor_nj": nj, "pj": nj * 1e3 / n if n else None}


def fit_l2(en: dict, tech: str, f_dma: float, points: list[str]) -> dict:
    """e_l2 pooled over the points' transfer windows: the long transfers set it."""
    pts = {pt: t for pt in points if (t := transfer_windows(en, _ge(tech, pt), pt, f_dma))["beats"]}
    return {"e_l2_pj": sum(p["dma_above_floor_nj"] for p in pts.values()) * 1e3 / sum(p["beats"] for p in pts.values()),
            "points": pts}


def fit(en: dict, tech: str, points: list[str]) -> dict:
    """The floor and e_l2 on the given points."""
    floor = fit_floor(en, tech, points)
    return {"floor": floor, "l2": fit_l2(en, tech, floor["dma"]["pj"], points)}


def ge_path(tech: str, pt: str) -> Path:
    """The point's energy run as the fits read it: the first of GE_ORDER's folders under ge/ that has it."""
    for d in GE_ORDER:
        f = _res(tech) / "ge" / d / f"{pt}.json"
        if f.is_file():
            return f
    raise FileNotFoundError(f"no {pt}.json under ge/ ({', '.join(d + '/' if d else 'ge/' for d in GE_ORDER)})")


def _ge(tech: str, pt: str) -> dict:
    return json.loads(ge_path(tech, pt).read_text())


def lane_prices(ge: dict) -> dict[str, tuple[float, float]]:
    """Per mover, a lane's granted price in the streamers and in the crossbar (its input kind, D178)."""
    pr = ge["prices"]
    return {m: (v["e_beat"] / v["channels"], pr["e_xbar_wo"] if v["write"] else pr["e_xbar_ro"])
            for m, v in pr["movers"].items()}


def refused(ge: dict, marks: set[int]) -> dict:
    """Refusals over the windows and their energy at the granted price, per part and per mover (the streamers');
    grants for the pair check."""
    lp = lane_prices(ge)
    out = {"refusals": 0, "grants": 0, "streamers_nj": 0.0, "crossbar_nj": 0.0, "movers_nj": {}}
    for w in ge["windows"]:
        if w["mark"] not in marks:
            continue
        for name, c in w["counters"]["inputs"].items():
            mover = name.split(".lane")[0]
            if mover not in lp:
                continue
            out["refusals"] += c["stalls"]
            out["grants"] += c["grants"]
            out["streamers_nj"] += c["stalls"] * lp[mover][0] / 1e3
            out["movers_nj"][mover] = out["movers_nj"].get(mover, 0.0) + c["stalls"] * lp[mover][0] / 1e3
            out["crossbar_nj"] += c["stalls"] * lp[mover][1] / 1e3
    return out


def program(en: dict, pt: str, parts: dict) -> dict:
    """The netlist over the program window: cycles and the six parts' dynamic nJ."""
    ws = en[pt]["windows"]
    return {"cycles": sum(w["cycles"] for w in ws),
            "nj": {p: sum(sum(w["groups"][g] for g in parts[p]) * w["cycles"] / 1e3 for w in ws) for p in tc.DYN}}


def shape_of(tech: str, pt: str) -> dict:
    return shape(_ge(tech, pt))


def pair(en: dict, tech: str, a: str, b: str, floor: dict, parts: dict) -> dict:
    """Two points' differences a - b: the netlist's per part, the extra cycles, the floor over them, refusals."""
    na, nb = program(en, a, parts), program(en, b, parts)
    ra, rb = (refused(_ge(tech, p), {w["mark"] for w in en[p]["windows"]}) for p in (a, b))
    f = floor_pj(floor, shape_of(tech, a))
    dc = na["cycles"] - nb["cycles"]
    out = {"points": [a, b], "d_cycles": dc, "d_refusals": ra["refusals"] - rb["refusals"],
           "grants": [ra["grants"], rb["grants"]], "parts": {}}
    for p in ("streamers", "crossbar"):
        d_nl = na["nj"][p] - nb["nj"][p]
        out["parts"][p] = {"d_netlist_nj": d_nl, "d_floor_nj": f[p] * dc / 1e3,
                           "d_granted_nj": ra[f"{p}_nj"] - rb[f"{p}_nj"]}
    out["d_memory_nj"] = na["nj"]["memory"] - nb["nj"]["memory"]
    return out


def blocks(tech: str) -> dict:
    """The refusal fractions from refusal.json (X121): the reader grid's mean r and range, the interconnect's
    r_first and r_more (xbar and xbar_mix together); r_xbar is r_more."""
    f = json.loads((ROOT / "results" / "strm" / tech / "refusal.json").read_text())
    s = f["sets"]["streamer"]
    ab = [q for k in ("xbar", "xbar_mix") for q in f["ab"][k]["points"].values()]
    if not s["n"] or not ab:
        raise SystemExit("refusal.json has no reader grid or no refused-against-apart runs: run refusal-fit first")
    first = sum(q["r_first"] for q in ab) / len(ab)
    more = sum(q["r_more"] for q in ab) / len(ab)
    return {"r_strm": max(s["mean"], 0.0), "r_xbar": max(more, 0.0),
            "strm": {"points": s["n"], "mean": s["mean"], "min": s["min"], "max": s["max"]},
            "xbar": {"points": len(ab), "r_first": first, "r_more": more}}


def fit_refusal(en: dict, tech: str, floor: dict, parts: dict) -> dict:
    """The blocks' r (X121), and both refusal pairs as checks: REF_PAIR's own r beside it (X111's fit)."""
    b = blocks(tech)
    r = {"streamers": b["r_strm"], "crossbar": b["r_xbar"]}
    fit = pair(en, tech, *REF_PAIR, floor, parts)
    if fit["grants"][0] != fit["grants"][1]:
        raise SystemExit(f"{REF_PAIR}: the grants differ ({fit['grants']}), refusals are not the only difference")
    chk = pair(en, tech, *REF_CHECK, floor, parts)
    for side in (fit, chk):
        for p, v in side["parts"].items():
            v["raw"] = (v["d_netlist_nj"] - v["d_floor_nj"]) / v["d_granted_nj"]   # the pair's own r
            v["model_nj"] = r[p] * v["d_granted_nj"] + v["d_floor_nj"]
    return {"r_strm": b["r_strm"], "r_xbar": b["r_xbar"], "source": "blocks", "blocks": b, "fit": fit,
            "check": chk}


def checks(en: dict, tech: str, floor: dict, e_l2: float) -> dict:
    """The fitted floor and e_l2 against every point's own configuration and transfer windows; the copies' crossbar
    above its floor per burst against D184's two accesses."""
    out = {"floor": {}, "l2": {}, "copy_crossbar": {}}
    for pt in en:
        f = floor_pj(floor, shape_of(tech, pt))
        w = config_window(en, pt)
        if w is not None:
            out["floor"][pt] = {q: {"fitted": f[q], "measured": w["groups"][g]} for q, g in FLOOR_GROUPS.items()}
        ge = _ge(tech, pt)
        t = transfer_windows(en, ge, pt, floor["dma"]["pj"])
        if t["beats"]:
            out["l2"][pt] = t
        gw = {x["mark"]: x for x in ge["windows"]}
        for x in en[pt]["windows"]:
            if x["kind"] == "dma_copy":
                bursts = gw[x["mark"]]["counters"]["copies"]["reads"]
                above = (x["groups"]["tcdm_interconnect"] - f["crossbar"]) * x["cycles"]
                out["copy_crossbar"][pt] = {"bursts": bursts, "above_floor_pj_burst": above / bursts,
                                            "d184_pj_burst": ge["prices"]["e_xbar_ro"] + ge["prices"]["e_xbar_wo"]}
    return out


def report(tech: str) -> dict:
    en = json.loads((_res(tech) / "energy.json").read_text())
    parts = json.loads(tc.GROUPS.read_text())["parts"]
    cal = [pt for pt in CALIBRATION if pt in en]
    f = fit(en, tech, cal)
    return {"tech": tech, "calibration": cal, "held_out": [pt for pt in en if pt not in CALIBRATION], **f,
            "refusal": fit_refusal(en, tech, f["floor"], parts),
            "check": checks(en, tech, f["floor"], f["l2"]["e_l2_pj"])}


def _pct(a: float, b: float) -> str:
    return f"{100 * (a / b - 1):+.0f} %" if b else "–"


def markdown(j: dict) -> str:
    fl, r = j["floor"], j["refusal"]
    out = ["The idle floor (pJ a cycle):", "",
           f"- streamers {fl['streamers']['k_pj']:.4f} a mover or channel; crossbar {fl['crossbar']['a_pj']:.3f} "
           f"+ {fl['crossbar']['b_pj']:.4f} an input; DMA {fl['dma']['pj']:.3f}",
           f"- e_l2 {j['l2']['e_l2_pj']:.2f} pJ a beat; r_strm {r['r_strm']:.4f} (the readers' mean, "
           f"{r['blocks']['strm']['min']:.3f}–{r['blocks']['strm']['max']:.3f}), r_xbar {r['r_xbar']:.4f} "
           f"(r_first {r['blocks']['xbar']['r_first']:+.4f}); the mvt pair's own {r['fit']['parts']['streamers']['raw']:.4f}, "
           f"{r['fit']['parts']['crossbar']['raw']:.4f}", "",
           "| point | streamers fitted / measured | crossbar | DMA | e_l2 pJ a beat |", "|---|---|---|---|---|"]
    for pt, v in j["check"]["floor"].items():
        cells = [f"{v[q]['fitted']:.2f} / {v[q]['measured']:.2f} ({_pct(v[q]['fitted'], v[q]['measured'])})"
                 for q in ("streamers", "crossbar", "dma")]
        l2 = j["check"]["l2"].get(pt)
        out.append(f"| `{pt}` | " + " | ".join(cells) + (f" | {l2['pj']:.1f} |" if l2 else " | – |"))
    out += ["", "The refusal pairs (nJ, a − b), the blocks' r:", "", "| pair | part | netlist | model (r × granted + floor) |",
            "|---|---|---|---|"]
    for name, side in (("mvt", r["fit"]), ("bicg", r["check"])):
        for p, v in side["parts"].items():
            out.append(f"| {name} | {p} | {v['d_netlist_nj']:+.2f} | {v['model_nj']:+.2f} |")
    out += ["", "| copy | crossbar above floor, pJ a burst | D184's two accesses |", "|---|---|---|"]
    for pt, v in j["check"]["copy_crossbar"].items():
        out.append(f"| `{pt}` | {v['above_floor_pj_burst']:.2f} | {v['d184_pj_burst']:.2f} |")
    return "\n".join(out) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--tech", default="nangate45")
    ap.add_argument("--md", action="store_true", help="also print the tables as Markdown")
    a = ap.parse_args()
    rep = report(a.tech)
    path = _res(a.tech) / "model_fit.json"
    path.write_text(json.dumps(rep, indent=1) + "\n")
    print(f"wrote {path.relative_to(ROOT)}")
    if a.md:
        print(markdown(rep))
    return 0


if __name__ == "__main__":
    sys.exit(main())
