// SPDX-License-Identifier: Apache-2.0
// Functional low-phase latch for RTL tests. Gate simulations use IHP's model.
`default_nettype none
module sg13cmos5l_lgcp_1 (output wire GCLK, input wire CLK, GATE);
    reg gate_latched;
    always @(CLK or GATE)
        if (!CLK)
            gate_latched <= GATE;
    assign GCLK = CLK && gate_latched;
endmodule

// Functional version of the IHP output-enable selector for RTL tests.
module sg13cmos5l_mux2_2 (output wire X, input wire A0, A1, S);
    assign X = S ? A1 : A0;
endmodule
