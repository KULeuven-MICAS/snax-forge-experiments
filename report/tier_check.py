#!/usr/bin/env python3
"""report/tier_check.py - the designs at three levels: the graph's estimate, SNAX-GVSoC and the netlist.

    pixi run tier-check [--tech nangate45] [--md]

For every point of cluster/points.json whose id is a row of snax-forge's paper/data/{forms,limits,gemm,e2e,kws}.csv
or of a grid (`{mlp,mlp_array,mlp_v5,ip,kws,tf}_grid.csv`, a `_contiguous` id also under its design's name), read through SNAX_FORGE
(default ../snax-forge), over the program window (the quiet build's windows from the first mark to the
check's): cycles; area in the eight parts (groups.json's `parts`; a point with `netlist_of` takes its twin's);
dynamic energy in the six parts the graph prices and in the core and the rest, the netlist's banks counted from the
SAIFs where bank_counts.json has the point (X114, PT's beside as memory_pt); leakage apart (X106). Per kernel, the
order of its designs at each level in five metrics (cycles, dynamic, dynamic + the design's leakage, + the fixed
cluster, and the whole cluster at the paper's clock, report/paper_clock.py, X131) and area: top-1 and Kendall's tau-a per pair of levels, a pair within TIE_PCT tied; pooled over every
design too. "Where they differ" lists every cycle gap over GAP_PCT between levels (spans and windows) and every pair
two levels order oppositely. The same views over the run side (the `streamer_config`, `acc_config` and `run`
windows, X134) for every point that has them, less the configuration the default build hides (X141).
Writes results/cluster/<tech>/tier_check.json; --md prints the tables. Standard library and arc/arc.py.
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import sys
from itertools import combinations
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "report")]
import paper_clock as pc  # noqa: E402  the paper's clock and its correction (X128, X130)

GROUPS = ROOT / "cluster" / "groups.json"
POINTS = ROOT / "cluster" / "points.json"
FORGE = Path(os.environ.get("SNAX_FORGE", ROOT.parent / "snax-forge")).resolve()
DYN = ("datapath", "control", "streamers", "crossbar", "memory", "dma")    # the graph's six energy parts
AREA = (*DYN, "core", "rest")
LEVELS = ("estimate", "gvsoc", "netlist")
METRICS = ("cycles", "dynamic", "dynamic_leak", "total", "total_paper", "area")
RUN_KINDS = ("streamer_config", "acc_config", "run")  # the run side (X134; snax-forge D235)
CONFIG_KINDS = ("streamer_config", "acc_config")
GRIDS = ("mlp_grid", "mlp_array_grid", "mlp_v5_grid", "ip_grid", "kws_grid", "tf_grid")
WORKLOAD = {"m1": "mlp", "m2": "mlp", "m3": "mlp", "i1": "img", "i2": "img", "t1": "enc", "t2": "enc", "sep": "kws", "shr": "kws"}
TIE_PCT = 1.0
GAP_PCT = 20.0


def paper_rows() -> dict[str, dict]:
    out = {}
    for s in ("forms", "limits", "gemm", "e2e", "kws", *GRIDS):
        p = FORGE / "paper" / "data" / f"{s}.csv"
        if p.is_file():
            with p.open(newline="") as fh:
                for r in csv.DictReader(fh):
                    out.setdefault(r["id"], r)
                    out.setdefault(r["id"].removesuffix("_contiguous"), r)
    return out


def kernel_of(pid: str) -> str:
    """The kernel a design belongs to; a grid's designs by their workload (m1, m2 are the MLP's)."""
    head = pid.split("_")[0]
    return WORKLOAD.get(head, head)


def gvsoc_side(ge: dict, marks: set[int]) -> dict:
    """SNAX-GVSoC's energy run over the netlist's windows: cycles, the six parts' dynamic energy, the background."""
    ws = [w for w in ge["windows"] if w["mark"] in marks]
    dyn = {k: sum(w["energy"]["parts"].get(k, 0.0) for w in ws) for k in DYN}
    bg = {k: sum(w["background"][k] for w in ws) for k in ("leak_design", "leak_core", "leak_rest", "idle")}
    # back to the 10 ns base: a run made at the platform's clock states its background there, with its factors
    rates = ge["background"]
    k, back = rates.get("k", pc.ONE), pc.BASE_NS / float(rates["clock_ns"])
    bg = {"leak_design": bg["leak_design"] * back / k["leak_design"],
          "leak_core": bg["leak_core"] * back / k["leak_fixed"], "leak_rest": bg["leak_rest"] * back / k["leak_fixed"],
          "idle": bg["idle"] / k["dyn_fixed"]}
    return {"cycles": sum(w["cycles"] for w in ws), "windows": {w["mark"]: w["cycles"] for w in ws},
            "dyn_nj": dyn, "background_nj": bg, "background_rates": ge["background"]}


def hidden_config(windows: list[dict]) -> int:
    """The configuration cycles the default build hides (X141, snax-forge D235): each run's configuration windows
    up to the cycles of the run before it, never the first run's; ``windows`` in program order."""
    hidden, pending, before = 0, 0, None
    for w in windows:
        if w["kind"] in CONFIG_KINDS:
            pending += w["cycles"]
        elif w["kind"] == "run":
            if before is not None:
                hidden += min(pending, before)
            pending, before = 0, w["cycles"]
    return hidden


def hide(side: dict, h: int, level: str, idle_pj_cycle: float = 0.0) -> None:
    """A run side less ``h`` hidden configuration cycles (X141): its dynamic energy stays, the background shrinks
    with the cycles. SNAX-GVSoC's background lines scale with its cycles; the netlist's leakage per part goes at
    its cycle-weighted power, and the fixed parts' idle floor (in their dynamic energy) at SNAX-GVSoC's rate."""
    if not h:
        return
    c = side["cycles"]
    side["hidden_cycles"] = h
    if level == "gvsoc":
        side["background_nj"] = {k: v * (c - h) / c for k, v in side["background_nj"].items()}
    else:
        side["leak_nj"] = {p: v - side["leak_uw"][p] * h * pc.BASE_NS * 1e-6 for p, v in side["leak_nj"].items()}
        fixed = side["dyn_nj"]["core"] + side["dyn_nj"]["rest"]
        idle = idle_pj_cycle * h / 1e3
        for p in ("core", "rest"):
            side["dyn_nj"][p] -= idle * side["dyn_nj"][p] / fixed if fixed else 0.0
    side["cycles"] = c - h


def netlist_side(en: dict, br: dict, parts: dict[str, list[str]]) -> dict:
    """The netlist's windows: cycles, per part dynamic energy and leakage (nJ over the windows, µW cycle-weighted),
    area per part."""
    wins = en["windows"]
    cyc = sum(w["cycles"] for w in wins)
    dyn = {p: sum(sum(w["groups"][g] for g in gs) * w["cycles"] / 1e3 for w in wins) for p, gs in parts.items()}
    leak = {p: sum(sum(w["leak_uw"][g] for g in gs) * w["cycles"] * w["clock_ns"] * 1e-6 for w in wins)
            for p, gs in parts.items()}
    leak_uw = {p: sum(sum(w["leak_uw"][g] for g in gs) * w["cycles"] for w in wins) / cyc for p, gs in parts.items()}
    areas = {g["name"]: g["area_um2"] for g in br["groups"]}
    return {"cycles": cyc, "windows": {w["mark"]: w["cycles"] for w in wins},
            "kinds": {w["mark"]: (w["kind"], w["label"]) for w in wins},
            "dyn_nj": dyn, "leak_nj": leak, "leak_uw": leak_uw,
            "area_um2": {p: sum(areas[g] for g in gs) for p, gs in parts.items()}}


def estimate_side(r: dict, rates: dict) -> dict:
    """The graph's static estimate (paper/ CSV), its leakage over its own cycles and the fixed cluster's at the
    energy run's rates (core and rest leakage, idle floor)."""
    c = int(r["est_cycles"])
    t = pc.BASE_NS
    return {"cycles": c,
            "dyn_nj": {k: float(r[f"static_{k}_nj"]) for k in DYN},
            # the six parts' leakage at the 10 ns base from its power: a row's own energies are at
            # its clock_ns (snax-forge D224), every view here is built from 10 ns energies
            "leak_uw": float(r["leak_uw"]), "leak_nj": float(r["leak_uw"]) * c * pc.BASE_NS * 1e-6,
            "leak_part_uw": {k: float(r[f"leak_{k}_uw"]) for k in AREA if r.get(f"leak_{k}_uw")},
            "fixed_leak_nj": (rates["core_uw"] + rates["rest_uw"]) * c * t * 1e-6,
            "idle_nj": rates["idle_pj_cycle"] * c / 1e3,
            "fixed_nj": (rates["core_uw"] + rates["rest_uw"]) * c * t * 1e-6 + rates["idle_pj_cycle"] * c / 1e3,
            "area_um2": {k: float(r[f"area_{k}_um2"]) for k in AREA}}


def metrics(e: dict, g: dict, n: dict, k: dict[str, float] = pc.ONE) -> dict[str, dict[str, float]]:
    """Each metric at each level: COST2's views at the program window (A dynamic, C + the design's leakage, D + the
    fixed cluster) at 10 ns, the whole cluster at the paper's clock corrected by k, the cycles and the whole area."""
    t = pc.PAPER_NS
    est = {"cycles": e["cycles"], "dynamic": sum(e["dyn_nj"].values())}
    est["dynamic_leak"] = est["dynamic"] + e["leak_nj"]
    est["total"] = est["dynamic_leak"] + e["fixed_nj"]
    est["total_paper"] = pc.energy(est["dynamic"], e["idle_nj"], e["leak_nj"], e["fixed_leak_nj"], t, k)
    est["area"] = sum(e["area_um2"].values())
    gv = {"cycles": g["cycles"], "dynamic": sum(g["dyn_nj"].values())}
    b = g["background_nj"]
    gv["dynamic_leak"] = gv["dynamic"] + b["leak_design"]
    gv["total"] = gv["dynamic_leak"] + b["leak_core"] + b["leak_rest"] + b["idle"]
    gv["total_paper"] = pc.energy(gv["dynamic"], b["idle"], b["leak_design"], b["leak_core"] + b["leak_rest"], t, k)
    gv["area"] = None
    nl = {"cycles": n["cycles"], "dynamic": sum(n["dyn_nj"][k] for k in DYN)}
    nl["dynamic_leak"] = nl["dynamic"] + sum(n["leak_nj"][k] for k in DYN)
    nl["total"] = nl["dynamic_leak"] + sum(n["dyn_nj"][k] + n["leak_nj"][k] for k in ("core", "rest"))
    nl["total_paper"] = pc.energy(nl["dynamic"], sum(n["dyn_nj"][x] for x in ("core", "rest")),
                                  sum(n["leak_nj"][x] for x in DYN), sum(n["leak_nj"][x] for x in ("core", "rest")), t, k)
    nl["area"] = sum(n["area_um2"].values())
    return {"estimate": est, "gvsoc": gv, "netlist": nl}


def _sign(a: float, b: float) -> int:
    if abs(a - b) <= TIE_PCT / 100 * max(abs(a), abs(b)):
        return 0
    return 1 if a > b else -1


def kendall(xs: list[float], ys: list[float]) -> tuple[float | None, list[tuple[int, int]]]:
    """tau-a over the pairs, a pair within TIE_PCT at either level neither concordant nor discordant; and the
    discordant pairs (indices)."""
    pairs = list(combinations(range(len(xs)), 2))
    if not pairs:
        return None, []
    nc = nd = 0
    disc = []
    for i, j in pairs:
        s = _sign(xs[i], xs[j]) * _sign(ys[i], ys[j])
        nc += s > 0
        if s < 0:
            nd += 1
            disc.append((i, j))
    return (nc - nd) / len(pairs), disc


def best(xs: list[float]) -> list[int]:
    """The design(s) within TIE_PCT of the lowest."""
    lo = min(xs)
    return [i for i, x in enumerate(xs) if _sign(x, lo) == 0]


def order(rows: list[dict]) -> dict:
    """Per metric: each level's values, top-1 (the lowest, ties kept) and tau-a per pair of levels."""
    out = {}
    names = [r["id"] for r in rows]
    for m in METRICS:
        vals = {lv: [r["metrics"][lv][m] for r in rows] for lv in LEVELS}
        have = [lv for lv in LEVELS if all(v is not None for v in vals[lv])]
        top = {lv: [names[i] for i in best(vals[lv])] for lv in have}
        taus = {}
        for a, b in combinations(have, 2):
            t, disc = kendall(vals[a], vals[b])
            taus[f"{a}-{b}"] = {"tau": t, "discordant": [(names[i], names[j]) for i, j in disc]}
        same = len({tuple(sorted(v)) for v in top.values()}) == 1 or all(
            set(top["netlist"]) & set(v) for v in top.values()) if "netlist" in top else None
        out[m] = {"top": top, "top_agrees": same, "tau": taus}
    return out


def gaps(rows: list[dict]) -> list[dict]:
    """Every cycle gap over GAP_PCT: the span of each level against the netlist's, and each window SNAX-GVSoC
    against the netlist (the RTL's cycles, X108)."""
    out = []
    for r in rows:
        n = r["netlist"]["cycles"]
        for lv in ("estimate", "gvsoc"):
            c = r[lv]["cycles"]
            pct = 100 * (c - n) / n
            if abs(pct) > GAP_PCT:
                out.append({"id": r["id"], "where": f"span, {lv}", "level": c, "netlist": n, "pct": round(pct, 1)})
        for mark, c_nl in r["netlist"]["windows"].items():
            c_gv = r["gvsoc"]["windows"].get(mark)
            if c_gv is None:
                continue
            pct = 100 * (c_gv - c_nl) / c_nl if c_nl else 0.0
            if abs(pct) > GAP_PCT and max(c_gv, c_nl) > 20:
                kind, label = r["netlist"]["kinds"][mark]
                out.append({"id": r["id"], "where": f"window {mark} {kind} ({label})", "level": c_gv,
                            "netlist": c_nl, "pct": round(pct, 1)})
    return out


def check(tech: str) -> dict:
    cfg = json.loads(GROUPS.read_text())
    parts = cfg["parts"]
    points = json.loads(POINTS.read_text())["points"]
    res = ROOT / "results" / "cluster" / tech
    br, en = json.loads((res / "breakdown.json").read_text()), json.loads((res / "energy.json").read_text())
    paper = paper_rows()
    bcf = res / "bank_counts.json"
    counted = json.loads(bcf.read_text())["points"] if bcf.is_file() else {}
    kc = pc.correction(tech)["k"][pc.key(pc.PAPER_NS)]
    rows, missing = [], []
    for p in points:
        name = p["point"]
        pid = name.removesuffix("_cg")
        if pid not in paper:
            continue
        ge_path = res / "ge" / f"{name}.json"
        area = br.get(name) or br.get(p.get("netlist_of", ""))  # an adopted netlist's area is its twin's
        if name not in en or area is None or not ge_path.is_file():
            missing.append(name)
            continue
        ge = json.loads(ge_path.read_text())
        n = netlist_side(en[name], area, parts)
        n["banks"] = "PT"
        if name in counted:
            n["memory_pt_nj"] = n["dyn_nj"]["memory"]
            n["dyn_nj"]["memory"] = counted[name]["total"]["counted_nj"]
            n["banks"] = "counted"
        g = gvsoc_side(ge, set(n["windows"]))
        e = estimate_side(paper[pid], ge["background"])
        row = {"id": pid, "point": name, "kernel": kernel_of(pid), "estimate": e, "gvsoc": g, "netlist": n,
               "metrics": metrics(e, g, n, kc),
               "paper_cycles": int(paper[pid]["cycles"]), "paper_dynamic_nj": float(paper[pid]["dynamic_nj"])}
        run_wins = [w for w in en[name]["windows"] if w["kind"] in RUN_KINDS]
        if run_wins:  # a pipelined program's one window is a run window, so its run side is the whole window
            nr = netlist_side({"windows": run_wins}, area, parts)
            if name in counted:  # the counted banks are over the program window only
                nr["banks"] = "PT"
            gr = gvsoc_side(ge, set(nr["windows"]))
            rates = ge["background"]
            hide(nr, hidden_config(en[name]["windows"]), "netlist",
                 rates["idle_pj_cycle"] / rates.get("k", pc.ONE)["dyn_fixed"])
            hide(gr, hidden_config([w for w in ge["windows"] if w["mark"] in nr["windows"]]), "gvsoc")
            row["run"] = {"estimate": e, "gvsoc": gr, "netlist": nr, "metrics": metrics(e, gr, nr, kc)}
        rows.append(row)
    kernels = {}
    for k in dict.fromkeys(r["kernel"] for r in rows):
        kernels[k] = order([r for r in rows if r["kernel"] == k])
    runs = [{**r, "metrics": r["run"]["metrics"]} for r in rows if "run" in r]
    kernels_run = {k: order([r for r in runs if r["kernel"] == k]) for k in dict.fromkeys(r["kernel"] for r in runs)}
    return {"tech": tech, "snax_forge": str(FORGE), "paper_ns": pc.PAPER_NS, "paper_k": kc, "tie_pct": TIE_PCT,
            "gap_pct": GAP_PCT, "missing": missing,
            "points": rows, "kernels": kernels, "pooled": order(rows), "gaps": gaps(rows),
            "kernels_run": kernels_run}


def _n(x: float | None, nd: int = 1) -> str:
    return "–" if x is None else f"{x:,.{nd}f}"


def _r(a: float | None, b: float | None) -> str:
    return "–" if a is None or not b else f"{a / b:.2f}"


def markdown(j: dict) -> str:
    L = ["## Per design, over the program window", "",
         "| design | cycles est / GVSoC / netlist | dynamic nJ est / GVSoC / netlist | + design leakage | + fixed cluster "
         f"| whole cluster at {j['paper_ns']:g} ns | area mm² est / netlist |", "|---|---|---|---|---|---|---|"]
    for r in j["points"]:
        m = r["metrics"]
        L.append(f"| `{r['id']}` | {m['estimate']['cycles']} / {m['gvsoc']['cycles']} / {m['netlist']['cycles']} | "
                 + " | ".join(" / ".join(_n(m[lv][k]) for lv in LEVELS) for k in ("dynamic", "dynamic_leak", "total", "total_paper"))
                 + f" | {m['estimate']['area'] / 1e6:.3f} / {m['netlist']['area'] / 1e6:.3f} |")
    L += ["", "## Per design, over the run side (X134, X141)", "",
          "| design | cycles est / GVSoC / netlist | dynamic nJ est / GVSoC / netlist | + design leakage | + fixed cluster "
          f"| whole cluster at {j['paper_ns']:g} ns |", "|---|---|---|---|---|---|"]
    for r in j["points"]:
        if "run" not in r:
            continue
        m = r["run"]["metrics"]
        L.append(f"| `{r['id']}` | {m['estimate']['cycles']} / {m['gvsoc']['cycles']} / {m['netlist']['cycles']} | "
                 + " | ".join(" / ".join(_n(m[lv][k]) for lv in LEVELS) for k in ("dynamic", "dynamic_leak", "total", "total_paper"))
                 + " |")
    L += ["", "The estimate prices the tasks alone, so its column is the same as over the program window.", "",
          "## Per part, over the program window (ratio to the netlist)", "",
          "| design | " + " | ".join(DYN) + " | core dyn | rest dyn |", "|---|" + "---|" * (len(DYN) + 2)]
    for r in j["points"]:
        e, g, n = r["estimate"]["dyn_nj"], r["gvsoc"]["dyn_nj"], r["netlist"]["dyn_nj"]
        cells = [f"{_n(n[k], 2)} ({_r(e[k], n[k])}, {_r(g[k], n[k])})" for k in DYN]
        L.append(f"| `{r['id']}` | " + " | ".join(cells) + f" | {_n(n['core'], 1)} | {_n(n['rest'], 1)} |")
    L += ["", "Each cell: the netlist's dynamic nJ (estimate / netlist, SNAX-GVSoC / netlist).", "",
          "## Leakage per part (µW, the netlist's cycle-weighted over the window; estimate / netlist)", "",
          "| design | " + " | ".join(AREA) + " | six parts |", "|---|" + "---|" * (len(AREA) + 1)]
    for r in j["points"]:
        u, e = r["netlist"]["leak_uw"], r["estimate"].get("leak_part_uw", {})
        six = sum(u[k] for k in DYN)
        L.append(f"| `{r['id']}` | " + " | ".join(f"{_n(u[k], 0)} ({_r(e.get(k), u[k])})" for k in AREA)
                 + f" | {_n(six, 0)} ({_r(r['estimate']['leak_uw'], six)}) |")
    L += ["", "## Area per part (µm², estimate / netlist)", "",
          "| design | " + " | ".join(AREA) + " |", "|---|" + "---|" * len(AREA)]
    for r in j["points"]:
        e, n = r["estimate"]["area_um2"], r["netlist"]["area_um2"]
        L.append(f"| `{r['id']}` | " + " | ".join(f"{_n(e[k], 0)} / {_n(n[k], 0)}" for k in AREA) + " |")
    L += ["", "## Order per kernel", "",
          "| kernel | metric | top-1 estimate | top-1 GVSoC | top-1 netlist | τ est–GVSoC | τ est–netlist | τ GVSoC–netlist |",
          "|---|---|---|---|---|---:|---:|---:|"]
    for k, o in [*j["kernels"].items(), ("pooled", j["pooled"])]:
        for m in METRICS:
            x = o[m]
            tops = [", ".join(f"`{t}`" for t in x["top"].get(lv, [])) or "–" for lv in LEVELS]
            ts = [x["tau"].get(p, {}).get("tau") for p in ("estimate-gvsoc", "estimate-netlist", "gvsoc-netlist")]
            L.append(f"| {k} | {m} | " + " | ".join(tops) + " | " + " | ".join(_n(t, 2) for t in ts) + " |")
    L += ["", "## Where they differ", "", "### Pairs ordered oppositely", ""]
    for k, o in j["kernels"].items():
        for m in METRICS:
            for pair, v in o[m]["tau"].items():
                for a, b in v["discordant"]:
                    L.append(f"- {k}, {m}, {pair}: `{a}` against `{b}`")
    L += ["", f"### Cycle gaps over {GAP_PCT:.0f} % (against the netlist)", "",
          "| design | where | level | netlist | gap |", "|---|---|---:|---:|---:|"]
    L += [f"| `{x['id']}` | {x['where']} | {x['level']} | {x['netlist']} | {x['pct']:+.1f} % |" for x in j["gaps"]]
    return "\n".join(L) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--tech", default="nangate45")
    ap.add_argument("--md", action="store_true")
    a = ap.parse_args()
    j = check(a.tech)
    out = ROOT / "results" / "cluster" / a.tech / "tier_check.json"
    out.write_text(json.dumps(j, indent=1, default=list) + "\n")
    print(f"{out.relative_to(ROOT)}: {len(j['points'])} designs; missing {j['missing'] or 'none'}")
    if a.md:
        print(markdown(j))
    return 0


if __name__ == "__main__":
    sys.exit(main())
