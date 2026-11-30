# Initial findings: tier A at three levels

How close the graph's static estimate (ADFG) and SNAX-GVSoC's dynamic energy come to the synthesized cluster, on the 19 tier A points at W = 8 (13 own netlists, six on their twin's). CSYN2 drew them first; COST3 redrew them with its cost model (the refusals, the idle floor, the L2 ↔ L1 transfers, the copy on the DMA alone) and the netlist's banks counted from the SAIFs (X114). These are working figures for reading the numbers, not the paper's; `report/tier_check.py` and its `tier_check.json` hold the same numbers with the orders per kernel, and `report/ablation.py` the model's steps.

    pixi run python results/initial_findings/figures.py [--tech nangate45]

It reads `cluster/points.json`, `results/cluster/<tech>/{breakdown,energy,ablation}.json`, `ge/<point>.json` and snax-forge's `paper/data/{forms,limits}.csv` (`SNAX_FORGE`, default `../snax-forge`), and writes the files below beside itself. Over the program window SNAX-GVSoC's parts are `ablation.json`'s last step and the netlist's banks its counted ones.

## The files

| File | What it shows |
|---|---|
| `energy_run_windows.png` | dynamic energy per part in the windows where the accelerators run (and the DMA copies), three bars per design, and the ratio of each total to the netlist's |
| `energy_program_window.png`, `.pdf` | the same over the program window (DMA in, configuration, the runs, DMA out), the bars only |
| `energy_program_window_leak.png` | the program window with the six parts' leakage stacked on top, and the ratios |
| `energy_parts.png` | per part, SNAX-GVSoC and the estimate over the netlist, over the program window |
| `area.png` | the whole cluster's area per part, estimate against DC, and the ratio per part |
| `trends.png` | before and after pairs (contiguous → padded, sequential → pipeline), dynamic and with the design's leakage, the change in % on each level |
| `numbers.csv` | the totals behind the figures: cycles, dynamic energy and leakage per level, the netlist's L2 ↔ L1 transfers (`nl_dma_io_nj`), area |

The parts are COST2's, with the datapath and control as one "accelerator". The estimate's energy is the graph's static count; its leakage runs over its own cycles (the accelerator runs alone). A pipelined point has one window, the whole program window, so its run windows hold its DMA in and out too.

## What they show

- **Cycles and area are close.** SNAX-GVSoC's program window is 0.94–1.02 of the netlist's; the whole cluster's area is 0.98–1.00 of DC's.
- **The totals are close.** Over the program window SNAX-GVSoC's dynamic energy is 0.91–1.08 of the netlist's (0.54–1.07 before COST3, banks counted), the estimate's 0.86–1.03; with the design's leakage SNAX-GVSoC is 0.93–1.07. The estimate's leakage runs over its own shorter cycles, so with leakage it reads 0.60–1.00.
- **So are the changes.** Every contiguous → padded and sequential → pipeline pair moves within 2.1 points of the netlist on SNAX-GVSoC (`ablation.json`), and each kernel's lowest dynamic energy is the netlist's (bicg's within the netlist's 1 % tie).
- **Per part the errors partly cancel.** The int8 datapaths are priced 1.30–1.46× the netlist (the char blocks, snax-forge's open item 185), the streamers 0.70–1.00 and the crossbar 0.78–1.11; the banks are equal by construction (both count the accesses at CACTI's price) and the DMA within 10 %.
- **Leakage is large on nangate45 at 10 ns:** 26–57 % of the netlist's program-window energy; it scales with the clock period (D201 in snax-forge). With leakage, gesummv's best design differs: SNAX-GVSoC picks `gesummv_factor_out_pipeline`, the netlist `gesummv_x_read_once`, as SNAX-GVSoC's shorter run pays less leakage.
