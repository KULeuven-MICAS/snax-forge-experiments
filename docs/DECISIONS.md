# Decisions

What this repository has settled: one entry per live choice, in its current form. Flows are in [`TOOL.md`](TOOL.md), the folder READMEs and [`power.md`](power.md); the tables in [`cost_tables.md`](cost_tables.md); tool behaviour in [`PITFALLS.md`](PITFALLS.md).

Rules:

- An entry is a choice someone may want to reverse: what was decided, why, and where the detail lives. A change is written into the entry, not chained after it.
- Entries merged into one keep all their numbers in its heading, so a cite of any of them still finds it. A number is never changed or reused; a removed entry's text is in git history.
- A new decision gets the next free number, under its area, and names the run note that found it. Next free number: **X142**.

Retired numbers: X26, X27, X35 and X43 under "Retired" at the end.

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

- **Decided:** count free licences (`lmutil lmstat`) before a batch; PT threads = cores // jobs. At most 16 cores (24 on Ryan's word), never every licence: DC `-j 4 --cores 4`, power `--cores 16 -j 4`, one batch at a time. Cluster runs: X68.
- **Why:** host and licences are shared; a multicore DC run can hold several DC-Expert licences (PITFALLS L4).
- **Where:** `TOOL.md`, section 1.

### X17 — Licence errors are retried once

- **Decided:** a licence failure is retried once; a second is reported.
- **Why:** error -92 was transient (PITFALLS L1).
- **Where:** `syn/syn.py` `run_dc`, `sim/pwr.py`, `cluster/power.py`.

### X51 — Outputs zipped one per point

- **Decided:** each point's bulky outputs are one deterministic zip through `arc/arc.py`, unpacked into `tmp/` one point at a time; `pixi run arc check` ends every round with nothing left over.
- **Why:** the home's file quota is shared; loose outputs took about 116,000 inodes, the zips about 2,500.
- **Where:** `CLAUDE.md`, "Files are zipped".

## Libraries and synthesis

### X1 — Nangate 45 nm

- **Decided:** Nangate 45 nm Open Cell Library (typical, 1.10 V, 25 °C), `--tech nangate45`, the only library.
- **Why:** open, with CACTI memories at the same node (X47); OSU gscl45nm has 31 cells and broken pin limits.
- **Where:** `syn/tech/nangate45.json`.

### X2 — Clock 10 ns

- **Decided:** 10 ns on every point; `fmax_mhz` = 1000 / (`clock_ns` − `slack_ns`) is a lower bound. A cluster point may name another clock (X126), and recip's depth was chosen at 2.5 ns (X132).
- **Why:** one clock makes area and energy per cycle comparable; DC never upsizes for speed at 10 ns.
- **Where:** `syn/scripts/constraints.sdc`.

### X3 — No wire load; drive and load

- **Decided:** no wire-load model; inputs driven by `INV_X4`, outputs loaded with four `INV_X4` inputs (25.0 fF), max transition 0.25 ns; a run whose `area.rpt` shows a model fails.
- **Why:** the default changes timing and power and survives `auto_wire_load_selection false` (PITFALLS DC1).
- **Where:** `syn/scripts/dc_syn.tcl`.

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

- **Decided:** `--clk-gate` runs `clock_gating.tcl` with `compile_ultra -gate_clock`, tags the run `_cg` and its rows `clk_gate` 1. Every source and HWCOST's tables (X83) are gated; ungated twins and the 15 nm library were removed.
- **Why:** real designs are gated; ungated windows were 46 to 82 % idle clocking, the cluster's energy 2 to 5 times too high.
- **Where:** `syn/README.md`, "Clock gating".

## Power

### X7 — Energy from simulated activity

- **Decided:** a zero-delay Questa run of the mapped netlist, then PrimePower averaged mode with DC's netlist, library and constraints; no resynthesis.
- **Why:** DC's default activity follows structure, not work (PITFALLS DC4); zero delay suits an unplaced netlist and a per-cycle model.
- **Where:** `power.md`.

### X8 — Activity through vcd2saif

- **Decided:** the TB dumps a VCD over the window, `vcd2saif` makes the SAIF for PT's `read_saif`, the VCD goes at once; Questa's SAIF is unused.
- **Why:** Questa 2022.4's SAIF is wrong at zero delay (PITFALLS Q4); vcd2saif matches PT's `read_vcd` within 0.1 %.
- **Where:** `power.md`, "Stages".

### X9 — Every SAIF is checked

- **Decided:** T0 + T1 + TX = DURATION on every driven net, the clock's TC = 2 x cycles; at least 99 % of nets annotated (95 % of driven nets on a cluster); a failure fails the point.
- **Why:** coverage alone passed a defective SAIF.
- **Where:** `sim/pwr.py` `saif_check`.

### X11 — Flop energy is clock plus register

- **Decided:** flop energy is always e_clk + e_reg.
- **Why:** PT books a clock edge under register when the output toggles, else under clock (PITFALLS PT3).
- **Where:** `power.md`, "Energy quantities".

### X12 — Vitis's window

- **Decided:** rising edges from the first sampling `ap_start` = 1 to the first sampling `ap_done` = 1; the window runs between the falling edges before them. Other sources: X23, X44, X73; E7: X118.
- **Why:** equals cosim's latency with no offset.
- **Where:** `power.md`, "Stages".

### X13 — Busy-window dynamic energy

- **Decided:** per cycle E_comb and E_flop = E_clk + E_reg + E_seq; per task (E_comb + E_flop) x cycles; leakage apart (X106); idle windows only for blocks (X31) and the cluster (X73).
- **Why:** snax-forge's models take dynamic activity per active cycle.
- **Where:** `power.md`, "Energy quantities".

### X18 — No dumps kept

- **Decided:** no VCD, WLF or compiled design kept; the zip holds `tb.json`, the SAIF and PT's reports.
- **Why:** a VCD grows with nets x cycles; the rest rebuilds in seconds.
- **Where:** `power.md`, "Run folder".

### X19 — rand64 stimulus

- **Decided:** full-range int64 from NumPy's `default_rng(0)`, stream by stream in `tb.json` order, then the pins; default HLS task 64 beats (`b64`), every input bit toggling.
- **Why:** energy must not depend on how narrow the test values are.
- **Where:** `power.md`, "Stages".

### X90 — Narrow forge points

- **Decided:** at `types=i8` or `i16` each input is full-range at its dtype (X19's seed), packed 64 / bits a word little-endian (snax-forge D142), outputs wrapped to int32; a packed output is checked whole.
- **Why:** every bit toggles as rand64 at int64 does, and the int32 wrap is what the hardware computes.
- **Where:** `power.md`, "Forge".

### X20 · X60 · X74 — Power results

- **Decided:** `power_pt.csv` one row per point, size and seed; `power_pt_modules.csv` one per hierarchical cell; a cluster one per window (`e_win_pj`), from one VCD and one averaged PT session.
- **Why:** the model needs energy per cycle and firing; time-based mode halves clock-pin energy (PITFALLS PT10).
- **Where:** `power.md`, "Energy quantities" and "What is committed".

### X25 · X10 — PT the reference, setup check a diagnostic

- **Decided:** PT with simulated activity is the reference, DC's power an early check; `pwr setup-check` prints PT-vs-DC differences and never fails a point; the wire-load and SAIF checks stay gates.
- **Why:** they agree within 0.02 % on nangate45 and differ only in default-activity propagation (PITFALLS PT2).
- **Where:** `power.md`, "What is committed"; `TOOL.md`, section 4.

### X76 — 1 ns clock read as 10 ns

- **Decided:** each cut VCD's `$timescale 1ps` becomes `10ps`, so snax_cluster's 1 ns run reads as 10 ns.
- **Why:** zero-delay activity does not depend on the period; X9 and PT's clock then hold.
- **Where:** `sim/pwr.py` `vcd_windows`.

## Memory

### X47 · X100 — SRAM from CACTI 7, lstp cells

- **Decided:** one-port banks, no ECC, from CACTI 7 (`pixi run ram-build`) at 45 nm, itrs-lstp cells and peripherals; lstp's 1.1 V is Nangate's, so nothing is scaled; a bank's leakage is CACTI's subthreshold plus gate leakage.
- **Why:** OpenRAM gives one power for read, write and idle; CACTI gives both energies, area and leakage in 0.2 s. At itrs-hp 32 banks leaked more a cycle than any design's dynamic energy; an L1 like this one would use low-standby-power cells.
- **Where:** `ram/README.md`.

### X48 — SRAM table a lookup

- **Decided:** `ram_table.csv`: depth 32–4096 (step 32) x width 8–256 (step 8), 4,095 rows, never interpolated.
- **Why:** CACTI jumps up to 30 % between neighbours (PITFALLS C5); the best fit misses by 6 %.
- **Where:** `cost_tables.md`, "SRAM banks".

### X49 — Generated SRAM macros

- **Decided:** `pixi run ram lib` writes a Liberty model and a counting Verilog model (`RAMCOUNT`) with `tc_sram_impl`'s ports; never committed.
- **Why:** CACTI has no Liberty; the table's own numbers add no second model.
- **Where:** `ram/README.md`.

### X50 — Counted memory accesses

- **Decided:** a single point's macros cost counted reads and writes x table energies, plus PT for the rest; clusters: X114.
- **Why:** averaged PT is 12.5 % low on macros (PITFALLS PT7); counters are exact.
- **Where:** `cost_tables.md`, "SRAM banks".

## Cost tables

### X28 — The char source

- **Decided:** `char/points.json`, one catalogue datapath a point; `pixi run char-rtl` runs `gen-block` into `rtl/char/`, refusing a dirty checkout; a group of points made at a later snax-forge commit records it (`source.snax_forge_<group>`).
- **Why:** a result traces to the RTL synthesized (as X21).
- **Where:** `TOOL.md`; `results/char/README.md`.

### X29 — The block grid

- **Decided:** 27 int64 points: SimdLanes add, mul and the accumulating Mac at W = 1, 8, 32; TreeAccumulate W = 1–32; SerialAccumulate W = 2–32; LinkBuffer D = 1–16 (W = 1), D = 1 at W = 8, 32; beside them the forms of X89, X94, X97, X98, X99, X116 and X132.
- **Why:** the forms forge uses, enough for a first-order model.
- **Where:** `char/points.json`.

### X30 — A block alone

- **Decided:** `syn.py --source char` synthesizes the block as top, X22's settings, into `char_synth.csv`.
- **Why:** alone equals inside an accelerator within 0.05 %.
- **Where:** `results/char/README.md`.

### X31 — Block windows

- **Decided:** fixed 128-cycle windows: `busy` and `idle` for compute blocks, `stream` for LinkBuffer; inputs change at the rising edge, after a lead-in of the window's kind.
- **Why:** the model needs busy and idle apart; falling-edge inputs doubled transitions.
- **Where:** `power.md`, "Char".

### X32 — VCD cut per window

- **Decided:** `vcd_windows` cuts one VCD per window and vcd2saif runs on each cut (char, streamer, xbar, cluster).
- **Why:** on a shared VCD vcd2saif adds a phantom toggle (PITFALLS VS1).
- **Where:** `power.md`, "Stages".

### X33 — char_power.csv and e_hold

- **Decided:** one row per point and window; e_hold = mean idle energy per sequential cell of the registered blocks; an idle LinkBuffer costs flops x e_hold; the spread is reported, not checked.
- **Why:** a held register costs its gate's share, so points spread with the bits per gate (X83).
- **Where:** `results/char/README.md`.

### X34 — busy_t1, duty50 dropped

- **Decided:** busy and idle only (stream for LinkBuffer); an isolated accumulator fire costs 25 to 30 % more, a known limit.
- **Why:** `busy_t1` was within 5 % of busy; `duty50` is a check.
- **Where:** `results/char/char_table.md`, "Known limits".

### X37 · X36 — char.json, the block model

- **Decided:** `char-export` writes `char.json` from gated rows: flop constants per sequential cell, control's counter factor, per block and type pair comb area and energy a fire with a lane rule (X89).
- **Why:** it lands within 0.997 to 1.035 of the forge kernels at W = 8 and 32; 0.92 to 1.40 in energy on narrow types.
- **Where:** `results/char/README.md`, "The block model".

### X89 — The type axis

- **Decided:** each compute block at its 10 width pairs (8 to 64, w_out ≥ w_in) at one lane count, FifoPacker one point per type and lanes in; over lanes `copy` for lane-copy blocks, `slope` (int64 per-lane cost x w_in / 64) for narrow folds; LinkBuffer x w / 64.
- **Why:** DC trims sign bits differently per block (shared ratios missed by 2x); the slope lands within 1 to 5 % on area.
- **Where:** `results/char/char_table.md`, "The type axis".

### X94 — The input slicer

- **Decided:** `FifoSlicer` (D180) at int32 x1, int16 x1, x2, int8 x1, x2, x4, gated, windows `busy` and `idle`; one `char.json` entry per lane type and lanes.
- **Why:** HWCOST listed it in `char.missing`; d_in sets the cost.
- **Where:** `results/char/char_table.md`, "FifoSlicer".

### X97 — The Mac's bank of rows

- **Decided:** the `Mac` with R rows (D191) at int8/int32, R = 2 to 16, W = 4, 8, against its rows-1 base, gated; fitted forms in `char.json`'s `bank` (D193).
- **Why:** the flop-only estimate gave 0.76 to 0.87 of the area, up to 3.37 times the energy; with the forms 0.99 to 1.01 and 0.90 to 1.06 (PITFALLS DC20).
- **Where:** `results/char/char_table.md`; `char/checks.py --bank`.

### X98 — Mixed input pairs

- **Decided:** a block whose inputs differ in width (a SimdLanes mul and the Mac at int8 × int32) is measured at its exact `inTypes` as its own `char.json` entry, `char_table` keying it by both input widths.
- **Why:** atax multiplies A at int8 by t at int32, which the lookup priced at int32 × int32; measured, the Mac's comb is about a third of the way from int8 × int8 to int32 × int32.
- **Where:** `results/char/char_table.md`, "Mixed input pairs".

### X99 — SimdLanes' scalar forms

- **Decided:** each SimdLanes form with a scalar the estimate looks up (a scale by k, `max` with k baked, axpby with k1 and k2 from CSRs or baked) is its own `char.json` entry at W = 1, keyed by its scalars, `copy` over lanes. A scalar from a CSR is an input pin the testbench holds at one random full-width value a window, outside the toggle check.
- **Why:** gesummv, axpy and relu have scalars, which `char.json` priced at 0 (`char.missing`); a held scale by a CSR k costs about 0.8 of the plain multiplier a fire.
- **Where:** `results/char/char_table.md`, "Scalar forms"; `power.md`, "Char".

### X116 · X117 · X132 · X133 — The workloads' SimdLanes forms and folds, each at its own params

- **Decided:** the blocks the workloads added are measured alone, gated, at X2's 10 ns, each its own `char.json` entry at W = 1 at its exact params and types, `copy` over lanes, its W = 8 point a check of the rule: E2E1's requant, axpbypcz and threshold (X116); the encoder's iexp, recip, qmul, rqadd and requant with CSR settings, the folds at max, the Mac of int16 E and int8 V, the mul of int16 × int8 and the identity requant (X132, X133). A slot from a CSR holds a value a window drawn inside the data's range (a threshold's k inside a's range, X117; d, lo and hi from `clamp_slots`), so the outputs move; T2's tail requant switches between its tasks' settings and identity inside the busy window. The halo link has no entry: its taps are wires, priced by its flops. recip's depth is the smallest S whose slack at 2.5 ns is not negative, from a timing-only DC run: S = 8 (snax-forge D229).
- **Why:** the lookup keys these ops at their own types and slots, and without entries every workload design raised `char.missing`; a full-width k or d held the output constant, pricing the block at nearly nothing. The copy rule prices a unit with d from a CSR high by about 100 µm² a lane beyond the first (the pin's encoder is built once).
- **Where:** `results/char/char_table.md`, "E2E1 forms", "HaloLink", "E2E3 forms" and "E2E3 mixed and identity forms"; `power.md`, "Char"; `sim/pwr.py` (`threshold_k`, `clamp_slots`, `requant_tasks`).

### X52 · X82 — Reader and interconnect characterized

- **Decided:** reader over depth {2, 4, 8, 16} x loops 1–7 x channels {1, 2, 4, 6, 8, 16} (168), interconnect over inputs 4–64 x banks {16, 32, 64} (27, energy where inputs ≤ banks), totals only; a writer priced as a reader.
- **Why:** the model scales from these full-rate costs; gate counts are read, not gated (Ryan, 13 Nov).
- **Where:** `cost_tables.md`; `power.md`, "Streamer and interconnect".

### X53 · X54 — STRM tables and interpolation

- **Decided:** `pixi run strm-table` writes `streamer.csv`, `xbar.csv`; linear one axis at a time between grid values, the interconnect's energy linear in 1/inputs; above inputs = banks the value at inputs = banks (by kind, X93).
- **Why:** near multilinear; energy a + b/n fits 1/inputs exactly (leave-one-out 2.5 % against 9.0 %).
- **Where:** `cost_tables.md`, "Reading a table".

### X70 · X71 · X93 — The interconnect by input kind

- **Decided:** `xbar_mix` ties inputs as the cluster does (inputs {16, 32, 64} x banks {16, 32, 64}, read-write, read-only and write-only). `xbar_kinds.json`'s area is `xbar.csv`'s scaled by the share of each kind's inputs (X71); an access of kind k costs $e_{access}(b, b)\thinspace(1 - g_k(b))$, $g_k$ the all-kind-k saving at n = b, linear in b (X93).
- **Why:** with every input read-write HWCOST was +74 %, as DC removes what the ties make dead; one-kind channels paid 0.67 to 0.81 of the read-write price, with the factors 0.94 to 0.99 at W ≤ 8.
- **Where:** `cost_tables.md`, "Read-only and write-only inputs" and "The energy by input kind"; `syn/README.md`, "The xbar_mix source".

### X83 · X85 — Clock-gated block tables

- **Decided:** tables from `clk_gate` 1 rows, a clock gate a sequential cell; beyond a grid the outermost line continues, clamped at 0.
- **Why:** gated clusters barely idle-clock, and the hold term is negligible.
- **Where:** `cost_tables.md`.

### X101 — Leakage in the tables

- **Decided:** the tables carry the clock-gated points' leakage beside their area, no new runs: `char.json`'s `flop.leak_uw` and each point's `leak_comb_uw`, `streamer.csv` and `xbar.csv`'s `leak_uw`. A block leaks $P_{comb} + n_{bits} P_{flop}$.
- **Why:** leakage is paid every cycle a design runs and follows what is placed; over the 87 char points the formula is a median 0.09 % from DC, at most 10 %.
- **Where:** `cost_tables.md`, "Leakage".

## Sources

### X14 — tb.json is internal

- **Decided:** an adapter per source (`sim/sources/`) writes `tb.json` from the producer's outputs; producers are never changed to be measured.
- **Why:** this repository is the measuring side.
- **Where:** `power.md`, "Stages".

### X21 — The forge source

- **Decided:** `forge/points.json` (`<tier>/<kernel>/<case>_w<W>`); `pixi run forge-rtl` zips snax-forge's bundles into `rtl/forge/`, each row recording its commit; dirty bundles refused.
- **Why:** trace to the RTL without changing snax-forge.
- **Where:** `TOOL.md`.

### X22 — Forge synthesis

- **Decided:** `<tag>_shell_wrapper` with hierarchy kept, boundary optimization on; rows add `csr_um2`, `ctrl_um2`, `datapath_um2`, `glue_um2`.
- **Why:** only a kept hierarchy splits control and datapath; glue under 0.1 %.
- **Where:** `syn/README.md`, "The forge source".

### X23 · X58 — Forge power, driven as LOWER

- **Decided:** `csr_seq.sv` writes LOWER's JOBS, JOB_BEATS and scalar CSRs then START, streams in streamer order; the window runs from START's edge to one cycle before done, BUSY_COUNTER beside it (X56). A point whose program is more than one task is driven as its program (X118).
- **Why:** LOWER is what the cluster runs; a per-group rule failed for untiered recipes.
- **Where:** `power.md`, "Forge".

### X24 — Reference task n2048

- **Decided:** one task of N = 2048 per input stream on every side; untiered relu, axpy n2048, matadd m32_n64, rowsum m16_n128. E7 at int8 takes its own sizes (X118).
- **Why:** comparable at every W and tool, at least 128 beats at W = 16.
- **Where:** `power.md`, "Stages".

### X38 — The HLS cases

- **Decided:** Vitis opt, Vitis dace, Bambu, Google XLS at a 10 ns HLS clock, W ≤ 16.
- **Why:** W = 32 needs 96 interconnect ports; Vitis unopt is a known-poor baseline.
- **Where:** `syn/README.md`, "Sources".

### X39 — HLS sources, port guard

- **Decided:** three HLS sources with own root, cases, clock and reset; a port guard runs before DC (`syn.py check-ports`).
- **Why:** Bambu's folders were once read with Vitis's port names.
- **Where:** `syn/README.md`, "Sources".

### X42 — Cycle CSVs with provenance

- **Decided:** `pixi run import-cycles` copies the cycle CSVs byte for byte with a `SOURCE` file; untracked or modified files refused.
- **Why:** a byte copy cannot drift.
- **Where:** `TOOL.md`.

### X44 — Bambu and XLS power

- **Decided:** measured as Vitis by their own handshakes: Bambu `start_port` to `done_port`, XLS cfg transfer to last output; one port table in `SOURCES`.
- **Why:** each handshake marks its task.
- **Where:** `power.md`, "Bambu" and "XLS".

### X56 — Cycles within 5 %

- **Decided:** the window is the measurement; expected cycles sit beside it, failing a point only past 5 %.
- **Why:** past 5 % means a wrong size, CSR or stimulus.
- **Where:** `sim/pwr.py` `CYCLES_TOL`.

### X57 — Untiered forge at int64

- **Decided:** relu, matadd, axpy, axpy_baked bundled at int64 through a temporary recipe's `dtypes`.
- **Why:** int32 in snax-forge, every other point int64.
- **Where:** `forge/bundles.py`.

### X62 — Vitis RAM to SRAM macro

- **Decided:** each one-port Vitis RAM becomes a CACTI macro (`ram/vitis_ram.py`), else the point parks or `--with-ram` builds it from flops; counted energy (X50) in `e_ram_pj`.
- **Why:** unparks the dace points; only the memory differs.
- **Where:** `syn/README.md`, "Sources".

### X118 · X119 · X120 · X123 — E7 at int8, one spec for every tool

- **Decided:** E7 runs at forge's `i8` preset (int8 in; int32 products, sums and outputs), W = 8, 4096 elements a stream (levels 1 and 2: the basic blocks, dot and matvec's row form) or 64 × 64 (tier A), data uniform over each type; cases Vitis opt, Bambu, XLS. Each stream's element is snax-forge's dtype of the array its port carries; cycles are the port window, first input beat accepted to last output beat, the same for every tool; operands used again are streamed again in forge's order. A forge point whose program is more than one task is driven as its program, `forge/query.py program` walking snax-forge's task list against the bundle's `main.c`, the DMA left out. forge's stream adapters are their own area part (`adapt_um2`). forge's engine per kernel: its form with the lowest energy among those within 1 % of the fewest cycles, control and datapath (X63).
- **Why:** one spec, the type and width §C uses, and one cycle count for every tool; tier A's forms are programs, not one task; matvec's column form cannot pack its lanes at int8, so level 2 takes the row form every tool builds as it builds dot.
- **Where:** `power.md`, "Narrow streams and the port window" and "Programs and streams entries"; `results/compare/README.md`; hls-exercises `docs/HLS_VS_FORGE.md`.

## Cluster

### X66 — Cluster SRAMs generated

- **Decided:** `cluster/mem.py` turns clustergen's `--memories` into one `tc_sram_impl.sv`, models and `sram_models.f`; per run, uncommitted.
- **Why:** one file swaps every memory; 0 Verilator mismatches against tech_cells_generic.
- **Where:** `cluster/README.md`.

### X67 · X81 · X84 · X108 — Cluster source and checks

- **Decided:** a snax-forge design in snax_cluster's main cluster, in `cluster rtl`, `syn`, `gls`, `pwr`. The `rtl` step also runs the quiet ELF on the RTL and the point's energy run on SNAX-GVSoC, gated on data and `[SUCCESS]` only; D123 and the quiet windows are recorded, never gates. The netlist run is gated on data, timing (within 10 %), swap and `[SUCCESS]`; RAMCOUNT allows one extra access per instance.
- **Why:** a wrong program is found before a night of DC; the RTL's timing is the truth, the model's gap investigated, not gated (Ryan, 26 Nov); `+initreg+0` allows one time-0 access (PITFALLS Q8, Q14).
- **Where:** `cluster/README.md`; `cluster/cluster.py`, `cluster/check.py`.

### X68 — Cluster constraints and budget

- **Decided:** `cluster/cluster.sdc`: reset and static ports false-pathed, I/O delay 30 % (AXI), 10 % (CSR); `SYN_IGNORE_LOAD=1` (PITFALLS DC13); cores and lanes as X109.
- **Why:** a cluster sits in a SoC.
- **Where:** `cluster/README.md`.

### X72 — Cluster area in groups

- **Decided:** `cluster/groups.json` path rules; a node's area goes to its first matching group, else its parent's.
- **Why:** nothing lost or counted twice.
- **Where:** `cluster/README.md`.

### X73 — Cluster windows and span

- **Decided:** the quiet program writes CSR `0x7c5` (port `obs_o`) per section; windows between marks, idle ones too; the span from the first mark to the check's.
- **Why:** marks from the netlist run; on `dot3_w16` they equal the RTL cycles.
- **Where:** `cluster/README.md`.

### X75 · X114 — Cluster banks counted from the SAIFs

- **Decided:** a cluster's TCDM banks cost their reads and writes counted per window from the SAIF (writes from `we_i`, reads from `req_i` less writes), at the bank's `ram_table.csv` prices; PT's averaged number kept beside it. The logic stays averaged PT.
- **Why:** averaged PT takes `req_i` and `we_i` as independent (PITFALLS PT7) and puts the DMA's accesses 34–67 % under their price; time-based PT agrees with the counts within 0.5 %, and the counts equal SNAX-GVSoC's bank counters on 21 of 22 points.
- **Where:** `report/bank_counts.py`.

### X78 · X80 · X86 — Cluster sweep over W

- **Decided:** `cluster-sweep` writes `sweep.csv` (long form) and four figures, stacking memory, control, streamers, crossbar, datapath, then not-priced. Raw data only; it no longer reproduces its files (snax-forge open item 135).
- **Why:** read by hand (Ryan, 12 Nov).
- **Where:** `cluster/README.md`.

### X91 · X124 · X140 — Comparison clusters as snb configs

- **Decided:** the clusters Atelier is compared with are `snb` configs, one gated netlist each through `cluster/snb.py`: the Snitch-only clusters of 1, 5 and 9 cores (X91), the KUL cluster's GeMMX as it is in snax_cluster (`gemmx_cg`, X124) and FlexiGen's VersaCore clusters for the MLP, KWS and the transformer layer (X140, at full-range data). Each run is gated on `[SUCCESS]` and its program's error count, not D123; a config's `groups` name its accelerator, streamer and DMA, which `snb-report` sums into coarse parts.
- **Why:** no SNAX-GVSoC model exists for them, and their netlist runs equal the RTL to the cycle; GeMMX and FlexiGen are clusters built by hand around one workload, a fair outside comparison, FlexiGen tuned to GRID1's workloads by its author on the same data.
- **Where:** `cluster/snb_points.json`, `cluster/README.md`, "snb"; `report/snb_report.py`.

### X92 · X125 — The comparison clusters' energy

- **Decided:** E11's run energy is the window's dynamic energy (`e_win_pj`), its leakage reported beside it: PrimePower's leakage less the macros, plus the config's macros at `ram_table.csv`'s lstp leakage (X125). At the paper's clock both are added (`e_paper_pj`, X131).
- **Why:** Snitch runs take 50 to 200 times forge's cycles, so leakage is shown apart; SNB1's first netlists linked the hp macros, whose leakage is a table value either way, so no run is repeated (Ryan, 3 Dec).
- **Where:** `report/snb_report.py` (`lstp_leakage`).

### X135 — Every requant counts as an operation

- **Decided:** a kernel's $n_\text{op}$ (`snb_points.json`) counts a product two and every other arithmetic step one, each requant output among them (its shift and clamp as one); `rqadd` and `qmul` count two.
- **Why:** the workload figures compare Atelier and OpenGeMM on one count per workload, and products alone left out work both do; the change moves η by at most 1.5 % and no cycles or energy.
- **Where:** `cluster/snb_points.json` (`n_op`); `cluster/README.md`, "snb".

### X95 · X96 · X102 · X113 — A DMA copy's energy

- **Decided:** D182's transposed copy runs as `dma_transpose` on `snitch1_cg` at 64 × 64, int8 and int64, against D184's price (X95). Each burst reads and writes a 64-byte superbank, 8 banks each way (X96). The engine costs `e_burst_pj` a burst on top: the `dma` group alone less its floor, the mean of the two copies (X102, X113); a copy takes no crossbar access.
- **Why:** the copy cost 3× D184's first price; the AXI's share is in the rest, as the netlist books it, and the DMA reaches the banks through its own superbank port.
- **Where:** `report/dma_copy.py`; `cost_tables.md`, "The DMA engine".

### X103 — The cluster's fixed parts

- **Decided:** `cluster_fixed.json` holds, per group HWCOST leaves out but the banks, its area, its leakage in `dot3_w8_cg`'s run window (the I-cache macros from the lstp table) and its idle floor, summed into three parts: core, DMA, rest. The TCDM bank logic has no floor: it moves with L1 traffic.
- **Why:** snax-forge's area parts and the energy run's cluster line need what every design pays; one point stands for all, the floor moving by about 1 pJ a cycle over W.
- **Where:** `report/cluster_fixed.py`; `cost_tables.md`, "The cluster's fixed parts".

### X104 · X138 — A point's sets are its forge command, priced as flow does

- **Decided:** `pixi run forge` takes the point's `sets` and nothing else; `W` is the point's label. `cluster-hwcost` prices a point's dotted sets (`design.`, `memory.`, `platform.`) through snax-forge's own flow path, so its parts equal the grid rows'.
- **Why:** tier A's recipes name their lanes differently and their sets are `paper/`'s rows copied verbatim; the grids' stars carry `design.data=full` and memory passes, which a plain parameter list refused.
- **Where:** `cluster/cluster.py` (`bundle_command`), `cluster/hwcost.py`; `cluster/README.md`.

### X105 · X139 — One netlist per hardware

- **Decided:** a point with `netlist_of` adopts its twin's netlist when the two bundles' hardware is byte-equal and snax_cluster changed no RTL file since the twin's DC run; else it is synthesized on its own.
- **Why:** a schedule or a layout changes the program, not the cluster, and DC is most of a point's time; an adoption must fail where the netlist's later steps would.
- **Where:** `cluster/cluster.py` (`adopt`, `twin_rtl_changes`), `cluster/check.py` (`hardware_diff`).

### X106 — Dynamic and leakage per group, apart

- **Decided:** `cluster-energy` records each group's leakage per window beside its dynamic energy, never summed into it; `groups.json` maps the groups to snax-forge's eight parts.
- **Why:** dynamic alone and dynamic with leakage are both compared; the sum is made where it is read.
- **Where:** `report/cluster_energy.py`, `cluster/groups.json`.

### X107 — The lstp macros only

- **Decided:** before DC and before PT the three macros' `.db` are checked against their sha256 (`check.LSTP_DB_SHA256`); a mismatch stops the step.
- **Why:** every cluster netlist before CSYN2 linked the hp macros; the two kinds differ only in their numbers.
- **Where:** `cluster/check.py` (`db_check`).

### X109 · X136 · X137 — One run at a time per lane, at most two lanes

- **Decided:** `cluster/batch.sh` takes `CORES`, `--steps` and `KEEP_GOING=1`; one DC, Questa or PT run at a time per lane. Two lanes may run at once, each with its own snax_cluster checkout and `BATCH_OUT`, when the licences leave each lane one of each tool; the merged CSVs are written under `arc.results_lock()`. Every `podman run` mounts the common folder of the repos and their git data (`git rev-parse --git-common-dir`).
- **Why:** a night holds about 12 hours; what lanes would share (snax_cluster's generated folders) is per checkout, every other output per point; with worktrees the image found no submodule unless the git data was mounted.
- **Where:** `cluster/batch.sh`, `arc/arc.py` (`results_lock`), `cluster/cluster.py` (`mount`); `TOOL.md`, section 7.

### X110 — Untracked files do not make a checkout dirty

- **Decided:** the cluster driver's clean check on snax-forge and snax_cluster ignores untracked files; a tracked change still refuses the run.
- **Why:** the editor's Save writes Ryan's own recipes into `recipes/custom/`; they change no bundle.
- **Where:** `cluster/cluster.py` (`check_repos`).

### X111 · X121 — A refused request's price, from the blocks alone

- **Decided:** a refused request costs $r$ of a granted one, measured on the streamer reader and the interconnect alone over their whole grant grid, each point also run idle and refused: the streamer's $r$ per reader (`streamer.csv`'s `r_refused`), the interconnect's its further cycles' share; the banks pay nothing. The `mvt_v4` and `bicg_v2` cluster pairs are the checks.
- **Why:** a refusal priced as a grant put contiguous mvt 32 % above its padded twin against the netlist's 10 %; a price fitted on the pairs it is checked on proves nothing, and the grid gives each point its own grant price on the same netlist (Ryan, 28 Nov).
- **Where:** `report/refusal_fit.py`, `report/model_fit.py`; `cost_tables.md`, "The model's gate-level terms"; `power.md`, "Streamer and interconnect".

### X112 · X122 · X127 — The idle floor and the L2 ↔ L1 transfers, fitted on a pinned set

- **Decided:** the floor per cycle of the parts that stay clocked (the streamers per mover or channel, the crossbar per input with an intercept, the DMA) is fitted on the configuration windows, and a transfer beat's $e_{l2}$ on the transfer windows, of a pinned calibration set: 32 cluster netlists of 12 kernels (`CALIBRATION`). Each kernel left out in turn is the check; later netlists are priced with those terms as a held-out check.
- **Why:** the terms are an average over many designs, not one sweep of one kernel; leaving a kernel out moves its designs by under 0.4 %. A refit on later points moved the terms without pricing them better, so a held-out check says more about the model (Ryan, 28–30 Nov).
- **Where:** `report/model_fit.py` (`CALIBRATION`), `report/ablation.py` (`loko`); `cost_tables.md`, "The model's gate-level terms".

### X115 — SNAX-GVSoC's runs by pricing: `ge/csyn2/`, `ge/ge1/`, `ge/`

- **Decided:** `ge/csyn2/` keeps CSYN2's energy runs, `ge/ge1/` GE1's of the five `dot3_w*_cg` points, and `ge/` the runs with the current prices; `model-fit` and `ablation` read a point's run in that order.
- **Why:** today's dot3 programs are not the ones their netlists ran, so the fits read the runs their power reports match (Ryan, 28 Nov).
- **Where:** `report/model_fit.py` (`GE_ORDER`), `report/ablation.py`; `cluster/README.md`, "ge".

### X134 · X141 — The run side in tier-check

- **Decided:** `tier-check` gives every view over the run side, the quiet build's `streamer_config`, `acc_config` and `run` windows (snax-forge D235), beside the program window, less the configuration the default build hides behind the run before (`hidden_config`); it reads the grids' rows and puts a grid's designs under their workload.
- **Why:** Fig. 14 counts the run side, so the gate level's check of its stars must count the same cycles and energy.
- **Where:** `report/tier_check.py` (`RUN_KINDS`, `hidden_config`, `hide`).

## Reports and comparison

### X128 · X126 · X130 · X131 — Energy at the paper's clock, from the 10 ns netlists

- **Decided:** every cluster netlist stays synthesized at 10 ns. Its energy at a period $T$ is $C\thinspace k_\text{dyn}\thinspace e_\text{dyn} + k_\text{leak}\thinspace P_\text{leak}\thinspace C\thinspace T$, the factors the ratio of the 512 array synthesized for that clock to its 10 ns twin, the design's parts and the core and the rest apart (`clock-scale`). The paper's clock is 2.5 ns (400 MHz), with the factors of the array synthesized for 2 ns (X130). A point's `syn` may set `clock_ns` for such a twin (X126). `tier-check` and `snb-report` state the whole cluster, dynamic and leakage, at that clock (X131).
- **Why:** at 10 ns a design's leakage is 0.3–2.7× its dynamic energy, enough to reorder the limits; with the correction no winner changes, so the 10 ns netlists stand for every design. The array synthesized for 2 ns reaches 392 MHz with DC's default effort, so 400 MHz is within reach (Ryan, 3–4 Dec).
- **Where:** `report/clock_scale.py`, `report/paper_clock.py`; `results/cluster/nangate45/clock_scale.json`; `report/tier_check.py`, `report/snb_report.py`.

### X45 · X55 · X61 — Comparison CSVs

- **Decided:** `pixi run compare` writes `compare_done.csv` and `compare_untiered.csv` from committed gated rows only (no ratios), untiered parts from n2048, forge by design name (PITFALLS E5); nothing written on a gap, failure, repeat or split mismatch.
- **Why:** every comparison reads the same raw rows.
- **Where:** `TOOL.md`; `report/compare.py`.

### X63 · X65 — Parts at n2048, total without csr

- **Decided:** kernel pages list n2048 parts; forge's total without csr (ctrl + datapath + glue) is the like-for-like figure; `<tag>_peripherals` stays in the CSVs only.
- **Why:** HLS has no CSR file; a part's energy comes from its own run.
- **Where:** `results/compare/README.md`.

### X64 · X46 — One page per kernel

- **Decided:** `compare-hls` writes `results/compare/`: a README and per kernel a page and figure, generated parts between `<!-- gen:NAME -->` markers.
- **Why:** one file passed 1,000 lines.
- **Where:** `results/compare/README.md`.

### X77 — forge's ctrl and datapath figure

- **Decided:** `<tier>/<kernel>_ctrl_dp.png`: forge's ctrl + datapath against HLS totals.
- **Why:** closest to an HLS block; differs from X63's figure only by glue.
- **Where:** `results/compare/README.md`.

## Retired

### X26 · X27 · X35 · X43 — Retired, no successor

- **Decided:** X26, X27, X43 (SYN1's and SYN2's analysis code and local runs) and X35 (a limit of the ungated LinkBuffer table) are deleted, never reused.
- **Why:** their code, runs and table are gone (X79 · X87 · X88).
- **Where:** git history; the run notes citing them.
