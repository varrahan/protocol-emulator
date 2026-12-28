// SPDX-License-Identifier: Apache-2.0
`default_nettype none
`timescale 1ps/1fs

// PHY-side interface for packet_checks.jittered_phy_response.
// Delay each pin separately so unrelated changes cannot cancel a pulse.
module sni_skew_tb;
    reg clk, rst_n, ena;
    reg [7:0] ui_in, uio_in;
    wire [7:0] uo_out, uio_out, uio_oe;
    wire [7:0] die_in, die_out, die_oe;
    reg rx_clk, rx_data, carrier, tx_clk;
    reg tx_data, tx_en, data_oe, enable_oe;
    integer skew, early_ps, late_ps, rx_clk_ps, rx_data_ps;
    integer tx_clk_ps, tx_data_ps, tx_en_ps;
    reg [127:0] mode;

    initial begin
        if (!$value$plusargs("skew_ps=%d", skew) || skew < 0 || skew > 5000)
            $fatal(1, "Expected skew_ps in 0..5000");
        if (!$value$plusargs("pad_mode=%s", mode))
            $fatal(1, "Missing pad_mode");
        early_ps = 5000 - skew;
        late_ps = 5000 + skew;
        rx_clk_ps = early_ps;
        rx_data_ps = late_ps;
        tx_clk_ps = late_ps;
        tx_data_ps = late_ps;
        tx_en_ps = early_ps;
        case (mode)
            "independent": ; // Late TX clock and data, early enables.
            "balanced": tx_data_ps = early_ps; // Each TX loop is 10 ns.
            "reverse": begin
                rx_clk_ps = late_ps;
                rx_data_ps = early_ps;
                tx_clk_ps = early_ps;
                tx_en_ps = late_ps;
            end
            default: $fatal(1, "Unknown pad mode");
        endcase
        $display("SNI pads (ps) RX_CLK=%0d RXD/CRS=%0d TX_CLK=%0d TXD=%0d TX_EN/OE=%0d",
            rx_clk_ps, rx_data_ps, tx_clk_ps, tx_data_ps, tx_en_ps);
    end

    always @(uio_in[4]) rx_clk  <= #(rx_clk_ps) uio_in[4];
    always @(uio_in[5]) rx_data <= #(rx_data_ps) uio_in[5];
    always @(uio_in[6]) carrier <= #(rx_data_ps) uio_in[6];
    always @(uio_in[0]) tx_clk  <= #(tx_clk_ps) uio_in[0];
    always @(die_out[1]) tx_data   <= #(tx_data_ps) die_out[1];
    always @(die_out[2]) tx_en     <= #(tx_en_ps) die_out[2];
    always @(die_oe[1])  data_oe   <= #(tx_en_ps) die_oe[1];
    always @(die_oe[2])  enable_oe <= #(tx_en_ps) die_oe[2];

    assign die_in = {uio_in[7], carrier, rx_data, rx_clk, uio_in[3:1], tx_clk};
    assign uio_out = {die_out[7:3], tx_en, tx_data, die_out[0]};
    assign uio_oe = {die_oe[7:3], enable_oe, data_oe, die_oe[0]};

    tt_um_varrahan_protocol_emulator user_project (
        .clk(clk), .rst_n(rst_n), .ena(ena), .ui_in(ui_in), .uo_out(uo_out),
        .uio_in(die_in), .uio_out(die_out), .uio_oe(die_oe)
    );
endmodule
`default_nettype wire
