// SPDX-License-Identifier: Apache-2.0
// Gate-level activity window. Keep pin loading outside the VCD interval.
`timescale 1ns/1ps
`default_nettype none
module power_tb;
    reg clk=0, rst_n=0;
    reg [7:0] ui=0;
    wire [7:0] data, outputs, enables;
    reg [7:0] wave[0:4351];
    reg [7:0] stimulus = 0;
    wire [7:0] inputs = ((outputs & enables & 8'h22) << 1) | stimulus;
    tt_um_varrahan_protocol_emulator dut (
        .clk(clk), .rst_n(rst_n), .ena(1'b1), .ui_in(ui), .uo_out(data),
        .uio_in(inputs), .uio_out(outputs), .uio_oe(enables)
    );
    always #8.333 clk = !clk;
    task command(input [2:0] op, input [3:0] arg);
        begin
            ui[6:0] = {op,arg};
            @(negedge clk);
            ui[7] = !ui[7];
            repeat (3) @(negedge clk);
            if (data[7:6] !== {ui[7],1'b0}) $fatal(1,"Bad host command %h",ui);
        end
    endtask
    reg [63:0] image[0:255];
    // PS/2 device frame, start bit first. 0x1c already has odd parity.
    localparam [10:0] PS2_FRAME = {1'b1, 1'b0, 8'h1c, 1'b0};
    integer rows, cycles, count, lane, row, nibble, i, active_ticks;
    reg [1:0] active_lanes;
    wire dual_rx = $test$plusargs("rx_quiet") || $test$plusargs("rx_noise") ||
                   $test$plusargs("rx_extra");
    initial begin
        active_lanes = $test$plusargs("stopped") ? 2'b00 :
                       $test$plusargs("spi0") ? 2'b01 :
                       $test$plusargs("single") ? 2'b10 : 2'b11;
        if (!$value$plusargs("rows=%d",rows) || !$value$plusargs("cycles=%d",cycles) ||
            !$value$plusargs("count=%d",count)) $fatal(1,"Missing workload parameters");
        $readmemh("image.hex",image,0,rows-1);
        repeat (6) @(negedge clk);
        rst_n=1;
        repeat (5) @(negedge clk);
        for (lane=0;lane<2;lane=lane+1) begin
            command(0,lane[3:0]);
            command(1,0);
            for (row=0;row<rows;row=row+1)
                for (nibble=15;nibble>=0;nibble=nibble-1)
                    command(2,image[row][4*nibble +: 4]);
            for (i=0;active_lanes[lane] && i<count;i=i+1) begin
                // Both single-lane SPI cases must transmit identical bytes.
                command(3,(5+3*i+(active_lanes == 2'b01 ? 1 : lane))&15);
                command(4,(10+5*i+(active_lanes == 2'b01 ? 1 : lane))&15);
            end
        end
        if ($test$plusargs("usb_rx") || $test$plusargs("ether_rx")) begin
            if (cycles != ($test$plusargs("usb_rx") ? 4352 : 4272)) $fatal(1,"Bad RX window");
            $readmemh("wave.hex",wave,0,cycles-1);
            stimulus = wave[0];
        end
        if ($test$plusargs("ps2")) stimulus = 8'h33;
        if (dual_rx) begin
            // The last load selected lane 1. Write the high pair in
            // every case so REQ/ACK polarity and setup time match.
            // On rev 5 either write just selects lane 0.
            command(0, $test$plusargs("rx_extra") ? 10 : 8);
            command(0,1);
            stimulus = 8'h11;
        end
        if (active_lanes == 2'b01) command(0,0);
        if (|active_lanes) command(1,active_lanes == 2'b11 ? 3 : 1);
        // Include cell pins. Dumping only the flat module covers just its ports.
        $dumpfile("activity.vcd");
        $dumpvars(0,dut);
        if (dual_rx) begin
            if (cycles != 60000) $fatal(1,"Wrong UART window");
            // One millisecond at 60 MHz. Optional 5 MHz activity on P3
            // of lane 1 during the gap. Both lanes receive 0xA5, 8N1.
            for (i=0;i<cycles-5210;i=i+1) begin
                if (!$test$plusargs("rx_quiet") && i%6 == 0) stimulus[7] = !stimulus[7];
                @(negedge clk);
            end
            for (i=0;i<10;i=i+1) begin
                stimulus = ((10'h34a >> i) & 1) ? 8'h11 : 8'h00;
                repeat (521) @(negedge clk);
            end
        end else if ($test$plusargs("usb_rx") || $test$plusargs("ether_rx")) begin
            for (i=0;i<cycles;i=i+1) begin
                stimulus = wave[i];
                @(negedge clk);
                if (enables !== 0) $fatal(1,"Unexpected drive on RX");
            end
        end else if ($test$plusargs("usb_data") || $test$plusargs("ether_frame")) begin
            active_ticks = 0;
            repeat (cycles) begin
                @(negedge clk);
                if (enables !== 0) begin
                    if (enables !== ($test$plusargs("usb_data") ? 8'h77 : 8'h33))
                        $fatal(1,"Unexpected packet enables");
                    if (outputs[7:4] !== outputs[3:0] || ^outputs === 1'bx)
                        $fatal(1,"Unknown or inconsistent packet data");
                    active_ticks = active_ticks+1;
                end
            end
            if (active_ticks !== ($test$plusargs("usb_data") ? 4240 : 3456))
                $fatal(1,"Incomplete packet, observed %d cycles",active_ticks);
        end else if ($test$plusargs("delay")) begin
            for (i=1;i<=cycles;i=i+1) begin
                @(negedge clk);
                if (enables !== (i < 4096 ? 8'h00 : 8'h11) ||
                    outputs !== (i >= 4096 && i < 8192 ? 8'h11 : 8'h00))
                    $fatal(1,"Wrong timing at cycle %d",i);
            end
        end else if ($test$plusargs("capture") || $test$plusargs("combined")) begin
            repeat (16) @(negedge clk);
            stimulus = 8'h11;
            repeat (2048) @(negedge clk);
            stimulus = 0;
            repeat (cycles-2064) @(negedge clk);
        end else if ($test$plusargs("ps2")) begin
            if (cycles != 44000) $fatal(1,"Wrong PS/2 window");
            for (i=0;i<11;i=i+1) begin
                stimulus = {2{2'b00, PS2_FRAME[i], 1'b1}};
                repeat (1000) @(negedge clk);
                stimulus = stimulus & 8'hee;
                repeat (2000) @(negedge clk);
                stimulus = stimulus | 8'h11;
                repeat (1000) @(negedge clk);
            end
        end else repeat (cycles) @(negedge clk);
        // Let the last falling edge settle before dump-off injects X values.
        #0.001;
        $dumpoff;
        if (data[5:4] !== active_lanes) $fatal(1,"Unexpected running flags");
        if (active_lanes == 2'b01 && enables[7:4] !== 0) $fatal(1,"Inactive lane driving");
        if (active_lanes == 2'b10 && enables[3:0] !== 0) $fatal(1,"Inactive lane driving");
        for (lane=0;lane<2;lane=lane+1) begin
            command(0,lane[3:0]);
            if ($test$plusargs("usb_rx") || $test$plusargs("ether_rx")) begin
                command(1,9);
                if (data[3:0] !== 0) $fatal(1,"Bad frame status");
                command(1,10);
                if (data[3:0] !== ($test$plusargs("usb_rx") ? 8 : 12)) $fatal(1,"RX size low");
                command(1,11);
                if (data[3:0] !== ($test$plusargs("usb_rx") ? 0 : 3)) $fatal(1,"RX size high");
                command(1,12);
                if (data[3:0] !== 0) $fatal(1,"Busy after RX or excess length");
            end
            command(7,12);
            if (data[3:0] !== 0) $fatal(1,"Undrained TX FIFO");
            command(7,13);
            if (data[3:0] !== (($test$plusargs("ps2") || dual_rx) ? 1 :
                              $test$plusargs("loopback") && active_lanes[lane] ? 8 : 0))
                $fatal(1,"Wrong RX depth");
            if (dual_rx) begin
                command(5,0);
                if (data[3:0] !== 5) $fatal(1,"Bad UART low nibble");
                command(6,0);
                if (data[3:0] !== 10) $fatal(1,"Bad UART high nibble");
            end
            if ($test$plusargs("guard") || $test$plusargs("pin") ||
                $test$plusargs("combined")) begin
                command(7,14);
                if (data[3:0] !== 4) $fatal(1,"Guard not armed");
            end
            if ($test$plusargs("capture") || $test$plusargs("combined")) begin
                command(1,4);
                if (data[3:0] !== 4) $fatal(1,"Missing pulse capture");
                for (i=5;i<=8;i=i+1) begin
                    command(1,i[3:0]);
                    if (data[3:0] !== (i == 7 ? 8 : 0)) $fatal(1,"Wrong width");
                end
            end
            if ($test$plusargs("ps2")) begin
                command(5,0);
                if (data[3:0] !== 12) $fatal(1,"Wrong low nibble");
                command(6,0);
                if (data[3:0] !== 1) $fatal(1,"Wrong high nibble");
                command(7,14);
                if (data[2:0] !== 0) $fatal(1,"PS/2 timeout still armed");
            end
        end
        $finish;
    end
endmodule
