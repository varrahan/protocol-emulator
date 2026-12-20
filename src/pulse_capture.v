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
    always @(posedge clk) begin
        if (reset) begin
            width <= 0;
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
            width <= 0;
            valid <= 0;
            overflow <= 0;
            armed <= 1;
            measuring <= 0;
        end else if (armed) begin
            if (!measuring) begin
                if (pins[sel] == level && prev[sel] != level) begin
                    measuring <= 1;
                    width <= 1;
                end
            end else if (pins[sel] != level) begin
                measuring <= 0;
                if (width >= threshold) begin
                    valid <= 1;
                    armed <= 0;
                end else
                    width <= 0;
            end else if (&width)
                overflow <= 1;
            else
                width <= width + 16'd1;
        end
    end
endmodule
