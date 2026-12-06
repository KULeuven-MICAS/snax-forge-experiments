#!/usr/bin/env python3
"""report/clock_scale.py - the designs' orders with leakage at a faster clock, from the netlists made at 10 ns.

    pixi run clock-scale [--tech nangate45] [--md]

A netlist's dynamic energy per cycle does not depend on its clock (zero-delay activity), its leakage power does not
either, so over C cycles at a period of T ns the leakage energy is P_leak C T: the 10 ns numbers times T / 10. This
is the lower bound for leakage at T, the same cells at a faster clock. A netlist synthesized for T has bigger cells:
CORRECTION, the 512 array synthesized for 4 and 2 ns, gives per clock the ratio of its leakage power and of its dynamic
energy per cycle to the 10 ns netlist's, for the design's six parts and for the core and the rest (X128); 2.5 ns,
the paper's clock, takes the 2 ns netlist's (X130, report/paper_clock.py); the corrected views multiply by them. Two sources, each over the program window:
  - the netlist: every design of results/cluster/<tech>/tier_check.json, its six parts' dynamic energy and leakage,
    and the core and the rest's (dynamic and leakage), grouped by kernel;
  - the model: every passed row of snax-forge's paper/data/{forms,limits,gemm,e2e}.csv (SNAX-GVSoC's dynamic energy,
    the design's, core's and rest's leakage at the estimate's rates, the idle floor), grouped by set and kernel.
Per group and clock: the leakage over the dynamic energy, the top-1 and Kendall's tau-a of each view (dynamic plus
the design's leakage; plus the fixed cluster), scaled and corrected, against the dynamic order. Writes
results/cluster/<tech>/clock_scale.json; --md prints the tables. Standard library, report/paper_clock.py and
report/tier_check.py.
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "report")]
import paper_clock as pc  # noqa: E402  the clocks, the correction (X128, X130)
import tier_check as tc  # noqa: E402  kendall, best, DYN, FORGE

SETS = ("forms", "limits", "gemm", "e2e", "kws")
VIEWS = ("design", "total")      # dynamic + the design's leakage; + the core and the rest, dynamic and leakage
BASE_NS, CLOCKS, ONE = pc.BASE_NS, pc.CLOCKS, pc.ONE


def netlist_rows(tc_json: dict) -> list[dict]:
    """One row per netlist design: its group, dynamic energy, the leakage that scales and the fixed dynamic part."""
    out = []
    for p in tc_json["points"]:
        n = p["netlist"]
        out.append({"group": p["kernel"], "id": p["id"],
                    "dyn": sum(n["dyn_nj"][k] for k in tc.DYN),
                    "leak_design": sum(n["leak_nj"][k] for k in tc.DYN),
                    "fixed_dyn": n["dyn_nj"]["core"] + n["dyn_nj"]["rest"],
                    "leak_fixed": n["leak_nj"]["core"] + n["leak_nj"]["rest"]})
    return out


def model_rows(forge: Path, corr: dict[str, dict[str, float]] | None = None) -> list[dict]:
    """One row per passed paper/ design at the model's level (SNAX-GVSoC's energy run, the estimate's rates), its
    energies brought back to the 10 ns base: a row states its leakage and idle floor at its own `clock_ns` with that
    clock's factors (snax-forge D224; corr, report/paper_clock.py), a row without the column at 10 ns."""
    out = []
    for s in SETS:
        p = forge / "paper" / "data" / f"{s}.csv"
        if not p.is_file():
            continue
        with p.open(newline="") as fh:
            for r in csv.DictReader(fh):
                if r.get("status") != "ok" or r.get("passed") not in ("True", "true", "1") or not r.get("dynamic_nj"):
                    continue
                t = float(r.get("clock_ns") or BASE_NS)
                k = (corr or {}).get(pc.key(t), ONE) if t != BASE_NS else ONE
                back = BASE_NS / t
                out.append({"group": f"{s}/{r['kernel']}", "id": r["id"], "dyn": float(r["dynamic_nj"]),
                            "leak_design": float(r["leak_design_nj"]) * back / k["leak_design"],
                            "fixed_dyn": float(r["idle_nj"]) / k["dyn_fixed"],
                            "leak_fixed": (float(r["leak_core_nj"]) + float(r["leak_rest_nj"])) * back / k["leak_fixed"]})
    return out


def energy(r: dict, view: str, t_ns: float, k: dict[str, float] = ONE) -> float:
    """The design's energy in nJ in a view at a period of t_ns: the leakage scaled by t_ns / BASE_NS, each term
    multiplied by its correction k (1 for the scaled bound)."""
    s = t_ns / BASE_NS
    e = r["dyn"] * k["dyn_design"] + r["leak_design"] * s * k["leak_design"]
    return e if view == "design" else e + r["fixed_dyn"] * k["dyn_fixed"] + r["leak_fixed"] * s * k["leak_fixed"]


def group(rows: list[dict], corr: dict[str, dict[str, float]] | None = None) -> dict:
    """Per clock: leakage over dynamic (min, max; scaled and corrected), and per view, scaled and corrected
    (`<view>_k`), the top-1 and tau-a against the dynamic order."""
    names = [r["id"] for r in rows]
    dyn = [r["dyn"] for r in rows]
    out = {"designs": names, "top_dynamic": [names[i] for i in tc.best(dyn)], "clocks": {}}
    for t in CLOCKS:
        k = (corr or {}).get(f"{t:g}", ONE)
        ratio = [r["leak_design"] * t / BASE_NS / r["dyn"] for r in rows]
        ratio_k = [x * k["leak_design"] / k["dyn_design"] for x in ratio]
        c = {"leak_over_dyn": [min(ratio), max(ratio)], "leak_over_dyn_k": [min(ratio_k), max(ratio_k)]}
        for v in VIEWS:
            for name, kk in ((v, ONE), (f"{v}_k", k)):
                e = [energy(r, v, t, kk) for r in rows]
                tau, disc = tc.kendall(dyn, e)
                c[name] = {"top": [names[i] for i in tc.best(e)], "tau": tau,
                           "discordant": [(names[i], names[j]) for i, j in disc]}
        out["clocks"][f"{t:g}"] = c
    return out


def scale(tech: str) -> dict:
    res = ROOT / "results" / "cluster" / tech
    tcj = json.loads((res / "tier_check.json").read_text())
    corr = pc.correction(tech)
    out = {"tech": tech, "base_ns": BASE_NS, "paper_ns": pc.PAPER_NS, "clocks": list(CLOCKS),
           "snax_forge": tcj.get("snax_forge"), "correction": corr, "netlist": {}, "model": {}}
    for level, rows in (("netlist", netlist_rows(tcj)), ("model", model_rows(tc.FORGE, corr["k"]))):
        by: dict[str, list[dict]] = {}
        for r in rows:
            by.setdefault(r["group"], []).append(r)
        out[level] = {g: group(rs, corr["k"]) for g, rs in sorted(by.items()) if len(rs) > 1}
    return out


def _ids(xs: list[str]) -> str:
    return ", ".join(f"`{x}`" for x in xs)


def markdown(rep: dict) -> str:
    adopted = rep["correction"].get("adopted", {})
    out = ["### correction", "", f"`{rep['correction']['point']}` synthesized at each clock, over its 10 ns netlist"
           + "".join(f"; {t} ns takes the {s} ns netlist's" for t, s in adopted.items()),
           "", "| clock ns | leakage, design | leakage, core and rest | dynamic, design | dynamic, core and rest |",
           "|---:|---:|---:|---:|---:|"]
    for t, k in rep["correction"]["k"].items():
        out.append(f"| {t} | {k['leak_design']:.3f} | {k['leak_fixed']:.3f} | {k['dyn_design']:.3f} | "
                   f"{k['dyn_fixed']:.3f} |")
    out.append("")
    for level in ("netlist", "model"):
        out += [f"### {level}", "", "| group | designs | top-1 dynamic | clock ns | leakage / dynamic (corrected) | "
                "top-1 + design leakage, corrected | τ (scaled) | top-1 + fixed cluster, corrected | τ (scaled) |",
                "|---|---:|---|---:|---|---|---:|---|---:|"]
        for g, r in rep[level].items():
            for k, (t, c) in enumerate(r["clocks"].items()):
                lo, hi = c["leak_over_dyn_k"]
                head = (f"| {g} | {len(r['designs'])} | {_ids(r['top_dynamic'])} " if k == 0 else "| | | ")
                out.append(head + f"| {t} | {lo:.2f}–{hi:.2f} | {_ids(c['design_k']['top'])} | "
                           f"{c['design_k']['tau']:.2f} ({c['design']['tau']:.2f}) | {_ids(c['total_k']['top'])} | "
                           f"{c['total_k']['tau']:.2f} ({c['total']['tau']:.2f}) |")
        out.append("")
    return "\n".join(out)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--tech", default="nangate45")
    ap.add_argument("--md", action="store_true", help="also print the tables as Markdown")
    a = ap.parse_args()
    rep = scale(a.tech)
    path = ROOT / "results" / "cluster" / a.tech / "clock_scale.json"
    path.write_text(json.dumps(rep, indent=1) + "\n")
    print(f"{path.relative_to(ROOT)}: {len(rep['netlist'])} netlist groups, {len(rep['model'])} model groups")
    if a.md:
        print(markdown(rep))
    return 0


if __name__ == "__main__":
    sys.exit(main())
