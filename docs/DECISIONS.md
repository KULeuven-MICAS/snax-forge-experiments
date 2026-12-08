# Decisions

What this repository has settled: one entry per live choice, in its current form. Flows are in [`TOOL.md`](TOOL.md), the folder READMEs and [`power.md`](power.md); the tables in [`cost_tables.md`](cost_tables.md); tool behaviour in [`PITFALLS.md`](PITFALLS.md).

Rules:

- An entry is a choice someone may want to reverse: what was decided, why, and where the detail lives. A change is written into the entry, not chained after it.
- Entries merged into one keep all their numbers in its heading, so a cite of any of them still finds it. A number is never changed or reused; a removed entry's text is in git history.
- A new decision gets the next free number, under its area, and names the run note that found it. Next free number: **X142**.

Retired numbers: X10 (now in X25's heading), X36 (in X37's), X46 (in X64's); X26, X27, X35 and X43 under "Retired" at the end.

## Environment and runs

### X6 — Run folders are kept

- **Decided:** a clean never deletes `syn/runs/` (netlists) or `sim/runs/` (power runs); a rerun replaces only its own points.
- **Why:** power reads DC's netlist with no resynthesis (X7), and a resynthesis can differ (PITFALLS DC3).
- **Where:** `CLAUDE.md`, "Working rules".

### X15 — Python from pixi

- **Decided:** Python 3.11 from the pixi workspace (`pixi run ...`), never the host's `python3`; scripts in files.
- **Why:** the server's `python3` is 3.6; one locked environment.
- **Where:** `pixi.toml`; `TOOL.md`, section 1.

### X16 · X59 — Jobs from free licences, 16 cores

- **Decided:** count free licences (`lmutil lmstat`) before a batch; PT threads = cores // jobs. At most 16 cores (24 on Ryan's word, 8 left free), never every licence: DC `-j 4 --cores 4` (`-j 6` at 24), power `--cores 16 -j 4`, one batch at a time. Cluster runs: X68.
- **Why:** host and licences are shared; a multicore DC run can hold several DC-Expert licences (PITFALLS L4).
- **Where:** `TOOL.md`, section 1; `results/forge/runs/2026-11-10_csyn1_r1.md`.

### X17 — Licence errors are retried once

- **Decided:** a licence failure is retried once; a second is reported.
- **Why:** error -92 was transient (PITFALLS L1).
- **Where:** `syn/syn.py` `run_dc`, `sim/pwr.py`, `cluster/power.py`.

### X51 — Outputs zipped one per point

- **Decided:** each point's bulky outputs are one deterministic zip through `arc/arc.py`, unpacked into `tmp/` one point at a time; `pixi run arc check` ends every round with nothing left over.
- **Why:** the home's file quota is shared; loose outputs took about 116,000 inodes, the zips about 2,500.
- **Where:** `CLAUDE.md`, "Files are zipped"; `results/runs/2026-11-06_arc1_r1.md`.

## Libraries and synthesis

### X1 — Nangate 45 nm

- **Decided:** Nangate 45 nm Open Cell Library (typical, 1.10 V, 25 °C), `--tech nangate45`; the 15 nm library was removed (X88).
- **Why:** open, with CACTI memories at the same node (X47); OSU gscl45nm has 31 cells and broken pin limits.
- **Where:** `syn/tech/nangate45.json`; `results/hls/runs/2026-10-28_step0_libs.md`.

### X2 — Clock 10 ns

- **Decided:** 10 ns on every point; `fmax_mhz` = 1000 / (`clock_ns` − `slack_ns`) is a lower bound.
- **Why:** one clock makes area and energy per cycle comparable; DC never upsizes for speed at 10 ns.
- **Where:** `syn/scripts/constraints.sdc`; `results/hls/runs/2026-10-27_done.md`.
- Amended by X126: a cluster point may name another clock, for CLK1's test of how far a faster clock moves the costs. Amended by X132: recip's pipeline depth is chosen from a timing-only run at 2.5 ns, its char entry still at 10 ns.

### X3 — No wire load; drive and load

- **Decided:** no wire-load model; inputs driven by `INV_X4`, outputs loaded with four `INV_X4` inputs (25.0 fF), max transition 0.25 ns; a run whose `area.rpt` shows a model fails.
- **Why:** the default changes timing and power and survives `auto_wire_load_selection false` (PITFALLS DC1).
- **Where:** `syn/scripts/dc_syn.tcl`; `results/hls/runs/2026-10-28_syn_tech_probe.md`.

### X4 — Units checked

- **Decided:** `constraints.sdc` in ns and fF, scaled by `syn.py`; DC stops when the library's name or units differ from the tech file.
- **Why:** other units put every constraint 1000x off silently (PITFALLS DC2).
- **Where:** `syn/README.md`, "Technologies".

### X5 — Results per technology

- **Decided:** `results/<source>/<tech>/` per technology; only `KEPT_REPORTS` committed.
- **Why:** areas compare only within a library; the kept reports are what the models read.
- **Where:** `syn/README.md`, "What a run leaves".

### X40 — Path-class slacks

- **Decided:** worst in2reg, reg2reg, reg2out, in2out slack into `path_classes.rpt` and `slack_*_ns`.
- **Why:** XLS's points are one combinational stage, which `fmax_mhz` hides.
- **Where:** `syn/README.md`, "Columns".

### X41 — Split only where declared

- **Decided:** split only where the hierarchy declares it: forge (X22), Bambu (`controller_*`, `datapath_*`, glue); Vitis and XLS report totals.
- **Why:** splitting a flat netlist means guessing.
- **Where:** `syn/README.md`, "Columns".

### X69 — No SDF unless asked

- **Decided:** DC writes an SDF only with `syn.py --sdf`.
- **Why:** energy comes from a zero-delay run (X7); nothing reads it.
- **Where:** `syn/syn.py`.

### X79 · X87 · X88 — Clock-gated synthesis is the basis

- **Decided:** `--clk-gate` (`SYN_CLK_GATE_ENABLE`, default 0) runs `clock_gating.tcl` (`latch_posedge` gates, `-minimum_bitwidth 2`) with `compile_ultra -gate_clock`, tags the run `_cg` and its rows `clk_gate` 1. Every source and HWCOST's tables (X83) are gated; ungated twins and the 15 nm library (X1) were removed.
- **Why:** real designs are gated; ungated windows were 46 to 82 % idle clocking, the cluster's energy 2 to 5 times too high; gated, HWCOST's streamers are within −3 to −7 %.
- **Where:** `syn/README.md`, "Clock gating"; `results/cluster/runs/2026-11-13_cg1_r1.md`, `2026-11-15_cg3_r3.md`, `2026-11-15_cg4_r1.md`; `results/runs/2026-11-15_cg6_r1.md`, `_r2.md`, `2026-11-16_cg5_r1.md`, `_r2.md`.

## Power

### X7 — Energy from simulated activity

- **Decided:** a zero-delay Questa run of the mapped netlist (`+nospecify +notimingchecks`, `vopt +initreg+0 +acc=n`), then PrimePower averaged mode with DC's netlist, library and constraints; no resynthesis.
- **Why:** DC's default activity follows structure, not work (PITFALLS DC4); zero delay suits an unplaced netlist and a per-cycle model.
- **Where:** `power.md`; `results/hls/runs/2026-10-29_pwr_step0.md`.

### X8 — Activity through vcd2saif

- **Decided:** the TB dumps a VCD over the window, `vcd2saif` makes the SAIF for PT's `read_saif`, the VCD goes at once; Questa's SAIF is unused.
- **Why:** Questa 2022.4's SAIF is wrong at zero delay (PITFALLS Q4); vcd2saif matches PT's `read_vcd` within 0.1 %.
- **Where:** `power.md`, "Stages"; `results/hls/runs/2026-10-29_pwr_r1.md`.

### X9 — Every SAIF is checked

- **Decided:** T0 + T1 + TX = DURATION (cycles x period) on every driven net, the clock's TC = 2 x cycles; at least 99 % of nets annotated (95 % of driven nets on a cluster); a failure fails the point.
- **Why:** coverage alone passed a defective SAIF.
- **Where:** `sim/pwr.py` `saif_check`; `results/hls/runs/2026-10-29_pwr_r1.md`.

### X11 — Flop energy is clock plus register

- **Decided:** flop energy is always e_clk + e_reg.
- **Why:** PT books a clock edge under register when the output toggles, else under clock (PITFALLS PT3).
- **Where:** `power.md`, "Energy quantities".

### X12 — Vitis's window

- **Decided:** rising edges from the first sampling `ap_start` = 1 to the first sampling `ap_done` = 1; the window runs between the falling edges before them. Other sources: X23, X44, X73.
- **Why:** equals cosim's latency with no offset.
- **Where:** `power.md`, "Stages".

### X13 — Busy-window dynamic energy

- **Decided:** per cycle E_comb and E_flop = E_clk + E_reg + E_seq; per task (E_comb + E_flop) x cycles. No leakage (in `synth_dc.csv`); idle windows only for blocks (X31) and the cluster (X73).
- **Why:** snax-forge's models take dynamic activity per active cycle.
- **Where:** `power.md`, "Energy quantities".

### X18 — No dumps kept

- **Decided:** no VCD, WLF or compiled design kept; the zip holds `tb.json`, the SAIF and PT's reports.
- **Why:** a VCD grows with nets x cycles; the rest rebuilds in seconds.
- **Where:** `power.md`, "Run folder".

### X19 — rand64 stimulus

- **Decided:** full-range int64 from NumPy's `default_rng(0)`, stream by stream in `tb.json` order, then the pins; default HLS task 64 beats (`b64`), every input bit toggling. Expected cycles from cosim's line a x loop_count + b.
- **Why:** energy must not depend on how narrow the test values are.
- **Where:** `power.md`, "Stages"; `results/hls/runs/2026-10-29_pwr_r1.md`.

### X90 — Narrow forge points

- **Decided:** at `types=i8` or `i16` each input is full-range at its dtype (X19's seed), packed num_slc = 64 / bits a word little-endian (snax-forge D142), outputs wrapped to int32 (OP_TYPE); a packed output (D174) is checked whole. The reference runs at the point's dtypes (`forge/query.py point`).
- **Why:** every bit toggles as rand64 at int64 does, and the int32 wrap is what the hardware computes.
- **Where:** `power.md`, "Forge"; `results/runs/2026-11-16_char2_r7.md`.

### X20 · X60 · X74 — Power results

- **Decided:** `power_pt.csv` one row per point, size and seed; `power_pt_modules.csv` one per hierarchical cell (default and n2048 runs); a cluster one per window (`e_win_pj`), from one VCD and one averaged PT session.
- **Why:** the model needs energy per cycle and firing; time-based mode halves clock-pin energy (PITFALLS PT10).
- **Where:** `power.md`, "Energy quantities" and "What is committed"; `results/cluster/runs/2026-11-12_pwr1_r2.md`.

### X25 · X10 — PT the reference, setup check a diagnostic

- **Decided:** PT with simulated activity is the reference, DC's power an early check; `pwr setup-check` prints PT-vs-DC differences and never fails a point (X10's tolerances gone); the wire-load and SAIF checks stay gates.
- **Why:** they agree within 0.02 % on nangate45 and differ only in default-activity propagation (PITFALLS PT2).
- **Where:** `power.md`, "What is committed"; `TOOL.md`, section 4.

### X76 — 1 ns clock read as 10 ns

- **Decided:** each cut VCD's `$timescale 1ps` becomes `10ps`, so snax_cluster's 1 ns run reads as 10 ns.
- **Why:** zero-delay activity does not depend on the period; X9 and PT's clock then hold.
- **Where:** `sim/pwr.py` `vcd_windows`; `results/cluster/runs/2026-11-12_pwr1_r1.md`.

## Memory

### X47 · X100 — SRAM from CACTI 7, lstp cells

- **Decided:** one-port banks, no ECC, from CACTI 7 (`pixi run ram-build`) at 45 nm, itrs-lstp cells and peripherals, weighted to dynamic energy and area; lstp's 1.1 V is Nangate's 1.10 V, so nothing is scaled; a bank's leakage is CACTI's subthreshold plus gate leakage, one value. The itrs-hp table and macros are dropped.
- **Why:** OpenRAM gives one power for read, write and idle; CACTI gives both energies, area and leakage in 0.2 s. An L1 at 100 MHz would use low-standby-power cells: at itrs-hp a 512 x 64 bank leaked 2.33 mW, so 32 banks 0.75 nJ a cycle, more than any design's dynamic energy; at lstp it leaks 0.14 µW with its area and energies within 0.2–4.3 % and a 1.02 ns read.
- **Where:** `ram/README.md`; `results/ram/runs/2026-11-05_ram1_r1.md`, `results/ram/runs/2026-11-26_cost2_r1.md`.

### X48 — SRAM table a lookup

- **Decided:** `ram_table.csv`: depth 32–4096 (step 32) x width 8–256 (step 8), 4,095 rows, never interpolated.
- **Why:** CACTI jumps up to 30 % between neighbours (PITFALLS C5); the best fit misses by 6 %.
- **Where:** `cost_tables.md`, "SRAM banks".

### X49 — Generated SRAM macros

- **Decided:** `pixi run ram lib` writes a Liberty model (pins from `DFF_X1`, `BUF_X4`) and a counting Verilog model (`RAMCOUNT`) with `tc_sram_impl`'s ports; never committed.
- **Why:** CACTI has no Liberty; the table's own numbers add no second model.
- **Where:** `ram/README.md`.

### X50 — Counted memory accesses

- **Decided:** a single point's macros cost counted reads and writes x table energies, plus PT for the rest; clusters: X75.
- **Why:** averaged PT is 12.5 % low on macros (PITFALLS PT7); counters are exact.
- **Where:** `cost_tables.md`, "SRAM banks".

## Cost tables

### X28 — The char source

- **Decided:** `char/points.json`, one catalogue datapath a point; `pixi run char-rtl` runs `gen-block` into `rtl/char/`, refusing a dirty checkout.
- **Why:** a result traces to the RTL synthesized (as X21).
- **Where:** `TOOL.md`; `results/char/README.md`.

### X29 — The block grid

- **Decided:** 27 int64 points: SimdLanes add, mul and the accumulating Mac at W = 1, 8, 32; TreeAccumulate W = 1–32; SerialAccumulate W = 2–32; LinkBuffer D = 1–16 (W = 1), D = 1 at W = 8, 32; beside them X89, X94, X97, X98, X99, X116, X132.
- **Why:** the forms forge uses, enough for a first-order model.
- **Where:** `char/points.json`.

### X30 — A block alone

- **Decided:** `syn.py --source char` synthesizes the block as top (`clock`, async high `reset`), X22's settings, into `char_synth.csv`.
- **Why:** alone equals inside an accelerator within 0.05 %.
- **Where:** `results/char/README.md`; `results/char/runs/2026-11-03_char1_r0.md`.

### X31 — Block windows

- **Decided:** fixed 128-cycle windows: `busy` and `idle` for compute blocks, `stream` for LinkBuffer; inputs change at the rising edge, after a lead-in of the window's kind.
- **Why:** the model needs busy and idle apart; falling-edge inputs doubled transitions (TreeAccumulate 1.36x).
- **Where:** `power.md`, "Char"; `results/char/runs/2026-11-03_char1_r2.md`.

### X32 — VCD cut per window

- **Decided:** `vcd_windows` cuts one VCD per window and vcd2saif runs on each cut (char, streamer, xbar, cluster).
- **Why:** on a shared VCD vcd2saif adds a phantom toggle (PITFALLS VS1).
- **Where:** `power.md`, "Stages".

### X33 — char_power.csv and e_hold

- **Decided:** one row per point and window; e_hold = mean idle energy per sequential cell of the registered blocks (0.0655 fJ, gated); an idle LinkBuffer costs flops x e_hold; the spread is reported, not checked (X82).
- **Why:** a held register costs its gate's share, so points spread with the bits per gate (X83).
- **Where:** `results/char/README.md`.

### X34 — busy_t1, duty50 dropped

- **Decided:** busy and idle only (stream for LinkBuffer); an isolated accumulator fire costs 25 to 30 % more, a known limit.
- **Why:** `busy_t1` was within 5 % of busy; `duty50` is a check.
- **Where:** `results/char/char_table.md`, "Known limits".

### X37 · X36 — char.json, the block model

- **Decided:** `char-export` writes `char.json` from gated rows (replacing X36's draft): flop constants per sequential cell, control's counter factor (over 48 int64 forge points), per block and type pair comb area and energy a fire with a lane rule (X89).
- **Why:** it lands within 0.997 to 1.035 of the forge kernels at W = 8 and 32; 0.92 to 1.40 in energy on narrow types.
- **Where:** `results/char/README.md`, "The block model"; `results/runs/2026-11-16_cg5_r2.md`, `2026-11-16_char2_r7.md`.

### X89 — The type axis

- **Decided:** each compute block at its 10 width pairs (8 to 64, w_out ≥ w_in) at one lane count (W0 = 1 for SimdLanes, 8 for the folds), FifoPacker one point per type and lanes in (int32, int16 at one lane in, int8 at 1, 2 and 4: the lanes a design packs below a word), made at a snax-forge commit of its own as X94's slicer (`source.snax_forge_FifoPacker`); over lanes `copy` for lane-copy blocks, `slope` (int64 per-lane cost x w_in / 64) for narrow folds; LinkBuffer x w / 64.
- **Why:** DC trims sign bits differently per block (shared ratios missed by 2x); the slope lands within 1 to 5 % on area.
- **Where:** `results/char/char_table.md`, "The type axis"; `results/char/runs/2026-11-16_char2_r2.md`, `_r4.md`, `2026-11-28_e2e1_a5b.md`.

### X94 — The input slicer

- **Decided:** `FifoSlicer` (D180) at int32 x1, int16 x1, x2, int8 x1, x2, x4 (d_in 8, 4, 2), gated; `slice` windows `busy` and `idle`; `char.json` one entry per lane type and lanes, `flops` = 64 + ⌈log₂ d_in⌉ + 1, `load_bits` = 64 / d_in + ⌈log₂ d_in⌉ a pop.
- **Why:** HWCOST listed it in `char.missing`; d_in sets the cost; the pop lands at 1.11 to 1.30 of busy.
- **Where:** `results/char/char_table.md`, "FifoSlicer"; `results/char/runs/2026-11-17_tiera1_r5d.md`.

### X97 — The Mac's bank of rows

- **Decided:** the `Mac` with R rows (D191) at int8/int32, R = 2 to 16, W = 4, 8, against its rows-1 base, gated, TB kind `bank`; fitted forms in `char.json`'s `bank` (D193): area 59.8 µm² × W · R beyond the flops, W · (0.343 log₂ R + 0.316) pJ a fire.
- **Why:** the flop-only estimate gave 0.76 to 0.87 of the area, up to 3.37 times the energy; with the forms 0.99 to 1.01 and 0.90 to 1.06 (MUX2 point aside, PITFALLS DC20).
- **Where:** `results/char/runs/2026-11-23_tiera2_b6x.md`; `char/checks.py --bank`.

### X98 — Mixed input pairs

- **Decided:** a SimdLanes mul (W = 1) and the accumulating Mac (W = 8) with a at int8 and b at int32, op and out int32, gated, each its own `char.json` entry at its exact `inTypes`, built at their own snax-forge commit (`source.snax_forge_mixed`); `char_table` keys a pair by both input widths (`pair_key`, in column `i8xi32`) and the CSVs' `in_type` is `int8xint32`, the widest input kept for the rules that compare widths (`pair`).
- **Why:** atax's second half multiplies A at int8 by t = A x at int32, and the cost lookup priced that block at int32 × int32 (snax-forge D176); measured, the Mac's comb is 7,690 µm² and 11.06 pJ a fire against 17,197 µm² and 25.67 pJ, 0.31 and 0.32 of the way from int8 × int8 to int32 × int32.
- **Where:** `results/char/runs/2026-11-24_tiera3_x1.md`; `results/char/char_table.md`, "Mixed input pairs".

### X99 — SimdLanes' scalar forms

- **Decided:** the seven SimdLanes scalar forms snax-forge's estimate looks up, each its own `char.json` entry at W = 1 keyed by its scalars, `copy` over lanes, gated, built at their own snax-forge commit (`source.snax_forge_scalar`): one stream with k (`mul` by k from a CSR at int64 and at int8 → int32, `max` with k = 0 baked at int32) and axpby with k1 and k2 (both from CSRs at int64 and int32, k1 from a CSR alone, k1 baked to 3, at int32). A scalar from a CSR is an input pin of opType's width that the testbench holds at one random full-width value a window (drawn after the data, applied at the window's lead-in), outside the toggle check; `char_table` lists the forms after the plain SimdLanes rows, the scalars in the op column, and sets each beside the plain SimdLanes at its pair and W.
- **Why:** gesummv's forms scale a matrix by a CSR scalar or end in one axpby, and axpy and relu have scalars too; `char.json` had no SimdLanes with a scalar, so the estimate priced all of them at 0 (`char.missing`). Measured, a scale by a CSR k is the plain multiplier's netlist (the int8 one X98's int8 × int32 mul) at 0.79 to 0.80 of its energy a fire, k held; axpby with both scalars from CSRs is two multipliers and an add in area (2.03 to 2.04 muls beyond the add) at 1.34 to 1.44 muls of energy; k1 baked to 3 is a second adder; relu's max with 0 a quarter of an add.
- **Where:** `results/char/runs/2026-11-25_tiera4_x1.md`; `results/char/char_table.md`, "Scalar forms"; `power.md`, "Char".

### X116 — SimdLanes' requant, axpbypcz and threshold, and the halo link

- **Decided:** the five SimdLanes forms E2E1 uses, each its own `char.json` entry at W = 1 at its exact params, its own types kept (uint8, uint16) and every slot (k1, k2, k3, d, lo, hi, the Csr pins), `copy` over lanes, gated, at snax-forge `aac5c21` (`source.snax_forge_e2e1`): requant int32 → int8 at d 1024 and 512 (lo 0, hi 127), axpbypcz of three uint8 at uint16 → uint8 for gray (k 77, 150, 29, d 256) and the blurs (k2 2, d 4), threshold uint8 at int16 → uint8 (k from a CSR, hi 255, its k X117); their W = 8 points check the copy rule and are not exported. The halo link (`HaloLink`, snax-forge D206) has no entry: snax-forge's lookup gives comb 0 and energy 0, found `wires`, its flops priced from the catalogue as every block's. The char testbench's kind `halo` drives it: one `stream` window, a load every cycle after a fill of H loads.
- **Why:** E2E1's int8 MLP and gray-blur-threshold pipeline, whose blocks had no entry, so every E2E1 design raised `char.missing`; snax-forge's lookup keys these ops at their own types and slots (a shift keeps a sum's high bits, a clamp or compare reads all of opType), not at the width pair. Measured at W = 1: requant 19.4 µm², 0.072 pJ a fire (d 512: 18.9 µm², 0.060 pJ), gray 331.4 µm², 0.534 pJ (2.53 int8 muls of area), blur 60.9 µm², 0.131 pJ, threshold 59.9 µm², 0.121 pJ. At W = 8 each is within 4 % of 8 × its W = 1 point but the threshold, which the rule prices high by 7 % in area, 8 % in energy and 27 % in leakage: DC builds its W = 8 from full adders that leak less per µm² (0.0207 against 0.0245 µW/µm²). Leakage is outside the default estimate and the paper's figures (COST2), so it moves no reported number. The halo link's comb is one reset inverter a flop (0.532 µm², DFFR_X1's reset is active low; 34.0 of 403.5 µm², 8.4 %, at W = 8) and its stream e_comb 0: the taps are wires and the load a clock gate. The inverters are left out of its price as they are a flop's, not the link's, and no lanes rule fits them (the link holds H = 2 beats at W = 1, 1 at W ≥ 2).
- **Where:** `results/char/runs/2026-11-27_e2e1_a5.md`; `results/char/char_table.md`, "E2E1 forms" and "HaloLink"; `power.md`, "Char"; snax-forge's `snax_forge/char/__init__.py` (`WIRES`).

### X117 — A threshold's k inside the data's range

- **Decided:** a SimdLanes threshold reading k from its CSR holds one value a window uniform over a's range above its least value (1 to 255 for uint8), from a generator of its own (`default_rng([seed, 1])`, `sim/pwr.py`'s `threshold_k`), not X99's full-width value drawn after the data; every other scalar as X99.
- **Why:** a full-width int16 k lies outside 1 to 256 in 99.6 % of draws, and then every lane's output is constant (k `0xb804` at W = 1 and `0xb1c6` at W = 8 gave 255 through busy); drawn after the data, W = 1 and W = 8 also held different values, and the W = 8 point came out at 0.62 of its copy rule. Inside the range both hold k = 134 in busy and 227 in idle, the output takes 0 and 255, and W = 8 lands at 0.917.
- **Where:** `sim/pwr.py` (`threshold_k`); `power.md`, "Char"; `results/char/runs/2026-11-27_e2e1_a5.md`.

### X132 — The encoder's block forms and recip's depth

- **Decided:** the blocks E2E3's encoder adds, measured alone at snax-forge `a55c0e4` (`source.snax_forge_e2e3`; `char/points.json`'s `group` `e2e3`, one commit group in `char_table`), gated, at X2's 10 ns. SimdLanes forms, each its own `char.json` entry at W = 1 at its exact params, `copy` over lanes: iexp int8 → int16 at int32 (k1 11, k2 21, k3 245 baked), recip int32 (k 2²³) at S = 8, qmul int32 × int32 → int8 (d 2²³, lo −128, hi 127), rqadd int32 × int8 → int8 (d from a CSR, lo −128, hi 127) and requant int32 → int8 (d and lo from CSRs, hi 127); their W = 8 points check the copy rule and are not exported, nor are recip's other depths (S = 1, 2, 4). A param blocks.json gained with a default (`stages` 0, `narrowMul`, `dCsr`, `loCsr`, `hiCsr` false; `char_table.LATER_DEFAULTS`, checked against blocks.json) is written out in a point and left out of an entry's key at its default, as snax-forge's lookup leaves it out; a Mac's false seed is left out while no Mac entry keys one. The folds at max, int8 → int8: TreeAccumulate and SerialAccumulate each one entry with its W = 8 and 32 points and the `slope` between them (no int64 max to take a cost per lane from, X89). The Mac of int16 E and int8 V into int32 at W = 8, its own entry at its exact `inTypes` (X98); the TreeAccumulate sum of int16 into int32 at W = 32 checks X89's slope (not exported). The testbench: a SimdLanes of `stages` S has the pin `adv`, high with every fire, low in idle, its output S advances back; a d, lo or hi from its CSR holds one value a window from a generator of its own (`clamp_slots`, `default_rng([seed, 2])`), d = 2^s with s uniform over 0 to opType's width − 2, lo uniform over the output type's range up to hi, so W = 1 and W = 8 hold the same (as X117); iexp's a and b swap per lane where a > b, its scores below their row max. recip's depth is the smallest S (S divides 32) whose slack at the paper's clock (2.5 ns, X130) is ≥ 0, from DC on the W = 1 point at 2.5 ns, clock-gated, for its timing only (not exported, not committed, the scratch deleted as X51): an exception to X2 for this one choice. At 2.5 ns S = 1, 2, 4 and 8 have −2.917, −2.170, −0.053 and +0.001 ns, so S = 8 (snax-forge D229, `chisel_pipelined`'s latency and `stages`).
- **Why:** E2E3's two sets (T1, every tail through L1; T2, the requant and the softmax linked) run on these blocks, and `char.json` had none of them, so the estimate priced them at 0 (`char.missing`). snax-forge's lookup keys these ops at their own types and slots (X116). Measured at W = 1: iexp 263.1 µm², 0.443 pJ a fire; recip at S = 8 6085 µm² of comb and 557 sequential cells, 2.22 pJ of comb a fire (8.96 pJ with its registers loading); qmul 1786 µm², 2.71 pJ; rqadd 493 µm², 0.585 pJ; requant 463 µm², 0.497 pJ. At W = 8 each is within 1.2 % of 8 × its W = 1 point in area but requant and rqadd with d from a CSR, 0.80 and 0.85: the pin's trailing-zero encoder is built once for every lane, so the rule prices them high by about 100 µm² a lane beyond the first (energy within 5 %: the pin holds). With k baked, DC removes recip's constant stage registers and merges equal ones (S = 8: 35 and 8), so the catalogue's `flops` (599 at S = 8) is above the 556 kept. Full-range a puts recip's quotient at 0 or −1 (c in the encoder is 686 to about 22 000), and the folds' running max settles within a few beats of the 128-beat job, so both are priced on data that exercises them less than the encoder does. At the paper's clock recip is 14 206 µm² at S = 8 (8 × 113 650 µm² at W = 8) against 9047 µm² at 10 ns.
- **Where:** `results/char/runs/2026-12-05_e2e3_r4.md`; `results/char/char_table.md`, "E2E3 forms"; `power.md`, "Char"; `sim/pwr.py` (`clamp_slots`, `iexp_domain`), `report/char_table.py` (`LATER_DEFAULTS`, `RECIP_STAGES`), `report/char_export.py`.

### X133 — The encoder's mixed-type lanes and its identity requant

- **Decided:** the two SimdLanes forms snax-forge's D231 and D232 add to the encoder, measured alone at snax-forge `3346cab` (`source.snax_forge_e2e3b`; `char/points.json`'s `group` `e2e3b`, one commit group in `char_table`), gated, at X2's 10 ns, each its own `char.json` entry at W = 1 at its exact params, `copy` over lanes, its W = 8 point a check of the rule and not exported: the mul of int16 a and int8 b into int32 (`lanes/mul_w<W>_i16xi8_i32`, `inTypes` [int16, int8], keyed as X98's mixed pairs), and requant int32 → int32 with d, lo and hi from CSRs (`lanes/requant_w<W>_i32_i32_dcsr_locsr_hicsr`). The requant's pins move inside the busy window as T2 writes them between tasks (`sim/pwr.py`'s `requant_tasks`, `+KB_HEX` one line a busy beat): beats 0–95 at the encoder's settings, 32 each of (d, lo, hi) = (1024, −128, 127), (256, −128, 127), (1024, 0, 127), then beats 96–127 at identity (1, −2³¹, 2³¹ − 1); the idle window holds one set from `clamp_slots` as X132; W = 1 and W = 8 the same. Only this point's busy pins change; every other point's stimulus is as before. The mixed mul is left out of X98's table of mixed pairs (no int8 × int8 or int16 × int16 at W = 8); its own section sets it beside them at W = 1.
- **Why:** after D231 the encoder's typed mul (int16 × int8 → int32) and after D232 its tail requant (int32 → int32, d, lo, hi per task, identity where the group stops on the prefix) were found by no `char.json` entry, so the estimate priced them at 0 (`char.missing`) or at the wrong pair. T2's split is 18,432 clamping outputs against 6,144 at identity at full size, three quarters, so the busy window is too. Measured at W = 1: the mul 694.0 µm², 1.305 pJ a fire, 15.10 µW, no flops, 0.48 of the way from int8 × int8 → int32 (293.9 µm², 0.646 pJ) to int16 × int16 → int32 (1124.1 µm², 1.909 pJ) in area and 0.52 in energy, the multiplier's w_a × w_b. The requant 645.1 µm², 0.751 pJ a fire, 15.89 µW, no flops: 1.39× X132's int32 → int8 requant with d and lo from CSRs in area and leakage and 1.51× in energy (a second 32-bit clamp bound from a pin, 32 output bits). At W = 8 the mul is 1.000 of 8 × W = 1 in area and leakage, 1.011 in energy; the requant 0.849 in area, 0.846 in leakage and 1.014 in energy: d's trailing-zero encoder is built once for all lanes (as X132), so `copy` prices it high by about 110 µm² a lane beyond the first.
- **Where:** `results/char/runs/2026-12-06_e2e3_r4b.md`; `results/char/char_table.md`, "E2E3 mixed and identity forms"; `power.md`, "Char"; `sim/pwr.py` (`requant_tasks`), `sim/tb/char_lanes_seq.sv` (`+KB_HEX`), `report/char_table.py` (`e2e3b_section`), `report/char_export.py`.

### X52 · X82 — Reader and interconnect characterized

- **Decided:** reader over depth {2, 4, 8, 16} x loops 1–7 x channels {1, 2, 4, 6, 8, 16} (168), interconnect over inputs 4–64 x banks {16, 32, 64} (27, energy where inputs ≤ banks), totals only; a writer priced as a reader. A row fails only with no data; flop counts are printed.
- **Why:** the model scales from these full-rate costs; gate counts are read, not gated (Ryan, 13 Nov).
- **Where:** `cost_tables.md`; `power.md`, "Streamer and interconnect"; `results/strm/runs/2026-11-06_strm1_r1.md`, `2026-11-13_cg2_r3.md`.

### X53 · X54 — STRM tables and interpolation

- **Decided:** `pixi run strm-table` writes `streamer.csv`, `xbar.csv`; linear one axis at a time between grid values, the interconnect's energy linear in 1/inputs; above inputs = banks the value at inputs = banks (by kind, X93).
- **Why:** near multilinear; energy a + b/n fits 1/inputs exactly (leave-one-out 2.5 % against 9.0 %).
- **Where:** `cost_tables.md`, "Reading a table"; `results/strm/runs/2026-11-06_strm1_r2.md`.

### X70 — xbar_mix: tied inputs

- **Decided:** `xbar_mix` ties inputs as the cluster does: inputs {16, 32, 64} x banks {16, 32, 64}, all read-write, read-only and write-only, plus two 36-input points; the 18 with $n \le b$ powered by kind (X93).
- **Why:** HWCOST was +74 % with every input read-write; DC removes what the ties make dead.
- **Where:** `syn/README.md`, "The xbar_mix source"; `results/xbar_mix/runs/2026-11-11_csyn1_r3c.md`; `results/runs/2026-11-16_cg5_r1.md`.

### X71 — Tied inputs in the area

- **Decided:** `xbar_kinds.json`'s default area is `xbar.csv`'s times $1 - f_{ro}\thinspace n_{ro}/n - f_{wo}\thinspace n_{wo}/n$; a least-squares cost per crosspoint kind is the option. Energy: X93.
- **Why:** two numbers on `xbar.csv`; +10.5 % on the gated cluster (crosspoint +7.6 %), within HWCOST's 30 %.
- **Where:** `cost_tables.md`, "Read-only and write-only inputs"; `results/xbar_mix/runs/2026-11-11_csyn1_r3d.md`.

### X93 — Interconnect energy by input kind

- **Decided:** $e_k(b) = e_{access}(b, b)\thinspace(1 - g_k(b))$, $g_k$ the all-kind-k saving at $n = b$, linear in $b$ over 16, 32, 64; read-write keeps $e_{access}$. Amends X70, X71, X54.
- **Why:** one-kind channels paid 0.67 to 0.81 of the read-write price; with the factors 0.94 to 0.99 at W ≤ 8.
- **Where:** `cost_tables.md`, "The energy by input kind"; `results/xbar_mix/runs/2026-11-17_ge1_r4.md`, `_r5.md`.

### X83 · X85 — Clock-gated block tables

- **Decided:** tables from `clk_gate` 1 rows, a clock gate a sequential cell; beyond a grid the outermost line continues, clamped at 0 (`extrapolate=True`).
- **Why:** gated clusters barely idle-clock; a gate's 4.9 fJ a cycle is shared, so e_hold (0.0655 fJ) spreads 0.0024 to 0.0754 fJ and the hold term is negligible.
- **Where:** `cost_tables.md`; `results/strm/runs/2026-11-14_cg2_r4.md`, `results/cluster/runs/2026-11-14_cg3_r1.md`.

### X101 — Leakage in the tables

- **Decided:** the tables carry the clock-gated points' leakage beside their area, no new runs: `char.json`'s `flop.leak_uw` (the mean sequential leakage per sequential cell over the int64 points, as `flop.area_um2`) and each point's `leak_comb_uw`, read by the entry's lanes rule; `streamer.csv` and `xbar.csv`'s `leak_uw` (DC's `leak_power_uw`). A block leaks $P_{comb} + n_{bits} P_{flop}$.
- **Why:** leakage is paid every cycle a design runs and follows what is placed, as area does; over the 87 char points the formula is a median 0.09 % from DC, at most 10 %.
- **Where:** `cost_tables.md`, "Leakage"; `results/char/README.md`; `results/runs/2026-11-26_cost2_r1c.md`.

## Sources

### X14 — tb.json is internal

- **Decided:** an adapter per source (`sim/sources/`) writes `tb.json` from the producer's outputs; producers are never changed to be measured.
- **Why:** this repository is the measuring side.
- **Where:** `power.md`, "Stages".

### X21 — The forge source

- **Decided:** `forge/points.json` (`<tier>/<kernel>/<case>_w<W>`); `pixi run forge-rtl` zips snax-forge's bundles into `rtl/forge/`, each row recording its commit; dirty bundles refused, a re-label needs a byte-for-byte rebundle diff.
- **Why:** trace to the RTL without changing snax-forge.
- **Where:** `TOOL.md`; `results/forge/runs/2026-10-31_syn1_r1b.md`.

### X22 — Forge synthesis

- **Decided:** `<tag>_shell_wrapper` with hierarchy kept (`-no_autoungroup`), boundary optimization on; rows add `csr_um2`, `ctrl_um2`, `datapath_um2`, `glue_um2`.
- **Why:** only a kept hierarchy splits control and datapath; glue under 0.1 %.
- **Where:** `syn/README.md`, "The forge source"; `results/forge/runs/2026-10-31_syn1_r1.md`.

### X23 · X58 — Forge power, driven as LOWER

- **Decided:** bundled at n2048; `csr_seq.sv` writes LOWER's JOBS, JOB_BEATS and scalar CSRs then START, streams in streamer order; the window runs from START's edge to one cycle before done, BUSY_COUNTER beside it (X56).
- **Why:** LOWER is what the cluster runs; a per-group rule failed for untiered recipes.
- **Where:** `power.md`, "Forge"; `results/forge/runs/2026-10-31_syn1_r2.md`, `2026-11-10_csyn1_r1.md`.

### X24 — Reference task n2048

- **Decided:** one task of N = 2048 per input stream (`n2048`, 2048 / W beats) on every side; untiered relu, axpy n2048, matadd m32_n64, rowsum m16_n128.
- **Why:** comparable at every W and tool, at least 128 beats at W = 16.
- **Where:** `power.md`, "Stages".

### X38 — The HLS cases

- **Decided:** Vitis opt, Vitis dace, Bambu, Google XLS at a 10 ns HLS clock, W ≤ 16 (`MAX_W`).
- **Why:** W = 32 needs 96 interconnect ports; Vitis unopt is a known-poor baseline.
- **Where:** `syn/README.md`, "Sources"; `results/runs/2026-11-05_hsyn1_r5.md`.

### X39 — HLS sources, port guard

- **Decided:** three HLS sources with own root, cases, clock and reset; a port guard runs before DC (`syn.py check-ports`).
- **Why:** Bambu's folders were once read with Vitis's port names.
- **Where:** `syn/README.md`, "Sources".

### X42 — Cycle CSVs with provenance

- **Decided:** `pixi run import-cycles` copies the cycle CSVs byte for byte with a `SOURCE` file; untracked or modified files refused.
- **Why:** a byte copy cannot drift.
- **Where:** `TOOL.md`.

### X44 — Bambu and XLS power

- **Decided:** measured as Vitis by their own handshakes: Bambu `start_port` to `done_port`, XLS cfg transfer to last output (`cycles` + 1); one port table in `SOURCES`.
- **Why:** each handshake marks its task.
- **Where:** `power.md`, "Bambu" and "XLS"; `results/runs/2026-11-05_hsyn1_r5.md`.

### X56 — Cycles within 5 %

- **Decided:** the window is the measurement; expected cycles sit beside it, failing a point only past 5 %.
- **Why:** past 5 % means a wrong size, CSR or stimulus.
- **Where:** `sim/pwr.py` `CYCLES_TOL`.

### X57 — Untiered forge at int64

- **Decided:** relu, matadd, axpy, axpy_baked bundled at int64 through a temporary recipe's `dtypes`.
- **Why:** int32 in snax-forge, every other point int64.
- **Where:** `forge/bundles.py`; `results/forge/runs/2026-11-10_csyn1_r1.md`.

### X62 — Vitis RAM to SRAM macro

- **Decided:** each one-port Vitis RAM becomes a CACTI macro (`ram/vitis_ram.py`), else the point parks or `--with-ram` builds it from flops; counted energy (X50) in `e_ram_pj`.
- **Why:** unparks the dace points; only the memory differs.
- **Where:** `syn/README.md`, "Sources"; `results/hls/runs/2026-11-10_csyn1_r3.md`.

### X118 — E7 at int8, one spec for every tool

- **Decided:** E7 runs at forge's `i8` preset (int8 in; int32 products, sums and outputs), W = 8, 4096 elements a stream (levels 1 and 2) or 64 × 64 (tier A), data uniform over each type; cases Vitis opt, Bambu, XLS (dace out: W = 1 only, X62's RAM). Cycles from the first input beat accepted to the last output beat, on the ports, the same for every tool. Operands used again are streamed again in forge's order, and an HLS block holds no more storage than forge's engine. forge's engine per kernel: its form with the lowest energy per task among those within 1 % of the fewest cycles, control and datapath (X63). Amends X24 and the windows of X12 and X44 for E7; the int64 rows stay until the int8 rows replace them.
- **Why:** one spec, the type and width §C uses, and cycles every tool counts alike.
- **Where:** hls-exercises `docs/HLS_VS_FORGE.md`; `results/compare/README.md`.

### X119 — E7's narrow streams and the port window

- **Decided:** for E7 (X118) the HLS sources take each stream's element from `params.json` (inputs at `dtype`, outputs at `acc_dtype`), lanes = TDATA bits / its bits; each input uniform over its dtype from X19's seed; the reference is snax-forge's kernel at the point's type preset (`forge/query.py types`, `ref`), as forge's own check; such a point runs its `params.json` size (n4096) and `b64`, no n2048. Forge points bundle at n4096 with `design.` sets passed to snax-forge's design step (`design.data=full`, `design.narrow_mul=true`). Every TB prints a port window, the first input beat accepted to the last output beat accepted (`cycles_ports` beside `cycles` in `power_pt.csv`); the energy window stays each source's. forge's stream adapters (FifoSlicer, FifoPacker) are their own area part, `adapt_um2`. Amends X12, X19, X23 and X44 for E7; int64 points build as before.
- **Why:** one spec and one cycle count for every tool; the adapters exist only at narrow types, so they must not hide in ctrl, datapath or glue.
- **Where:** `power.md`, "Narrow streams and the port window"; `syn/README.md`; `results/compare/runs/2026-11-28_hcmp1_r4b.md`.

### X120 — forge's programs and the HLS streams entries

- **Decided:** a forge point whose program is more than one accelerator task of one group (several jobs, groups or accelerators, a chain's `JOBS_<SINK>`, ROWS, a forked input, a copy) is driven as its program: `forge/query.py program` walks snax-forge's task list as the C backend does (default build) and checks it against the bundle's `main.c`; the TB (`sim/tb/csr_prog_seq.sv`) issues every CSR write, scalar (int32 one word, int64 two), START, wait (a group's done pulses equal its starts: the program's poll on STATUS) and BUSY_COUNTER read in that order; each wrapper port is one stream carrying its streamer tasks in program order (a container read twice is two streams; one unit run on A then B is one), each task's beats offered only once its job's START is (`sim/tb/axis_seg_src.sv`, as the streamer starts a mover with its job: offered early, a slicer takes the next job's first word and the START drops it, HCMP1 R8b). Its data: inputs drawn at their dtype from X19's seed, every other container (an intermediate, a copy's destination) from snax-forge's executor on the design point's graph (`dfg/execute.py`, `forge/query.py run`), whose outputs must equal the kernel's; a read between two writes of an element is refused. The DMA is left out: a copy between jobs (mvt_v4_1_1's and atax_v1_2's `transpose_A_T`) is not run, its destination read as the graph gives it (the copy is §C's). The window is the first START to the last run's end; expected cycles from each job's `group_counter` in program order, each job's BUSY_COUNTER against its own. The one-task points build as before. On the HLS side, a narrow point's stream element is snax-forge's dtype of the array the port carries (amends X119's `dtype` / `acc_dtype`: axpy's `y` and mvt's `x1_in` are int32 inputs), a port with an hls-exercises `params.json` `streams` entry follows it (array, lanes, beats, index; each array drawn once), `narrow_ref` checks each stream's array, scalar pins and XLS cfg fields are drawn at their dtype, and XLS's cfg widths are 32 bits for loop_count and len and the container's for a scalar. The input-toggle check is enforced only where every lane carries 64 distinct draws.
- **Why:** tier A's forms are programs, not one task; the HLS ports of matvec_col and tier A carry arrays in their own orders, some again for every row.
- **Where:** `power.md`, "Programs and streams entries"; `forge/README.md`; `results/compare/runs/2026-11-28_hcmp1_r8a.md`, `2026-11-29_hcmp1_r8b.md`.

### X123 — E7's level 2 takes matvec's row form

- **Decided:** E7's level 2 (X118) is dot and matvec's row form. The row form is each tool's dot engine as its own top, `matvec_row`, run with `len` = N / W (one int32 result a row) over an M × N matrix at m64_n64, W = 8: A row by row, p streamed again for every row, q one int32 a row (hls-exercises `bench/tier_untiered/matvec_row`, dslx-exercises `kernels/untiered/matvec_row`, forge `matvec_v3`, each row a `dot_v3` group, as dot's pick in E7 is `dot_v3`; no other forge form). matvec's column form stays out of E7: forge cannot pack its lanes at int8 (HCMP1 R8a).
- **Why:** the paper's kernel table lists matvec at level 2; the row form is the one every tool builds as it builds dot, so it is measured at the same spec.
- **Where:** `report/compare_e7.py` (`KERNELS`); `results/compare/README.md`; `results/compare/runs/2026-11-30_hcmp1_r11.md`.

## Cluster

### X66 — Cluster SRAMs generated

- **Decided:** `cluster/mem.py` turns clustergen's `--memories` into one `tc_sram_impl.sv`, models and `sram_models.f`, read via `SRAM_IMPL`, `SRAM_MODELS`; per run, uncommitted.
- **Why:** one file swaps every memory; 0 Verilator mismatches against tech_cells_generic.
- **Where:** `cluster/README.md`; `results/cluster/runs/2026-11-11_csyn1_r2.md`.

### X67 · X81 · X84 — Cluster source and checks

- **Decided:** a snax-forge design in snax_cluster's main cluster, in `cluster rtl`, `syn`, `gls`, `pwr`; the netlist run gated on data, timing (within 10 %), swap and `[SUCCESS]`; D123 and RAMCOUNT (one extra access per instance) reported.
- **Why:** data and cycles prove the netlist; `+initreg+0` allows one time-0 access (PITFALLS Q8, Q14).
- **Where:** `cluster/README.md`; `results/cluster/runs/2026-11-11_csyn1_r4.md`, `2026-11-14_cg3_r1.md`.

### X68 — Cluster constraints and budget

- **Decided:** `cluster/cluster.sdc`: reset and static ports false-pathed, I/O delay 30 % (AXI), 10 % (CSR); one cluster run alone at `--cores 16` (PT 24 where the licences allow, X109), `SYN_IGNORE_LOAD=1` (PITFALLS DC13), replacing X16 · X59 here.
- **Why:** a cluster sits in a SoC; cluster runs are few.
- **Where:** `cluster/README.md`.

### X72 — Cluster area in groups

- **Decided:** `cluster/groups.json` path rules; a node's area goes to its first matching group, else its parent's; `cluster-breakdown` compares with HWCOST's five parts.
- **Why:** nothing lost or counted twice.
- **Where:** `cluster/README.md`; `results/cluster/runs/2026-11-11_csyn1_r3b.md`.

### X73 — Cluster windows and span

- **Decided:** the quiet program writes CSR `0x7c5` (port `obs_o`) per section; windows between marks, idle ones too; the span from the first mark to the check's.
- **Why:** marks from the netlist run; on `dot3_w16` they equal the RTL cycles.
- **Where:** `cluster/README.md`; `results/cluster/runs/2026-11-12_pwr1_r1.md`.

### X75 — Cluster macros as measured

- **Decided:** a cluster's macros as averaged PT measures them (PT7's bias noted), no counts.
- **Why:** comparing measured with HWCOST's counts is the point (banks within 1 % on `dot3_w16`).
- **Where:** `cluster/README.md`. Amended by X114.

### X78 · X80 · X86 — Cluster sweep over W

- **Decided:** `cluster-sweep` writes `sweep.csv` (long form) and four figures (energy and area, all parts and five parts), stacking memory, control, streamers, crossbar, datapath, then not-priced; `--points --out` for a look. Raw data only.
- **Why:** read by hand (Ryan, 12 Nov); what changes least at the bottom (Ryan, 15 Nov).
- **Where:** `cluster/README.md`; `results/cluster/runs/2026-11-13_pwr2_r2.md`, `2026-11-15_cg3_r4.md`.

### X91 — Snitch-only clusters

- **Decided:** `snax_snitch_cluster_{1,5,9}` through `cluster/snb.py`: one gated netlist a config, runs `<config>_<kernel>_<type>` gated on `[SUCCESS]` and `snitch-forge errors: 0`, not D123, RAMCOUNT or 10 %; E11: four area parts, $C_\text{run}$ from the RTL run, energy on $C_w$.
- **Why:** no SNAX-GVSoC model; R7's 26 netlist runs equalled the RTL to the cycle.
- **Where:** `cluster/README.md`, "snb"; `results/snb/runs/2026-11-16_snb1_r7.md`, `2026-11-17_snb1_r6.md`.

### X92 — E11 energy dynamic only

- **Decided:** $E_\text{run}$ and $\eta_E$ from `e_win_pj`; $E_\text{leak} = P_\text{leak}\thinspace C_w\thinspace t_\text{clk}$ reported beside, never added.
- **Why:** Snitch runs take 50 to 200 times forge's cycles; leakage would swamp the work.
- **Where:** `cluster/README.md`, "snb"; `report/snb_report.py`.

### X125 — E11's macro leakage from the lstp table

- **Decided:** E11's $P_\text{leak}$ is the window's PrimePower leakage less its macros (`black_box` and `memory`), plus the config's macros at `ram_table.csv`'s lstp leakage, as X103 prices the I-cache macros; PT's total and macro numbers stay in `e11.json` beside it. Amends X92.
- **Why:** SNB1's runs before X107 linked the hp macros: on `snitch1_cg` their 36 macros leak 79.8 mW in PT against 4.8 µW at lstp, so the run window's leakage was 86.1 mW against 6.4 mW on the lstp runs, with the dynamic power alike. The macros' leakage is a table value in both cases, so no run is repeated (Ryan, 3 Dec).
- **Where:** `report/snb_report.py` (`lstp_leakage`); `cluster/README.md`, "snb"; `results/snb/runs/2026-12-03_gmx1_r4.md`.

### X126 — A cluster point at another clock; leakage at a faster clock scaled from 10 ns

- **Decided:** a point's `syn` may set `clock_ns`: DC synthesizes it for that clock, the point named `<…>_c<ns>_cg` (its run and report zips keep the point's name), best effort, and its `gls` and `pwr` read that netlist as any other; a twin adopts only a netlist made for its own clock. PrimePower keeps its 10 ns time base: on the zero-delay SAIF a window's dynamic energy per cycle and its leakage power do not depend on the clock PT is given. `clock-scale` scales the 10 ns netlists' leakage energy to T by T / 10, the lower bound at T. Amends X2 for these points.
- **Why:** at 10 ns a design's leakage is 0.3–2.7× its dynamic energy, enough to reorder the limits; a faster clock divides it, but needs bigger cells (Nangate 45 has one threshold voltage, so only sizing and buffers). One design synthesized at 2 and 4 ns says how far the scaled bound is off before anything else is synthesized again (Ryan, 3 Dec).
- **Where:** `cluster/cluster.py` (`SYN_KEYS`, `clock_of`), `syn/syn.py` (`point_tag`), `cluster/points.json`, `report/clock_scale.py`; `results/cluster/runs/2026-12-03_clk1_a.md`. A per-part timing report (`cluster_timing.rpt`) was tried and dropped: DC refused its queries (PITFALLS DC24).
- Amended by X128: the scaled leakage is corrected by the 512 array's measured factors.

### X140 — FlexiGen's VersaCore clusters as snb configs, at full-range data

- **Decided:** `flexigen_mlp_cg`, `flexigen_kws_cg` and `flexigen_enc_cg` are snb configs, one netlist each, clock-gated: snax_cluster's `cfg/snax_versacore_{mlp,kws,encoder}_cluster.hjson` as merged, their programs `mlp_int_versacore`, `ds_cnn_versacore` and `encoder_int_versacore` unchanged, the whole encoder layer a kernel of its own (`encoder_int`, with snax-forge's operation count for it, X135). A config may set `range`; these three set `full`, which `snb` passes to the build as `RANGE=full` and checks in data.h's first line. Their run side is the run section, as `gemmx_cg`'s. The cfg's cluster name may be a bare hjson string. Each config's `groups` name VersaCore's array (its shell with the CSR manager) and its streamer, `snb-report`'s accelerator part, and the encoder cluster's xDMA. In the paper the clusters are named FlexiGen.
- **Why:** FlexiGen was tuned to GRID1's three workloads by its author and runs the same values (its programs import snitch-forge's draws, the encoder's copies snax-forge's), so it is a fair outside comparison in Fig. 14's MLP, KWS and transformer columns. Atelier's points run on full-range data (snax-forge's D199); at the default range KWS's program also moves its first CSR writes and a clearing job into the DMA-in section, out of the run side.
- **Where:** `cluster/snb_points.json`, `cluster/snb.py` (`run_of`, `make_args`, `data_line`, `cluster_name`), `report/snb_report.py` (`COARSE`), `cluster/test_snb.py`, `report/test_snb_report.py`, `cluster/README.md` ("snb"); run note `results/snb/runs/2026-12-08_grid1_v.md`.

### X124 — The KUL cluster's GeMMX as an snb config

- **Decided:** `gemmx_cg` is snax_cluster's `cfg/snax_KUL_cluster.hjson` as it is (GeMMX with its streamer, the XDMA, two cores), one gated netlist through `snb`'s four steps; a config's DC top, netlist member and testbench instance follow its cfg's cluster name. Its area groups (the GeMMX array with its CSR manager, its streamer, the XDMA) are its own in `snb_points.json`, ahead of `groups.json`'s, and E11 sums them into two more coarse parts, accelerator and xdma, so a report gives the cluster without the XDMA's cells (idle in the MLP). Its netlist linked the lstp macros, the Snitch-only ones the hp (598 µm² apart, not synthesized again); PT prices the lstp ones for all. Amends X91, whose configs were Snitch-only.
- **Why:** GMX1's question is a compute cluster built by hand around a GeMM, as it exists; one DC run (55 min), and the XDMA subtracted in the report rather than a second netlist.
- **Where:** `cluster/snb.py` (`names`), `cluster/snb_points.json`, `report/snb_report.py` (`config_groups`, `COARSE`); `cluster/README.md`, "snb"; `results/snb/runs/2026-12-01_gmx1_r3a.md`.

### X135 — Every requant counts as an operation

- **Decided:** a kernel's $n_\text{op}$ (`snb_points.json`) counts a product two, and every other arithmetic step one: an add, compare, shift, exp, divide and each requant output (its shift and clamp as one). A residual add with its requant (`rqadd`) and a normalise with its requant (`qmul`) count two. So `mlp_int` adds its two requantized layers' outputs (D1 + D2; layer 3 gives int32 logits), `ds_cnn` its conv's, four depthwise's and four pointwise's requants and its average pool's sums and requant (10 H W C), and `encoder_int_mm`, GeMMX's ten jobs, their rescales (5 L D + 4 L² + L F). `gray_blur_threshold`, the vector kernels and gesummv counted every step already.
- **Why:** the workload figures compare Atelier's designs and OpenGeMM on one count per workload, and a count of products alone left out work both do (the requants) and work only Atelier does on the transformer (its softmax, E V and residual adds, counted on snax-forge's side). The change is small: `mlp_int` 200 704 → 201 088 (+0.19 %), `mlp_int_small` 20 480 → 20 608, `mlp_int_b8` 1 605 632 → 1 608 704, `ds_cnn` 5 313 536 → 5 393 536 (+1.5 %), `encoder_int_mm` 3 276 800 → 3 299 328 (+0.69 %); a run's η_A and η_E move by the same factor, its cycles and energy not at all.
- **Where:** `cluster/snb_points.json` (`n_op`), `results/snb/nangate45/runs.csv` (its `n_op` column rewritten from the rules) and `e11.json` (`pixi run snb-report`); `cluster/README.md`, "snb"; `results/snb/runs/2026-12-07_grid1_nop.md`.

### X95 — A copy's energy against D184

- **Decided:** D182's transposed copy runs as `dma_transpose` on `snitch1_cg` at 64 × 64, int8 and int64, its window summed by group against D184's price; `e11: false`.
- **Why:** D184 is a lower bound; no synthesis needed; int8 vs int64 tests burst cost.
- **Where:** `cluster/README.md`, "snb"; `report/dma_copy.py`.

### X96 — A burst touches a superbank

- **Decided:** banks also read against the SAIF's counts: each burst reads and writes 8 banks (a 64-byte superbank), 32 768 reads and writes for 4096 bursts; D184's banks are 327.87 nJ counted, PT's 251.0 nJ (23.4 % under; PITFALLS PT7, PT11).
- **Why:** the accesses are 8 times D184's, so a byte burst costs what a word does.
- **Where:** `results/snb/runs/2026-11-19_tiera1_r7g.md`; `results/snb/nangate45/dma_copy.json`.

### X102 — The DMA engine per burst

- **Decided:** a copy's engine (the iDMA, its AXI-to-memory, the wide AXI path) costs `e_burst_pj` per burst on top of D184's L1 accesses: the `dma` and `axi` groups' energy in the copy's run window less their floor with the DMA idle (`dot3_w8_cg`'s run window), per burst, the mean of the int8 and int64 copies: 106.40 pJ (`dma_copy.json`'s `engine`).
- **Why:** X95's copy cost 3× D184; the engine is about 106 pJ a burst, the rest is paid every cycle whatever runs (X103).
- **Where:** `report/dma_copy.py`; `cost_tables.md`, "The DMA engine"; `results/runs/2026-11-26_cost2_r1c.md`. Amended by X113.

### X103 — The cluster's fixed parts

- **Decided:** `cluster_fixed.json` holds, per group HWCOST leaves out but the banks, its area, its PrimePower leakage in `dot3_w8_cg`'s run window (the I-cache macros from the lstp table) and its idle floor in that window, summed into three parts: core, DMA, rest. The TCDM bank logic has no floor: it moves with L1 traffic.
- **Why:** snax-forge's area parts and the energy run's cluster line need what every design pays (6.27 mW of leakage and 23.6 pJ a cycle at W = 8); one point stands for all, the floor moving by about 1 pJ a cycle over W = 2–32 (CG3). CSYN2's per-instance reports can replace the point.
- **Where:** `report/cluster_fixed.py`; `cost_tables.md`, "The cluster's fixed parts"; `results/runs/2026-11-26_cost2_r1c.md`.

### X104 — A point's sets are its forge command

- **Decided:** `pixi run forge` takes the point's `sets` and nothing else; `W` is the point's label. The dot points carry `W=<W>` as their first set, so their command and bundles are unchanged.
- **Why:** tier A's recipes name their lanes `W_x1` or take W from a default, and their sets are `paper/`'s rows copied verbatim.
- **Where:** `cluster/cluster.py` (`bundle_command`); `cluster/README.md`.

### X105 — One netlist per hardware

- **Decided:** a point with `netlist_of` adopts its twin's netlist when the twin's syn run has one and the two bundles' hardware (`bundle/snax_forge.hjson` without its comment lines, `bundle/rtl/` with `emitted.json`'s `rtl` path left out, both naming forge's output folder) is byte-equal: no DC, `syn/adopted.json` in its run zip, and `gls` and `pwr` run its own ELF on the twin's netlist. When the hardware differs it is synthesized on its own.
- **Why:** a schedule or a layout changes the program, not the cluster; DC is most of a point's time.
- **Where:** `cluster/cluster.py` (`adopt`, `netlist_point`), `cluster/check.py` (`hardware_diff`).

### X106 — Dynamic and leakage per group, apart

- **Decided:** `cluster-energy` records each group's leakage per window (µW, and nJ over the window) beside its dynamic energy, never summed into it; `groups.json` maps the groups to snax-forge's eight parts (core, DMA, datapath, control, streamers, crossbar, memory, rest; `acc_csr`, `acc_interface` and `tcdm_logic` in rest). Amends X13 for the reports only.
- **Why:** §D compares dynamic alone and dynamic with leakage; the sum is made where it is read.
- **Where:** `report/cluster_energy.py`, `cluster/groups.json`, `report/tier_check.py`.

### X107 — The lstp macros only

- **Decided:** before DC and before PT the three macros' `.db` are checked against COST2 R1b's sha256 (`check.LSTP_DB_SHA256`); a mismatch stops the step; the checksums go into `tech.json` and `pt_check.json`.
- **Why:** every cluster netlist before CSYN2 linked the hp macros; the two kinds differ only in their numbers.
- **Where:** `cluster/check.py` (`db_check`); `results/ram/runs/2026-11-26_cost2_r1b.md`.

### X108 — The programs checked before DC

- **Decided:** the `rtl` step also runs the quiet ELF on the RTL with the macros (`obs_o` logged, no VCD) and the point's energy run on SNAX-GVSoC (`flow --energy`, kept as `ge/<point>.json`). Its gates are the data line of both default runs and `[SUCCESS]` with no output in all three; D123 and the quiet windows are recorded, never gates: within 10 % OK, within 20 % WARNING, beyond INVESTIGATE, a window of at most 20 cycles SMALL (its gap in cycles). `pwr` checks the netlist's windows against the point's own quiet RTL run. Amends X67 · X81 · X84 for the `rtl` step.
- **Why:** a wrong program is found before a night of DC; the RTL's timing is the truth, the model's gap is investigated, not gated (Ryan, 26 Nov).
- **Where:** `cluster/cluster.py` (`gvsoc_energy`, `quiet_rtl`, `quiet_windows`), `cluster/check.py` (`data_ok`, `quiet_compare`).

### X109 — One run at a time, more cores

- **Decided:** `cluster/batch.sh` takes `CORES` (PT's threads, 24 where the licences allow, else 16; DC's cores, capped at 16, as DC refuses more and then runs on one core), `--steps`, and `KEEP_GOING=1` (a failed step skips the rest of its point, the batch goes on); still one DC, Questa or PT run at a time.
- **Why:** parallel cluster runs would share snax_cluster's generated folders and the Scala caches; more cores per run is safe.
- **Where:** `cluster/batch.sh`.

### X134 — The run side in tier-check

- **Decided:** `tier-check` also gives every view over the run side, the `streamer_config`, `acc_config` and `run` windows of the quiet build (snax-forge's D235), beside the program window: the netlist's windows of those kinds, SNAX-GVSoC's energy run over the same marks, the estimate as before (it prices the tasks alone). A pipelined program's one window is a `run` window, so its run side is its program window. It reads the grids' rows too (`{mlp,ip,kws,tf}_grid.csv`, a `_contiguous` id also under its design's name), and puts a grid's designs under their workload (`m1`, `m2` the MLP's; `i1`, `i2` the image pipeline's; `t1`, `t2` the encoder's; `sep`, `shr` KWS's). `cluster-energy` is unchanged: `energy.json` already holds every window with its kind. Amends X131.
- **Why:** Fig. 14 counts the run side (snax-forge D235), so the gate level's check of its stars must count the same cycles and energy; the program window stays for the earlier sections.
- **Where:** `report/tier_check.py` (`RUN_KINDS`, `check`, the markdown's run-side table), `report/test_tier_check.py`; run note `results/cluster/runs/2026-12-08_grid1_r6.md`.

### X141 — The run side less the configuration the default build hides

- **Decided:** `tier-check`'s run side leaves out the configuration the default build hides, as snax-forge's D235 counts it: each run's `streamer_config` and `acc_config` windows up to the cycles of the run before it, never the first run's (`hidden_config`), at each level from its own windows in program order. The dynamic energy stays; SNAX-GVSoC's background lines shrink with its cycles, the netlist's leakage per part at its cycle-weighted power and the fixed parts' idle floor at SNAX-GVSoC's rate (`hide`). Amends X134.
- **Why:** the quiet build waits on every start to keep its windows apart, but the serial schedule configures before its sync and the CSR managers take the next task's values while a run goes, so the default build hides that configuration, as FlexiGen's program hides its own; the gate level's check of the stars must count the same cycles as Fig. 14. On R6's six stars the netlist hides 99–1 589 cycles (the transformer's the most), SNAX-GVSoC up to 17 % more, its configuration windows a little longer.
- **Where:** `report/tier_check.py` (`hidden_config`, `hide`, `check`), `report/test_tier_check.py`.

### X136 — Two batches at once, each with its own snax_cluster

- **Decided:** two `cluster/batch.sh` runs may go at once (two lanes), each on its own points and with its own snax_cluster checkout (`SNAX_CLUSTER`, a second clone or worktree on `origin/main` with its own `pixi install`) and its own `BATCH_OUT`, when the licences leave each lane one Design-Compiler with DC-Expert, one `msimhdlsim` and one PrimeTime with PrimePower (L2) and the host its cores (`CORES` per lane, the two at most `nproc`). The merged CSVs (the run summary, `synth_dc.csv`, `power_pt.csv` and their module CSVs, snb's `runs.csv`) are read, merged and written under `arc.results_lock()` (`tmp/results.lock`, an empty file left in place between runs, which `arc check` does not count). The lanes start some minutes apart, so their first `rtl-gen` runs do not share the Scala caches at the same moment. One lane stays the default. Amends X109.
- **Why:** a night holds about 12 hours, and GRID1's eight stars at one run at a time take more; what X109 feared shared (snax_cluster's generated, `work-vsim` and `work-syn` folders) is per checkout, and every other output is already per point (`tmp/cluster/<point>/`, the run folders and zips), but for the merged CSVs, which a lock keeps whole.
- **Where:** `arc/arc.py` (`results_lock`), `syn/syn.py` and `sim/pwr.py` (`_merge`), `cluster/power.py` (`merge_csv`), `cluster/snb.py` (`merge_runs`); `docs/TOOL.md`, section 7.

### X137 — The image mount holds the repos' git data

- **Decided:** the folder the cluster steps mount in every `podman run` is the common folder of this repo, snax_cluster and snax-forge and of each one's git data (`git rev-parse --git-common-dir`), not of the three checkouts alone. Amends X136's worktree lanes.
- **Why:** GRID1 R6 (`results/cluster/runs/2026-12-08_grid1_r6.md`): with the three repos as git worktrees in `kul_main/grid1/`, the mount was `grid1/` while their git data lay in the main checkouts' `.git`; forge in the image found its `gvsoc/snax-gvsoc` submodule not checked out and every `rtl` step failed at forge. With the git data the mount is `kul_main/`, as in every round before.
- **Where:** `cluster/cluster.py` (`git_common_dir`, `mount`), `cluster/test_cluster.py`.

### X138 — HWCOST prices a point's dotted sets as flow does

- **Decided:** `cluster-hwcost` takes a point's dotted sets (`design.`, `memory.`, `platform.`, `dtypes.`) through snax-forge's own path: flow's `setting` and `split_sets`, the recipe with its parameters, the design step (`load`, `run_checks`, `DesignPoint.of`) and `estimate` with the point's schedule; a point with only `NAME=INT` sets is priced as before, so the committed estimates stay as they are. The recipe's parameters are the point's sets alone, `W` the point's label as X104 has it (the dot3 points carry `W` in their sets); `m2_64_32_8_cg`'s `mlp_int_v2` has `W1`, `W2`, `W3` and no `W`.
- **Why:** GRID1 R6 (`results/cluster/runs/2026-12-08_grid1_r6.md`): every GRID1 star has `design.data=full` and the transformers `memory.passes.*`, which `params` refused, so `hwcost` failed on `t1_4x8x8_w8_cg`; E2E1's points had never run it. With the fix `t1_4x8x8_w8_cg`'s six parts equal the grid row's (`tf_grid.csv`, snax-forge's `paper` through flow) to the 0.1 µm².
- **Where:** `cluster/hwcost.py` (`params`, `inner`), `report/test_cluster_breakdown.py` (`test_hwcost_params`).

### X139 — A twin's netlist only from the same RTL

- **Decided:** a point with `netlist_of` adopts its twin's netlist only when, besides X105's equal bundle hardware, snax_cluster changed no RTL file between the commit the twin's DC read (its `tech.json`) and HEAD (`rtl_changes`, the gate `gls` and `pwr` apply); else it is synthesized on its own. Amends X105.
- **Why:** GRID1 R6 (`results/cluster/runs/2026-12-08_grid1_r6.md`): `i2_32_32_cg` adopted E2E1's `img_chain_w32_cg` netlist (snax_cluster `7db0f88d`; equal bundles), then its `gls` refused it in a second, as snax_cluster #723 had changed `Bender.yml`, `util/snaxgen/snaxgen.py`, a datapath extension and two cfgs since. The adoption has to fail where the netlist's later steps would.
- **Where:** `cluster/cluster.py` (`twin_rtl_changes`, `adopt`), `cluster/test_cluster.py` (`test_twin_rtl_changes`).

### X110 — Untracked files do not make a checkout dirty

- **Decided:** the cluster driver's clean check on snax-forge and snax_cluster ignores untracked files (`git status --untracked-files=no`), as forge's bundle `dirty` flag does; a tracked change still refuses the run.
- **Why:** the editor's Save writes Ryan's own recipes into `recipes/custom/`; they change no bundle.
- **Where:** `cluster/cluster.py` (`check_repos`).

### X111 — A refused request's price

- **Decided:** a refused request costs $r$ of a granted one per part, fitted on `mvt_contiguous_w8_cg` against `mvt_padded_w8_cg` (one netlist, equal grants, 23 637 more refusals): the netlist's difference less the fitted floor (X112) over the 2 729 extra cycles, over SNAX-GVSoC's difference at the granted price: $r_{strm}$ = 0.085, $r_{xbar}$ = 0 (−0.026, clamped); the banks pay nothing (−0.33 nJ). Checked on `bicg_pipeline_contiguous_w8_cg` against its sequential twin: streamers and crossbar −2.37 nJ at the netlist, −1.89 in the model.
- **Why:** pricing a refusal as a grant made SNAX-GVSoC's contiguous mvt 32 % above its padded twin against the netlist's 10 %; the stall cycles' cost is the floor's.
- **Where:** `report/model_fit.py`; `cost_tables.md`, "The model's gate-level terms"; `results/cluster/runs/2026-11-27_cost3_r1.md`. Amended by X121 (the price from the blocks alone, these two pairs its checks).

### X112 — The idle floor and the L2 ↔ L1 transfers

- **Decided:** the floor per cycle of the parts that stay clocked, from the configuration window (accelerators and DMA idle) of the five `dot3_w*_cg` points: the streamers 0.126 pJ a mover or channel (least squares through 0), the crossbar 1.424 + 0.0574 pJ an input (least squares), the DMA 3.378 pJ. A transfer beat (a DMA access to a superbank of 8 banks) costs the `dma` group's energy in the points' `dma_in` and `dma_out` windows less the DMA's floor, per beat: $e_{l2}$ = 54.48 pJ (54.47–54.49 on the five). Its bank accesses keep CACTI's prices: PT puts the banks there at 4.17 pJ an access against CACTI's 3.39 and 6.45, PT7's bias on the DMA's correlated `req_i` and `we_i` (as X96's copy, 23.4 % under its counts), not a price to fit.
- **Why:** the configuration window is the one every point has with nothing moving; counts the estimate knows exactly beat areas, the streamers' estimated area being 6–35 % under DC's on tier A. Held out on tier A: the floor within −17 to +6 % (streamers), −5 to +22 % (crossbar), −2 to +4 % (DMA); $e_{l2}$ 54.3–59.7 pJ.
- **Where:** `report/model_fit.py`; `cost_tables.md`, "The model's gate-level terms"; `results/cluster/runs/2026-11-27_cost3_r1.md`.
- Amended by X122: fitted on every cluster netlist, not the five `dot3` points.

### X113 — The DMA engine per burst, the DMA alone

- **Decided:** `e_burst_pj` is the `dma` group alone, less its floor in `dot3_w8_cg`'s configuration window (3.37 pJ a cycle, X112's), per burst, the mean of X102's two copies: 78.08 pJ (76.18 at int8, 79.99 at int64). A copy's beat takes no crossbar access: the copies' crossbar sits at its floor (−0.06 and 1.11 pJ a burst above it, against D184's 3.29). Amends X102.
- **Why:** the netlist books the AXI in the rest, so X102's 106.40 pJ put the AXI's share in the DMA part and the copies at 1.22 of the netlist's DMA; the DMA reaches the banks through its own superbank port.
- **Where:** `report/dma_copy.py`, `report/model_fit.py`; `cost_tables.md`, "The DMA engine"; `results/cluster/runs/2026-11-27_cost3_r1.md`.

### X114 — A cluster's banks counted from its SAIFs

- **Decided:** a cluster's TCDM banks cost their reads and writes, counted per window from the SAIF, at the bank's `ram_table.csv` prices: writes = T1(`we_i`) / $t_{clk}$, reads = (T1(`req_i`) − T1(`we_i`)) / $t_{clk}$, exact because a bank writes only with `req_i` high; PT's averaged number kept beside it (`bank_counts.json`). The logic stays averaged PT (X20 · X60 · X74). Amends X75.
- **Why:** averaged PT takes `req_i` and `we_i` as independent (PITFALLS PT7) and puts the DMA's accesses 34–67 % under their price; the macro's Liberty model is CACTI's energy per access, so counts × prices is what time-based PT gives for it. Ryan, 27 Nov: counted on all 17 tier A points, with one time-based cross-check. The cross-check (COST3 R3, `mvt_column_cg`, `cluster pwr --time-based`): time-based PT's banks are 1.0046 of the counts over the program's 13 windows (1.0000 on every `dma_in`, within 1.1 % on every window), averaged PT's 0.828 (0.53–0.59 on `dma_in`); the counts equal SNAX-GVSoC's bank counters on 21 of 22 points.
- **Where:** `report/bank_counts.py`; `results/cluster/runs/2026-11-27_cost3_r1.md`, `2026-11-28_cost3_r3.md`.

### X115 — SNAX-GVSoC's runs by pricing: `ge/csyn2/`, `ge/ge1/`, `ge/`

- **Decided:** `ge/csyn2/` keeps CSYN2's energy runs of the 17 tier A points, `ge/ge1/` GE1's of the five `dot3_w*_cg` points (snax-forge `0416557`, bundles `b29bf0c`: the program their power runs used), and `ge/` the runs with the current prices (`cluster ge`, tier A only). `model-fit` and `ablation` read a point's run in that order (`model_fit.py`'s `GE_ORDER`); `ablation`'s `run` column is `ge/<point>.json` when it is not that run.
- **Why:** today's dot3 programs are not the ones their netlists ran (window cycles, `stall_in`, a `copies` counter), so a new dot3 run would not match its power reports; the fits must read the runs as priced before the terms, which the new runs already include (Ryan, 28 Nov).
- **Where:** `report/model_fit.py`, `report/ablation.py`, `cluster/README.md` ("ge"); `results/cluster/runs/2026-11-28_cost3_r3.md`.
- Amended by X122: `ge/` also holds COST3 R9's ten points, whose runs are priced with the terms; the fits read their beats from the priced `dma` part.

### X121 — A refused request's price from the blocks alone

- **Decided:** $r$ is measured on the streamer reader and the interconnect alone, on the whole grant grid (168 readers, 17 interconnects, 18 `xbar_mix` points, gated), each point also run idle (nothing requested) and refused (requests held while refused: a reader's TCDM `ready` random each cycle, the interconnect's inputs paired on one bank in step): $r = (E_{ref} - E_{grant} - (C_{ref} - C_{grant})\thinspace e_{idle}) / (R\thinspace e_{grant})$, $R$ the refused request-cycles, $e_{grant}$ a lane's or an access's granted price. One $r$ per block when every point is within ±20 % of its set's mean, else a table beside the grant prices; clamped at 0. The `mvt_v4` and `bicg_v2` pairs become checks. The interconnect's refused runs are also run against `apart` runs (the same grants, cycles and request fields, one input of a group valid at a time), at 2 and 4 inputs a bank, to split a refusal's energy into its first cycle and each further one. The result: the streamer's $r$ per reader, `streamer.csv`'s `r_refused` (0.072–0.262, not within ±20 %; `r_strm` its mean, 0.1505); the interconnect's $r$ its further cycles' share, 0.0018 (its first cycle's −0.002). Amends X111.
- **Why:** X111's $r$ was fitted on one of the two pairs it is checked on; the grant grid gives each point its own grant price on the same netlist and testbench (Ryan, 28 Nov). The idle runs also check the floor (X112) block by block, a check only. The first grid (COST3 R6): the streamer's $r$ 0.151 (0.072–0.262, falling with depth and channels) passes both pairs better than X111's, but the interconnect's 0.853 (3.2–3.9 pJ a refusal on `xbar`) puts mvt's pair at −18.4 % against the netlist's −10.1 %, where the cluster's 23 637 extra refusals cost about nothing above the floor; the refused-against-apart runs test whether the block's refusals cost in their first cycle, where the cluster's long-held ones would not (Ryan, 28 Nov). They cost nothing in either (R6c): R6's 3.2–3.9 pJ was the extra half-busy cycles' energy above idle.
- **Where:** `sim/sources/strm.py` (the modes), `sim/pwr.py` (`--mode`, `--group`), `report/refusal_fit.py`; `power.md`, "Streamer and interconnect"; `results/strm/runs/2026-11-28_cost3_r5.md` to `2026-11-28_cost3_r6c.md`; `report/strm_table.py` (`r_refused`), `report/model_fit.py`.

### X122 — The floor and transfers fitted on every cluster netlist, checked by leaving a kernel out

- **Decided:** `model-fit` fits the floor and $e_{l2}$ (X112's forms, unchanged) on every point of `energy.json`: 32 cluster netlists of 12 kernels (`dot3`, tier A, COST3 R9's two twins and eight other kernels). The floor reads the 28 points with a configuration window; $e_{l2}$ is pooled over every transfer window's beats, so the long transfers set it. The result: $k_s$ 0.1303 pJ, $a_x$ 1.251 + $b_x$ 0.0596 pJ an input, $f_{dma}$ 3.358 pJ, $e_{l2}$ 55.1 pJ (on `dot3` alone 0.126, 1.424 + 0.0574, 3.378, 54.48). `ablation` reports every point and, per kernel, its designs priced with the terms fitted without that kernel (leave-one-kernel-out). Not priced: an intercept for the streamers' floor and an extra price per transfer. Amends X112 and the fit input of X115.
- **Why:** the terms are an average over many designs rather than one sweep of one kernel (Ryan, 28 Nov). Leaving a kernel out moves the terms by about 2 % and its designs by under 0.4 % (0.906–1.105 of the netlist), so the fit is not tuned to any one kernel. The two effects the small designs show change no total by more than 3 %: an intercept only moves about 0.2 pJ a cycle between the streamers and the crossbar, and transfers of 1–8 beats cost up to 76 pJ a beat with no constant per-transfer part (Ryan, 30 Nov). The small designs read 0.90–0.97 of the netlist mostly because SNAX-GVSoC runs them 5–14 % faster than the RTL, which no price fixes.
- **Where:** `report/model_fit.py`, `report/ablation.py` (`loko`); `cost_tables.md`, "The model's gate-level terms"; `results/cluster/runs/2026-11-29_cost3_r9.md`, `results/cluster/runs/2026-11-30_cost3_r10.md`.
- Amended by X127: the fit set is pinned to these 32 netlists; later points are held out.

### X127 — The fit set pinned, later netlists held out

- **Decided:** `model-fit` fits the floor and $e_{l2}$ on `CALIBRATION`, X122's 32 netlists, and prices every point of `energy.json` added later with those terms as a held-out check (`model_fit.json`'s `held_out`); `ablation`'s leave-one-kernel-out fits on the calibration points too. Amends X122.
- **Why:** E2E1 G1 and GSYN1 added 17 netlists (the workloads' picks, GEMM1's arrays). Fitted on all 49, the crossbar's floor moves from 1.251 + 0.0596 to 1.424 + 0.0463 pJ an input and $e_{l2}$ from 55.1 to 51.7 pJ, without pricing the new points better: seven points then miss the floor by over 10 % (`vsum_i8_cg`, within before, and six new ones), against six new ones and no old one when the new points are held out. Held out, the terms price the 17 within 15 % on the streamers and crossbar together (the crossbar alone 46 % high on the 512 and outer arrays, the streamers 22 % low on the image stages), the DMA within 1 %, the transfers at 48–53 pJ a beat; SNAX-GVSoC with every term reads 1.02–1.17 of their netlists, against 0.91–1.11 on the calibration. A held-out check says more about the model than a refit, and the prices snax-forge uses stay as they are.
- **Where:** `report/model_fit.py` (`CALIBRATION`), `report/ablation.py` (`loko`), `report/test_model_fit.py` (`test_held_out_points`); `cost_tables.md`, "The model's gate-level terms".

## Reports and comparison

### X128 — Leakage at a faster clock: the 10 ns netlists, corrected by one design synthesized for it

- **Decided:** every cluster netlist stays synthesized at 10 ns. Its energy at a period $T$ is $C\thinspace k_\text{dyn}\thinspace e_\text{dyn} + k_\text{leak}\thinspace P_\text{leak}\thinspace C\thinspace T$, with $k_\text{leak}$ and $k_\text{dyn}$ the ratio of `matmul_inner_512_c<T>_cg`'s leakage power and dynamic energy per cycle to `matmul_inner_512_cg`'s over the program window, the design's six parts and the core and the rest apart (`clock-scale`'s `correction`; 1 at a clock without that netlist). Amends X126.
- **Why:** synthesized for 4 ns the 512 array closes timing; for 2 ns it misses by 0.551 ns (2.41 ns, about 400 MHz, the worst path from core 0's accelerator-request register into a streamer, not the copies). DC only resized logic (registers and macros unchanged, the cluster +2.5 % and +4.9 %). Leakage power rose 3.1 % and 12.1 % (the design's parts 3.1 % and 15.0 %, the crossbar most, 37.8 % at 2 ns), the dynamic energy per cycle 0.2 % and 0.7 % in the run window. With the correction no winner on the netlist or the model changes; a pair comes within 1 % or leaves it in two places, and τ moves by at most 0.10. So the 10 ns netlists, scaled and corrected, stand for every design. The paper states its energy at 4 ns (250 MHz), the clock the 512 array closes; 2 ns, which it misses, is not claimed (Ryan, 3 Dec).
- **Where:** `report/clock_scale.py` (`correction`, the `_k` views), `results/cluster/nangate45/clock_scale.json`; `results/cluster/runs/2026-12-03_clk1_r2b.md`, `2026-12-03_clk1_r3.md`.

### X130 — The paper's clock: 400 MHz, priced with the 2 ns netlist's factors

- **Decided:** the paper states every energy at 2.5 ns (400 MHz, `report/paper_clock.py`'s `PAPER_NS`). No netlist is synthesized for it: it takes the factors of `matmul_inner_512_c2_cg` (`ADOPT`), $k_\text{leak}$ 1.150 (design) and 1.062 (core and rest), $k_\text{dyn}$ 1.003 and 1.038, and `clock-scale` writes them as `correction.k["2.5"]`, the clock it was taken from in `correction.adopted`. Amends X128 (250 MHz, "2 ns not claimed").
- **Why:** the 512 array, synthesized for 2 ns, reaches 392 MHz (`fmax_mhz`, X2) with DC's default effort, its worst path in the cluster's own logic; 400 MHz is within what more effort closes, and the leakage a run pays falls with the period. Against 250 MHz no winner on the netlist or the model changes; leakage drops by about a third (Ryan, 4 Dec).
- **Where:** `report/paper_clock.py`, `report/clock_scale.py`; `results/cluster/nangate45/clock_scale.json`; `results/cluster/runs/2026-12-04_leak1_r2.md`.

### X131 — The reports state the whole cluster at the paper's clock

- **Decided:** `tier-check` adds a metric `total_paper` per level, the whole cluster (the six parts and the core and the rest, dynamic and leakage) at the paper's clock with X130's factors, beside the 10 ns views, with its order per kernel; the estimate's fixed part over its own cycles, SNAX-GVSoC's idle floor as the core's and the rest's dynamic energy. `snb-report` adds `e_paper_pj` per run, its dynamic energy and leakage at the paper's clock on the core and the rest's factors (the Snitch and GeMMX clusters have no six-part split).
- **Why:** every energy the paper compares across levels and clusters is the whole cluster's at one clock, from a committed report rather than a figure script (snax-forge D224).
- **Where:** `report/tier_check.py` (`metrics`), `report/snb_report.py` (`run_row`); `tier_check.json`, `e11.json`.

### X45 · X55 · X61 — Comparison CSVs

- **Decided:** `pixi run compare` writes `compare_done.csv` and `compare_untiered.csv` from committed gated rows only (no ratios), untiered parts from n2048, forge by design name (PITFALLS E5); nothing written on a gap, failure, repeat or split mismatch.
- **Why:** every comparison reads the same raw rows.
- **Where:** `TOOL.md`; `report/compare.py`; `results/runs/2026-11-16_cg5_r3.md`.

### X63 · X65 — Parts at n2048, total without csr

- **Decided:** kernel pages list n2048 parts; forge's total without csr (ctrl + datapath + glue) is the like-for-like figure; `<tag>_peripherals` (D168) stays in the CSVs only.
- **Why:** HLS has no CSR file; a part's energy comes from its own run.
- **Where:** `results/compare/README.md`; `results/forge/runs/2026-11-11_ctrl2_r5.md`.

### X64 · X46 — One page per kernel

- **Decided:** `compare-hls` writes `results/compare/` (replacing X46's single file): a README and per kernel a page and figure, generated parts between `<!-- gen:NAME -->` markers.
- **Why:** the one file passed 1,000 lines.
- **Where:** `results/compare/README.md`.

### X77 — forge's ctrl and datapath figure

- **Decided:** `<tier>/<kernel>_ctrl_dp.png`: forge's ctrl + datapath against HLS totals.
- **Why:** closest to an HLS block; differs from X63's figure only by glue (at most 1.1 µm²).
- **Where:** `results/compare/README.md`.

## Retired

### X26 · X27 · X35 · X43 — Retired, no successor

- **Decided:** X26, X27, X43 (SYN1's and SYN2's analysis code and local runs) and X35 (a limit of the ungated LinkBuffer table) are deleted, never reused.
- **Why:** their code, runs and table are gone (X79 · X87 · X88).
- **Where:** git history; the run notes citing them.
