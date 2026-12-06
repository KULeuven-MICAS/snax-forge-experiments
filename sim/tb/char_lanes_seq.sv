// sim/tb/char_lanes_seq.sv - CHAR1 sequencer of kind lanes (SimdLanes): data, its scalars and adv.
// The windows (sim/sources/char.py schedule(), CYCLES = 128 each) after 4 settle slots, each after one lead-in
// slot of its own kind (outside every window, char_seq_core.svh):
//   busy    new a, b every cycle, adv high (lead-in: new data, adv high)
//   idle    inputs held, adv low (lead-in: held, adv low)
// A cycle with new data is a fire. adv moves a SimdLanes' stage registers (stages >= 1); left open by a block
// without them. The shared part (clock, reset, sampling, windows, dumping) is char_seq_core.svh.
//
// Scalars (NK > 0: a SimdLanes reading k, or k1 and k2, from its CSRs, tb.json's scalars): `scal` holds a 64-bit
// slot per scalar pin, a pin on its slot's low bits (not `k`: the core's sample count, PITFALLS Q17). +K_HEX=<file>
// +K_N=<n> give one line per window in the order the windows run (busy, idle), applied at the window's lead-in slot
// and held through the window, as a program writes a CSR once for a job; 0 while settling. With NK = 0 (every other
// point) `scal` is left open and no plusarg read. +KB_HEX=<file> +KB_N=<CYCLES> (a requant with d, lo and hi from
// its CSRs, X133) give one line per busy beat, applied with that beat's data, as the CSRs written between the tasks
// T2 runs; without them busy holds its K_HEX line.
`timescale 1ns/1ps

module char_lanes_seq #(
    parameter real T_NS   = 10.0,
    parameter int  NI     = 2,
    parameter int  NO     = 1,
    parameter int  NK     = 0,
    parameter int  CYCLES = 128
) (
    output logic             clk  = 1'b0,
    output logic             rst  = 1'b1,
    output logic [64*NI-1:0] data = '0,
    output logic [64*(NK > 0 ? NK : 1)-1:0] scal = '0,
    output logic             adv  = 1'b0,
    input  logic [64*NO-1:0] out
);
`include "char_seq_core.svh"

    localparam int NWIN = 2;
    logic [64*(NK > 0 ? NK : 1)-1:0] scal_lines [];
    logic [64*(NK > 0 ? NK : 1)-1:0] beat_lines [];
    string kfile, kbfile;
    int    n_ks, n_kb;

    initial if (NK > 0) begin
        if (!$value$plusargs("K_HEX=%s", kfile)) $fatal(1, "char seq: +K_HEX=<file> missing (NK = %0d)", NK);
        if (!$value$plusargs("K_N=%d", n_ks) || n_ks != NWIN) $fatal(1, "char seq: +K_N=%0d, %0d windows", n_ks, NWIN);
        scal_lines = new[n_ks];
        $readmemh(kfile, scal_lines);
        if ($value$plusargs("KB_HEX=%s", kbfile)) begin
            if (!$value$plusargs("KB_N=%d", n_kb) || n_kb != CYCLES)
                $fatal(1, "char seq: +KB_N=%0d, %0d busy beats", n_kb, CYCLES);
            beat_lines = new[n_kb];
            $readmemh(kbfile, beat_lines);
        end
    end

    // kw >= 0: the slot is window kw's lead-in, its scalars applied (nonblocking, with the slot's data); kb >= 0 and
    // +KB_HEX: busy beat kb, its own scalars
    task automatic slot(input string win, input bit nw, input int kw = -1, input int kb = -1);
        enter(win, nw);
        if (NK > 0 && kw >= 0) scal <= scal_lines[kw];
        if (NK > 0 && kb >= 0 && beat_lines.size() > 0) scal <= beat_lines[kb];
        adv <= nw;
        if (nw) next_beat();
        sample();
    endtask

    initial begin : run
        reset_and_settle(4);
        slot("", 1'b1, 0);
        for (int i = 0; i < CYCLES; i++) slot("busy", 1'b1, -1, i);
        slot("", 1'b0, 1);
        for (int i = 0; i < CYCLES; i++) slot("idle", 1'b0);
        finish_run();
    end
endmodule
