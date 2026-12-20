// SPDX-License-Identifier: Apache-2.0
`default_nettype none

// Measure one pulse independently of program execution. Keep the result
// stable for software until rearmed. Short glitches restart the measurement.
module pulse_capture (
    input wire clk, reset, arm, cancel,
    input wire [3:0] pins, prev,
    input wire [1:0] source,
    input wire polarity,
    input wire [15:0] minimum,
    output reg [15:0] width,
    output reg valid, overflow, armed, measuring
);
    reg [1:0] sel;
    reg level;
    reg [15:0] threshold;
    wire active = pins[sel] == level;
    wire begin_pulse = active && prev[sel] != level;

    // Keep the hold/increment logic separate from the synchronous clear.
    // Otherwise mapping can factor complementary feedback through reset,
    // leaving unknown counter bits in a four-state gate simulation.
    (* keep *) wire [15:0] sampled_width =
        (cancel || !armed) ? width :
        !measuring ? (begin_pulse ? 16'd1 : width) :
        !active ? (width >= threshold ? width : 16'd0) :
        (&width) ? width : width + 16'd1;
    always @(posedge clk) begin
        if (reset || (arm && !cancel))
            width <= 0;
        else
            width <= sampled_width;
    end

    always @(posedge clk) begin
        if (reset) begin
            valid <= 0;
            overflow <= 0;
            armed <= 0;
            measuring <= 0;
        end else if (cancel) begin
            armed <= 0;
            measuring <= 0;
        end else if (arm) begin
            sel <= source;
            level <= polarity;
            threshold <= minimum;
            valid <= 0;
            overflow <= 0;
            armed <= 1;
            measuring <= 0;
        end else if (armed) begin
            if (!measuring) begin
                if (begin_pulse)
                    measuring <= 1;
            end else if (!active) begin
                measuring <= 0;
                if (width >= threshold) begin
                    valid <= 1;
                    armed <= 0;
                end
            end else if (&width)
                overflow <= 1;
        end
    end
endmodule
