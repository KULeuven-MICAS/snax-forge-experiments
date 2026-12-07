#!/usr/bin/env python3
"""report/char_table.py - the blocks alone at every type pair, the table: results/char/char_table.md.

  pixi run char-table          (after pixi run char-export)

Reads results/char/<tech>/char_synth.csv and char_power.csv and char/points.json; for the model and the known
limits, char.json, the forge points' power_pt.csv, power_pt_modules.csv and synth_dc_modules.csv, the duty50 rows
at R1_COMMIT and a run note's diagnostic table. Every number is computed from those files, on the clock-gated rows
(the duty50 rows, from before clock gating, are ungated). Checks, each a failure: every point present, every row
ok, one snax-forge commit per block, the windows each block has, char.json current.
"""
from __future__ import annotations

import csv
import io
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RES = ROOT / "results"
CHAR = RES / "char"
OUT = CHAR / "char_table.md"
POINTS = ROOT / "char" / "points.json"
R1_COMMIT = "03b7a835eec358ceee94e3a4fc7ed82617489659"   # the commit holding the duty50 rows, pushed
R1_NOTE = "results/char/runs/2026-11-03_char1_r1.md"
TECHS = ["nangate45"]
N = 2048                      # the forge points' task, the dot 4 to 6 Mac comparison
CLOCK, SEED, CYCLES = "10", "0", 128
BLOCKS = [("SimdLanes", "lanes"), ("Mac", "mac"), ("TreeAccumulate", "tree"),
          ("SerialAccumulate", "serial"), ("LinkBuffer", "link"), ("HaloLink", "halo"), ("FifoPacker", "pack"), ("FifoSlicer", "slice")]
STREAM_BLOCKS = ("FifoPacker", "FifoSlicer")
REGISTERED = ("Mac", "TreeAccumulate", "SerialAccumulate")
FOLDS = ("TreeAccumulate", "SerialAccumulate")
TYPE_KEYS = ("inTypes", "opType", "outType", "inType", "dtype", "laneType")
W0 = {"SimdLanes": 1, "Mac": 8, "TreeAccumulate": 8, "SerialAccumulate": 8,
      "HaloLink": 1}   # the lanes each pair is measured at
PAIRS = [(i, o) for i in (8, 16, 32, 64) for o in (8, 16, 32, 64) if o >= i]
SCALARS = ("k", "k1", "k2")     # SimdLanes' scalar slots, each baked (k, k1, k2) or from its CSR (kCsr, ...; X99)
E2E1_OPS = ("requant", "axpbypcz", "threshold")      # SimdLanes' ops keyed at their own types and slots (X116)
E2E3_OPS = ("iexp", "recip", "qmul", "rqadd")         # and E2E3's (X132)
SLOTS = ("k", "k1", "k2", "k3", "d", "lo", "hi")     # every slot an op column names, X99's, X116's and X132's
# The params blocks.json gained with a default after the first table (X132): a point writes them out, char.json keys an
# entry without them where they are at the default (snax-forge's lookup leaves them out there); char_export checks
# them against blocks.json at the points' commit
LATER_DEFAULTS = {"SimdLanes": {"narrowMul": False, "stages": 0, "dCsr": False, "loCsr": False, "hiCsr": False},
                  "Mac": {"narrowMul": False}, "SerialAccumulate": {"op": "add"}}
RECIP_STAGES = 8     # recip's depth exported (X132): the smallest that closes the paper's clock; its other depths check
STREAM_WINDOW = ("LinkBuffer", "HaloLink")           # the blocks measured in one stream window
WIRES = ("HaloLink",)       # no char.json entry: its taps are wires, priced by its flops alone (X116)


def fail(msg: str) -> None:
    sys.exit(f"char_table: {msg}")


def width(dtype: str) -> int:
    m = re.fullmatch(r"u?int(\d+)", dtype)
    if not m:
        fail(f"dtype {dtype}: not an integer type")
    return int(m.group(1))


def types(params: dict) -> list[str]:
    """Every type a block's params name (inputs, op, output, a buffer's or a stream block's lane)."""
    out = []
    for k in TYPE_KEYS:
        v = params.get(k)
        out += v if isinstance(v, list) else [v] if v else []
    return out


def is64(params: dict) -> bool:
    """A point of the int64 set: every type int64 (the set the flop constants and the lanes rules come from)."""
    return all(t == "int64" for t in types(params))


def pair(params: dict) -> tuple[int, int]:
    """(w_in, w_out): the widest input and the output (LinkBuffer: its dtype twice; a stream block: its laneType).
    The widths a rule compares (a slope's w_in, in against out); a mixed pair is told apart by pair_key."""
    if "dtype" in params or "laneType" in params:
        w = width(params.get("dtype") or params["laneType"])
        return w, w
    ins = params.get("inTypes") or [params["inType"]]
    return max(width(t) for t in ins), width(params["outType"])


def in_widths(params: dict) -> tuple[int, ...]:
    """The inputs' widths: (w,) when a and b share one, (w_a, w_b) for a mixed pair (X98, int8 x int32); a one-input
    block's (w_in,), a SimdLanes of one stream's (w_a,) (X99)."""
    ins = params.get("inTypes")
    if not ins:
        return pair(params)[:1]
    ws = tuple(width(t) for t in ins[:2])
    return ws[:1] if len(set(ws)) == 1 else ws


def mixed(params: dict) -> bool:
    """A SimdLanes or Mac whose a and b differ in width (X98)."""
    return len(in_widths(params)) > 1


def scalar(params: dict) -> bool:
    """A SimdLanes scalar form (X99): k, k1 or k2 baked or read from its CSR (one stream with k, or axpby)."""
    return any(params.get(n) is not None or params.get(f"{n}Csr") for n in SCALARS)


def e2e1(params: dict) -> bool:
    """A SimdLanes form of X116 or X132 (requant, axpbypcz, threshold; iexp, recip, qmul, rqadd), keyed at its own
    types and slots."""
    return params.get("op") in E2E1_OPS + E2E3_OPS


def other_depth(params: dict) -> bool:
    """recip at another depth than RECIP_STAGES: a check of the depth, with no entry to price it by a rule (X132)."""
    return params.get("op") == "recip" and params.get("stages", 0) != RECIP_STAGES


def at_default(datapath: str, params: dict) -> dict:
    """params without those at a LATER_DEFAULTS value (stages 0, narrowMul false, ...): the block as an entry keys it."""
    later = LATER_DEFAULTS.get(datapath, {})
    return {k: v for k, v in params.items() if not (k in later and v == later[k])}


def scalar_label(params: dict) -> str:
    """The scalars as the op column shows them: "k csr", "k = 0", "k1 csr, k2 csr", "k1 = 3" (and X116's k3, d, lo,
    hi: "d = 1024, lo = 0, hi = 127"); "" for none."""
    return ", ".join(f"{n} csr" if params.get(f"{n}Csr") else f"{n} = {params[n]}" for n in SLOTS
                     if params.get(f"{n}Csr") or params.get(n) is not None)


def op_label(params: dict) -> str:
    """The op column: the op, and a scalar form's scalars in brackets (mul (k csr), axpby (k1 = 3)); an X116 or X132
    form's op type too (axpbypcz at u16 (k2 = 2, d = 4)), and its stages (recip at i32 (k = 8388608, S = 4))."""
    op = str(params.get("op", "-"))
    if e2e1(params):
        st = f", S = {params['stages']}" if params.get("stages") else ""
        return f"{op} at {type_tag(params['opType'])} ({scalar_label(params)}{st})"
    return f"{op} ({scalar_label(params)})" if scalar(params) else op


def type_tag(t: str) -> str:
    """int8 -> i8, uint16 -> u16."""
    return ("u" if t.startswith("u") else "i") + str(width(t))


def window_of(datapath: str) -> str:
    """The window a block's comb per fire is read from: stream for the links, busy for every other block."""
    return "stream" if datapath in STREAM_WINDOW else "busy"


def pair_key(params: dict) -> tuple[tuple[int, ...], int]:
    """(the inputs' widths, w_out): a pair as the tables key it, a mixed pair by its two input widths (X98), so
    int8 x int32 sorts after int8's pairs and never with int32 x int32."""
    return in_widths(params), pair(params)[1]


def pair_label(params: dict) -> str:
    """The in column: i8, or i8xi32 for a mixed pair; an X116 or X132 form's own input types (u8, i32xi8)."""
    if e2e1(params):
        return "x".join(dict.fromkeys(type_tag(t) for t in params["inTypes"]))
    return "x".join(f"i{w}" for w in in_widths(params))


def out_label(params: dict) -> str:
    """The out column: i<w_out>; an X116 form's own output type (u8)."""
    return type_tag(params["outType"]) if e2e1(params) else f"i{pair(params)[1]}"


def bank_study(point: dict) -> bool:
    """A point of the Mac bank's study (X97): a Mac that names its rows, measured beside the table at a later
    snax-forge commit; neither char.json nor char_table.md reads it."""
    return point["datapath"] == "Mac" and "rows" in point["params"]


def table_points() -> list[dict]:
    """char/points.json without the bank study's points (bank_study)."""
    return [p for p in json.loads(POINTS.read_text()) if not bank_study(p)]


def check_only(datapath: str, params: dict) -> bool:
    """A narrow point measured to check a rule, not a char.json point: a narrow LinkBuffer (its comb scales with
    its dtype's width), or a narrow point of a block at other lanes than the pair's measured W0; recip at another
    depth than RECIP_STAGES (X132). A fold at max is exported at every lanes it has (W = 8 and 32: no int64 max to take
    a slope from, X132)."""
    if is64(params) or datapath in STREAM_BLOCKS:
        return False
    if datapath == "SimdLanes" and other_depth(params):
        return True
    if datapath in FOLDS and params.get("op") == "max":
        return False
    return datapath == "LinkBuffer" or params.get("lanes") != W0[datapath]


def read_csv(path: Path, at: str | None = None, gate: str = "1") -> list[dict]:
    """The CSV's rows whose clk_gate is `gate` (empty reads as 0): the clock-gated rows, unless an older commit's
    ungated rows are asked for."""
    keep = lambda r: ("1" if r.get("clk_gate", "") == "1" else "0") == gate  # noqa: E731
    if at is None:
        with path.open(newline="") as fh:
            return [r for r in csv.DictReader(fh) if keep(r)]
    rel = path.relative_to(ROOT).as_posix()
    text = subprocess.run(["git", "show", f"{at}:{rel}"], cwd=ROOT, capture_output=True, text=True, check=True).stdout
    return [r for r in csv.DictReader(io.StringIO(text)) if keep(r)]


def git(*args: str) -> str:
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, check=True).stdout.strip()


def table(head: list[str], rows: list[list]) -> str:
    out = ["| " + " | ".join(head) + " |", "|" + "|".join("---" for _ in head) + "|"]
    return "\n".join(out + ["| " + " | ".join(str(x) for x in r) + " |" for r in rows])


def f(x: float, nd: int = 4) -> str:
    return f"{x:.{nd}f}"


def pct(a: float, b: float) -> str:
    return f"{100 * (a - b) / b:+.1f} %"


def lsq(xs: list[float], ys: list[float]) -> tuple[float, float]:
    mx, my = sum(xs) / len(xs), sum(ys) / len(ys)
    m = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / sum((x - mx) ** 2 for x in xs)
    return m, my - m * mx


def load(tech: str, points: list[dict], gate: str = "1") -> dict:
    """{point: {datapath, params, synth row, windows: {name: power row}}} for `tech`, checked; the rows whose
    clk_gate is `gate`."""
    synth = {r["point"]: r for r in read_csv(CHAR / tech / "char_synth.csv", gate=gate)}
    power: dict = {}
    for r in read_csv(CHAR / tech / "char_power.csv", gate=gate):
        power.setdefault(r["point"], {})[r["window"]] = r
    out = {}
    for p in points:
        name = p["point"]
        if name not in synth or name not in power:
            fail(f"{tech}: {name} has no synthesis or power row")
        want = ["stream"] if p["datapath"] in STREAM_WINDOW else ["busy", "idle"]
        if sorted(power[name]) != sorted(want):
            fail(f"{tech}: {name} has windows {sorted(power[name])}, R2 has {want}")
        rows = [synth[name], *power[name].values()]
        bad = [r for r in rows if not r["status"].startswith("ok")]
        if bad:
            fail(f"{tech}: {name}: status {bad[0]['status']}")
        out[name] = {"datapath": p["datapath"], "params": p["params"], "synth": synth[name], "windows": power[name],
                     "group": p.get("group")}
    for g in {group(v) for v in out.values()}:
        commits = {r["snax_forge_commit"] for v in out.values() if group(v) == g
                   for r in [v["synth"], *v["windows"].values()]}
        if len(commits) != 1:
            fail(f"{tech}: {g}: snax-forge commits {commits}, one per block expected")
    return out


MIXED = "the mixed pairs"   # X98's points, measured at their own snax-forge commit beside their blocks'
SCALAR = "the scalar forms"     # X99's SimdLanes points, the same
E2E1 = "the E2E1 forms"         # X116's SimdLanes forms and the halo link, the same
E2E3 = "the E2E3 forms"         # X132's points (char/points.json's group e2e3), the same
E2E3B = "the E2E3 mixed and identity forms"     # X133's points (group e2e3b), the same


def group(v: dict) -> str:
    """The points one snax-forge commit covers: a block, the mixed pairs (X98) of every block, SimdLanes' scalar
    forms (X99), SimdLanes' E2E1 forms with the halo link (X116), or the points char/points.json puts in group e2e3
    (X132: SimdLanes' encoder forms, the folds at max, a fold and a Mac at the encoder's types)."""
    if v.get("group") == "e2e3":
        return E2E3
    if v.get("group") == "e2e3b":
        return E2E3B
    if e2e1(v["params"]) or v["datapath"] == "HaloLink":
        return E2E1
    return MIXED if mixed(v["params"]) else SCALAR if scalar(v["params"]) else v["datapath"]


def source_key(v: dict) -> str:
    """char.json's source.snax_forge_<key> for a point at another commit than the first row's: mixed, scalar, e2e1
    or the block."""
    return {MIXED: "mixed", SCALAR: "scalar", E2E1: "e2e1", E2E3: "e2e3", E2E3B: "e2e3b"}.get(group(v),
                                                                                       v["datapath"])


def block_commits(d: dict) -> dict:
    """{snax-forge commit: [datapaths, or MIXED]} in the points' order."""
    out: dict = {}
    for v in d.values():
        c = out.setdefault(v["synth"]["snax_forge_commit"], [])
        if group(v) not in c:
            c.append(group(v))
    return out


def e(d: dict, p: str, w: str, col: str = "e_dyn_pj") -> float:
    return float(d[p]["windows"][w][col])


def ehold(d: dict) -> dict:
    bits = {p: 1000 * e(d, p, "idle", "e_bit_pj") for p, v in d.items()
            if v["datapath"] in REGISTERED and is64(v["params"])}
    vals = list(bits.values())
    mean = sum(vals) / len(vals)
    sd = (sum((x - mean) ** 2 for x in vals) / (len(vals) - 1)) ** 0.5
    return {"mean": mean, "min": min(vals), "max": max(vals), "sd": sd, "n": len(vals)}


# ---------------------------------------------------------------- the block sections
def params_cell(v: dict) -> list[str]:
    p = v["params"]
    lanes = p.get("lanes", p.get("inLanes", p.get("outLanes", "-")))
    return [str(lanes), str(p.get("depth", "-")), op_label(p), pair_label(p), out_label(p)]


def form_rank(params: dict) -> int:
    """A SimdLanes row's place: the plain ops, then X99's scalar forms, then X116's forms."""
    return 2 if e2e1(params) else 1 if scalar(params) else 0


def block_rows(D: dict, prefix: str) -> tuple[list[str], list[list]]:
    windows = ["stream"] if prefix in ("link", "halo") else ["busy", "idle"]
    head = ["point", "lanes", "depth", "op", "in", "out"]
    for t in TECHS:
        tag = t.removeprefix("nangate")
        head += [f"{tag} area", f"{tag} comb", f"{tag} seq", f"{tag} flops"]
        head += [f"{tag} {w} {g}" for w in windows for g in ("e_comb", "e_flop", "e_dyn")]
    pts = [p for p in D[TECHS[0]] if p.startswith(prefix + "/")]
    pts.sort(key=lambda p: (form_rank(D[TECHS[0]][p]["params"]), not is64(D[TECHS[0]][p]["params"]),
                            D[TECHS[0]][p]["params"].get("op", ""),
                            pair_key(D[TECHS[0]][p]["params"]),
                            int(D[TECHS[0]][p]["params"].get("lanes", D[TECHS[0]][p]["params"].get("outLanes", 0))),
                            int(D[TECHS[0]][p]["params"].get("depth", 0))))
    rows = []
    for p in pts:
        row = [f"`{p}`", *params_cell(D[TECHS[0]][p])]
        for t in TECHS:
            s = D[t][p]["synth"]
            row += [f(float(s["area_um2"]), 1), f(float(s["comb_area_um2"]), 1), f(float(s["seq_area_um2"]), 1),
                    s["seq_cells"]]
            row += [f(e(D[t], p, w, c)) for w in windows for c in ("e_comb_pj", "e_flop_pj", "e_dyn_pj")]
        rows.append(row)
    return head, rows


def area(d: dict, p: str) -> float:
    return float(d[p]["synth"]["area_um2"])


def copies(D: dict, pat: str, what: str, ws=(8, 32)) -> str:
    """'area 1.000 / 1.000, busy ...' ratios of X(W) / (W X(1)) per technology."""
    parts = []
    for t in TECHS:
        d = D[t]
        def val(w):
            p = pat.format(w)
            return area(d, p) if what == "area" else e(d, p, what)
        parts.append(f"{t} " + ", ".join(f"{val(w) / (w * val(1)):.3f} at W = {w}" for w in ws))
    return f"{what}: " + "; ".join(parts)


def scaling(D: dict, prefix: str) -> list[str]:
    if prefix == "lanes":
        return [f"- **{op}**, lane copies, X(W) / (W X(1)): " + "; ".join(copies(D, f"lanes/{op}_w{{}}", what) for what in ("area", "busy"))
                + ". Idle is 0 at every W (no flop)." for op in ("add", "mul")]
    if prefix == "mac":
        return ["- Lane copies, X(W) / (W X(1)): " + "; ".join(copies(D, "mac/acc_w{}", what) for what in ("area", "busy", "idle")) + "."]
    if prefix in ("tree", "serial"):
        ws = (1, 2, 4, 8, 16, 32) if prefix == "tree" else (2, 4, 8, 16, 32)
        pat = "tree/add_w{}" if prefix == "tree" else "serial/sum_w{}"
        lines = []
        for t in TECHS:
            d = D[t]
            vals = ", ".join(f"{e(d, pat.format(w), 'busy', 'e_comb_pj'):.3f}" for w in ws)
            flop = [e(d, pat.format(w), "busy", "e_flop_pj") for w in ws]
            idle = [e(d, pat.format(w), "idle") for w in ws]
            lines.append(f"- {t}: busy e_comb at W = {', '.join(map(str, ws))}: {vals} pJ; busy e_flop {min(flop):.3f} to "
                         f"{max(flop):.3f} pJ and idle {min(idle):.4f} to {max(idle):.4f} pJ at every W (64 flops).")
        return lines
    if prefix == "pack":
        lines = []
        for t in TECHS:
            d = D[t]
            per = ", ".join(f"d_out {r} ({t_}) {e(d, f'pack/d{r}_{t_}', 'busy'):.4f}"
                            for r, t_ in ((2, "i32"), (4, "i16"), (8, "i8")))
            lines.append(f"- {t}: busy e_dyn a push: {per} pJ; idle is its clock gates' (and at d_out 2 its "
                         "ungated 1-bit counter's).")
            twins = [(f"pack/d{r}_i8", f"pack/d{r}_{t_}", n) for r, t_, n in ((4, "i16", 2), (2, "i32", 4))
                     if f"pack/d{r}_i8" in d]
            if twins:                       # int8 at 2 and 4 lanes in: the RTL of int16 and int32 at one
                same = all(area(d, a) == area(d, b) and e(d, a, "idle") == e(d, b, "idle") for a, b, _ in twins)
                per = ", ".join(f"`{a}` (int8 x{n}) {e(d, a, 'busy'):.4f} against `{b}` {e(d, b, 'busy'):.4f}"
                                for a, b, n in twins)
                lines.append(f"- {t}: int8 at 2 and 4 lanes in holds the bits of int16 and int32 at one, "
                             f"{'the same area and idle energy' if same else 'area or idle energy NOT the same'}; "
                             f"busy e_dyn a push {per} pJ, the stimulus differing (rand64 draws one stream a lane "
                             "port).")
        return lines
    if prefix == "slice":
        import char_export as ce
        lines = []
        for t in TECHS:
            d = D[t]
            by_r: dict = {}
            for p, v in d.items():
                if v["datapath"] == "FifoSlicer":
                    by_r.setdefault(ce.slicer_r(v["params"]), []).append(p)
            same = all(len({(d[p]["synth"]["area_um2"], e(d, p, "busy"), e(d, p, "idle")) for p in ps}) == 1
                       for ps in by_r.values())
            per = ", ".join(f"d_in {r} {e(d, ps[0], 'busy'):.4f}" for r, ps in sorted(by_r.items()))
            idle = ", ".join(f"{e(d, ps[0], 'idle'):.4f}" for _, ps in sorted(by_r.items()))
            lines.append(f"- {t}: busy e_dyn a pop: {per} pJ; idle {idle} pJ a cycle, its clock gates' and its "
                         "ungated full flag's (and at d_in 2 its 1-bit counter's).")
            lines.append(f"- {t}: the points at one d_in are {'the same netlist and energy' if same else 'NOT equal'} "
                         "whatever the type and lanes: a pop is 64 / d_in bits of the held word, cut in lanes only "
                         "by the wiring.")
            j = json.loads(ce.path(t).read_text())
            ratio = []
            for r, ps in sorted(by_r.items()):
                v = d[ps[0]]
                m = ce.e_fire(j, "FifoSlicer", v["params"]) + ce.e_hold_pj(j, ce.n_bits("FifoSlicer", v["params"]))
                per_bit = 1000 * e(d, ps[0], "busy", "e_flop_pj") / ce.load_bits("FifoSlicer", v["params"])
                ratio.append(f"d_in {r} {m:.4f} pJ, {m / e(d, ps[0], 'busy'):.3f} (busy e_flop {per_bit:.1f} fJ a "
                             "loading bit)")
            lines.append(f"- {t}: the model a pop (char.json's e_fire plus n_bits e_hold) against busy e_dyn: "
                         f"{'; '.join(ratio)}, against e_load {j['flop']['e_load_fj']:.1f} fJ (the accumulators', "
                         "X37): the model prices the slicer high, most where the word loads most often (d_in 2).")
        return lines
    if prefix == "halo":
        import char_export as ce
        lines = []
        for t in TECHS:
            d = D[t]
            pts = sorted((p for p, v in d.items() if v["datapath"] == "HaloLink"), key=lambda p: d[p]["params"]["lanes"])
            per = "; ".join(f"W = {d[p]['params']['lanes']}: {float(d[p]['synth']['comb_area_um2']) / ce.n_bits('HaloLink', d[p]['params']):.3f} µm² "
                            f"and {1000 * e(d, p, 'stream', 'e_bit_pj'):.1f} fJ" for p in pts)
            comb_e = max(e(d, p, "stream", "e_comb_pj") for p in pts)
            lines.append(f"- {t}: comb area per flop and e_bit in stream: {per}. The comb is one reset inverter a flop "
                         f"(DFFR_X1's active-low RN), the largest stream e_comb {comb_e:.4f} pJ: the taps are wires, the "
                         "load the clock gate. char.json has no entry: snax-forge prices the link by its flops alone "
                         "(found `wires`, X116), leaving out the inverters.")
        return lines
    lines = []
    for t in TECHS:
        d = D[t]
        ds = [2, 4, 8, 16]
        md, cd = lsq(ds, [e(d, f"link/d{x}_w1", "stream") for x in ds])
        mf, cf = lsq(ds, [e(d, f"link/d{x}_w1", "stream", "e_flop_pj") for x in ds])
        one = e(d, "link/d1_w1", "stream")
        w = "; ".join(f"d1 at W = {x}: {e(d, f'link/d1_w{x}', 'stream') / (x * one):.3f} of W x d1_w1" for x in (8, 32))
        lines.append(f"- {t}: stream at W = 1 over D = 2, 4, 8, 16 (least squares): e_dyn = {md:.4f} D + {cd:.4f} pJ, "
                     f"e_flop = {mf:.4f} D + {cf:.4f} pJ; D = 1 apart (no read mux): e_dyn {one:.4f} pJ, e_flop "
                     f"{e(d, 'link/d1_w1', 'stream', 'e_flop_pj'):.4f} pJ; {w}.")
    return lines


# ---------------------------------------------------------------- the known limits
def limit_first(D: dict) -> list[str]:
    rows = []
    for t in TECHS:
        mods = read_csv(RES / "forge" / t / "synth_dc_modules.csv")
        for w in (1, 2, 4, 8, 16, 32):
            top = D[t][f"tree/add_w{w}"]["synth"]["top"]
            inside = [m for m in mods if m["point"] == f"done/dot/forge4_w{w}" and re.fullmatch(rf"{top}(_\d+)?", m["design"])]
            if len(inside) != 1:
                fail(f"{t}: TreeAccumulate W = {w} inside dot 4: {len(inside)} cells")
            a, i = area(D[t], f"tree/add_w{w}"), float(inside[0]["area_um2"])
            rows.append([t, w, f(a, 1), f(i, 1), f(a - i, 1), pct(a, i)])
    return [table(["tech", "W", "alone µm²", "inside dot 4 µm²", "alone - inside µm²", "diff"], rows)]


def limit_isolated() -> list[str]:
    rows = []
    r1 = {}
    for r in read_csv(CHAR / "nangate45" / "char_power.csv", R1_COMMIT, gate="0"):
        r1.setdefault(r["point"], {})[r["window"]] = float(r["e_dyn_pj"])
    for p, w in sorted(r1.items()):
        if "duty50" in w and "idle" in w:
            half = (w["busy"] + w["idle"]) / 2
            rows.append([f"`{p}`", f(w["busy"]), f(w["idle"]), f(w["duty50"]), f(half), pct(w["duty50"], half)])
    return [table(["point (nangate45, R1)", "busy", "idle", "duty50", "(busy + idle) / 2", "duty50 against it"], rows)]


def limit_mac(D: dict) -> list[str]:
    rows = []
    for t in TECHS:
        pwr = {r["point"]: r for r in read_csv(RES / "forge" / t / "power_pt.csv") if r["size"] == "n2048"}
        mods = read_csv(RES / "forge" / t / "power_pt_modules.csv")
        for k in (4, 5, 6):
            for w in LIMIT_MAC_WS:
                p = f"done/dot/forge{k}_w{w}"
                top = D[t][f"mac/acc_w{w}"]["synth"]["top"]
                inside = [float(m["e_dyn_pj"]) for m in mods if m["point"] == p and re.fullmatch(rf"{top}(_\d+)?", m["design"])]
                if len(inside) != 1:
                    fail(f"{t}: {p}: {len(inside)} Mac cells")
                cyc, fires = int(pwr[p]["cycles"]), N // w
                busy, idle = e(D[t], f"mac/acc_w{w}", "busy"), e(D[t], f"mac/acc_w{w}", "idle")
                model = (fires * busy + (cyc - fires) * idle) / cyc
                rows.append([t, f"dot {k}", w, cyc, fires, f(busy, 3), f(model, 3), f(inside[0], 3),
                             f"{busy / inside[0]:.3f}", f"{model / inside[0]:.3f}"])
    return [table(["tech", "design", "W", "cycles", "fires", "busy alone pJ", "model pJ", "inside pJ",
                   "busy / inside", "model / inside"], rows)]



# ---------------------------------------------------------------- the type axis (X89)
def point_name(prefix: str, case: str, w: int, i: int, o: int) -> str:
    return f"{prefix}/{case}_w{w}" if (i, o) == (64, 64) else f"{prefix}/{case}_w{w}_i{i}_i{o}"


def rule_of(datapath: str) -> str:
    return "width" if datapath == "LinkBuffer" else "slope" if datapath in FOLDS else "copy"


def types_section(D: dict, J: dict) -> list[str]:
    """The pairs per block, the bits each computes (SimdLanes), each rule against the points that check it, and the
    narrow registers' load energy."""
    import char_export as ce
    out = []
    for t in TECHS:
        d, j = D[t], J[t]
        comb = lambda p, w="busy": (float(d[p]["synth"]["comb_area_um2"]), e(d, p, w, "e_comb_pj"))  # noqa: E731
        rows = []
        for i, o in PAIRS:
            wp = min(2 * i, o)
            (aa, ea), (am, em) = comb(point_name("lanes", "add", 1, i, o)), comb(point_name("lanes", "mul", 1, i, o))
            rows.append([f"i{i}", f"i{o}", wp, f(aa, 1), f(aa / i, 2), f(ea, 4), f(am, 1), f(am / (i * wp), 3), f(em, 4)])
        trend = table(["in", "out", "w_p", "add comb µm²", "add µm² / w_in", "add e_comb pJ", "mul comb µm²",
                       "mul µm² / (w_in w_p)", "mul e_comb pJ"], rows)
        rows = []
        for i, o in PAIRS:
            r = [f"i{i}", f"i{o}"]
            for prefix, case in (("mac", "acc"), ("tree", "add"), ("serial", "sum")):
                a, en = comb(point_name(prefix, case, 8, i, o))
                r += [f(a, 1), f(en, 4)]
            rows.append(r)
        folds = table(["in", "out", "Mac comb µm²", "Mac e_comb pJ", "TreeAccumulate comb µm²", "TreeAccumulate e_comb pJ",
                       "SerialAccumulate comb µm²", "SerialAccumulate e_comb pJ"], rows)
        slopes = []
        for dp, prefix, case in (("TreeAccumulate", "tree", "add"), ("SerialAccumulate", "serial", "sum")):
            lo, hi = ce.SLOPE_WS
            (a8, e8), (a32, e32) = comb(f"{prefix}/{case}_w{lo}"), comb(f"{prefix}/{case}_w{hi}")
            slopes.append(f"{dp} {(a32 - a8) / (hi - lo):.2f} µm² and {(e32 - e8) / (hi - lo):.4f} pJ a lane")
        rows = []
        for p in sorted(x for x, v in d.items() if check_only(v["datapath"], v["params"])
                        and v["datapath"] not in WIRES and not other_depth(v["params"])):
            v = d[p]
            a, en = comb(p, window_of(v["datapath"]))
            ma, me = (ce.comb_at(j, v["datapath"], v["params"], c) for c in ("comb_um2", "e_comb_pj"))
            rows.append([f"`{p}`", rule_of(v["datapath"]), f(a, 1), f(ma, 1), f"{a / ma:.3f}", f(en, 4), f(me, 4),
                         f"{en / me:.3f}"])
        checks = table(["point", "rule", "comb µm²", "rule µm²", "ratio", "e_comb pJ", "rule pJ", "ratio"], rows)
        bits = {p: 1000 * e(d, p, "busy", "e_bit_pj") for p, v in d.items()
                if v["datapath"] in REGISTERED and not is64(v["params"]) and not check_only(v["datapath"], v["params"])
                and v["params"].get("op") != "max"}     # a running max's register barely changes (X132's section)
        same = [x for p, x in bits.items() if pair(d[p]["params"])[0] == pair(d[p]["params"])[1]]
        wider = [x for p, x in bits.items() if pair(d[p]["params"])[0] < pair(d[p]["params"])[1]]
        out += [f"**{t}: what SimdLanes computes at each pair** (W = 1). DC removes the logic on an input's copied sign "
                "bits, so an add costs about its input width and a multiply about w_in x w_p, w_p = min(2 w_in, w_out) "
                "the product bits it keeps; a wider output only copies the sign. 8 → 16 is the one outlier: its 16-bit "
                "multiplier is built larger than 8 → 32's 32-bit one, for the same product. This is a finding, not the "
                "model: the model reads each pair's own point.", "", trend, "",
                f"**{t}: the Mac and the folds at each pair** (W = 8):", "", folds, "",
                f"**{t}: the rules against the points that check them.** copy: W / W0 x the pair's point; slope: the "
                "pair's point at W0 = 8 plus (W - 8) x the int64 cost per lane between W = 8 and 32 x w_in / 64 "
                f"({'; '.join(slopes)}): a lane is a leaf or a mux input at the input's width, while the accumulator's "
                "adder and register stay at the output's; width: the int64 LinkBuffer x w / 64.", "", checks, "",
                f"**{t}: narrow registers load fewer toggling bits.** The busy e_bit of the narrow Mac and folds is "
                f"{min(same):.1f} to {max(same):.1f} fJ where in = out and {min(wider):.1f} to {max(wider):.1f} fJ where "
                f"in < out (the upper bits copy the sign), against e_load {j['flop']['e_load_fj']:.1f} fJ: the model "
                "prices those registers high by up to "
                f"{j['flop']['e_load_fj'] / min(wider):.1f}x, a pessimistic price as the rand64 data's.", ""]
    return out

# ---------------------------------------------------------------- mixed input pairs (X98)
def mixed_rows(d: dict) -> list[tuple[str, str, str]]:
    """(mixed point, the block at a's type on both inputs, at b's) for every mixed point, the others' params the
    mixed one's with inTypes [a, a] and [b, b]."""
    out = []
    for p, v in d.items():
        if not mixed(v["params"]) or e2e1(v["params"]) or group(v) == E2E3B:
            continue    # an X132 form's mixed inputs (rqadd's) are its own; X133's mul has its own neighbours (e2e3b_section)
        a, b = v["params"]["inTypes"][:2]
        mine = at_default(v["datapath"], v["params"])
        twin = lambda t: next((q for q, u in d.items() if u["datapath"] == v["datapath"]  # noqa: E731
                               and at_default(u["datapath"], u["params"]) == {**mine, "inTypes": [t, t]}), None)
        lo, hi = twin(a), twin(b)
        if lo is None or hi is None:
            fail(f"{p}: no point at {a} x {a} or {b} x {b} beside it")
        out.append((p, lo, hi))
    return out


def mixed_section(D: dict) -> list[str]:
    head = ["point", "in", "out", "area", "comb", "seq", "seq cells", "e/fire", "e_flop", "e_comb", "idle/cycle",
            "area between", "e/fire between"]
    out = []
    for t in TECHS:
        d = D[t]
        rows = []
        for trio in mixed_rows(d):
            val = lambda p: (float(d[p]["synth"]["area_um2"]), e(d, p, "busy"))  # noqa: E731
            (alo, elo), (ahi, ehi) = val(trio[1]), val(trio[2])
            for p in trio:
                s, pr = d[p]["synth"], d[p]["params"]
                a, en = val(p)
                rows.append([f"`{p}`", pair_label(pr), f"i{pair(pr)[1]}", f(a, 1), f(float(s["comb_area_um2"]), 1),
                             f(float(s["seq_area_um2"]), 1), s["seq_cells"], f(en), f(e(d, p, "busy", "e_flop_pj")),
                             f(e(d, p, "busy", "e_comb_pj")), f(e(d, p, "idle")),
                             f"{(a - alo) / (ahi - alo):.3f}", f"{(en - elo) / (ehi - elo):.3f}"])
        out += [f"**{t}: a mixed pair beside its block at each input's type on both** (e/fire the busy e_dyn, "
                "pJ; between: 0 at a x a, 1 at b x b):", "", table(head, rows), ""]
    return out


# ---------------------------------------------------------------- SimdLanes' scalar forms (X99)
def plain(d: dict, p: str, op: str | None = None, ins: list[str] | None = None) -> str | None:
    """The plain SimdLanes beside scalar point p: two streams, no scalar, its pair and W (a one-stream point's a on
    both inputs, or `ins`); op add for axpby and max, mul for a scale, or `op`."""
    v = d[p]["params"]
    a = v["inTypes"][0]
    want = {**v, "inTypes": ins or (v["inTypes"] if len(v["inTypes"]) == 2 else [a, a]), "streams": 2,
            "op": op or ("mul" if v["op"] == "mul" else "add"), **{n: None for n in SCALARS},
            **{f"{n}Csr": False for n in SCALARS}}
    return next((q for q, u in d.items() if u["datapath"] == "SimdLanes" and u["params"] == want), None)


def scalar_section(D: dict) -> list[str]:
    head = ["point", "op", "in", "out", "area", "comb", "seq", "seq cells", "e/fire", "e_comb", "idle/cycle",
            "area - plain", "e/fire - plain", "comb - plain, in muls", "e_comb - plain, in muls"]
    out = []
    for t in TECHS:
        d = D[t]
        rows = []
        for p in [q for q, v in d.items() if v["datapath"] == "SimdLanes" and scalar(v["params"])
                  and not e2e1(v["params"])]:
            v = d[p]["params"]
            base, mul = plain(d, p), plain(d, p, "mul")
            if base is None or mul is None:
                fail(f"{t}: {p}: no plain SimdLanes at its pair and W beside it")
            near = []      # a scale at a narrower a than its k: the mixed mul a x opType too (X98), the multiplier it is
            if v["op"] == "mul" and len(v["inTypes"]) == 1 and width(v["inTypes"][0]) < width(v["opType"]):
                near = [q for q in [plain(d, p, "mul", [v["inTypes"][0], v["opType"]])] if q]
            val = lambda q: (float(d[q]["synth"]["area_um2"]), e(d, q, "busy"),  # noqa: E731
                             float(d[q]["synth"]["comb_area_um2"]), e(d, q, "busy", "e_comb_pj"))
            ab, eb, _, _ = val(base)
            for q in [p, base, *near]:
                s, pr = d[q]["synth"], d[q]["params"]
                a, en, cm, ec = val(q)
                delta = ["-"] * 4
                if q == p:          # the scalar form less the plain one (the mixed mul is shown, not differenced)
                    delta = [f(a - ab, 1), f(en - eb)]
                    if v["op"] == "axpby":
                        cb, ecb, cmul, emul = val(base)[2], val(base)[3], val(mul)[2], val(mul)[3]
                        delta += [f"{(cm - cb) / cmul:.3f}", f"{(ec - ecb) / emul:.3f}"]
                    else:
                        delta += ["-", "-"]
                rows.append([f"`{q}`", op_label(pr), pair_label(pr), f"i{pair(pr)[1]}", f(a, 1), f(cm, 1),
                             f(float(s["seq_area_um2"]), 1), s["seq_cells"], f(en), f(ec), f(e(d, q, "idle")), *delta])
        out += [f"**{t}: each scalar form, then the plain SimdLanes at its pair and W** (e/fire the busy e_dyn, pJ; "
                "- plain: the scalar form less the plain one; in muls: axpby's comb and e_comb over the plain add's, "
                "in units of the plain mul's at the pair; the mixed mul is shown beside a scale, not differenced):", "", table(head, rows), ""]
    return out


# ---------------------------------------------------------------- SimdLanes' E2E1 forms (X116)
def at_lanes(d: dict, p: str, w: int) -> str | None:
    """The point of p's datapath and params at lanes w, None without one."""
    v = d[p]
    want = {**v["params"], "lanes": w}
    return next((q for q, u in d.items() if u["datapath"] == v["datapath"] and u["params"] == want), None)


def e2e1_section(D: dict) -> list[str]:
    """Each X116 form at W = 1 beside the plain SimdLanes add and mul at its widest input width (both inputs and the
    output there), then its W = 8 point against 8 x its W = 1 point (the copy rule)."""
    head = ["point", "op", "in", "out", "comb µm²", "e/fire pJ", "leak µW", "idle/cycle", "add comb", "add e",
            "comb in adds", "comb in muls", "e in adds", "e in muls"]
    out = []
    for t in TECHS:
        d = D[t]
        val = lambda q: (float(d[q]["synth"]["comb_area_um2"]), e(d, q, "busy"),  # noqa: E731
                         float(d[q]["synth"]["leak_comb_uw"]))
        rows, copies_ = [], []
        for p in [q for q, v in d.items() if group(v) == E2E1 and e2e1(v["params"]) and v["params"]["lanes"] == 1]:
            v = d[p]["params"]
            w = pair(v)[0]
            add, mul = point_name("lanes", "add", 1, w, w), point_name("lanes", "mul", 1, w, w)
            if add not in d or mul not in d:
                fail(f"{t}: {p}: no plain SimdLanes add and mul at i{w} beside it")
            (c, en, lk), (ca, ea, _), (cm, em, _) = val(p), val(add), val(mul)
            rows.append([f"`{p}`", op_label(v), pair_label(v), out_label(v), f(c, 1), f(en), f(lk, 4),
                         f(e(d, p, "idle")), f(ca, 1), f(ea), f"{c / ca:.2f}", f"{c / cm:.2f}", f"{en / ea:.2f}",
                         f"{en / em:.2f}"])
            q = at_lanes(d, p, 8)
            if q is None:
                fail(f"{t}: {p}: no W = 8 point to check the copy rule")
            (c8, e8, l8) = val(q)
            copies_.append([f"`{q}`", f(c8, 1), f(8 * c, 1), f"{c8 / (8 * c):.3f}", f(e8), f(8 * en),
                            f"{e8 / (8 * en):.3f}", f(l8, 4), f(8 * lk, 4), f"{l8 / (8 * lk):.3f}"])
        out += [f"**{t}: each E2E1 form at W = 1, then the plain SimdLanes add and mul at its widest input width** "
                "(e/fire the busy e_dyn, which is e_comb: no flop; leak the comb leakage; in adds and in muls: the "
                "form over the plain add's and mul's comb and e/fire, at i<w_in> on both inputs and the output):", "",
                table(head, rows), "",
                f"**{t}: each W = 8 point against 8 x its W = 1 point** (the copy rule, `copy` over lanes):", "",
                table(["point", "comb µm²", "8 x W1", "ratio", "e/fire pJ", "8 x W1", "ratio", "leak µW", "8 x W1",
                       "ratio"], copies_), ""]
    return out


# ---------------------------------------------------------------- E2E3's forms (X132)
def e2e3_section(D: dict) -> list[str]:
    """X132's SimdLanes forms at W = 1 beside the plain add and mul at i32, their W = 8 points against 8 x W = 1 (the
    copy rule), recip at each depth, and the folds at max beside add at their types."""
    out = []
    for t in TECHS:
        d = D[t]
        syn = lambda q, c: float(d[q]["synth"][c])  # noqa: E731
        mine = [q for q, v in d.items() if group(v) == E2E3]
        forms = sorted((q for q in mine if d[q]["datapath"] == "SimdLanes" and d[q]["params"]["lanes"] == 1),
                       key=lambda q: (d[q]["params"]["op"], d[q]["params"].get("stages", 0)))
        add, mul = point_name("lanes", "add", 1, 32, 32), point_name("lanes", "mul", 1, 32, 32)
        rows, copies_ = [], []
        for p in forms:
            v = d[p]["params"]
            c, ec, en, lk = syn(p, "comb_area_um2"), e(d, p, "busy", "e_comb_pj"), e(d, p, "busy"), syn(p, "leak_comb_uw")
            rows.append([f"`{p}`", op_label(v), pair_label(v), out_label(v), f(c, 1), d[p]["synth"]["seq_cells"],
                         f(ec), f(en), f(lk, 4), f(e(d, p, "idle")), f"{c / syn(add, 'comb_area_um2'):.2f}",
                         f"{c / syn(mul, 'comb_area_um2'):.2f}", f"{ec / e(d, add, 'busy', 'e_comb_pj'):.2f}",
                         f"{ec / e(d, mul, 'busy', 'e_comb_pj'):.2f}"])
            q = at_lanes(d, p, 8)
            if q is None:
                continue
            c8, ec8, en8, l8 = syn(q, "comb_area_um2"), e(d, q, "busy", "e_comb_pj"), e(d, q, "busy"), syn(q, "leak_comb_uw")
            copies_.append([f"`{q}`", f(c8, 1), f"{c8 / (8 * c):.3f}", f(ec8), f"{ec8 / (8 * ec):.3f}", f(en8),
                            f"{en8 / (8 * en):.3f}", f(l8, 4), f"{l8 / (8 * lk):.3f}"])
        recips = [q for q in forms if d[q]["params"]["op"] == "recip"]
        depth = [[d[q]["params"]["stages"], f"`{q}`", f(syn(q, "area_um2"), 1), f(syn(q, "comb_area_um2"), 1),
                  f(syn(q, "seq_area_um2"), 1), d[q]["synth"]["seq_cells"], d[q]["synth"]["slack_ns"],
                  f(e(d, q, "busy", "e_comb_pj")), f(e(d, q, "busy", "e_flop_pj")), f(e(d, q, "busy")),
                  f(e(d, q, "idle")), "exported" if d[q]["params"]["stages"] == RECIP_STAGES else "check"]
                 for q in recips]
        folds = []
        for q in sorted((q for q in mine if d[q]["datapath"] in FOLDS and d[q]["params"]["op"] == "max"),
                        key=lambda q: (d[q]["datapath"], d[q]["params"]["lanes"])):
            v = d[q]
            twin = f"{'tree/add' if v['datapath'] == 'TreeAccumulate' else 'serial/sum'}_w8_i8_i8"
            folds.append([f"`{q}`", v["params"]["lanes"], f(syn(q, "comb_area_um2"), 1), v["synth"]["seq_cells"],
                          f(e(d, q, "busy", "e_comb_pj")), f(e(d, q, "busy")), f(e(d, q, "idle")),
                          f(syn(q, "leak_comb_uw"), 4), f"`{twin}`", f(syn(twin, "comb_area_um2"), 1),
                          f(e(d, twin, "busy", "e_comb_pj"))])
        out += [f"**{t}: each E2E3 form at W = 1, then over the plain SimdLanes add and mul at i32** (e_comb the busy "
                "window's comb energy a fire; e/fire its e_dyn, with recip's stage registers; leak the comb leakage; "
                "in adds and in muls: comb and e_comb over the plain i32 add's and mul's):", "",
                table(["point", "op", "in", "out", "comb µm²", "seq cells", "e_comb pJ", "e/fire pJ", "leak µW",
                       "idle/cycle", "comb in adds", "comb in muls", "e_comb in adds", "e_comb in muls"], rows), "",
                f"**{t}: each W = 8 point against 8 x its W = 1 point** (the copy rule, `copy` over lanes; ratio = "
                "W = 8 / (8 x W = 1)):", "",
                table(["point", "comb µm²", "ratio", "e_comb pJ", "ratio", "e/fire pJ", "ratio", "leak µW", "ratio"],
                      copies_), "",
                f"**{t}: recip at each depth S, at 10 ns** (seq cells count its clock gates; slack at the 10 ns clock; "
                f"the depth exported is S = {RECIP_STAGES}, the others check, X132):", "",
                table(["S", "point", "area µm²", "comb µm²", "seq µm²", "seq cells", "slack ns", "e_comb pJ",
                       "e_flop pJ", "e_dyn pJ", "idle/cycle"
                       , "char.json"], depth), "",
                f"**{t}: the folds at max beside add at the same types** (W = 8; e_comb and e_dyn busy, pJ a fire; "
                "char.json's slope from the max fold's own W = 8 and 32 points):", "",
                table(["point", "W", "comb µm²", "seq cells", "e_comb pJ", "e_dyn pJ", "idle/cycle", "leak µW",
                       "add at W = 8", "add comb µm²", "add e_comb pJ"], folds), ""]
    return out


# ---------------------------------------------------------------- E2E3's mixed and identity forms (X133)
def e2e3b_section(D: dict) -> list[str]:
    """X133's SimdLanes forms at W = 1, their W = 8 points against 8 x W = 1 (the copy rule), the int16 x int8 mul
    beside the plain mul at int8 x int8 and int16 x int16 into int32 (where it lies between them), the requant with
    all three slots from CSRs beside X132's with d and lo from CSRs into int8."""
    out = []
    for t in TECHS:
        d = D[t]
        syn = lambda q, c: float(d[q]["synth"][c])  # noqa: E731
        mine = sorted(q for q, v in d.items() if group(v) == E2E3B and v["params"]["lanes"] == 1)
        rows, copies_, beside = [], [], []
        twins = {"mul": ("lanes/mul_w1_i8_i32", "lanes/mul_w1_i16_i32"),
                 "requant": ("lanes/requant_w1_i32_i8_dcsr_locsr",)}
        for p in mine:
            v = d[p]["params"]
            c, ec, en, lk = syn(p, "comb_area_um2"), e(d, p, "busy", "e_comb_pj"), e(d, p, "busy"), syn(p, "leak_comb_uw")
            rows.append([f"`{p}`", op_label(v), pair_label(v), out_label(v), f(c, 1), d[p]["synth"]["seq_cells"],
                         f(ec), f(en), f(lk, 4), f(e(d, p, "idle"))])
            q = at_lanes(d, p, 8)
            if q is not None:
                c8, ec8, en8, l8 = syn(q, "comb_area_um2"), e(d, q, "busy", "e_comb_pj"), e(d, q, "busy"), syn(q, "leak_comb_uw")
                copies_.append([f"`{q}`", f(c8, 1), f"{c8 / (8 * c):.3f}", f(ec8), f"{ec8 / (8 * ec):.3f}", f(en8),
                                f"{en8 / (8 * en):.3f}", f(l8, 4), f"{l8 / (8 * lk):.3f}"])
            for w in twins.get(v["op"], ()):
                tc, tec, tlk = syn(w, "comb_area_um2"), e(d, w, "busy", "e_comb_pj"), syn(w, "leak_comb_uw")
                beside.append([f"`{p}`", f"`{w}`", f(tc, 1), f(tec), f(tlk, 4), f"{c / tc:.3f}", f"{ec / tec:.3f}",
                               f"{lk / tlk:.3f}"])
            if v["op"] == "mul":
                (lo_, hi_) = twins["mul"]
                way = lambda col: (syn(p, col) - syn(lo_, col)) / (syn(hi_, col) - syn(lo_, col))  # noqa: E731
                way_e = (ec - e(d, lo_, "busy", "e_comb_pj")) / (e(d, hi_, "busy", "e_comb_pj") - e(d, lo_, "busy", "e_comb_pj"))
                beside.append([f"`{p}`", "of the way from i8 x i8 to i16 x i16", "", "", "",
                               f"{way('comb_area_um2'):.2f}", f"{way_e:.2f}", f"{way('leak_comb_uw'):.2f}"])
        out += [f"**{t}: each X133 form at W = 1** (e_comb the busy window's comb energy a fire, the requant's busy "
                "window at T2's tasks: 96 beats at the encoder's three settings, 32 at identity; e/fire its e_dyn; leak "
                "the comb leakage):", "",
                table(["point", "op", "in", "out", "comb µm²", "seq cells", "e_comb pJ", "e/fire pJ", "leak µW",
                       "idle/cycle"], rows), "",
                f"**{t}: each W = 8 point against 8 x its W = 1 point** (the copy rule, `copy` over lanes; ratio = "
                "W = 8 / (8 x W = 1)):", "",
                table(["point", "comb µm²", "ratio", "e_comb pJ", "ratio", "e/fire pJ", "ratio", "leak µW", "ratio"],
                      copies_), "",
                f"**{t}: each form beside its neighbours at W = 1** (ratio = the form over the neighbour; the mul's "
                "last row, where it lies from i8 x i8 to i16 x i16, 0 the first and 1 the second):", "",
                table(["form", "neighbour", "comb µm²", "e_comb pJ", "leak µW", "comb ratio", "e_comb ratio",
                       "leak ratio"], beside), ""]
    return out


# ---------------------------------------------------------------- the model (char.json against the forge points)
MODEL_DESIGNS = [("vecmul", "done/vecmul/forge_w{}"), ("vsum", "done/vsum/forge_w{}"), ("dot 4", "done/dot/forge4_w{}"),
                 ("dot 5", "done/dot/forge5_w{}")]
MODEL_WS = (8, 32)
LIMIT_MAC_WS = (1, 8, 32)


def unit_of(design: str, top: str) -> str:
    """A unit's name from its cell's design: the top's tag (snax_forge_ or snax_forge_<design>_) removed."""
    return design.removeprefix(top.removesuffix("shell_wrapper"))


def model_json(D: dict, points: list[dict]) -> tuple[dict, dict]:
    """{tech: char.json}, {tech: spreads}: built again from the CSVs and checked equal to the files."""
    import char_export as ce
    J, S = {}, {}
    for t in TECHS:
        J[t], S[t] = ce.build(t, D[t], points)
        p = ce.path(t)
        if not p.is_file() or p.read_text() != ce.dumps(J[t]):
            fail(f"{p.relative_to(ROOT)} is not current: pixi run char-export")
    return J, S


def model_constants(J: dict, S: dict) -> list[str]:
    rows = []
    for t in TECHS:
        j, s = J[t], S[t]
        for name, k, val in (("flop.e_load_fj", "load", j["flop"]["e_load_fj"]),
                             ("flop.e_hold_fj", "hold", j["flop"]["e_hold_fj"])):
            x = s[k]
            rows.append([t, f"`{name}`", f(val), x["n"], f(x["min"]), f(x["max"]), f(x["sd"]), f"{x['range_pct']:.2f} %"])
        c = s["ctrl"]
        rows.append([t, "`ctrl.counter_factor`", f"{j['ctrl']['counter_factor']:.2f}", c["n"], f(c["min"]), f(c["max"]),
                     f(c["sd"]), f"{c['range_pct']:.2f} %"])
    area = "; ".join(f"{t} {J[t]['flop']['area_um2']} µm²" for t in TECHS)
    spread = "; ".join(f"{t} {S[t]['area']['min']:.4f} to {S[t]['area']['max']:.4f}" for t in TECHS)
    return [f"`flop.area_um2` is the mean of `seq_area_um2 / seq_cells` over the 21 registered points (flops and clock "
            f"gates): {area} ({spread}).", "",
            table(["tech", "constant", "value", "points", "min", "max", "sd", "range"], rows), "",
            "e_load is the mean busy e_bit of the points whose flops all load every cycle (Mac, TreeAccumulate and "
            "SerialAccumulate busy, LinkBuffer depth 1 stream); e_hold the mean idle e_bit (as above); the counter "
            "factor, per tier-done forge point ctrl/ctrl's e_dyn per cycle (`power_pt_modules.csv`) over its sequential "
            f"cells x e_hold, the mean over the {S[TECHS[0]]['ctrl']['n']} points with a power row rounded to two "
            "decimals (the 48 int64 tier-done points, forge/points.json's without a `types=` set). "
            "`synth_dc_modules.csv` has no per-module `seq_cells`: ctrl's cells are its `seq_um2` / `flop.area_um2`, "
            "rounded. The factor spreads widely: a gated control unit's energy follows its counters' activity more than "
            "its cell count."]


def model_points(D: dict, J: dict) -> list[str]:
    import char_export as ce
    head = ["point", "n_bits"]
    for t in TECHS:
        tag = t.removeprefix("nangate")
        head += [f"{tag} e_comb", f"{tag} e_fire", f"{tag} n_bits e_hold"]
    rows = []
    for dp, prefix in BLOCKS:
        _, brows = block_rows(D, prefix)
        for br in brows:
            p = br[0].strip("`")
            v = D[TECHS[0]][p]
            if check_only(dp, v["params"]) or dp in WIRES:
                continue
            row = [br[0], ce.n_bits(dp, v["params"])]
            for t in TECHS:
                j = J[t]
                row += [f(ce.e_comb_at(j, dp, v["params"])), f(ce.e_fire(j, dp, v["params"])),
                        f(ce.e_hold_pj(j, ce.n_bits(dp, v["params"])))]
            rows.append(row)
    return [table(head, rows)]


def syn2_units(t: str, D: dict, point: str, w: int, mods: list[dict], top: str) -> list[dict]:
    """The forge point's units of `point` in block order: {name (the unit), design (the block module), char (the char point at
    W whose top it is), datapath, params, e (pJ per cycle)}."""
    out = []
    for m in mods:
        mm = re.fullmatch(rf"{top}/dp/blocks_(\d+)_\d+", m["path"])
        if m["point"] != point or not mm:
            continue
        unit = unit_of(m["design"], top)
        blk = [x for x in mods if x["point"] == point and x["path"] == m["path"] + "/m"]
        if len(blk) != 1:
            fail(f"{t}: {point}: {m['path']}: {len(blk)} block cells")
        chars = [p for p, v in D[t].items() if v["params"].get("lanes") == w
                 and re.fullmatch(rf"{v['synth']['top']}(_\d+)?", blk[0]["design"])]
        if not chars:   # a narrow block at lanes no char point has: the same block at other lanes
            lanes_free = lambda x: re.sub(r"_n\d+", "", x)  # noqa: E731
            chars = sorted(p for p, v in D[t].items()
                           if re.fullmatch(rf"{lanes_free(v['synth']['top'])}(_\d+)?", lanes_free(blk[0]["design"])))[:1]
        if len(chars) != 1:
            fail(f"{t}: {point}: {blk[0]['design']}: {len(chars)} char points at W = {w}")
        v = D[t][chars[0]]
        out.append({"k": int(mm.group(1)), "name": unit, "design": blk[0]["design"], "char": chars[0],
                    "datapath": v["datapath"], "params": {**v["params"], "lanes": w}, "e": float(blk[0]["e_dyn_pj"])})
    return sorted(out, key=lambda u: u["k"])


def fires(t: str, point: str, w: int, config: str, units: list[dict], cat: dict) -> list[int]:
    """n_fire per unit along the chain: the sink gives JOBS results, a unit before s gives R_s T_s, and fires R T
    span times (T its JOB_BEATS, else 1; span blocks.json's, `lanes` = W). The head must fire N / W."""
    kv = dict(x.split("=") for x in config.split())
    jobs = int(kv.pop("JOBS"))
    T = {u["name"]: int(kv.pop(f"{u['name']}.JOB_BEATS", 1)) for u in units}
    if kv:
        fail(f"{t}: {point}: config {config}: {sorted(kv)} not a unit's")
    out, r = [], jobs
    for u in reversed(units):
        span = cat[u["datapath"]]["span"]
        span = w if span == "lanes" else int(span)
        out.append(r * T[u["name"]] * span)
        r *= T[u["name"]]
    out.reverse()
    if out[0] != N // w:
        fail(f"{t}: {point}: the head fires {out[0]}, N / W = {N // w}")
    return out


def narrow_designs() -> list[tuple[str, str, int]]:
    """(label, forge point, W) of forge/points.json's narrow tier-done points (a types= set) with a gated power row at
    the reference task n<N>: T7's check (E7's narrow points run at n4096 only, X118)."""
    at_n = {r["point"] for t in TECHS for r in read_csv(RES / "forge" / t / "power_pt.csv") if r["size"] == f"n{N}"}
    out = []
    for p in json.loads((ROOT / "forge" / "points.json").read_text()):
        types = [x.removeprefix("types=") for x in p.get("sets", []) if x.startswith("types=")]
        if types and p["point"].startswith("done/") and p["point"] in at_n:
            out.append((f"{p['recipe']} {types[0]}", p["point"], p["W"]))
    return out


def model_syn2(D: dict, J: dict, designs: list[tuple[str, str, int]] | None = None) -> tuple[list[str], list[str]]:
    """The model against the forge points `designs` ((label, point, W); MODEL_DESIGNS at MODEL_WS by default)."""
    import char_export as ce
    cat = ce.catalogue_at(next(iter(D[TECHS[0]].values()))["synth"]["snax_forge_commit"])
    if designs is None:
        designs = [(name, pat.format(w), w) for name, pat in MODEL_DESIGNS for w in MODEL_WS]
    drows, urows, prows = [], [], []
    for t in TECHS:
        j = J[t]
        pwr = {r["point"]: r for r in read_csv(RES / "forge" / t / "power_pt.csv") if r["size"] == f"n{N}"}
        mods = read_csv(RES / "forge" / t / "power_pt_modules.csv")
        bits = ce.ctrl_bits(t, j["flop"]["area_um2"])
        for name, p, w in designs:
            cyc = int(pwr[p]["cycles"])
            top = pwr[p]["top"]
            units = syn2_units(t, D, p, w, mods, top)
            nf = fires(t, p, w, pwr[p]["config"], units, cat)
            per = {m["path"]: float(m["e_dyn_pj"]) for m in mods if m["point"] == p}
            dp_s, ctrl_s = per[f"{top}/dp"] * cyc, per[f"{top}/ctrl/ctrl"] * cyc
            dp_m = dp_r = 0.0
            for u, n in zip(units, nf):
                nb = ce.n_bits(u["datapath"], u["params"])
                fire_part = n * ce.e_fire(j, u["datapath"], u["params"])
                hold_part = cyc * ce.e_hold_pj(j, nb)
                um, us = fire_part + hold_part, u["e"] * cyc
                dp_m += um
                dp_r += ce.e_unit(j, u["datapath"], u["params"], n, cyc, rule_only=True)
                urows.append([t, name, w, f"{u['name']}: {u['datapath']}", n, nb, cyc, f(fire_part / 1000, 3),
                              f(hold_part / 1000, 3), f(um / 1000, 3), f(us / 1000, 3), f"{um / us:.3f}"])
            cm = ce.e_ctrl(j, bits[p], cyc)
            km, ks, kr = dp_m + cm, dp_s + ctrl_s, dp_r + cm
            drows.append([t, name, w, ", ".join(f"{u['datapath']} {n}" for u, n in zip(units, nf)), cyc, bits[p],
                          f(dp_m / 1000, 3), f(dp_s / 1000, 3), f"{dp_m / dp_s:.3f}",
                          f(cm / 1000, 3), f(ctrl_s / 1000, 3), f"{cm / ctrl_s:.3f}",
                          f(km / 1000, 3), f(ks / 1000, 3), f"{km / ks:.3f}", f"{kr / ks:.3f}"])
            for path, e_pk in sorted(per.items()):     # a packed output's packer, beside the kernel (D174)
                if not re.fullmatch(rf"{top}/\w+_packer", path):
                    continue
                design = next(m["design"] for m in mods if m["point"] == p and m["path"] == path)
                mm = re.fullmatch(r"FifoPacker_n(\d+)_i(\d+)_w(\d+)", design)
                pp = {"inLanes": int(mm.group(1)), "laneType": f"int{mm.group(2)}", "words": int(mm.group(3))}
                pushes = int(dict(x.split("=") for x in pwr[p]["config"].split())["JOBS"])
                pm = pushes * ce.e_fire(j, "FifoPacker", pp) + cyc * ce.e_hold_pj(j, ce.n_bits("FifoPacker", pp))
                prows.append([t, name, w, path.removeprefix(top + "/"), pushes, cyc, f(pm / 1000, 4),
                              f(e_pk * cyc / 1000, 4), f"{pm / (e_pk * cyc):.3f}"])
    dt = table(["tech", "design", "W", "units, n_fire", "C_acc", "ctrl bits", "datapath model", "datapath forge", "ratio",
                "ctrl model", "ctrl forge", "ratio", "kernel model", "kernel forge", "ratio", "ratio, rules only"], drows)
    ut = table(["tech", "design", "W", "unit", "n_fire", "n_bits", "C_acc", "n_fire e_fire", "C_acc n_bits e_hold",
                "model", "forge", "ratio"], urows)
    pt = table(["tech", "design", "W", "packer", "pushes", "C_acc", "model nJ", "forge nJ", "ratio"], prows) if prows else ""
    return [dt], [ut], [pt]


def model_area(D: dict, J: dict, designs: list[tuple[str, str, int]]) -> list[str]:
    """Each design's datapath area against the model's: per unit its comb at its pair and lanes plus its bits x the
    flop area (`synth_dc_modules.csv`'s `dp`)."""
    import char_export as ce
    rows = []
    for t in TECHS:
        j = J[t]
        mods = read_csv(RES / "forge" / t / "power_pt_modules.csv")
        syn = {r["point"]: float(r["area_um2"]) for r in read_csv(RES / "forge" / t / "synth_dc_modules.csv")
               if r["path"] == "dp"}
        pwr = {r["point"]: r for r in read_csv(RES / "forge" / t / "power_pt.csv") if r["size"] == f"n{N}"}
        for name, p, w in designs:
            units = syn2_units(t, D, p, w, mods, pwr[p]["top"])
            m = sum(ce.comb_at(j, u["datapath"], u["params"], "comb_um2")
                    + ce.n_bits(u["datapath"], u["params"]) * j["flop"]["area_um2"] for u in units)
            rows.append([t, name, w, f(m, 1), f(syn[p], 1), f"{m / syn[p]:.3f}"])
    return [table(["tech", "design", "W", "datapath model µm²", "datapath forge µm²", "ratio"], rows)]


def main() -> int:
    points = table_points()
    D = {t: load(t, points) for t in TECHS}
    commits = {"snax_forge": block_commits(D[TECHS[0]]),
               "sfe": git("log", "-1", "--format=%H", "--", *(f"results/char/{t}/char_power.csv" for t in TECHS))}
    if any(block_commits(D[t]) != commits["snax_forge"] for t in TECHS):
        fail("the technologies name different snax-forge commits")
    by_commit = list(commits["snax_forge"].items())
    sf = f"`{by_commit[0][0]}` (every row)" if len(by_commit) == 1 else "; ".join(
        f"`{c}` ({'every other block' if i == 0 else ', '.join(dps)})" for i, (c, dps) in enumerate(by_commit))

    L = ["# The blocks alone, int8 to int64", "",
         "Generated by `report/char_table.py` (`pixi run char-table`) from `results/char/<tech>/char_synth.csv` and "
         "`char_power.csv`; the known limits also read the files they cite. Do not edit by hand.", "",
         f"- **Commits:** snax-forge {sf}; snax-forge-experiments `{commits['sfe']}` "
         "(the commit that wrote the power CSVs).",
         f"- **Settings:** clock {CLOCK} ns; synthesis as SYN1 and SYN2 (X1 to X4, X22; the block as top, X30), clock-gated "
         "(X79 · X87 · X88; a clock gate is a sequential cell, X83); power "
         f"rand64 seed {SEED}, {CYCLES} cycles per window (SerialAccumulate's busy: {CYCLES} beats of W cycles), "
         "inputs at the rising edge, a lead-in slot before each window, the VCD cut per window (X31, X32).",
         "- **Units:** area µm²; energy pJ per cycle of the window (e_comb, e_flop = clock + register + sequential, "
         "e_dyn = the two); e_bit and e_hold fJ per sequential cell per cycle.",
         "- **Windows:** busy (a fire every cycle; FifoPacker a push every cycle, its output always ready; FifoSlicer "
         "a pop every cycle, its input always valid, its output always ready, a take every d_in cycles) and idle "
         "(the enable at 0, every other input held; FifoSlicer's output not ready) for SimdLanes, Mac, TreeAccumulate, "
         "SerialAccumulate, FifoPacker and FifoSlicer; stream for LinkBuffer (a load every cycle at full occupancy) and HaloLink (a load every cycle after its fill), a link that is not loading costing "
         "its flops x e_hold (X33).",
         "- **Types:** the int64 set (CHAR1's 27 points) gives the flop constants and the lanes rules; every compute "
         "block has its 10 (in, out) pairs, out at least in, the op at out, at one lane count W0 (SimdLanes 1, the "
         "others 8), each input port at its own width with rand64's low bits (X89).", "",
         "## e_hold", ""]
    rows = []
    for t in TECHS:
        h = ehold(D[t])
        rows.append([t, h["n"], f(h["mean"]), f(h["min"]), f(h["max"]), f(h["sd"]),
                     f"{100 * (h['max'] - h['min']) / h['mean']:.2f} %"])
    L += ["The mean idle e_bit of the registered int64 blocks (Mac, TreeAccumulate, SerialAccumulate), fJ per sequential cell "
          "per cycle. A gated register holds at its clock gate's cost, shared by the bits behind it, so the spread follows "
          "the bits per gate (X83):",
          "", table(["tech", "points", "e_hold", "min", "max", "sd", "range"], rows), ""]
    for dp, prefix in BLOCKS:
        head, rows = block_rows(D, prefix)
        L += [f"## {dp}", "", table(head, rows), "", "How it scales:", "", *scaling(D, prefix), ""]
    J, S = model_json(D, points)
    L += ["## The type axis", "", *types_section(D, J)]
    L += ["## Mixed input pairs", "",
          "A SimdLanes or Mac whose inputs differ in width (X98): a at int8, b at int32, op and out at int32, as "
          "atax's second half multiplies A by t = A x. Each is its own char.json entry with its exact inTypes; the "
          "tables above key it by both input widths (in `i8xi32`).", "", *mixed_section(D)]
    L += ["## Scalar forms", "",
          "SimdLanes with a scalar (X99): one stream with k, `a * k` (gesummv's literal scale, k from a CSR) or "
          "`max(a, k)` (relu, k = 0 baked), and axpby, `k1 * a + k2 * b` (gesummv's reordered forms, both from CSRs) "
          "or `k1 * a + b` (axpy, k1 from a CSR or baked to 3). A scalar from a CSR is an input pin of the op's width "
          "the program writes once: the testbench holds one random value on it a window. Each is its own char.json "
          "entry at W = 1, `copy` over lanes; the tables above show its scalars in the op column, after the plain "
          "SimdLanes rows. Beside each, the plain SimdLanes at its pair and W (two streams, no scalar: add for axpby "
          "and max, mul for a scale); a scale of a narrower a than its k also beside the mixed mul (X98) of a and "
          "the op's type, the multiplier it is.", "", *scalar_section(D)]
    L += ["## E2E1 forms", "",
          "SimdLanes' requant, axpbypcz and threshold, the forms E2E1's int8 MLP and image pipeline use (X116): requant "
          "`min(max(a // d, lo), hi)` (int32 to int8, d 1024 and 512), axpbypcz `(k1 a + k2 b + k3 c) // d` (gray, k = "
          "(77, 150, 29) and d 256; the blurs, k2 2 and d 4, an unset k no multiplier) and threshold, hi where `a - k + 1` "
          "is at least 1 at the op's type (k from a CSR, held at one value a window inside a's range, 1 to 255, from a "
          "generator of its own, X117). snax-forge's lookup keys these at their own types and slots, not at the width "
          "pair, so each is its own char.json entry at W = 1 at its exact params, `copy` over lanes, and the tables "
          "show the types as measured (u8, u16). The W = 8 points check the copy rule and are not exported. DC builds "
          "the threshold at W = 8 from full adders that leak less per µm² than W = 1's gates, so the rule prices it "
          "high (X116).", "", *e2e1_section(D)]
    L += ["## E2E3 forms", "",
          "The encoder's blocks (X132): SimdLanes' iexp (I-BERT's exp of a - b, k1 11, k2 21, k3 245 baked, its scores "
          "drawn below their row max), recip (`2^23 // a`, a restoring divider over S stage registers that move on the pin "
          "adv), qmul (`min(max(a b // 2^23, -128), 127)`), rqadd (`min(max(a // d + b, -128), 127)`, d from a CSR) and "
          "requant with d and lo from CSRs (`min(max(a // d, lo), 127)`); the folds at max (a row's max m), the "
          "TreeAccumulate sum of int16 into int32 at W = 32 (a check of the slope rule) and the Mac of int16 E and int8 "
          "V. A d, lo or hi from a CSR is held a window from a generator of its own, d a power of two, lo inside the "
          "output's range. Each SimdLanes form is its own char.json entry at W = 1 at its exact params, `copy` over "
          "lanes; recip at the depth that closes the paper's clock (S = "
          f"{RECIP_STAGES}). The W = 8 points check the copy rule and are not exported.", "", *e2e3_section(D)]
    L += ["## E2E3 mixed and identity forms", "",
          "The encoder's typed ports (D231) and its identity requant (D232; X133): SimdLanes' mul of int16 a and int8 b "
          "into int32, and requant of int32 into int32 with d, lo and hi from CSRs (`min(max(a // d, lo), hi)`). The "
          "requant's pins move in the busy window as T2 writes them between tasks: beats 0 to 95 at the encoder's "
          "settings, 32 each of (d, lo, hi) = (1024, -128, 127), (256, -128, 127) and (1024, 0, 127), beats 96 to 127 at "
          "identity (1, -2^31, 2^31 - 1); the idle window holds one random set. Each is its own char.json entry at "
          "W = 1 at its exact params, `copy` over lanes; the W = 8 points check the copy rule and are not exported.",
          "", *e2e3b_section(D)]
    designs, units, _ = model_syn2(D, J)
    n_designs, n_units, n_packers = model_syn2(D, J, narrow_designs())
    L += ["## Model", "",
          "The table snax-forge reads is `results/char/<tech>/char.json` (`report/char_export.py`, `pixi run "
          "char-export`; X37). Registers are bits: a flop that loads costs e_load per cycle, one that holds e_hold; a "
          "block keeps its comb part per fire (its busy window's e_comb; LinkBuffer's stream, per load); ctrl is its "
          "flops x e_hold x a counter factor. Per unit and task, with C_acc the task's cycles:", "",
          "$$E_{\\mathit{unit}} = n_{\\mathit{fire}}\\thinspace\\big(e_{\\mathit{comb}} + n_{\\mathit{bits}}\\thinspace"
          "(e_{\\mathit{load}} - e_{\\mathit{hold}})\\big) + C_{\\mathit{acc}}\\thinspace n_{\\mathit{bits}}\\thinspace "
          "e_{\\mathit{hold}}, \\qquad E_{\\mathit{ctrl}} = f_{\\mathit{ctrl}}\\thinspace n_{\\mathit{bits}}^{\\mathit{ctrl}}"
          "\\thinspace C_{\\mathit{acc}}\\thinspace e_{\\mathit{hold}}$$", "",
          "### The constants", "", *model_constants(J, S), "",
          "### Per block point", "",
          "e_fire = e_comb + n_bits (e_load - e_hold), pJ per fire, and the hold term n_bits e_hold, pJ per cycle, "
          "from char.json at each measured point. n_bits is the block's register bits from its params (lanes x depth "
          "x the output's width; SimdLanes none; FifoPacker its held slots and counter, of which (r - 1) / r of a slot "
          "and the counter load per push, r = d_out; FifoSlicer its word, counter and full flag, of which 64 / r of the "
          "word and the counter load per pop, r = d_in, X94); `seq_cells` adds the block's clock gates, one per register "
          "enable (`pixi run char-export` prints each). A lanes value "
          "char.json does not hold takes the entry's `lanes_rule`: `copy`, W / W0 x the point at W0 (SimdLanes, "
          "Mac, LinkBuffer, whose W = 8 and 32 points are the copy's checks above); `interpolate`, linear in lanes "
          "(the int64 TreeAccumulate and SerialAccumulate); `slope`, a narrow fold's point at W0 = 8 plus its slope per "
          "lane (the type axis, above); a LinkBuffer at a narrower dtype is the int64 one x w / 64.", "",
          *model_points(D, J), "",
          "### Against the forge points", "",
          f"vecmul, vsum, dot 4 and dot 5 at W = {', '.join(map(str, MODEL_WS))}, "
          f"n = {N}, energy per task in nJ. Per design its units in "
          "block order, each firing along the chain from `power_pt.csv`'s config: the sink gives JOBS results, a unit "
          "before it the sink's T per result, and a unit fires its results x its T x its span (blocks.json's; "
          f"SerialAccumulate's is lanes): the streaming unit N / W, a T = 1 TreeAccumulate sum once, a SerialAccumulate "
          "sum W times. C_acc is the run's cycles (`power_pt.csv`), ctrl's bits its sequential cells (`synth_dc_modules.csv`, "
          "seq_um2 / flop area). forge is `power_pt_modules.csv`'s e_dyn per cycle x cycles: datapath `dp`, ctrl "
          "`ctrl/ctrl`, kernel the two, each unit its block cell. Model uses char.json's point at the design's W; "
          "the last column, \"ratio, rules only\", takes every e_comb from the lanes rule instead (W x the lanes-1 point for "
          "SimdLanes and Mac).", "",
          *designs, "",
          "Per unit:", "", *units, "",
          "The model leaves out the csr, the memory and the streamers. A sum that fires once (dot 4's) or W times "
          "(dot 5's) costs, inside its design, its inputs' toggling every cycle, which a per-fire model does not see; "
          "it is under 3 % of the kernel. dot 4's sum alone keeps the feedback adder its tied `first` removes inside "
          "dot 4 (the free `first`, below): it costs area, which this check does not compare.", "",
          "### Against the narrow forge points", "",
          "The forge points of `forge/points.json` with a `types=` set (int8 or int16 in, int32 out and OP_TYPE), the same "
          "check: each unit priced at its width pair from char.json (a lanes count no char point has takes the "
          "pair's rule), n = 2048, energy per task in nJ (X89).", "",
          *n_designs, "",
          "Per unit:", "", *n_units, "",
          "The packed output's packer, outside the datapath, a push per result: the model prices its pushes; inside a "
          "design it also sees the unit before it change every cycle, which a per-push model does not see (as a sum "
          "fed by another unit).", "",
          *n_packers, "",
          "Area: each design's datapath against the model's, every unit at its pair and lanes (comb, and its bits x "
          "the flop area), the int64 designs beside them:", "",
          *model_area(D, J, [(n, pat.format(w), w) for n, pat in MODEL_DESIGNS for w in MODEL_WS] + narrow_designs()), ""]
    L += ["## Known limits", "",
          "**The free `first`.** A TreeAccumulate alone has its `first` driven; inside dot 4 it is tied and firtool "
          "folds it (R0, `results/char/runs/2026-11-03_char1_r0.md`), so the block alone is larger than dot 4's sum by:",
          "", *limit_first(D), "",
          f"**An isolated fire costs more than a back-to-back one.** R1's duty50 window (a fire every other cycle) against "
          f"the mean of busy and idle, from R1's `char_power.csv` at `{R1_COMMIT[:7]}` ([{Path(R1_NOTE).name}](runs/"
          f"{Path(R1_NOTE).name})): with a fire every other cycle the inputs change at one edge and the accumulator "
          "at the next, so its adders settle twice per fire. busy and idle do not model it; R2 dropped duty50 (X34).",
          "", *limit_isolated(), "",
          "**The Mac inside dot 4 to 6.** The Mac fires N / W of the run's cycles, the rest being the sum's tail "
          f"(N = {N}), so its energy per cycle inside sits below busy alone; busy and idle reproduce the tail: model = "
          "(fires E_busy + (cycles - fires) E_idle) / cycles, the cycles from the forge point's `power_pt.csv`, inside "
          "from its `power_pt_modules.csv`. What is left is the Mac alone against inside, at W = "
          f"{', '.join(map(str, LIMIT_MAC_WS))} (W = 32 has no gated power):", "", *limit_mac(D), ""]
    OUT.write_text("\n".join(L))
    print(f"wrote {OUT.relative_to(ROOT)} for {', '.join(TECHS)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
