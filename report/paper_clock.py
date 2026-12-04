#!/usr/bin/env python3
"""report/paper_clock.py - the clock the paper states its energy at, and the correction from the 10 ns netlists.

Every cluster netlist is synthesized at BASE_NS. At a period T its energy is k_dyn E_dyn + (T / BASE_NS) k_leak
E_leak, per side (the design's six parts; the core and the rest), with k the ratio of CORRECTION synthesized for a
faster clock to its 10 ns netlist over the program window (X128). PAPER_NS has no netlist of its own: it takes the
factors of the netlist made for ADOPT[PAPER_NS] (X130). Entry points: `correction(tech)` (per clock, the four
factors), `energy(...)` (one design's nJ at a period). Reads results/cluster/<tech>/energy.json and
cluster/groups.json. Standard library only.
"""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BASE_NS = 10.0
PAPER_NS = 2.5                   # 400 MHz, the clock the paper states its energy at
CLOCKS = (10.0, 4.0, 2.5, 2.0)
ADOPT = {2.5: 2.0}               # a clock without its own netlist: the factors of the netlist made for this clock
CORRECTION = "matmul_inner_512"  # its <..>_cg at 10 ns and <..>_c<ns>_cg at the faster clocks (X126)
DYN = ("datapath", "control", "streamers", "crossbar", "memory", "dma")
ONE = {"leak_design": 1.0, "leak_fixed": 1.0, "dyn_design": 1.0, "dyn_fixed": 1.0}


def key(t_ns: float) -> str:
    """A clock as the reports key it: 10, 4, 2.5, 2."""
    return f"{t_ns:g}"


def point(t_ns: float) -> str:
    """CORRECTION's point synthesized for t_ns (X126)."""
    return f"{CORRECTION}_c{key(t_ns)}_cg".replace(".", "p")


def correction(tech: str) -> dict:
    """Per clock of CLOCKS: `k`, CORRECTION's leakage power and dynamic energy per cycle over the program window at that
    clock's netlist, the design's six parts and the core and the rest apart, over the 10 ns netlist's (ONE at BASE_NS
    or without a netlist); `adopted`, the clocks that take another clock's netlist (ADOPT)."""
    en = json.loads((ROOT / "results" / "cluster" / tech / "energy.json").read_text())
    parts = json.loads((ROOT / "cluster" / "groups.json").read_text())["parts"]
    sides = {"design": [g for k in DYN for g in parts[k]], "fixed": [g for k in ("core", "rest") for g in parts[k]]}

    def sums(pt: str) -> dict[str, float]:
        ws = en[pt]["windows"]
        out = {}
        for side, gs in sides.items():
            out[f"leak_{side}"] = sum(sum(w["leak_uw"].get(g, 0.0) for g in gs) * w["cycles"] for w in ws)
            out[f"dyn_{side}"] = sum(sum(w["groups"].get(g, 0.0) for g in gs) * w["cycles"] for w in ws)
        return out

    k = {key(t): dict(ONE) for t in CLOCKS}
    adopted: dict[str, str] = {}
    base = f"{CORRECTION}_cg"
    if base in en:
        b = sums(base)
        for t in CLOCKS:
            src = ADOPT.get(t, t)
            if t != BASE_NS and point(src) in en:
                m = sums(point(src))
                k[key(t)] = {f: m[f] / b[f] for f in ONE}
                if src != t:
                    adopted[key(t)] = key(src)
    return {"point": CORRECTION, "k": k, "adopted": adopted}


def energy(dyn_design: float, dyn_fixed: float, leak_design: float, leak_fixed: float, t_ns: float,
           k: dict[str, float] = ONE) -> float:
    """nJ at a period of t_ns from the 10 ns energies: each side's dynamic energy times its k_dyn, its leakage scaled by
    t_ns / BASE_NS times its k_leak."""
    s = t_ns / BASE_NS
    return (dyn_design * k["dyn_design"] + dyn_fixed * k["dyn_fixed"]
            + s * (leak_design * k["leak_design"] + leak_fixed * k["leak_fixed"]))
