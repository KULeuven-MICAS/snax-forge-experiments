#!/usr/bin/env python3
"""report/compare_e7.py - E7 at X118's spec: forge's pick per kernel against Vitis opt, Bambu and XLS.

  pixi run compare-e7

Reads results/{hls,bambu,xls,forge}/nangate45/{synth_dc,power_pt,power_pt_modules}.csv, clock-gated rows of the X118
points only: int8 in, W = 8, levels 1 and 2 at n4096 (matvec's row form at m64_n64, X123), tier A at m64_n64 (gesummv
n64). Every HLS case counts whole; forge counts its control + datapath, its CSR file, peripherals, stream adapters and
glue apart (X118). Energy per task is the dynamic energy over the tool's task window (e_dyn x cycles); cycles are
`cycles_ports` (X119). forge's pick: among its forms within 1 % of their fewest cycles, the lowest energy; a kernel
with narrow-multiplier forms (`nm`) counts those only (R5's choice). Writes results/compare/e7/points.csv (every point)
and picks.csv (per kernel, the pick and the three HLS cases with their ratios to the best HLS case), the data of §B's
figure.
"""
from __future__ import annotations

import csv
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "results"
OUT = RESULTS / "compare" / "e7"
TECH = "nangate45"
CYCLES_SLACK = 1.01  # within 1 % of the fewest cycles
# (level, tier, kernel, size)
KERNELS = [(1, "done", "vecadd", "n4096"), (1, "done", "vecmul", "n4096"), (1, "untiered", "relu", "n4096"),
           (1, "untiered", "axpy", "n4096"), (1, "done", "vsum", "n4096"), (2, "done", "dot", "n4096"),
           (2, "untiered", "matvec_row", "m64_n64"), (3, "a", "mvt", "m64_n64"), (3, "a", "bicg", "m64_n64"),
           (3, "a", "atax", "m64_n64"), (3, "a", "gesummv", "n64")]
HLS = [("vitis", "hls", "opt"), ("bambu", "bambu", "bambu"), ("xls", "xls", "xls")]  # case, results folder, point stem
POINT_COLS = ["level", "kernel", "case", "point", "form", "recipe", "size", "status", "pipelined", "area_um2", "energy_pj",
              "cycles_ports", "cycles", "beats", "whole_area_um2", "whole_energy_pj", "in_window", "pick"]
PICK_COLS = ["level", "kernel", "case", "point", "form", "recipe", "pipelined", "area_um2", "energy_pj", "cycles_ports",
             "area_x", "energy_x", "cycles_x", "best_hls_area", "best_hls_energy", "best_hls_cycles"]


def read(source: str, name: str) -> list[dict]:
    path = RESULTS / source / TECH / name
    with path.open(newline="") as fh:
        return [r for r in csv.DictReader(fh) if r.get("clk_gate", "1") == "1"]


class Rows(dict):
    """{point: row}; a point with two clock-gated rows stops the script when it is read, not before (other tasks'
    points may repeat)."""

    def __init__(self, rows: list[dict]):
        super().__init__()
        self.twice = set()
        for r in rows:
            if r["point"] in self:
                self.twice.add(r["point"])
            self[r["point"]] = r

    def get(self, point, default=None):
        if point in self.twice:
            sys.exit(f"compare_e7: {point} has two clock-gated rows; keep one (the latest run) in its CSV")
        return super().get(point, default)

    def __getitem__(self, point):
        if point in self.twice:
            sys.exit(f"compare_e7: {point} has two clock-gated rows; keep one (the latest run) in its CSV")
        return super().__getitem__(point)


def by_point(rows: list[dict]) -> Rows:
    return Rows(rows)


def forge_parts(mods: list[dict]) -> dict[str, float]:
    """{point: e_dyn of ctrl + datapath} from the module rows: the wrapper's children whose design is the ctrl or
    the datapath (snax-forge names them after the design)."""
    out: dict[str, float] = {}
    for m in mods:
        parts = m["path"].split("/")
        if len(parts) != 2:
            continue
        if re.fullmatch(r"snax_forge_\w*_(ctrl|datapath)", m["design"]):
            out[m["point"]] = out.get(m["point"], 0.0) + float(m["e_dyn_pj"])
    return out


def pipelined(cycles_ports: int, beats: int) -> bool:
    """One beat a cycle, within 10 % (atax's last row and the pipeline fill included)."""
    return cycles_ports <= 1.1 * beats


def forge_form(point: str) -> str:
    """forge's form from the point's name: done/dot/forge3nm_w8_i8_n4096 is 3nm, a/mvt/forge6_1nm_... 6_1nm."""
    stem = point.split("/")[-1]
    return stem.split("_w8_")[0][len("forge"):]


def pick_forge(cands: list[dict]) -> dict:
    """The pick among ok forge points: the narrow forms where there are any, then within 1 % of the fewest
    cycles_ports, the lowest energy."""
    ok = [c for c in cands if c["status"] == "ok"]
    if not ok:
        raise ValueError("no forge point is ok")
    if any("nm" in c["form"] for c in ok):
        ok = [c for c in ok if "nm" in c["form"]]
    fewest = min(c["cycles_ports"] for c in ok)
    window = [c for c in ok if c["cycles_ports"] <= CYCLES_SLACK * fewest]
    for c in cands:
        c["in_window"] = c in window
    return min(window, key=lambda c: c["energy_pj"])


def points() -> list[dict]:
    rows = []
    for source, stem in [(s, p) for _, s, p in HLS]:
        syn, pwr = by_point(read(source, "synth_dc.csv")), by_point(read(source, "power_pt.csv"))
        case = next(c for c, s, _ in HLS if s == source)
        for level, tier, kernel, size in KERNELS:
            point = f"{tier}/{kernel}/{stem}_w8"
            p, s = pwr.get(point), syn.get(point)
            if p is None or s is None or p["size"] != size:
                rows.append({"level": level, "kernel": kernel, "case": case, "point": point, "form": "", "size": size,
                             "status": "missing"})
                continue
            cp, beats = int(p["cycles_ports"]), int(p["beats"])
            rows.append({"level": level, "kernel": kernel, "case": case, "point": point, "form": "", "size": size,
                         "status": "ok" if p["status"] == s["status"] == "ok" else f"{s['status']}/{p['status']}",
                         "pipelined": pipelined(cp, beats), "area_um2": float(s["area_um2"]),
                         "energy_pj": float(p["e_run_pj"]), "cycles_ports": cp, "cycles": int(p["cycles"]),
                         "beats": beats, "whole_area_um2": float(s["area_um2"]), "whole_energy_pj": float(p["e_run_pj"])})
    syn, pwr = by_point(read("forge", "synth_dc.csv")), by_point(read("forge", "power_pt.csv"))
    parts = forge_parts(read("forge", "power_pt_modules.csv"))
    for level, tier, kernel, size in KERNELS:
        pat = re.compile(rf"{re.escape(tier)}/{re.escape(kernel)}/forge[^/]*_w8_i8_{size}")
        cands = []
        for point in sorted(pt for pt in pwr if pat.fullmatch(pt)):
            p, s = pwr[point], syn.get(point)
            if s is None or point not in parts:
                cands.append({"level": level, "kernel": kernel, "case": "forge", "point": point,
                              "form": forge_form(point), "size": size, "status": "missing"})
                continue
            cycles, cp = int(p["cycles"]), int(p["cycles_ports"])
            cands.append({"level": level, "kernel": kernel, "case": "forge", "point": point, "form": forge_form(point),
                          "recipe": Path(p.get("recipe", "")).stem, "size": size, "status": "ok" if p["status"] == s["status"] == "ok" else
                          f"{s['status']}/{p['status']}", "pipelined": pipelined(cp, int(p["beats"])),
                          "area_um2": float(s["ctrl_um2"]) + float(s["datapath_um2"]),
                          "energy_pj": parts[point] * cycles, "cycles_ports": cp, "cycles": cycles,
                          "beats": int(p["beats"]), "whole_area_um2": float(s["area_um2"]),
                          "whole_energy_pj": float(p["e_run_pj"])})
        if not cands:
            sys.exit(f"compare_e7: no forge point for {tier}/{kernel} at {size}")
        best = pick_forge(cands)
        for c in cands:
            c["pick"] = c is best
        rows += cands
    return rows


def picks(rows: list[dict]) -> list[dict]:
    out = []
    for level, _, kernel, _ in KERNELS:
        hls = [r for r in rows if r["kernel"] == kernel and r["case"] != "forge" and r["status"] == "ok"]
        if len(hls) != len(HLS):
            sys.exit(f"compare_e7: {kernel} has {len(hls)} of {len(HLS)} HLS points ok")
        best = {m: min(r[m] for r in hls) for m in ("area_um2", "energy_pj", "cycles_ports")}
        chosen = [next(r for r in rows if r["kernel"] == kernel and r["case"] == "forge" and r.get("pick"))] + hls
        for r in chosen:
            out.append({"level": level, "kernel": kernel, "case": r["case"], "point": r["point"], "form": r["form"],
                        "recipe": r.get("recipe", ""),
                        "pipelined": r["pipelined"], "area_um2": r["area_um2"], "energy_pj": r["energy_pj"],
                        "cycles_ports": r["cycles_ports"], "area_x": r["area_um2"] / best["area_um2"],
                        "energy_x": r["energy_pj"] / best["energy_pj"],
                        "cycles_x": r["cycles_ports"] / best["cycles_ports"], "best_hls_area": best["area_um2"],
                        "best_hls_energy": best["energy_pj"], "best_hls_cycles": best["cycles_ports"]})
    return out


def fmt(v) -> str:
    if isinstance(v, float):
        return f"{v:.4f}" if v < 100 else f"{v:.1f}"
    return "" if v is None else str(v)


def write(path: Path, cols: list[str], rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="") as fh:
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(cols)
        for r in rows:
            w.writerow([fmt(r.get(c)) for c in cols])


def main() -> int:
    rows = points()
    chosen = picks(rows)
    write(OUT / "points.csv", POINT_COLS, rows)
    write(OUT / "picks.csv", PICK_COLS, chosen)
    for r in chosen:
        if r["case"] == "forge":
            print(f"{r['kernel']:10s} forge {r['recipe']:14s} area {r['area_x']:.2f}x energy {r['energy_x']:.2f}x "
                  f"cycles {r['cycles_x']:.3f}x")
    print(f"compare_e7: {len(rows)} points, {len(chosen)} picks -> {OUT.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
