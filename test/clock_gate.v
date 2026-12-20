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
