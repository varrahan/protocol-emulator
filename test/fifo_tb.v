// SPDX-License-Identifier: Apache-2.0
// Exercise every legal occupancy, read pointer and push/pop combination.
`timescale 1ns/1ps
`default_nettype none
module fifo_tb;
    reg clk, push, pop, clear;
    reg [7:0] din;
    wire [7:0] front;
    wire [3:0] count;
    wire full, valid;
    queue8 q (.clk(clk), .control_clk(clk), .clear(clear), .push(push), .pop(pop),
              .din(din), .front(front), .count(count), .full(full), .valid(valid));

    integer pulses = 0, writes = 0, clocks = 0, cases = 0;
`ifdef FIFO_BANKS
    genvar i;
    generate
        for (i = 0; i < `FIFO_BANKS; i = i + 1) begin : bank
            always @(posedge q.bank[i].write_clk) pulses = pulses + 1;
        end
    endgenerate
`else
    always @(posedge q.store_clk) pulses = pulses + 1;
`endif

    // Model the queue as a list, independently of the ring pointers.
    reg [7:0] items [0:7];
    integer live = 0;
    task cycle(input reset, input put, input get);
        integer j;
        begin
            #1;
            clear = reset;
            push = put;
            pop = get;
            din = (clocks * 73 + 7) % 256;
            #3 clk = 1;
            #1;
            if (reset) begin
                live = 0;
            end else begin
                if (get) begin
                    live = live - 1;
                    for (j = 0; j < live; j = j + 1)
                        items[j] = items[j+1];
                end
                if (put) begin
                    if (live > 0) writes = writes + 1;
                    items[live] = din;
                    live = live + 1;
                end
            end
            if (pulses !== writes || count !== live[3:0] || valid !== (live > 0) ||
                full !== (live == 8) || (live != 0 && front !== items[0]) ||
                (reset && front !== 0))
                $fatal(1, "FIFO mismatch at cycle %d, case %d, count %d, pulses %d",
                       clocks, cases, count, pulses);
            clocks = clocks + 1;
            #3 clk = 0;
        end
    endtask

    integer rd, depth, op, t;
    initial begin
        clk = 0;
        for (rd = 0; rd < 8; rd = rd + 1)
            for (depth = 0; depth <= 8; depth = depth + 1)
                for (op = 0; op < 4; op = op + 1) begin
                    // No pop from empty. A full queue can accept a replacement.
                    if ((depth != 0 || !op[0]) && (depth != 8 || op != 2)) begin
                        cycle(1, 1, 1);  // Clear has priority over both requests.
                        // Two pushes and two pops advance both pointers by one.
                        for (t = 0; t < rd; t = t + 1) begin
                            cycle(0, 1, 0);
                            cycle(0, 1, 0);
                            cycle(0, 0, 1);
                            cycle(0, 0, 1);
                        end
                        for (t = 0; t < depth; t = t + 1) cycle(0, 1, 0);
                        if (q.rd !== rd[2:0] || q.wr !== ((rd + (depth > 0 ? depth-1 : 0)) % 8))
                            $fatal(1, "Unexpected FIFO pointers at case %d", cases);
                        cycle(0, op[1], op[0]);
                        while (live > 0) cycle(0, 0, 1);
                        cases = cases + 1;
                    end
                end
        if (cases != 264) $fatal(1, "Incomplete FIFO sweep");
        $display("FIFO passed %0d cases, %0d cycles, %0d storage pulses", cases, clocks, writes);
        $finish;
    end
endmodule
