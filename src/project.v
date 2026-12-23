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

    // Bit i gives the link exclusive access to RX[i] and TX[1-i].
    // Keep the route across STOP, but disarm both directions on a reload.
    reg [1:0] routes;
    wire [1:0] rx_valid, tx_full, half_tx;
    wire [7:0] rx0, rx1;
    wire route_cmd = cmd == 1 && data >= 13;
    wire route_write = data != 15;
    wire route_reject = route_write && ((|running) ||
                        (data == 13 && (selected ? half_tx[0] : half_tx[1])));
    wire clear = request && cmd == 1 && data == 0;
    wire stop = request && cmd == 1 && data == 2;

    // Decide from registered occupancy only. Each accepted transfer pops
    // and pushes on the same edge, with no path through the peer's decoder.
    wire active = (&running) && !reset && !clear && !stop;
    wire move01 = active && routes[0] && rx_valid[0] && !tx_full[1];
    wire move10 = active && routes[1] && rx_valid[1] && !tx_full[0];

    assign uo_out = {ack, error, running, reply};
    // Retain the original two synchronizer stages for every input.
    always @(posedge clk) begin
        if (reset) begin
            host_meta <= 0;
            host_sync <= 0;
            pin_meta <= 0;
            pin_sync <= 0;
        end else begin
            host_meta <= ui_in;
            host_sync <= host_meta;
            pin_meta <= uio_in;
            pin_sync <= pin_meta;
        end
    end

    // A synchronized command wakes the tree on the ordinary ACK edge.
    // Seed pin history on START, one cycle before row zero evaluates.
    wire core_clk;
    sg13cmos5l_lgcp_1 core_gate (
        .CLK(clk), .GATE(reset || request || (|running)), .GCLK(core_clk)
    );

    // Between requests the only interface state that can change is pin
    // history. Skip a sample only when the synchronized value is already
    // stored. START still seeds history even after a long stopped interval.
    wire interface_clk;
    sg13cmos5l_lgcp_1 interface_gate (
        .CLK(core_clk), .GATE(reset || request || (pin_sync != pin_prev)),
        .GCLK(interface_clk)
    );
    always @(posedge interface_clk)
        pin_prev <= reset ? 8'd0 : pin_sync;

    always @(posedge interface_clk) begin
        if (reset || clear)
            routes <= 0;
        else if (request && route_cmd && route_write && !route_reject)
            routes[selected] <= data == 13;
    end

    always @(posedge interface_clk) begin
        if (reset) begin
            selected <= 0;
            ack <= 0;
            error <= 0;
            reply <= 0;
        end else if (request) begin
            ack <= host_sync[7];
            error <= route_cmd ? route_reject : reject[lane];
            reply <= route_cmd ? {2'b0, routes} : (lane ? result1 : result0);
            if (cmd == 0)
                selected <= data[0];
        end
    end

    protocol_channel lane0 (
        .clk(core_clk), .reset(reset), .pins(pin_sync[3:0]), .prev(pin_prev[3:0]),
        .drive(uio_out[3:0]), .oe(uio_oe[3:0]),
        .cmd(cmd), .data(data), .request(request && !lane && !route_cmd),
        .rx_routed(routes[0]), .tx_routed(routes[1]),
        .route_pop(move01), .route_push(move10), .route_data(rx1),
        .rx_mail(rx0), .rx_valid(rx_valid[0]), .tx_full(tx_full[0]), .half_tx(half_tx[0]),
        .start_pair(start_pair), .ready(ready[0]), .running(running[0]),
        .reject(reject[0]), .reply(result0), .mark(mark[0]), .peer(mark[1])
    );
    protocol_channel lane1 (
        .clk(core_clk), .reset(reset), .pins(pin_sync[7:4]), .prev(pin_prev[7:4]),
        .drive(uio_out[7:4]), .oe(uio_oe[7:4]),
        .cmd(cmd), .data(data), .request(request && lane && !route_cmd),
        .rx_routed(routes[1]), .tx_routed(routes[0]),
        .route_pop(move10), .route_push(move01), .route_data(rx0),
        .rx_mail(rx1), .rx_valid(rx_valid[1]), .tx_full(tx_full[1]), .half_tx(half_tx[1]),
        .start_pair(start_pair), .ready(ready[1]), .running(running[1]),
        .reject(reject[1]), .reply(result1), .mark(mark[1]), .peer(mark[0])
    );
endmodule
