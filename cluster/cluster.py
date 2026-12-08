#!/usr/bin/env python3
"""cluster/cluster.py - a snax-forge design built into snax_cluster's whole cluster.

  pixi run cluster rtl <point> [--allow-branch]    step 1: the RTL with every memory as an SRAM macro
  pixi run cluster syn <point> [--cores N] [--allow-branch]   step 2: DC on the whole cluster
  pixi run cluster gls <point> [--allow-branch]    step 3: the netlist in the same testbench
  pixi run cluster pwr <point> [--cores N] [--again | --time-based] [--allow-branch]   step 4: the energy per program section
  pixi run cluster ge <point> [--allow-branch]     step 1's energy run on SNAX-GVSoC alone, into ge/<point>.json

A point is an entry of cluster/points.json; snax_cluster is read from SNAX_CLUSTER (default ../snax_cluster),
clean and on origin/main unless --allow-branch, snax-forge from SNAX_FORGE (default ../snax-forge), clean. Every
step works in tmp/cluster/<point>/ and keeps what it made under its own folder of
sim/runs/cluster/nangate45/<point>.zip (syn: syn/runs/cluster/nangate45/<point>.zip and a synth_dc.csv row),
also on a failure. The steps, their checks and what each keeps are in cluster/README.md; step 4 is
cluster/power.py.
"""

from __future__ import annotations

import argparse
import contextlib
import datetime as dt
import hashlib
import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
HERE = ROOT / "cluster"
for d in ("arc", "forge", "strm", "cluster", "syn", "ram", "sim"):
    sys.path.insert(0, str(ROOT / d))
import arc  # noqa: E402  arc/arc.py
import bundles  # noqa: E402  forge/bundles.py: find_recipe, inner_env
import check  # noqa: E402  cluster/check.py
import gen as strm_gen  # noqa: E402  strm/gen.py: podman_cmd with the Scala caches (SC6)
import mem  # noqa: E402  cluster/mem.py
import syn as synpy  # noqa: E402  syn/syn.py: the cluster source's DC run (step 2)
import tree  # noqa: E402  cluster/tree.py

POINTS = HERE / "points.json"
SC = Path(os.environ.get("SNAX_CLUSTER", ROOT.parent / "snax_cluster")).resolve()
FORGE = Path(os.environ.get("SNAX_FORGE", ROOT.parent / "snax-forge")).resolve()
TB_DIR = SC / "target" / "snitch_cluster"
BENDER_DIR = SC / ".pixi" / "envs" / "default" / "bin"
TECH = "nangate45"
RTL_ZIPS = ROOT / "rtl" / "cluster"
RUN_ZIPS = ROOT / "sim" / "runs" / "cluster" / TECH
TMP = ROOT / "tmp" / "cluster"
TAIL = 30
TIMEOUT = {"forge": 3600, "rtl-gen": 3600, "clustergen": 600, "vsim_preparation": 1800,
           "snax-forge-sim": 3600, "snax-forge-run": 3600, "clean": 600, "gen-syn": 1800}
SYN_FLIST = TB_DIR / "work-syn" / "syn_flist.tcl"        # snax_cluster's gen-syn output
DC_MAX_CORES = 16           # NB (X109): DC's -max_cores takes 1 to 16; more is refused (CMD-019) and it runs on one
SDC = HERE / "cluster.sdc"
CHECK_TCL = HERE / "cluster_check.tcl"
TREE_DEPTH = 4
RUN_LOG = "logs/snax-forge-vsim.txt"          # snax_forge.mk's SNAX_FORGE_LOG for SIM=vsim, under TB_DIR
SUCCESS = check.SUCCESS
GENERIC_SRAM = "tech_cells_generic/src/rtl/tc_sram"
WRAPPER = "snax_forge_cluster_wrapper"                  # the cluster's top (syn.py's cluster source)
NETLIST = f"out/{WRAPPER}_mapped.v"                    # step 2's netlist in its run zip
GLS_TIMEOUT = {"gls_vsim_preparation": 1800, "gls_snax-forge-sim": 4 * 3600, "gls_snax-forge-run": 8 * 3600}
RTL_PATHS = ("hw", "util", "target/snitch_cluster/cfg", "Bender.yml")
NOT_RTL = re.compile(r"(^|/)(Makefile[^/]*|[^/]*\.mk|[^/]*\.md|README[^/]*)$")
PEAK_EVERY = 2.0
QUESTA_EXE = re.compile(r"^v(log|opt|sim|ish|lib)\w*$")
# Questa's programs by tool: vsim runs as vish (the Tcl shell, also of `vsim -c -do`) and vsimk (the kernel), vopt as
# vopt and voptk2
QUESTA_TOOL = (("vish", "vsim"), ("vsim", "vsim"), ("vopt", "vopt"), ("vlog", "vlog"), ("vlib", "vlib"))


class StepFailed(Exception):
    def __init__(self, step: str, log: Path, why: str):
        super().__init__(f"{step}: {why}")
        self.step, self.log, self.why = step, log, why


SYN_KEYS = {"clk_gate": bool, "clock_ns": float}     # a point's optional "syn" settings and their types


def _is(v, t: type) -> bool:
    """v is of type t, an int counting as a float and a bool as nothing but a bool."""
    return isinstance(v, bool) if t is bool else isinstance(v, (int, float)) and not isinstance(v, bool)


def syn_settings(p: dict) -> dict:
    """The point's "syn" settings, checked: only SYN_KEYS, each of its type; {} when the point has none."""
    syn = p.get("syn", {})
    if not isinstance(syn, dict):
        sys.exit(f"{POINTS}: {p['point']}: syn must be an object, not {syn!r}")
    bad = [k for k, v in syn.items() if k not in SYN_KEYS or not _is(v, SYN_KEYS[k]) or (k == "clock_ns" and v <= 0)]
    if bad:
        sys.exit(f"{POINTS}: {p['point']}: syn {bad} not understood (known: "
                 f"{', '.join(f'{k} ({t.__name__})' for k, t in SYN_KEYS.items())})")
    return syn


def clock_of(point: str) -> str:
    """The clock DC synthesizes the point for, as syn.py writes it ("10" unless the point's syn sets clock_ns, X126):
    it also names the run's zip (syn.py's point_tag)."""
    pts = {p["point"]: p for p in json.loads(POINTS.read_text())["points"]}
    ns = syn_settings(pts[point]).get("clock_ns") if point in pts else None
    return synpy.DEFAULT_CLOCK if ns is None else f"{float(ns):g}"


def load(point: str) -> tuple[dict, dict]:
    cfg = json.loads(POINTS.read_text())
    pts = {p["point"]: p for p in cfg["points"]}
    if point not in pts:
        sys.exit(f"no point {point!r} in {POINTS} (points: {', '.join(pts)})")
    syn_settings(pts[point])
    return cfg["images"], pts[point]


def git(repo: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=False)


def check_repos(allow_branch: bool) -> dict:
    """snax_cluster clean and on origin/main (unless allow_branch), snax-forge clean; their commits."""
    out = {}
    for name, repo in (("snax_cluster", SC), ("snax_forge", FORGE)):
        if not (repo / ".git").exists():
            sys.exit(f"no {name} checkout at {repo}")
        # NB (X110): untracked files do not count (the editor's Save writes recipes/custom/), as forge's dirty flag
        st = git(repo, "status", "--porcelain", "--untracked-files=no").stdout
        if st.strip():
            hint = " (a submodule line: PITFALLS E7)" if name == "snax_forge" else ""
            sys.exit(f"{name} at {repo} is not clean{hint}:\n{st.rstrip()}")
        out[name] = git(repo, "rev-parse", "HEAD").stdout.strip()
    out["snax_cluster_branch"] = git(SC, "rev-parse", "--abbrev-ref", "HEAD").stdout.strip()
    on_main = git(SC, "merge-base", "--is-ancestor", "HEAD", "origin/main").returncode == 0
    out["snax_cluster_on_main"] = on_main
    if not on_main and not allow_branch:
        sys.exit(f"snax_cluster HEAD {out['snax_cluster'][:12]} is not on origin/main (--allow-branch to run it)")
    return out


def git_common_dir(repo: Path) -> Path | None:
    """The repo's git data (`git rev-parse --git-common-dir`): for a git worktree the main checkout's .git, which
    holds its submodules' git data too; None when the folder is no git checkout."""
    done = git(repo, "rev-parse", "--path-format=absolute", "--git-common-dir")
    return Path(done.stdout.strip()).resolve() if done.returncode == 0 and done.stdout.strip() else None


def mount() -> Path:
    """The folder holding this repo, snax_cluster and snax-forge, and their git data, mounted at its own path: a
    worktree's git data lies in its main checkout, which git in the image (forge's submodule check and dirty flag)
    must see (X137)."""
    paths = [ROOT, SC, FORGE]
    paths += [d for d in map(git_common_dir, paths) if d is not None]
    m = Path(os.path.commonpath(paths))
    if m == Path("/"):
        sys.exit(f"{', '.join(map(str, paths))} share no folder but /")
    return m


def image_id(image: str) -> str:
    done = subprocess.run(["podman", "image", "inspect", "--format", "{{.Id}}", image],
                          capture_output=True, text=True, check=False)
    if done.returncode:
        sys.exit(f"no image {image}: {done.stderr.strip()}")
    return done.stdout.strip()


def host_env() -> dict:
    """Outside the image: this repo's pixi variables removed (forge/bundles.py), bender appended to PATH."""
    env = bundles.inner_env()
    env["PATH"] += os.pathsep + str(BENDER_DIR)
    return env


def tail(log: Path, n: int = TAIL) -> str:
    try:
        return "\n".join(log.read_text(errors="replace").rstrip().splitlines()[-n:])
    except OSError:
        return f"(no {log})"


class Steps:
    """Each step's command into logs/<k>_<name>.log, its path printed when it starts."""

    def __init__(self, work: Path, images: dict):
        self.work, self.images, self.mount = work, images, mount()
        self.logs = work / "logs"
        self.scripts = work / "scripts"
        self.logs.mkdir(parents=True, exist_ok=True)
        self.scripts.mkdir(exist_ok=True)
        self.k, self.times, self.peaks = 0, {}, {}

    def _run(self, name: str, kind: str, argv: list[str], cwd: Path | None, env: dict | None,
             timeout: int, watch: list[tuple[str, str]] | None = None) -> Path:
        self.k += 1
        log = self.logs / f"{self.k:02d}_{name}.log"
        print(f"  {name:<28s} ({kind}) log {log}", flush=True)
        t0 = time.monotonic()
        peak = None
        with log.open("w") as f:
            proc = subprocess.Popen(argv, cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=f,
                                    stderr=subprocess.STDOUT, start_new_session=True)
            if watch is not None:
                peak = Peak(proc.pid, watch, t0)
                peak.start()
            try:
                rc = proc.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                rc = f"timeout after {timeout} s"
            finally:
                if proc.poll() is None:      # a timeout, or a TERM in the driver: stop the whole tree
                    with contextlib.suppress(ProcessLookupError):
                        os.killpg(proc.pid, signal.SIGKILL)
                    proc.wait()
                if peak is not None:
                    self.peaks[name] = peak.finish()
        s = time.monotonic() - t0
        self.times[name] = round(s, 1)
        with log.open("a") as f:
            f.write(f"\n[cluster] exit {rc}, {s:.1f} s\n")
        mem_note = ""
        if peak is not None:
            mem_note = "; peak " + ", ".join(f"{k} {v['peak_mb']:.0f} MB" for k, v in self.peaks[name]["tools"].items())
        print(f"  {name:<28s} exit {rc}, {s:.0f} s{mem_note}", flush=True)
        if rc != 0:
            raise StepFailed(name, log, f"exit {rc}")
        return log

    def image(self, name: str, which: str, cwd: Path, cmd: str, timeout: int) -> Path:
        script = self.scripts / f"{name}.sh"
        script.write_text(f"set -e\ncd {shlex.quote(str(cwd))}\nset -x\n{cmd}\n")
        argv = strm_gen.podman_cmd(self.images[which], script, self.mount)
        return self._run(name, f"image {self.images[which]}", argv, None, None, timeout)

    def host(self, name: str, cwd: Path, cmd: str, timeout: int, watch: list[tuple[str, str]] | None = None) -> Path:
        return self._run(name, "host", ["bash", "-c", f"set -x; {cmd}"], cwd, host_env(), timeout, watch)


class Peak(threading.Thread):
    """The Questa processes under a step's command, sampled from /proc every PEAK_EVERY s: per label, the peak of
    the resident memory its processes hold together, and when it was first and last seen. A process's tool is its
    program's (QUESTA_TOOL: vish and vsimk are vsim, voptk2 is vopt); its label the first of `labels` ((tool, text
    in its command line, label)) that matches, else the tool. A label names its tool, since vopt's command line
    holds `-o tb_bin_opt` as the run's does."""

    def __init__(self, root: int, labels: list[tuple[str, str, str]], t0: float):
        super().__init__(daemon=True)
        self.root, self.labels, self.t0 = root, labels, t0
        self.seen: dict[str, dict] = {}
        self.tree_kb = 0
        self.halt = threading.Event()

    def run(self) -> None:
        while True:
            self.sample()
            if self.halt.wait(PEAK_EVERY):
                return

    def sample(self) -> None:
        now = time.monotonic()
        kids: dict[int, list[int]] = {}
        for d in os.listdir("/proc"):
            if d.isdigit():
                try:
                    stat = Path(f"/proc/{d}/stat").read_text()
                except OSError:
                    continue
                kids.setdefault(int(stat.rsplit(")", 1)[1].split()[1]), []).append(int(d))
        todo, total, now_kb = [self.root], 0, {}
        while todo:
            pid = todo.pop()
            todo += kids.get(pid, [])
            try:
                cmd = [c.decode(errors="replace") for c in Path(f"/proc/{pid}/cmdline").read_bytes().split(b"\0") if c]
                rss = next(int(ln.split()[1]) for ln in Path(f"/proc/{pid}/status").read_text().splitlines()
                           if ln.startswith("VmRSS:"))
            except (OSError, StopIteration, ValueError, IndexError):
                continue
            total += rss
            exe = os.path.basename(cmd[0]) if cmd else ""
            if exe in ("sh", "bash") and len(cmd) > 1:     # Questa's wrapper scripts
                exe = os.path.basename(cmd[1])
            if not QUESTA_EXE.match(exe):
                continue
            tool = next(t for pre, t in QUESTA_TOOL if exe.startswith(pre))
            text = " ".join(cmd)
            label = next((lab for tl, sub, lab in self.labels if tl == tool and sub in text), tool)
            now_kb[label] = now_kb.get(label, 0) + rss
        for label, kb in now_kb.items():
            r = self.seen.setdefault(label, {"peak_kb": 0, "first": now, "last": now})
            r["peak_kb"], r["last"] = max(r["peak_kb"], kb), now
        self.tree_kb = max(self.tree_kb, total)

    def finish(self) -> dict:
        self.halt.set()
        self.join()
        return {"every_s": PEAK_EVERY, "tree_peak_mb": round(self.tree_kb / 1024, 1),
                "tools": {k: {"peak_mb": round(v["peak_kb"] / 1024, 1), "first_s": round(v["first"] - self.t0, 1),
                              "last_s": round(v["last"] - self.t0, 1)} for k, v in self.seen.items()}}


# ---------------------------------------------------------------- the bundle
FORGE_BUNDLE = re.compile(r"^\s*bundle\s+(\S+?)/?:", re.M)
FORGE_ELF = re.compile(r"^\s*sw\s+(\S+\.elf)\b", re.M)
PROVENANCE_KEY = ("snax_forge_commit", "image_id", "command")


def check_flag(p: dict) -> list[str]:
    """The point's "check": "last" as forge's and the flow's --check last: the sandbox checks only the last graph,
    for sizes where each step's check takes minutes (keyword spotting's model)."""
    return ["--check", p["check"]] if p.get("check", "step") != "step" else []


def bundle_command(p: dict) -> str:
    """forge's command for the point: its recipe and its sets, nothing added (X104: W is a label of the point)."""
    recipe = bundles.find_recipe(p["recipe"], FORGE)
    return " ".join(["pixi", "run", "forge", str(recipe), *(f"--set {shlex.quote(s)}" for s in p.get("sets", [])),
                     *check_flag(p)])


def flow_command(p: dict) -> str:
    """The point's energy run on SNAX-GVSoC (snax-forge's flow --energy): the quiet build's windows (X108)."""
    recipe = bundles.find_recipe(p["recipe"], FORGE)
    return " ".join(["pixi", "run", "flow", str(recipe), "--platform", "platforms/snax_forge.json",
                     *(f"--set {shlex.quote(s)}" for s in p.get("sets", [])), *check_flag(p), "--energy"])


# ---------------------------------------------------------------- a netlist adopted (X105)
ADOPTED = "syn/adopted.json"     # in the point's sim/runs zip: the twin whose netlist it uses


def netlist_point(point: str) -> str:
    """The point whose netlist this point's gls and pwr read: its twin when its syn step adopted one, else itself."""
    z = RUN_ZIPS / f"{point}.zip"
    if arc.has(z, ADOPTED):
        return json.loads(arc.read(z, ADOPTED))["netlist_of"]
    return point


def adoption_diff(point: str, twin: str) -> list[str]:
    """The hardware members (check.hardware) that differ between the two points' bundle zips; empty when they
    are the same cluster."""
    za, zb = RTL_ZIPS / f"{point}.zip", RTL_ZIPS / f"{twin}.zip"
    for z in (za, zb):
        if not z.is_file():
            return [f"no bundle zip {z.name} in {z.parent.name}/"]
    return check.hardware_diff(arc.read_all(za), arc.read_all(zb))


def make_bundle(p: dict, images: dict, repos: dict, steps: Steps) -> tuple[Path, dict]:
    """rtl/cluster/<point>.zip: forge in snax-forge's image, or the zip already made with the same key."""
    z = RTL_ZIPS / f"{p['point']}.zip"
    cmd = bundle_command(p)
    key = {"snax_forge_commit": repos["snax_forge"], "image_id": images["snax_forge_id"], "command": cmd}
    if arc.has(z, "provenance.json"):
        old = json.loads(arc.read(z, "provenance.json"))
        if {k: old.get(k) for k in PROVENANCE_KEY} == key:
            print(f"  bundle                       reused {z.relative_to(ROOT)} (same commit, image, command)",
                  flush=True)
            return z, old
    log = steps.image("forge", "snax_forge", FORGE, cmd, TIMEOUT["forge"])
    text = log.read_text(errors="replace")
    mb, me = FORGE_BUNDLE.search(text), FORGE_ELF.search(text)
    if not mb or not me:
        raise StepFailed("forge", log, "no bundle or sw line in forge's output")
    bdir, elf = FORGE / mb.group(1), FORGE / me.group(1)
    b = json.loads((bdir / "bundle.json").read_text())
    if b.get("dirty"):
        raise StepFailed("forge", log, f"dirty bundle (bundle.json dirty: true, commit {b.get('snax_forge_commit')})")
    if b.get("snax_forge_commit") != repos["snax_forge"]:
        raise StepFailed("forge", log, f"bundle commit {b.get('snax_forge_commit')} is not the checkout's "
                                       f"{repos['snax_forge']}")
    if not (bdir / "forge_expected.txt").is_file() or not elf.is_file():
        raise StepFailed("forge", log, f"no {bdir}/forge_expected.txt or no {elf}")
    quiet, marks = elf.parent / "forge_quiet.elf", elf.parent / "obs_marks.json"
    if not quiet.is_file() or not marks.is_file():
        raise StepFailed("forge", log, f"no {quiet} or no {marks}: the quiet build (snax-forge D135, "
                                       "from the one-core cluster on)")
    forge_log = elf.parent.parent / "forge.log"
    prov = {"point": p["point"], "recipe": p["recipe"], "recipe_file": str(bundles.find_recipe(p["recipe"], FORGE)),
            "W": p["W"], "sets": p.get("sets", []), **key, "image": images["snax_forge"],
            "snax_forge_dirty": b.get("dirty"), "bundle": str(bdir.relative_to(FORGE)),
            "elf": str(elf.relative_to(FORGE)), "elf_sha256": hashlib.sha256(elf.read_bytes()).hexdigest(),
            "quiet_elf_sha256": hashlib.sha256(quiet.read_bytes()).hexdigest(),
            "date": dt.datetime.now().isoformat(timespec="seconds")}
    members = {f"bundle/{rel}": f.read_bytes() for rel, f in arc.files_of(bdir).items()}
    members["sw/forge.elf"] = elf.read_bytes()
    members["sw/forge_quiet.elf"] = quiet.read_bytes()
    members["sw/obs_marks.json"] = marks.read_bytes()
    members["forge.txt"] = log.read_bytes()
    if forge_log.is_file():
        members["forge.log"] = forge_log.read_bytes()
    members["provenance.json"] = (json.dumps(prov, indent=2) + "\n").encode()
    arc.write(z, members)
    print(f"  bundle                       {z.relative_to(ROOT)} ({len(members)} members)", flush=True)
    return z, prov


# ---------------------------------------------------------------- rtl
def unpack(z: Path, dest: Path) -> None:
    for name, data in arc.read_all(z).items():
        f = dest / name
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(data)


def questa_version() -> str:
    done = subprocess.run(["vsim", "-version"], capture_output=True, text=True, env=host_env(), check=False)
    return (done.stdout.strip().splitlines() or ["unknown"])[0]


def vlog_check(text: str, impl: Path, macros: list[str]) -> dict:
    """The macro run's vlog.log: tc_sram_impl.sv read, every macro compiled, no tech_cells_generic tc_sram."""
    compiled = set(re.findall(r"-- Compiling module (\w+)", text))
    return {"tc_sram_impl_sv": str(impl) in text,
            "macros_compiled": {m: m in compiled for m in macros},
            "generic_tc_sram": GENERIC_SRAM in text}


def run_checks(work: Path, p: dict, ms: list[str]) -> dict:
    want = (work / "bundle" / "forge_expected.txt").read_text()
    runs = {r: (work / r / "snax-forge-vsim.txt").read_text(errors="replace")
            for r in ("plain", "macro") if (work / r / "snax-forge-vsim.txt").is_file()}
    c = {}
    data_notes = []
    for r in ("plain", "macro"):
        if r not in runs:
            c[f"d123_{r}"] = {"status": "FAIL", "notes": [f"no {r} run output"], "gate": False}
            data_notes.append(f"no {r} run output")
            continue
        ok, notes = check.compare(want, runs[r])
        c[f"d123_{r}"] = {"status": "PASS" if ok else "FAIL", "notes": notes, "gate": False}   # X108: reported
        ok, notes = check.data_ok(want, runs[r])
        data_notes += [f"{r}: {n}" for n in notes]
    c["data"] = {"status": "PASS" if not data_notes else "FAIL", "notes": data_notes}
    cyc = {r: check.parse(t)["cycles"] for r, t in runs.items()}
    c["cycles"] = {"status": "PASS" if cyc.get("plain") is not None and cyc.get("plain") == cyc.get("macro")
                   else "FAIL", "plain": cyc.get("plain"), "macro": cyc.get("macro")}
    got = check.sram_counts(runs.get("macro", ""))
    lines = check.sram_lines(runs.get("macro", ""))
    want_srams = dict(sorted(p["srams"].items()))
    c["srams"] = {"status": "PASS" if got == want_srams and lines == sum(want_srams.values()) else "FAIL",
                  "want": want_srams, "got": got, "lines": lines,
                  "plain_lines": check.sram_lines(runs.get("plain", ""))}
    vlog = work / "macro" / "vlog.log"
    v = vlog_check(vlog.read_text(errors="replace") if vlog.is_file() else "", work / "mem" / "tc_sram_impl.sv", ms)
    v["status"] = "PASS" if v["tc_sram_impl_sv"] and all(v["macros_compiled"].values()) and \
        not v["generic_tc_sram"] else "FAIL"
    c["vlog"] = v
    succ = {r: check.success(runs.get(r, "")) for r in ("plain", "macro")}
    c["success"] = {"status": "PASS" if all(succ.values()) else "FAIL", **succ}
    return c


def failed_log(work: Path, name: str) -> Path:
    """The log to show for a failed check: the macro run's vlog.log, or the run whose output failed."""
    if name == "vlog":
        return work / "macro" / "vlog.log"
    if name == "quiet":
        return work / "quiet" / "vsim.txt"
    r = "plain" if name == "d123_plain" or (name == "success" and not check.success(
        (work / "plain" / "snax-forge-vsim.txt").read_text(errors="replace")
        if (work / "plain" / "snax-forge-vsim.txt").is_file() else "")) else "macro"
    return work / r / "snax-forge-vsim.txt"


FLOW_OUT = re.compile(r"^flow \S+ .* -> (\S+?)/?$", re.M)      # flow's first line: its folder
GE_DIR = ROOT / "results" / "cluster" / TECH / "ge"              # SNAX-GVSoC's energy run per point (GE1's form)


def gvsoc_energy(work: Path, p: dict, steps: Steps, prov: dict) -> dict:
    """The point's energy run on SNAX-GVSoC (X108): flow --energy in snax-forge's image, its energy.json into
    work/gvsoc/ and results/cluster/<tech>/ge/<point>.json. Recorded, never a gate."""
    out = {"command": flow_command(p), "gate": False, "status": "FAIL"}
    try:
        log = steps.image("gvsoc", "snax_forge", FORGE, out["command"], TIMEOUT["forge"])
    except StepFailed as e:
        out.update(why=e.why, log=str(e.log.relative_to(work)), tail=tail(e.log))
        return out
    m = FLOW_OUT.search(log.read_text(errors="replace"))
    if not m:
        out["why"] = "no flow line in its output"
        return out
    folder = FORGE / m.group(1)
    ej, qe = folder / "energy" / "energy.json", folder / "sw" / "forge_quiet.elf"
    if not ej.is_file():
        out["why"] = f"no {ej}"
        return out
    (work / "gvsoc").mkdir(exist_ok=True)
    shutil.copy(ej, work / "gvsoc" / "energy.json")
    GE_DIR.mkdir(parents=True, exist_ok=True)
    shutil.copy(ej, GE_DIR / f"{p['point']}.json")
    q = hashlib.sha256(qe.read_bytes()).hexdigest() if qe.is_file() else None
    out.update(status="PASS", folder=str(folder.relative_to(FORGE)), quiet_elf_sha256=q,
               same_quiet_elf=q == prov.get("quiet_elf_sha256"), ge=str((GE_DIR / f"{p['point']}.json").relative_to(ROOT)))
    return out


def ge_run(work: Path, p: dict, steps: Steps) -> dict:
    """gvsoc_energy alone, against the bundle zip's provenance (same_quiet_elf) when the point has one; the energy
    run's windows (mark, kind, label, cycles) added when it passed."""
    z = RTL_ZIPS / f"{p['point']}.zip"
    prov = json.loads(arc.read(z, "provenance.json")) if arc.has(z, "provenance.json") else {}
    out = gvsoc_energy(work, p, steps, prov)
    out["bundle_quiet_elf_sha256"] = prov.get("quiet_elf_sha256")
    if out["status"] == "PASS":
        ws = json.loads((work / "gvsoc" / "energy.json").read_text())["windows"]
        out["windows"] = [{k: w.get(k) for k in ("mark", "kind", "label", "cycles")} for w in ws]
    return out


def ge(p: dict, images: dict, args) -> int:
    """`cluster ge POINT`: the point's energy run on SNAX-GVSoC alone (gvsoc_energy, rtl's own step), into
    results/cluster/<tech>/ge/<point>.json; nothing else is run or kept, the work folder is deleted."""
    repos = check_repos(args.allow_branch)
    work = TMP / p["point"]
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    print(f"cluster ge {p['point']}: snax-forge {repos['snax_forge'][:12]} ({FORGE}); work {work}", flush=True)
    try:
        out = ge_run(work, p, Steps(work, images))
    finally:
        shutil.rmtree(work, ignore_errors=True)
        if TMP.is_dir() and not any(TMP.iterdir()):
            TMP.rmdir()
    if out["status"] == "PASS":
        wins = ", ".join(f"{w['mark']} {w['kind']} {w['cycles']}" for w in out["windows"])
        print(f"cluster ge {p['point']}: PASS, {out['ge']} from {out['folder']}; quiet ELF "
              f"{str(out['quiet_elf_sha256'])[:16]}, the bundle's {'same' if out['same_quiet_elf'] else 'NOT the same'}"
              f"; windows {wins}", flush=True)
        return 0
    print(f"cluster ge {p['point']}: FAIL ({out.get('why')})" + (f"; last {TAIL} lines of {out['log']}:\n{out['tail']}"
                                                                  if out.get("tail") else ""), flush=True)
    return 1


def quiet_rtl(work: Path, steps: Steps) -> dict:
    """The quiet build on the RTL with the macros (X108), right after the macro run, on its build: obs_o's changes
    (power.quiet_do_file), the windows (power.windows). Its gate is [SUCCESS] (the program returns its error count,
    data included) with no program output; the windows are recorded."""
    import power  # noqa: PLC0415  cluster/power.py (it imports this file as the module cluster)
    marks = json.loads((work / "sw" / "obs_marks.json").read_text())
    _, chk = power.obs_marks(marks)
    qdir = work / "quiet"
    qdir.mkdir(exist_ok=True)
    (qdir / "quiet.do").write_text(power.quiet_do_file(qdir, chk["mark"]))
    script = (TB_DIR / "bin" / "snitch_cluster.vsim").read_text()
    (qdir / "vsim_cmd.sh").write_text(power.vsim_command(script, qdir / "quiet.do", work / "sw" / "forge_quiet.elf"))
    vtxt = qdir / "vsim.txt"
    out: dict = {"status": "FAIL", "check_mark": chk["mark"]}
    try:
        steps.host("quiet_vsim", TB_DIR, f"bash {shlex.quote(str(qdir / 'vsim_cmd.sh'))} > {shlex.quote(str(vtxt))} 2>&1",
                   TIMEOUT["snax-forge-run"])
    except StepFailed as e:
        out["why"] = e.why
    run = vtxt.read_text(errors="replace") if vtxt.is_file() else ""
    out["success"] = check.success(run)
    out["program_lines"] = power.program_output(run)[:20]
    try:
        wins = power.windows((qdir / "obs_log.txt").read_text() if (qdir / "obs_log.txt").is_file() else "", marks)
        out["windows"] = [{k: w[k] for k in ("mark", "kind", "label", "cycles")} for w in wins]
        out["span_cycles"] = sum(w["cycles"] for w in wins)
    except ValueError as e:
        out["windows_error"] = str(e)
    if out["success"] and not out["program_lines"]:
        out["status"] = "PASS"
    return out


def quiet_windows(qr: dict, ge: dict, work: Path, default_cycles: int | None) -> dict:
    """The quiet windows on the RTL against SNAX-GVSoC's (check.quiet_compare), and the quiet span beside the
    default build's cycles; recorded, never a gate (X108)."""
    out = {"gate": False, "status": "NONE", "default_cycles": default_cycles, "quiet_span": qr.get("span_cycles")}
    ej = work / "gvsoc" / "energy.json"
    if not qr.get("windows") or not ej.is_file():
        out["why"] = "no quiet windows on the RTL or no energy run on SNAX-GVSoC"
        return out
    chk = qr["check_mark"]
    gv = [w for w in json.loads(ej.read_text())["windows"] if 1 <= w["mark"] < chk]
    worst, rows = check.quiet_compare(qr["windows"], gv)
    out.update(status="PASS" if worst == "OK" else worst, worst=worst, rows=rows,
               gvsoc_span=sum(w["cycles"] for w in gv))
    return out


def rtl(p: dict, images: dict, args) -> int:
    repos = check_repos(args.allow_branch)
    images = {**images, "snax_forge_id": image_id(images["snax_forge"]),
              "snax_cluster_id": image_id(images["snax_cluster"])}
    work = TMP / p["point"]
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    print(f"cluster rtl {p['point']}: snax_cluster {repos['snax_cluster'][:12]} ({repos['snax_cluster_branch']}), "
          f"snax-forge {repos['snax_forge'][:12]}; work {work}", flush=True)
    steps = Steps(work, images)
    t0 = time.monotonic()
    res = {"point": p["point"], "tech": TECH, "status": "FAIL", "failed": None,
           "snax_cluster_commit": repos["snax_cluster"], "snax_cluster_on_main": repos["snax_cluster_on_main"],
           "snax_forge_commit": repos["snax_forge"], "images": {k: images[k] for k in
           ("snax_forge", "snax_forge_id", "snax_cluster", "snax_cluster_id")}}
    ms: list[str] = []
    try:
        z, prov = make_bundle(p, images, repos, steps)
        res["bundle"] = {"zip": str(z.relative_to(ROOT)), "elf_sha256": prov["elf_sha256"], "command": prov["command"]}
        unpack(z, work)
        ge = gvsoc_energy(work, p, steps, prov)
        cfg, elf = work / "bundle" / "snax_forge.hjson", work / "sw" / "forge.elf"
        q = shlex.quote
        steps.image("rtl-gen", "snax_cluster", TB_DIR,
                    f"make clean-generated clean-vsim\nmake rtl-gen CFG_OVERRIDE={q(str(cfg))}", TIMEOUT["rtl-gen"])
        steps.image("clustergen", "snax_cluster", TB_DIR,
                    f"python3 {q(str(SC / 'util' / 'clustergen.py'))} -c {q(str(cfg))} -o {q(str(work))} --memories",
                    TIMEOUT["clustergen"])
        print("  mem.py", flush=True)
        made = mem.make(work / "memories.json", work / "mem")
        ms = [m["name"] for m in made["macros"]]
        print("  " + "; ".join(f"{m['name']} ({'cached' if m.get('cached') else 'made'})" for m in made["macros"]),
              flush=True)
        sram = f"SRAM_IMPL={q(str(work / 'mem' / 'tc_sram_impl.sv'))} SRAM_MODELS={q(str(work / 'mem' / 'sram_models.f'))}"
        for r, opts in (("plain", ""), ("macro", " " + sram)):
            (work / r).mkdir()
            (TB_DIR / RUN_LOG).unlink(missing_ok=True)
            try:
                steps.image(f"{r}_vsim_preparation", "snax_cluster", TB_DIR,
                            f"make vsim_preparation CFG_OVERRIDE={q(str(cfg))}{opts}", TIMEOUT["vsim_preparation"])
                steps.host(f"{r}_snax-forge-sim", TB_DIR,
                           f"make snax-forge-sim SIM=vsim CFG_OVERRIDE={q(str(cfg))}{opts}", TIMEOUT["snax-forge-sim"])
                steps.host(f"{r}_snax-forge-run", TB_DIR,
                           f"make snax-forge-run SIM=vsim CFG_OVERRIDE={q(str(cfg))} ELF={q(str(elf))}{opts}",
                           TIMEOUT["snax-forge-run"])
            finally:
                if (TB_DIR / RUN_LOG).is_file():
                    shutil.copy(TB_DIR / RUN_LOG, work / r / "snax-forge-vsim.txt")
                if r == "macro":
                    for f in ("vlog.log", "vopt.log"):
                        if (TB_DIR / "work-vsim" / f).is_file():
                            shutil.copy(TB_DIR / "work-vsim" / f, work / r / f)
        res["checks"] = run_checks(work, p, ms)
        qr = quiet_rtl(work, steps)
        res["checks"]["quiet"] = qr
        res["checks"]["gvsoc"] = ge
        res["checks"]["quiet_windows"] = quiet_windows(qr, ge, work, res["checks"]["cycles"].get("macro"))
        bad = gates_failed(res["checks"])
        res["status"] = "PASS" if not bad else "FAIL"
        res["failed"] = ", ".join(bad) or None
        if bad:
            log = failed_log(work, bad[0])
            res["failed_log"], res["failed_tail"] = str(log.relative_to(work)), tail(log)
    except StepFailed as e:
        res["failed"] = f"step {e.step} ({e.why})"
        res["failed_log"] = str(e.log.relative_to(work))
        print(f"cluster rtl {p['point']}: FAIL at {e.step} ({e.why}); last {TAIL} lines of {e.log}:\n{tail(e.log)}",
              flush=True)
        if (work / "plain").is_dir() or (work / "macro").is_dir():
            res["checks"] = run_checks(work, p, ms) if (work / "bundle").is_dir() else {}
    except Exception as e:  # noqa: BLE001 - recorded as the run's failure, the zip and the clean still done
        res["failed"] = f"driver: {e!r}"
        print(f"cluster rtl {p['point']}: FAIL in the driver: {e!r}", flush=True)
    finally:
        res["questa"] = questa_version()
        res["seconds"] = {**steps.times, "total": round(time.monotonic() - t0, 1)}
        res["date"] = dt.datetime.now().isoformat(timespec="seconds")
        try:
            drop_wlf(res)
        except OSError as e:
            print(f"  could not delete vsim.wlf: {e!r}", flush=True)
        try:
            pack_run(work, p, res)
        finally:
            shutil.rmtree(work, ignore_errors=True)
            clean = subprocess.run(["bash", "-c", "make clean-vsim clean-generated"], cwd=TB_DIR, env=host_env(),
                                   stdin=subprocess.DEVNULL, capture_output=True, text=True,
                                   timeout=TIMEOUT["clean"], check=False)
            st = git(SC, "status", "--porcelain").stdout.strip()
            print(f"  cleaned: {work} deleted; snax_cluster make clean-vsim clean-generated exit {clean.returncode}"
                  + (f"; snax_cluster not clean after it:\n{st}" if st else "; snax_cluster clean"), flush=True)
            if (TMP.is_dir() and not any(TMP.iterdir())):
                TMP.rmdir()
    summary(p, res)
    return 0 if res["status"] == "PASS" else 1


def pack_run(work: Path, p: dict, res: dict) -> None:
    """Under rtl/ of sim/runs/cluster/nangate45/<point>.zip; the zip's other members (syn/, gls/) kept."""
    z = RUN_ZIPS / f"{p['point']}.zip"
    keep = {"memories.json": work / "memories.json"}
    for f in ("mem.json", "tc_sram_impl.sv", "sram_models.f"):
        keep[f] = work / "mem" / f
    for r in ("plain", "macro"):
        for f in ("snax-forge-vsim.txt", "vlog.log", "vopt.log"):
            keep[f"{r}/{f}"] = work / r / f
    for f in ("vsim.txt", "obs_log.txt", "quiet.do", "vsim_cmd.sh"):
        keep[f"quiet/{f}"] = work / "quiet" / f
    keep["gvsoc/energy.json"] = work / "gvsoc" / "energy.json"
    new = {f"rtl/{k}": v.read_bytes() for k, v in keep.items() if v.is_file()}
    new.update({f"rtl/logs/{k}": v.read_bytes() for k, v in arc.files_of(work / "logs").items()})
    new["rtl/check.json"] = (json.dumps(res, indent=2) + "\n").encode()
    old = {k: v for k, v in arc.read_all(z).items() if not k.startswith("rtl/")}
    arc.write(z, {**old, **new})
    res["zip"] = str(z.relative_to(ROOT))
    print(f"  packed {res['zip']} ({len(new)} members under rtl/)", flush=True)


def summary(p: dict, res: dict) -> None:
    c = res.get("checks", {})
    cyc, sr = c.get("cycles", {}), c.get("srams", {})
    n_macros = len(sr.get("got", {}))
    line = (f"cluster rtl {p['point']}: {res['status']}, {cyc.get('macro')} cycles (plain {cyc.get('plain')}), "
            f"{sr.get('lines', 0)} tc_sram_impl on {n_macros} macros")
    if res["status"] != "PASS":
        line += f"; failed: {res['failed']}"
    print(line, flush=True)
    if res.get("failed_tail"):
        print(f"  last {TAIL} lines of {res['failed_log']}:\n{res['failed_tail']}", flush=True)
    qw = c.get("quiet_windows", {})
    if qw:
        print(f"  quiet windows (reported): {qw.get('status')}, span {qw.get('quiet_span')} on the RTL, "
              f"{qw.get('gvsoc_span')} on SNAX-GVSoC; default build {qw.get('default_cycles')} cycles", flush=True)
    for k, v in c.items():
        if v.get("status") != "PASS" and k != "quiet_windows":
            how = "reported" if v.get("gate", True) is False else "gate"
            skip = {"status", "gate", "windows", "rows", "tail"}
            print(f"  {k} ({how}): {json.dumps({x: y for x, y in v.items() if x not in skip})}", flush=True)


class Stop(Exception):
    """The syn step stops before DC (a check failed); the message says why."""


def _sigterm(signum, frame):   # a watchdog's TERM still runs the cleanup (finally blocks)
    raise SystemExit(f"terminated by signal {signum}")


def twin_rtl_changes(tz: Path) -> str | None:
    """Why the twin's netlist is not of this snax_cluster's RTL: the RTL files changed between the snax_cluster
    commit its DC run read (tech.json) and HEAD, as gls and pwr check them (rtl_changes); None when none (X139)."""
    commit = json.loads(arc.read(tz, "tech.json"))["resolved"]["cluster"]["snax_cluster_commit"]
    changed = rtl_changes(commit)
    if not changed:
        return None
    return f"snax_cluster changed RTL since its netlist's commit {commit[:12]}: {changed[:5]}"


def adopt(p: dict, step1: Path) -> bool:
    """X105: the point takes its twin's netlist (points.json's netlist_of) when the twin's syn run has one and the
    two bundles' hardware is byte-equal; syn/adopted.json in the point's run zip records it. False (and any
    earlier record dropped) when it cannot: the point is then synthesized on its own."""
    point, twin = p["point"], p["netlist_of"]
    if clock_of(twin) != clock_of(point):
        print(f"cluster syn {point}: not adopting {twin}'s netlist (made for {clock_of(twin)} ns, the point is for "
              f"{clock_of(point)} ns); synthesized on its own", flush=True)
        return False
    tz = synpy.run_zip(TECH, twin, clock_of(twin))
    why = None if arc.has(tz, NETLIST) else f"no netlist in {tz.relative_to(ROOT)}"
    diff = [] if why else adoption_diff(point, twin)
    if diff:
        why = f"the hardware differs: {diff[:5]}"
    if not why and (changed := twin_rtl_changes(tz)):
        why = changed
    members = arc.read_all(step1)
    if why:
        print(f"cluster syn {point}: not adopting {twin}'s netlist ({why}); synthesized on its own", flush=True)
        if ADOPTED in members:
            arc.write(step1, {k: v for k, v in members.items() if k != ADOPTED})
        return False
    rec = {"point": point, "netlist_of": twin, "netlist_sha256": hashlib.sha256(arc.read(tz, NETLIST)).hexdigest(),
           "hardware_members": len(check.hardware(arc.read_all(RTL_ZIPS / f"{point}.zip"))),
           "date": dt.datetime.now().isoformat(timespec="seconds")}
    arc.write(step1, {**members, ADOPTED: (json.dumps(rec, indent=2) + "\n").encode()})
    print(f"cluster syn {point}: PASS, adopts {twin}'s netlist ({rec['netlist_sha256'][:12]}; "
          f"{rec['hardware_members']} hardware files equal); no DC", flush=True)
    return True


def syn(p: dict, images: dict, args) -> int:
    signal.signal(signal.SIGTERM, _sigterm)
    repos = check_repos(args.allow_branch)
    images = {**images, "snax_forge_id": image_id(images["snax_forge"]),
              "snax_cluster_id": image_id(images["snax_cluster"])}
    step1 = RUN_ZIPS / f"{p['point']}.zip"
    if not arc.has(step1, "rtl/tc_sram_impl.sv"):
        sys.exit(f"no rtl/tc_sram_impl.sv in {step1.relative_to(ROOT)}: run pixi run cluster rtl {p['point']} first")
    synpy.use_source("cluster")
    if p.get("netlist_of") and adopt(p, step1):
        return 0
    tech = synpy.load_tech(TECH)
    res = synpy.resolve(tech)
    dc = os.environ.get("DC_SHELL", "dc_shell")
    if shutil.which(dc) is None:
        sys.exit(f"'{dc}' not found: load Design Compiler or set DC_SHELL")
    if not Path(res["lib_db"]).is_file():
        sys.exit(f"no library at {res['lib_db']}")
    res["lib_md5"] = synpy.md5_of(Path(res["lib_db"]))
    sargs = SimpleNamespace(clock=clock_of(p["point"]), cores=min(args.cores, DC_MAX_CORES), sdf=False)
    point = p["point"]
    rdir = synpy.run_dir(TECH, point, sargs.clock)
    work = TMP / point
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    print(f"cluster syn {point}: snax_cluster {repos['snax_cluster'][:12]} ({repos['snax_cluster_branch']}), "
          f"snax-forge {repos['snax_forge'][:12]}, --cores {sargs.cores}, clock {sargs.clock} ns; work {work}",
          flush=True)
    steps = Steps(work, images)
    t0 = time.monotonic()
    row, failed, dc_start = None, None, None
    try:
        z, prov = make_bundle(p, images, repos, steps)
        unpack(z, work)
        cfg = work / "bundle" / "snax_forge.hjson"
        q = shlex.quote
        steps.image("rtl-gen", "snax_cluster", TB_DIR,
                    f"make clean-generated clean-syn\nmake rtl-gen CFG_OVERRIDE={q(str(cfg))}", TIMEOUT["rtl-gen"])
        steps.image("clustergen", "snax_cluster", TB_DIR,
                    f"python3 {q(str(SC / 'util' / 'clustergen.py'))} -c {q(str(cfg))} -o {q(str(work))} --memories",
                    TIMEOUT["clustergen"])
        made = mem.make(work / "memories.json", work / "mem", text_only=True)
        impl = work / "mem" / "tc_sram_impl.sv"
        if impl.read_bytes() != arc.read(step1, "rtl/tc_sram_impl.sv"):
            raise Stop(f"{impl} differs from step 1's rtl/tc_sram_impl.sv in {step1.relative_to(ROOT)}")
        print("  tc_sram_impl.sv               equals step 1's", flush=True)
        macros = [m["name"] for m in made["macros"]]
        if sorted(macros) != sorted(p["srams"]):
            raise Stop(f"the list's macros {macros} are not points.json's srams {sorted(p['srams'])}")
        steps.image("gen-syn", "snax_cluster", TB_DIR,
                    f"make gen-syn CFG_OVERRIDE={q(str(cfg))} SRAM_IMPL={q(str(impl))}", TIMEOUT["gen-syn"])
        if not SYN_FLIST.is_file():
            raise Stop(f"gen-syn wrote no {SYN_FLIST}")
        flist = SYN_FLIST.read_text()
        if str(impl) not in flist:
            raise Stop(f"{SYN_FLIST} does not read {impl}")

        syn_env = synpy.dc_env(tech, res, point, sargs)
        syn_env.pop("SYN_FILELIST")
        dbs = [rdir / "macros" / f"{m}.db" for m in macros]
        db_ok, db_rows = check.db_check({m: arc.read(Path(ram_zip(m)), f"{m}.db") for m in macros})
        if not db_ok:                                      # NB (X107): DC links the lstp macros only
            raise Stop(f"a macro's .db is not the lstp one: {db_rows}")
        print("  macros' .db                   the lstp ones (" + ", ".join(f"{m} {r['sha256'][:12]}"
                                                                         for m, r in db_rows.items()) + ")", flush=True)
        syn_env.update({"SYN_FLIST_TCL": str(rdir / "syn_flist.tcl"), "SYN_TOP": synpy.SOURCES["cluster"]["top"],
                        "SYN_EXTRA_SDC": str(rdir / "cluster.sdc"), "SYN_POST_TCL": str(CHECK_TCL),
                        "SYN_RAM_DBS": " ".join(str(d) for d in dbs),
                        "SYN_IGNORE_LOAD": "1"})   # the cores asked for, whatever the host's load (UIO-231)
        clk_gate = syn_settings(p).get("clk_gate", False)
        if clk_gate:                                       # dc_syn.tcl's CLK_GATE_ENABLE
            syn_env["SYN_CLK_GATE_ENABLE"] = "1"
        print(f"  clock gating                 {'on (SYN_CLK_GATE_ENABLE=1)' if clk_gate else 'off'}", flush=True)

        def prepare() -> None:
            (rdir / "syn_flist.tcl").write_text(flist)
            shutil.copy(SDC, rdir / "cluster.sdc")
            shutil.copy(impl, rdir / "tc_sram_impl.sv")
            (rdir / "macros").mkdir()
            for m, d in zip(macros, dbs):
                d.write_bytes(arc.read(Path(ram_zip(m)), f"{m}.db"))

        def write_tree() -> None:
            rpt = rdir / "reports" / "area_hierarchy.rpt"
            if rpt.is_file():
                lines = tree.tree(tree.parse(rpt.read_text(errors="replace")), TREE_DEPTH)
                (rdir / "tree.txt").write_text("".join(f"{ln}\n" for ln in lines))

        cmd = [dc, "-f", str(synpy.SCRIPT), "-output_log_file", "logs/dc_shell.log"]
        print(f"  DC: {rdir.relative_to(ROOT)}, follow with: tail -f {rdir / 'logs' / 'dc_stdout.log'}", flush=True)
        t_dc, dc_start = time.monotonic(), time.time()
        rc = synpy.run_dc(point, TECH, rdir, cmd, syn_env, sargs.clock, prepare)
        steps.times["dc"] = round(time.monotonic() - t_dc, 1)
        cluster_info = {"point": point, "recipe": p["recipe"], "W": p["W"], "sets": p.get("sets", []),
                        "snax_forge_commit": repos["snax_forge"], "snax_cluster_commit": repos["snax_cluster"],
                        "snax_cluster_on_main": repos["snax_cluster_on_main"], "images": images,
                        "bundle_zip": str(z.relative_to(ROOT)), "elf_sha256": prov["elf_sha256"],
                        "srams": p["srams"], "macros": macros, "macro_db": db_rows, "syn": syn_settings(p),
                        "step_seconds": steps.times}
        row = synpy.finish_run(point, rdir, tech, res, sargs, syn_env, rc, {"ram": None, "cluster": cluster_info},
                               before_pack=write_tree)
        synpy.write_summary(tech, [row])
    except StepFailed as e:
        failed = f"step {e.step} ({e.why})"
        print(f"cluster syn {point}: FAIL at {e.step} ({e.why}); last {TAIL} lines of {e.log}:\n{tail(e.log)}",
              flush=True)
    except Stop as e:
        failed = str(e)
        print(f"cluster syn {point}: FAIL: {e}", flush=True)
    except Exception as e:  # noqa: BLE001 - recorded as the run's failure; the cleanup below still runs
        failed = f"driver: {e!r}"
        print(f"cluster syn {point}: FAIL in the driver: {e!r}", flush=True)
    finally:
        # Each step on its own, so one that fails does not skip the rest (a stopped run left the rest undone).
        try:
            unfinished(rdir, synpy.run_zip(TECH, point, sargs.clock), dc_start)
        except Exception as e:  # noqa: BLE001
            print(f"  could not pack or remove {rdir}: {e!r}", flush=True)
        shutil.rmtree(work, ignore_errors=True)
        try:
            clean = subprocess.run(["bash", "-c", "make clean-syn clean-generated"], cwd=TB_DIR, env=host_env(),
                                   stdin=subprocess.DEVNULL, capture_output=True, text=True,
                                   timeout=TIMEOUT["clean"], check=False)
            st = git(SC, "status", "--porcelain").stdout.strip()
            print(f"  cleaned: {work} deleted; snax_cluster make clean-syn clean-generated exit {clean.returncode}"
                  + (f"; snax_cluster not clean after it:\n{st}" if st else "; snax_cluster clean"), flush=True)
        except Exception as e:  # noqa: BLE001
            print(f"  snax_cluster's clean failed: {e!r}", flush=True)
        if TMP.is_dir() and not any(TMP.iterdir()):
            TMP.rmdir()
    total = time.monotonic() - t0
    if row is None:
        print(f"cluster syn {point}: FAIL: {failed or 'stopped'} ({total:.0f} s)", flush=True)
        return 1
    print(f"cluster syn {point}: {row['status']}, area {row['area_um2']} um2 (macros {row['macro_um2']} um2: "
          f"{row['macros']}), slack {row['slack_ns']} ns, errors {row['errors']}; DC {steps.times.get('dc', 0):.0f} s, "
          f"total {total:.0f} s", flush=True)
    return 0 if row["status"].startswith("ok") else 1


def unfinished(rdir: Path, z: Path, dc_start: float | None) -> None:
    """A run folder left after the step: pack it (its DC logs kept) when finish_run did not write the zip
    after DC started; otherwise finish_run's zip is the run's and only the folder's remnants go."""
    if not rdir.is_dir():
        return
    if dc_start is not None and z.is_file() and z.stat().st_mtime >= dc_start:
        shutil.rmtree(rdir)
        print(f"  removed what was left of {rdir.relative_to(ROOT)} ({z.relative_to(ROOT)} written by the run)", flush=True)
        return
    synpy.pack_run(rdir)
    print(f"  packed the unfinished run into {z.relative_to(ROOT)}", flush=True)


def ram_zip(name: str) -> Path:
    import ram  # noqa: PLC0415  ram/ram.py: the macros' zips
    return ram.macro_zip(name)


# ---------------------------------------------------------------- gls (step 3)
def rtl_changes(old: str) -> list[str]:
    """The files changed between the netlist's snax_cluster commit and HEAD that can change the RTL (RTL_PATHS,
    all but Makefiles, .mk and docs)."""
    done = git(SC, "diff", "--name-only", old, "HEAD", "--", *RTL_PATHS)
    if done.returncode:
        sys.exit(f"git diff {old[:12]} HEAD in {SC}: {done.stderr.strip()}")
    return [f for f in done.stdout.split() if not NOT_RTL.search(f)]


ELAPSED = re.compile(r"Elapsed time: (\d+):(\d+):(\d+)")


def elapsed(text: str, needle: str | None = None) -> int | None:
    """Questa's `Elapsed time: h:mm:ss` in seconds: of the tool call whose text holds `needle` (vlog.log holds one
    call per Start time), or the last one."""
    calls = text.split("Start time:")
    if needle is not None:
        calls = [c for c in calls if needle in c]
    for c in reversed(calls):
        if (m := ELAPSED.search(c)):
            return int(m.group(1)) * 3600 + int(m.group(2)) * 60 + int(m.group(3))
    return None


def swap_check(vopt: str, vlog: str, run: str, netlist: Path, cell_names: set[str],
               top: str = WRAPPER) -> dict:
    """The netlist took the RTL's place: vopt loaded the wrapper (top) and cells from the gls library with
    +initreg+0 and +acc=n, vlog compiled the netlist, the run printed no [tc_sram_impl] (the RTL tc_sram_impl gone)."""
    loaded = re.findall(r"^-- Loading module (?:(\S+)\.)?(\w+)\s*$", vopt, re.M)
    wrapper = sorted({lib or "(work)" for lib, m in loaded if m == top})
    from_gls = {m for lib, m in loaded if lib and lib.endswith("gls")}
    cmd = next((ln.strip() for ln in vopt.splitlines() if ln.lstrip().startswith("vopt ")), "")
    c = {"wrapper_from": wrapper, "cells_loaded": len(from_gls & cell_names),
         "netlist_modules_loaded": len(from_gls - cell_names), "vopt_command": cmd,
         "initreg0": "+initreg+0" in cmd, "acc_n": "+acc=n" in cmd,
         "netlist_compiled": str(netlist) in vlog, "tc_sram_impl_prints": check.sram_lines(run)}
    c["status"] = "PASS" if (len(wrapper) == 1 and wrapper[0].endswith("gls") and c["cells_loaded"] > 0
                             and c["initreg0"] and c["acc_n"] and c["netlist_compiled"]
                             and c["tc_sram_impl_prints"] == 0) else "FAIL"
    return c


def gls_checks(work: Path, p: dict, rtl_res: dict, rtl_run: str, netlist: Path, cell_names: set[str]) -> dict:
    g = work / "gls"
    run = (g / "snax-forge-vsim.txt").read_text(errors="replace") if (g / "snax-forge-vsim.txt").is_file() else ""
    vopt = (g / "vopt.log").read_text(errors="replace") if (g / "vopt.log").is_file() else ""
    vlog = (g / "vlog.log").read_text(errors="replace") if (g / "vlog.log").is_file() else ""
    c = {}
    expected = (work / "bundle" / "forge_expected.txt").read_text()
    ok, notes = check.data_compare(expected, rtl_run, run) if run else (False, ["no run output"])
    c["data"] = {"status": "PASS" if ok else "FAIL", "notes": notes}
    want = rtl_res["checks"]["cycles"]["macro"]
    got = check.parse(run)["cycles"]
    ok, notes, rows = check.timing_compare(rtl_run, run) if run else (False, ["no run output"], [])
    c["cycles"] = {"status": "PASS" if ok else "FAIL", "gls": got, "rtl": want, "pct": check.TIMING_PCT,
                   "notes": notes, "rows": rows}
    c["swap"] = swap_check(vopt, vlog, run, netlist, cell_names)
    succ = {"gls": check.success(run), "rtl": check.success(rtl_run)}
    c["success"] = {"status": "PASS" if all(succ.values()) else "FAIL", **succ}
    # reported, not gates: D123 against SNAX-GVSoC (the rtl step's gate) and the RAMCOUNT comparison
    ok, notes = check.compare(expected, run) if run else (False, ["no run output"])
    c["d123"] = {"status": "PASS" if ok else "FAIL", "gate": False, "notes": notes}
    ok, notes, extra = check.ram_compare(rtl_run, run, p["srams"])
    c["ramcount"] = {"status": "PASS" if ok else "FAIL", "gate": False, "notes": notes,
                     "lines": len(check.ramcounts(run)),
                     "extra_writes": [e for e in extra if "rtl_writes" in e],
                     "extra_reads": [e for e in extra if "rtl_reads" in e],
                     "gls": check.ramcounts(run), "rtl": check.ramcounts(rtl_run)}
    return c


def gates_failed(checks: dict) -> list[str]:
    """The gls checks that fail the step: every check but those marked gate False."""
    return [k for k, v in checks.items() if v.get("gate", True) and v["status"] != "PASS"]


def gls(p: dict, images: dict, args) -> int:
    signal.signal(signal.SIGTERM, _sigterm)
    repos = check_repos(args.allow_branch)
    images = {**images, "snax_forge_id": image_id(images["snax_forge"]),
              "snax_cluster_id": image_id(images["snax_cluster"])}
    point = p["point"]
    step1 = RUN_ZIPS / f"{point}.zip"
    for m in ("rtl/check.json", "rtl/tc_sram_impl.sv", "rtl/macro/snax-forge-vsim.txt"):
        if not arc.has(step1, m):
            sys.exit(f"no {m} in {step1.relative_to(ROOT)}: run pixi run cluster rtl {point} first")
    rtl_res = json.loads(arc.read(step1, "rtl/check.json"))
    if rtl_res.get("status") != "PASS":
        sys.exit(f"step 1 of {point} is {rtl_res.get('status')} ({step1.relative_to(ROOT)}), not PASS")
    rtl_run = arc.read_text(step1, "rtl/macro/snax-forge-vsim.txt")
    synpy.use_source("cluster")     # run_zip's folder is the source's
    of = netlist_point(point)
    synz = synpy.run_zip(TECH, of, clock_of(of))
    if not arc.has(synz, NETLIST):
        sys.exit(f"no {NETLIST} in {synz.relative_to(ROOT)}: run pixi run cluster syn {of} first")
    dc = json.loads(arc.read(synz, "tech.json"))["resolved"]["cluster"]
    z = RTL_ZIPS / f"{point}.zip"
    prov = json.loads(arc.read(z, "provenance.json"))
    shas = {"bundle": prov["elf_sha256"], "step 1": rtl_res["bundle"]["elf_sha256"]}
    if of == point:
        shas["step 2"] = dc["elf_sha256"]
    elif diff := adoption_diff(point, of):
        sys.exit(f"{point} adopts {of}'s netlist but their hardware differs: {diff[:5]}")
    if len(set(shas.values())) != 1:
        sys.exit(f"the ELF differs between the bundle zip and the steps: {shas}")
    changed = rtl_changes(dc["snax_cluster_commit"])
    if changed:
        sys.exit(f"snax_cluster changed RTL between the netlist's commit {dc['snax_cluster_commit'][:12]} and HEAD "
                 f"{repos['snax_cluster'][:12]}; the netlist is not of the testbench's RTL:\n  " + "\n  ".join(changed))
    import pwr  # noqa: PLC0415  sim/pwr.py: the cell models' rule (CELL_MODELS beside the .db)
    cells = pwr.cell_model(TECH)
    if not cells.is_file():
        sys.exit(f"no cell models at {cells}")
    cell_names = set(re.findall(r"^\s*module\s+(\w+)", cells.read_text(errors="replace"), re.M))
    work = TMP / point
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    print(f"cluster gls {point}: snax_cluster {repos['snax_cluster'][:12]} ({repos['snax_cluster_branch']}), netlist "
          f"of {dc['snax_cluster_commit'][:12]} (no RTL change between), snax-forge {repos['snax_forge'][:12]} "
          f"(bundle of {prov['snax_forge_commit'][:12]}, reused); work {work}", flush=True)
    steps = Steps(work, images)
    t0 = time.monotonic()
    res = {"point": point, "tech": TECH, "status": "FAIL", "failed": None,
           "snax_cluster_commit": repos["snax_cluster"], "snax_cluster_branch": repos["snax_cluster_branch"],
           "snax_cluster_on_main": repos["snax_cluster_on_main"],
           "netlist_snax_cluster_commit": dc["snax_cluster_commit"],
           "snax_forge_commit": repos["snax_forge"], "bundle_snax_forge_commit": prov["snax_forge_commit"],
           "netlist": {"zip": str(synz.relative_to(ROOT)), "member": NETLIST, "of": of,
                       "sha256": hashlib.sha256(arc.read(synz, NETLIST)).hexdigest()},
           "cells": str(cells), "elf_sha256": prov["elf_sha256"],
           "rtl_check": f"{step1.relative_to(ROOT)}:rtl/check.json",
           "images": {k: images[k] for k in ("snax_cluster", "snax_cluster_id")}}
    try:
        unpack(z, work)
        netlist = work / "netlist" / Path(NETLIST).name
        netlist.parent.mkdir()
        netlist.write_bytes(arc.read(synz, NETLIST))
        cfg, elf = work / "bundle" / "snax_forge.hjson", work / "sw" / "forge.elf"
        q = shlex.quote
        steps.image("rtl-gen", "snax_cluster", TB_DIR,
                    f"make clean-generated clean-vsim\nmake rtl-gen CFG_OVERRIDE={q(str(cfg))}", TIMEOUT["rtl-gen"])
        steps.image("clustergen", "snax_cluster", TB_DIR,
                    f"python3 {q(str(SC / 'util' / 'clustergen.py'))} -c {q(str(cfg))} -o {q(str(work))} --memories",
                    TIMEOUT["clustergen"])
        made = mem.make(work / "memories.json", work / "mem")
        impl = work / "mem" / "tc_sram_impl.sv"
        if impl.read_bytes() != arc.read(step1, "rtl/tc_sram_impl.sv"):
            raise Stop(f"{impl} differs from step 1's rtl/tc_sram_impl.sv in {step1.relative_to(ROOT)}")
        print("  tc_sram_impl.sv               equals step 1's; " + "; ".join(
            f"{m['name']} ({'cached' if m.get('cached') else 'made'})" for m in made["macros"]), flush=True)
        opts = (f" SRAM_IMPL={q(str(impl))} SRAM_MODELS={q(str(work / 'mem' / 'sram_models.f'))}"
                f" SIM_TYPE=gate_level_sim GLS_NETLIST={q(str(netlist))} GLS_CELLS={q(str(cells))}")
        watch = [("vlog", str(netlist), "vlog netlist"), ("vlog", str(cells), "vlog cells"),  # vopt: its tool
                 ("vsim", "compile.vsim.tcl", "vsim compile"), ("vsim", "tb_bin_opt", "vsim run")]
        (work / "gls").mkdir()
        (TB_DIR / RUN_LOG).unlink(missing_ok=True)
        try:
            steps.image("gls_vsim_preparation", "snax_cluster", TB_DIR,
                        f"make vsim_preparation CFG_OVERRIDE={q(str(cfg))}{opts}", GLS_TIMEOUT["gls_vsim_preparation"])
            steps.host("gls_snax-forge-sim", TB_DIR, f"make snax-forge-sim SIM=vsim CFG_OVERRIDE={q(str(cfg))}{opts}",
                       GLS_TIMEOUT["gls_snax-forge-sim"], watch)
            steps.host("gls_snax-forge-run", TB_DIR,
                       f"make snax-forge-run SIM=vsim CFG_OVERRIDE={q(str(cfg))} ELF={q(str(elf))}{opts}",
                       GLS_TIMEOUT["gls_snax-forge-run"], watch)
        finally:
            if (TB_DIR / RUN_LOG).is_file():
                shutil.copy(TB_DIR / RUN_LOG, work / "gls" / "snax-forge-vsim.txt")
            for f in ("vlog.log", "vopt.log"):
                if (TB_DIR / "work-vsim" / f).is_file():
                    shutil.copy(TB_DIR / "work-vsim" / f, work / "gls" / f)
            res["questa_elapsed_s"] = {
                "vlog_netlist": elapsed(_text(work / "gls" / "vlog.log"), str(netlist)),
                "vopt": elapsed(_text(work / "gls" / "vopt.log")),
                "run": elapsed(_text(work / "gls" / "snax-forge-vsim.txt"))}
        res["checks"] = gls_checks(work, p, rtl_res, rtl_run, netlist, cell_names)
        # the netlist's one write at time 0 per macro, allowed by the check (PITFALLS Q8, Q14)
        res["ram_extra_writes"] = res["checks"]["ramcount"]["extra_writes"]
        res["ram_extra_reads"] = res["checks"]["ramcount"]["extra_reads"]    # the gated netlist's, Q14
        bad = gates_failed(res["checks"])
        res["status"] = "PASS" if not bad else "FAIL"
        res["failed"] = ", ".join(bad) or None
        if bad:
            log = work / "gls" / ("vopt.log" if bad[0] == "swap" and not res["checks"]["swap"]["wrapper_from"]
                                  else "snax-forge-vsim.txt")
            res["failed_log"], res["failed_tail"] = str(log.relative_to(work)), tail(log)
    except StepFailed as e:
        res["failed"] = f"step {e.step} ({e.why})"
        res["failed_log"] = str(e.log.relative_to(work))
        print(f"cluster gls {point}: FAIL at {e.step} ({e.why}); last {TAIL} lines of {e.log}:\n{tail(e.log)}",
              flush=True)
        if (work / "gls" / "snax-forge-vsim.txt").is_file():
            res["checks"] = gls_checks(work, p, rtl_res, rtl_run, work / "netlist" / Path(NETLIST).name, cell_names)
    except Stop as e:
        res["failed"] = str(e)
        print(f"cluster gls {point}: FAIL: {e}", flush=True)
    except Exception as e:  # noqa: BLE001 - recorded as the run's failure, the zip and the clean still done
        res["failed"] = f"driver: {e!r}"
        print(f"cluster gls {point}: FAIL in the driver: {e!r}", flush=True)
    finally:
        res["questa"] = questa_version()
        res["seconds"] = {**steps.times, "total": round(time.monotonic() - t0, 1)}
        res["memory"] = steps.peaks
        res["date"] = dt.datetime.now().isoformat(timespec="seconds")
        try:
            drop_wlf(res)
        except OSError as e:
            print(f"  could not delete vsim.wlf: {e!r}", flush=True)
        try:
            pack_gls(work, point, res)
        except Exception as e:  # noqa: BLE001
            print(f"  could not pack gls/ of {step1.relative_to(ROOT)}: {e!r}", flush=True)
        shutil.rmtree(work, ignore_errors=True)
        try:
            clean = subprocess.run(["bash", "-c", "make clean-vsim clean-generated"], cwd=TB_DIR, env=host_env(),
                                   stdin=subprocess.DEVNULL, capture_output=True, text=True,
                                   timeout=TIMEOUT["clean"], check=False)
            st = git(SC, "status", "--porcelain").stdout.strip()
            print(f"  cleaned: {work} deleted; snax_cluster make clean-vsim clean-generated exit {clean.returncode}"
                  + (f"; snax_cluster not clean after it:\n{st}" if st else "; snax_cluster clean"), flush=True)
        except Exception as e:  # noqa: BLE001
            print(f"  snax_cluster's clean failed: {e!r}", flush=True)
        if TMP.is_dir() and not any(TMP.iterdir()):
            TMP.rmdir()
    gls_summary(point, res)
    return 0 if res["status"] == "PASS" else 1


def drop_wlf(res: dict) -> None:
    """VSIM_FLAGS' `log -r /*` writes vsim.wlf beside snax_cluster's Makefile: scratch, its size recorded in
    the run's check.json, then deleted (clean-vsim deletes it too; this does not rest on that)."""
    f = TB_DIR / "vsim.wlf"
    if f.is_file():
        res["wlf_bytes"] = f.stat().st_size
        f.unlink()
        print(f"  deleted {f} ({res['wlf_bytes'] / 1e6:.1f} MB)", flush=True)


def _text(f: Path) -> str:
    return f.read_text(errors="replace") if f.is_file() else ""


def pack_gls(work: Path, point: str, res: dict) -> None:
    """Under gls/ of sim/runs/cluster/nangate45/<point>.zip; the zip's other members (rtl/) kept."""
    z = RUN_ZIPS / f"{point}.zip"
    new = {f"gls/{f}": (work / "gls" / f).read_bytes() for f in ("snax-forge-vsim.txt", "vlog.log", "vopt.log")
           if (work / "gls" / f).is_file()}
    if (work / "logs").is_dir():
        new.update({f"gls/logs/{k}": v.read_bytes() for k, v in arc.files_of(work / "logs").items()})
    new["gls/check.json"] = (json.dumps(res, indent=2) + "\n").encode()
    old = {k: v for k, v in arc.read_all(z).items() if not k.startswith("gls/")}
    arc.write(z, {**old, **new})
    res["zip"] = str(z.relative_to(ROOT))
    print(f"  packed {res['zip']} ({len(new)} members under gls/)", flush=True)


def gls_summary(point: str, res: dict) -> None:
    c = res.get("checks", {})
    cyc, sw, rc = c.get("cycles", {}), c.get("swap", {}), c.get("ramcount", {})
    line = (f"cluster gls {point}: {res['status']}, {cyc.get('gls')} cycles (rtl {cyc.get('rtl')}), netlist swap "
            f"{'ok' if sw.get('status') == 'PASS' else 'FAIL'}, "
            + check.ram_summary(rc.get("lines", 0), rc.get("status") == "PASS",
                                rc.get("extra_writes", []) + rc.get("extra_reads", [])))
    if res["status"] != "PASS":
        line += f"; failed: {res['failed']}"
    print(line, flush=True)
    if res.get("failed_tail"):
        print(f"  last {TAIL} lines of {res['failed_log']}:\n{res['failed_tail']}", flush=True)
    for k, v in c.items():
        if v.get("status") != "PASS":
            skip = {"status", "gate"} | ({"gls", "rtl"} if k == "ramcount" else set())
            how = "reported" if v.get("gate", True) is False else "gate"
            print(f"  {k} ({how}): {json.dumps({x: y for x, y in v.items() if x not in skip})}", flush=True)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("rtl", help="step 1: RTL with the memory macros, against the plain RTL")
    r.add_argument("point")
    r.add_argument("--allow-branch", action="store_true", help="snax_cluster's HEAD need not be on origin/main")
    s = sub.add_parser("syn", help="step 2: DC on the whole cluster")
    s.add_argument("point")
    s.add_argument("--cores", type=int, default=16, help="DC's cores (default 16)")
    s.add_argument("--allow-branch", action="store_true", help="snax_cluster's HEAD need not be on origin/main")
    g = sub.add_parser("gls", help="step 3: step 2's netlist in step 1's testbench")
    g.add_argument("point")
    g.add_argument("--allow-branch", action="store_true", help="snax_cluster's HEAD need not be on origin/main")
    w = sub.add_parser("pwr", help="step 4: the quiet build on the netlist, one SAIF per program section, then PT per "
                                   "window (cluster/power.py)")
    w.add_argument("point")
    w.add_argument("--cores", type=int, default=16, help="PT's threads (default 16, lowered to the free cores)")
    w.add_argument("--again", action="store_true", help="run part 1 again even when pwr/check.json is current")
    w.add_argument("--time-based", action="store_true",
                   help="part 1 again into pwr_time/ keeping each window's VCD cut, then PT in time-based mode on the "
                        "cuts into pt_time/ and power_reports_time/; the averaged results are left as they are")
    w.add_argument("--recheck", action="store_true",
                   help="with --time-based: part 2's checks again from what it packed, with no Questa and no PT")
    w.add_argument("--allow-branch", action="store_true", help="snax_cluster's HEAD need not be on origin/main")
    e = sub.add_parser("ge", help="the point's energy run on SNAX-GVSoC alone (rtl's flow --energy), into ge/<point>.json")
    e.add_argument("point")
    e.add_argument("--allow-branch", action="store_true", help="snax_cluster's HEAD need not be on origin/main")
    a = ap.parse_args()
    images, p = load(a.point)
    if a.cmd == "pwr":
        import power  # noqa: PLC0415  cluster/power.py (it imports this file as the module cluster)
        return power.main(p, images, a)
    return {"rtl": rtl, "syn": syn, "gls": gls, "ge": ge}[a.cmd](p, images, a)


if __name__ == "__main__":
    sys.exit(main())
