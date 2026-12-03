#!/usr/bin/env python3
"""report/ablation.py - SNAX-GVSoC's dynamic energy against the netlist, one term of the cost model at a time.

    pixi run ablation [--tech nangate45] [--md]

Re-prices every cluster point's energy run as priced before the terms (model_fit's _ge: ge/csyn2/, ge/ge1/, then
ge/) over the program window with model_fit.json's terms, adding one per STEPS: refusals at r_xbar and each mover's r (its reader's, from ge/<point>.json's prices where
they carry one, else the readers' mean r_strm; X121) of the granted price (D210), the idle floor of the
streamers, crossbar and DMA (D205), the L2 <-> L1 transfers' bank accesses and e_l2 (D204), the copy at the dma
group's e_burst (dma_copy.json) with no crossbar access (X113). Per step, the six parts' total over the netlist's
(energy.json), the pairs PAIRS' changes at both levels, and per tier A kernel the dynamic top-1 and tau-a against
the netlist (tier_check's rules). A run already priced with the terms (its prices carry e_l2) has only the last step:
its own total with its floor and e_l2 swapped for model_fit.json's. Column `run` is ge/<point>.json's total as it was
priced. Leave-one-kernel-out (X122): per kernel, the floor and e_l2 fitted on every other kernel's points, and that
kernel's designs priced with them at the last step. The netlist's banks are bank_counts.json's counted energy where it has the point (X114), PT's otherwise
(`banks` says which). Writes results/cluster/<tech>/ablation.json; --md prints the tables.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "report")]
import model_fit as mf  # noqa: E402
import tier_check as tc  # noqa: E402

STEPS = ("committed", "refusals", "floor", "transfers", "copy")
PAIRS = (("mvt_contiguous_w8", "mvt_padded_w8"), ("bicg_sequential_contiguous_w8", "bicg_pipeline_contiguous_w8"),
         ("mvt_column", "mvt_column_pipeline"), ("bicg_two_pass", "bicg_two_pass_pipeline"),
         ("bicg_sequential_contiguous_w8", "bicg_sequential_padded_w8"), ("gesummv_factor_out", "gesummv_factor_out_pipeline"))
TIER_A = ("mvt", "bicg", "atax", "gesummv")
TERMS = ("streamers", "crossbar", "dma")


def steps(ge: dict, marks: set[int], fit: dict, e_burst: float, sh: dict,
          r_movers: dict[str, float] | None = None) -> dict[str, dict[str, float]]:
    """The six parts' nJ after each step, cumulative; a mover's refusals at its own r_movers (its reader's
    r_refused, X121) where given, at the readers' mean r_strm otherwise."""
    ws = [w for w in ge["windows"] if w["mark"] in marks]
    e = {p: sum(w["energy"]["parts"].get(p, 0.0) for w in ws) for p in tc.DYN}
    out = {"committed": dict(e)}
    ref = mf.refused(ge, marks)
    rm = r_movers or {}
    e["streamers"] -= sum((1 - rm.get(m, fit["refusal"]["r_strm"])) * nj for m, nj in ref["movers_nj"].items())
    e["crossbar"] -= (1 - fit["refusal"]["r_xbar"]) * ref["crossbar_nj"]
    out["refusals"] = dict(e)
    f = mf.floor_pj(fit["floor"], sh)
    cycles = sum(w["cycles"] for w in ws)
    for p in ("streamers", "crossbar", "dma"):
        e[p] += f[p] * cycles / 1e3
    out["floor"] = dict(e)
    pr = ge["prices"]
    rd, wr = (sum(x) for x in zip(*(mf.l2_accesses(w) for w in ws)))
    e["memory"] += (rd * pr["e_rd"] + wr * pr["e_wr"]) / 1e3
    e["dma"] += (rd + wr) / mf.SUPERBANK * fit["l2"]["e_l2_pj"] / 1e3
    out["transfers"] = dict(e)
    bursts = sum(w["counters"].get("copies", {"reads": 0})["reads"] for w in ws)
    e["dma"] -= bursts * (pr.get("e_dma_burst", 0.0) - e_burst) / 1e3
    e["crossbar"] -= bursts * (pr["e_xbar_ro"] + pr["e_xbar_wo"]) / 1e3
    out["copy"] = dict(e)
    return out


def basis(parts: dict[str, float], fit: dict, sh: dict, cycles: int, n: float) -> dict[str, float]:
    """The last step's parts less the floor and the transfers' e_l2 at fit's terms: what no cluster-level term prices."""
    f = mf.floor_pj(fit["floor"], sh)
    out = {p: v - (f[p] * cycles / 1e3 if p in TERMS else 0.0) for p, v in parts.items()}
    out["dma"] -= n * fit["l2"]["e_l2_pj"] / 1e3
    return out


def price(b: dict, fit: dict) -> dict[str, float]:
    """A basis priced at fit's floor and e_l2."""
    f = mf.floor_pj(fit["floor"], b["shape"])
    out = {p: v + (f[p] * b["cycles"] / 1e3 if p in TERMS else 0.0) for p, v in b["parts"].items()}
    out["dma"] += b["beats"] * fit["l2"]["e_l2_pj"] / 1e3
    return out


def base_ge(tech: str, pt: str) -> dict:
    """The point's energy run as CSYN2 priced it, as the fits read it (model_fit's _ge)."""
    return mf._ge(tech, pt)


def rerun_ge(tech: str, pt: str) -> dict | None:
    """ge/<point>.json when it is priced with the terms and is not the file base_ge read, else None."""
    f = ROOT / "results" / "cluster" / tech / "ge" / f"{pt}.json"
    if not f.is_file() or f.resolve() == mf.ge_path(tech, pt).resolve():
        return None
    ge = json.loads(f.read_text())
    return ge if "r_strm" in ge["prices"] else None


def r_movers(tech: str, pt: str) -> dict[str, float]:
    """Each mover's own refusal fraction, from the rerun's prices where they carry one (snax-forge's per mover r)."""
    ge = rerun_ge(tech, pt)
    return {m: v["r"] for m, v in ge["prices"]["movers"].items() if "r" in v} if ge else {}


def rerun_nj(tech: str, pt: str, marks: set[int]) -> float | None:
    """ge/<point>.json's six parts over the program window when it is priced with the terms, else None: also when
    there is no such file, or it is the one base_ge read (no run beside the base)."""
    ge = rerun_ge(tech, pt)
    if ge is None:
        return None
    return sum(sum(v for k, v in w["energy"]["parts"].items() if k in tc.DYN) for w in ge["windows"] if w["mark"] in marks)


def report(tech: str) -> dict:
    res = ROOT / "results" / "cluster" / tech
    en = json.loads((res / "energy.json").read_text())
    fit = json.loads((res / "model_fit.json").read_text())
    e_burst = json.loads((ROOT / "results" / "snb" / tech / "dma_copy.json").read_text())["engine"]["e_burst_pj"]
    parts = json.loads(tc.GROUPS.read_text())["parts"]
    bcf = res / "bank_counts.json"
    counted = json.loads(bcf.read_text())["points"] if bcf.is_file() else {}
    rows = {}
    for pt in en:
        pid = pt.removesuffix("_cg")
        ge = base_ge(tech, pt)
        marks = {w["mark"] for w in en[pt]["windows"]}
        ws = [w for w in ge["windows"] if w["mark"] in marks]
        sh, cycles = mf.shape(ge), sum(w["cycles"] for w in ws)
        n = sum(mf.beats(w, ge["prices"]) for w in ws)
        nl = mf.program(en, pt, parts)
        banks = "PT"
        if pt in counted:
            nl["nj"]["memory_pt"] = nl["nj"]["memory"]
            nl["nj"]["memory"] = counted[pt]["total"]["counted_nj"]
            banks = "counted"
        if "e_l2" in ge["prices"]:          # priced with the terms: its own floor and e_l2 swapped for the fit's
            own = {p: sum(w["energy"]["parts"].get(p, 0.0) for w in ws) for p in tc.DYN}
            fl = ge["prices"]["floor"]
            b = {p: v - (fl[p] * cycles / 1e3 if p in TERMS else 0.0) for p, v in own.items()}
            b["dma"] -= n * ge["prices"]["e_l2"] / 1e3
            rm = {m: v["r"] for m, v in ge["prices"]["movers"].items() if "r" in v}
            basis_ = {"parts": b, "shape": sh, "cycles": cycles, "beats": n}
            st = {"copy": price(basis_, fit)}
            run = sum(own.values())
        else:
            rm = r_movers(tech, pt)
            st = steps(ge, marks, fit, e_burst, sh, rm)
            basis_ = {"parts": basis(st["copy"], fit, sh, cycles, n), "shape": sh, "cycles": cycles, "beats": n}
            run = rerun_nj(tech, pt, marks)
        kern = mf.kernel(pt)
        rows[pid] = {"kernel": kern, "set": "tier A" if kern in TIER_A else "other", "banks": banks,
                     "r_movers": "own" if rm else "mean", "basis": basis_,
                     "netlist_nj": sum(v for k, v in nl["nj"].items() if k in tc.DYN), "netlist_parts": nl["nj"],
                     "steps": {s: {"nj": sum(v.values()), "parts": v} for s, v in st.items()}}
        for s in rows[pid]["steps"].values():
            s["ratio"] = s["nj"] / rows[pid]["netlist_nj"]
        if run is not None:
            rows[pid]["run"] = {"nj": run, "ratio": run / rows[pid]["netlist_nj"]}
    pairs = {}
    for a, b in PAIRS:
        if a in rows and b in rows:
            both = [s for s in STEPS if s in rows[a]["steps"] and s in rows[b]["steps"]]
            pairs[f"{a} -> {b}"] = {"netlist_pct": 100 * (rows[b]["netlist_nj"] / rows[a]["netlist_nj"] - 1),
                                    **{s: 100 * (rows[b]["steps"][s]["nj"] / rows[a]["steps"][s]["nj"] - 1)
                                       for s in both}}
    kernels = {}
    for k in TIER_A:
        ids = [i for i, r in rows.items() if r["kernel"] == k]
        nl = [rows[i]["netlist_nj"] for i in ids]
        kernels[k] = {"netlist_top1": [ids[i] for i in tc.best(nl)]}
        for s in (s for s in STEPS if all(s in rows[i]["steps"] for i in ids)):
            gv = [rows[i]["steps"][s]["nj"] for i in ids]
            kernels[k][s] = {"top1": [ids[i] for i in tc.best(gv)], "tau": tc.kendall(gv, nl)[0]}
    return {"tech": tech, "steps": list(STEPS), "rows": rows, "pairs": pairs, "kernels": kernels,
            "loko": loko(en, tech, rows)}


def loko(en: dict, tech: str, rows: dict) -> dict:
    """Leave-one-kernel-out (X122): per kernel, the floor and e_l2 fitted on every other kernel's calibration points
    (model_fit.CALIBRATION, X127), and that kernel's designs priced with them over the netlist."""
    out = {}
    for k in sorted({r["kernel"] for r in rows.values()}):
        f = mf.fit(en, tech, [pt for pt in mf.CALIBRATION if pt in en and mf.kernel(pt) != k])
        ratio = {pid: sum(price(r["basis"], f).values()) / r["netlist_nj"] for pid, r in rows.items()
                 if r["kernel"] == k}
        out[k] = {"terms": {"k_s": f["floor"]["streamers"]["k_pj"], "a_x": f["floor"]["crossbar"]["a_pj"],
                            "b_x": f["floor"]["crossbar"]["b_pj"], "f_dma": f["floor"]["dma"]["pj"],
                            "e_l2": f["l2"]["e_l2_pj"]},
                  "ratio": ratio}
    return out


def markdown(j: dict) -> str:
    st = j["steps"]
    run = any("run" in r for r in j["rows"].values())
    out = ["SNAX-GVSoC over the netlist, the six parts' dynamic energy over the program window:", "",
           "| design | set | netlist nJ | " + " | ".join(st) + (" | run |" if run else " |"),
           "|---|---|---|" + "---|" * (len(st) + run)]
    for pid, r in j["rows"].items():
        out.append(f"| `{pid}` | {r['set']} | {r['netlist_nj']:.1f} | "
                   + " | ".join(f"{r['steps'][s]['ratio']:.2f}" if s in r["steps"] else "–" for s in st)
                   + (f" | {r['run']['ratio']:.2f} |" if "run" in r else (" | – |" if run else " |")))
    for name in ("tier A", "other"):
        rs = {s: [r["steps"][s]["ratio"] for r in j["rows"].values() if r["set"] == name and s in r["steps"]]
              for s in st}
        out.append(f"| range | {name} | | " + " | ".join(f"{min(v):.2f}–{max(v):.2f}" if v else "–"
                                                         for v in rs.values()) + " |")
    out += ["", "| pair, change % | netlist | " + " | ".join(st) + " |", "|---|---|" + "---|" * len(st)]
    for name, v in j["pairs"].items():
        out.append(f"| {name} | {v['netlist_pct']:+.1f} | " + " | ".join(f"{v[s]:+.1f}" if s in v else "–" for s in st)
                   + " |")
    out += ["", "| kernel | netlist top-1 | " + " | ".join(f"{s} top-1, τ" for s in st) + " |",
            "|---|---|" + "---|" * len(st)]
    for k, v in j["kernels"].items():
        cells = [f"{', '.join(v[s]['top1'])}, {v[s]['tau']:.2f}" if s in v else "–" for s in st]
        out.append(f"| {k} | {', '.join(v['netlist_top1'])} | " + " | ".join(cells) + " |")
    out += ["", "Leave-one-kernel-out: the floor and e_l2 fitted without the kernel, its designs over the netlist "
            "(beside them, the fit on every point):", "",
            "| kernel | k_s | a_x | b_x | f_dma | e_l2 | held out | all points |", "|---|---|---|---|---|---|---|---|"]
    for k, v in j["loko"].items():
        t, held = v["terms"], list(v["ratio"].values())
        full = [j["rows"][p]["steps"][st[-1]]["ratio"] for p in v["ratio"]]
        out.append(f"| {k} | {t['k_s']:.4f} | {t['a_x']:.3f} | {t['b_x']:.4f} | {t['f_dma']:.3f} | {t['e_l2']:.2f} | "
                   f"{min(held):.3f}–{max(held):.3f} | {min(full):.3f}–{max(full):.3f} |")
    return "\n".join(out) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--tech", default="nangate45")
    ap.add_argument("--md", action="store_true", help="also print the tables as Markdown")
    a = ap.parse_args()
    rep = report(a.tech)
    path = ROOT / "results" / "cluster" / a.tech / "ablation.json"
    path.write_text(json.dumps(rep, indent=1) + "\n")
    print(f"wrote {path.relative_to(ROOT)}: {len(rep['rows'])} designs")
    if a.md:
        print(markdown(rep))
    return 0


if __name__ == "__main__":
    sys.exit(main())
