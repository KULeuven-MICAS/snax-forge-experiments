// sim/tb/axis_seg_src.sv - AXI4-Stream source of a forge program's port (sim/pwr.py, tb.json streams with segments,
// docs/DECISIONS.md X120): axis_src.sv's protocol, each segment's beats offered only once its job has started.
//
// A port moves one streamer task a job (its segments, in program order); the streamer starts a task's mover with
// its job (STREAMER_START, then START), so the next job's beats are not on the port before then. Offered early,
// they would be taken by the port's slicer and dropped by the next START (mvt_v4_1_1's seed port, HCMP1 R8b).
//   +<NAME>_HEX=<file>    one beat per line (as axis_src.sv's)
//   +<NAME>_BEATS=<n>     beats in the file
//   +<NAME>_SEGS=<file>   one segment per line, {end[31:0], job[31:0]}: its last beat + 1 (counted over the whole
//                         stream) and its job, in order
//   +<NAME>_NSEG=<n>      segments in that file
// started[j] rises when the sequencer offers job j's START (csr_prog_seq.sv). After a beat is taken the next one
// is offered at once if its job has started, else TVALID falls until it has; after the last beat the last beat
// stays offered (as axis_src.sv's).
`timescale 1ns/1ps

module axis_seg_src #(
    parameter int    DW   = 64,
    parameter int    NJ   = 1,
    parameter string NAME = "A"
) (
    input  logic          clk,
    input  logic [NJ-1:0] started,
    output logic [DW-1:0] tdata  = '0,
    output logic          tvalid = 1'b0,
    input  logic          tready
);
    logic [DW-1:0] mem [];
    logic [63:0]   segs [];
    int   beats, nseg, i = 0;
    logic tready_s;
    string file, sfile;

    initial begin
        if (!$value$plusargs({NAME, "_HEX=%s"}, file)) $fatal(1, "axis_seg_src %s: +%s_HEX=<file> missing", NAME, NAME);
        if (!$value$plusargs({NAME, "_BEATS=%d"}, beats) || beats < 1)
            $fatal(1, "axis_seg_src %s: +%s_BEATS=<n> missing", NAME, NAME);
        if (!$value$plusargs({NAME, "_SEGS=%s"}, sfile)) $fatal(1, "axis_seg_src %s: +%s_SEGS=<file> missing", NAME, NAME);
        if (!$value$plusargs({NAME, "_NSEG=%d"}, nseg) || nseg < 1)
            $fatal(1, "axis_seg_src %s: +%s_NSEG=<n> missing", NAME, NAME);
        mem = new[beats];
        segs = new[nseg];
        $readmemh(file, mem);
        $readmemh(sfile, segs);
        if (segs[nseg - 1][63:32] != beats) $fatal(1, "axis_seg_src %s: segments end at %0d, %0d beats", NAME,
                                                 segs[nseg - 1][63:32], beats);
    end

    function automatic bit ready_to_offer(int b);
        for (int s = 0; s < nseg; s++) if (b < segs[s][63:32]) return started[segs[s][31:0]] === 1'b1;
        return 1'b0;
    endfunction

    always @(negedge clk) tready_s = tready;

    always @(posedge clk) begin
        if (!tvalid) begin
            if (i < beats && ready_to_offer(i)) begin
                tvalid <= 1'b1;
                tdata  <= mem[i];
            end
        end else if (tready_s === 1'b1 && i < beats - 1) begin      // beat i taken
            i <= i + 1;
            if (ready_to_offer(i + 1)) tdata <= mem[i + 1];
            else tvalid <= 1'b0;
        end else if (tready_s === 1'b1 && i < beats) begin
            i <= beats;
        end
    end

    final $display("TB: source %s: %0d of %0d beats taken", NAME, i, beats);
endmodule
