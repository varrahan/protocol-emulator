// SPDX-License-Identifier: Apache-2.0
`default_nettype none

module tt_um_varrahan_protocol_emulator (
    input  wire [7:0] ui_in,
    output wire [7:0] uo_out,
    input  wire [7:0] uio_in,
    output wire [7:0] uio_out,
    output wire [7:0] uio_oe,
    input  wire       ena,
    input  wire       clk,
    input  wire       rst_n
);
    wire reset = !rst_n || !ena;

    // Bundled-data handshake. Change the payload before toggling REQ,
    // then keep it stable until ACK has followed REQ.
    (* async_reg = "true" *) reg [7:0] host_meta, host_sync;
    (* async_reg = "true" *) reg [7:0] pin_meta, pin_sync;
    reg [7:0] pin_prev;
    reg ack, error, selected;
    reg [3:0] reply;
    wire [2:0] cmd = host_sync[6:4];
    wire [3:0] data = host_sync[3:0];
    wire request = host_sync[7] != ack;
    wire lane = (cmd == 0) ? data[0] : selected;
    wire [1:0] running, ready, mark, reject;
    wire [3:0] result0, result1;
    wire start_pair = request && cmd == 1 && data == 3 && (&ready);

    assign uo_out = {ack, error, running, reply};
    always @(posedge clk) begin
        if (reset) begin
            host_meta <= 0;
            host_sync <= 0;
            pin_meta <= 0;
            pin_sync <= 0;
            pin_prev <= 0;
            selected <= 0;
            ack <= 0;
            error <= 0;
            reply <= 0;
        end else begin
            host_meta <= ui_in;
            host_sync <= host_meta;
            pin_meta <= uio_in;
            pin_sync <= pin_meta;
            pin_prev <= pin_sync;
            if (request) begin
                ack <= host_sync[7];
                error <= reject[lane];
                reply <= lane ? result1 : result0;
                if (cmd == 0)
                    selected <= data[0];
            end
        end
    end

    protocol_channel lane0 (
        .clk(clk), .reset(reset), .pins(pin_sync[3:0]), .prev(pin_prev[3:0]),
        .drive(uio_out[3:0]), .oe(uio_oe[3:0]),
        .cmd(cmd), .data(data), .request(request && !lane),
        .start_pair(start_pair), .ready(ready[0]), .running(running[0]),
        .reject(reject[0]), .reply(result0), .mark(mark[0]), .peer(mark[1])
    );
    protocol_channel lane1 (
        .clk(clk), .reset(reset), .pins(pin_sync[7:4]), .prev(pin_prev[7:4]),
        .drive(uio_out[7:4]), .oe(uio_oe[7:4]),
        .cmd(cmd), .data(data), .request(request && lane),
        .start_pair(start_pair), .ready(ready[1]), .running(running[1]),
        .reject(reject[1]), .reply(result1), .mark(mark[1]), .peer(mark[0])
    );
endmodule
