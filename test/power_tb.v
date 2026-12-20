// SPDX-License-Identifier: Apache-2.0
// Gate-level activity window. Keep pin loading outside the VCD interval.
`timescale 1ns/1ps
`default_nettype none
module power_tb;
    reg clk=0, rst_n=0;
    reg [7:0] ui=0;
    wire [7:0] data, outputs, enables;
    wire [7:0] inputs = (outputs & enables & 8'h22) << 1;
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
    integer rows, cycles, count, lane, row, nibble, i;
    reg [1:0] active_lanes;
    initial begin
        active_lanes = $test$plusargs("stopped") ? 2'b00 :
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
                command(3,(5+3*i+lane)&15);
                command(4,(10+5*i+lane)&15);
            end
        end
        if (active_lanes[1]) command(1,active_lanes[0] ? 3 : 1);
        // Include cell pins. Dumping only the flat module covers just its ports.
        $dumpfile("activity.vcd");
        $dumpvars(0,dut);
        if ($test$plusargs("delay")) begin
            for (i=1;i<=cycles;i=i+1) begin
                @(negedge clk);
                if (enables !== (i < 4096 ? 8'h00 : 8'h11) ||
                    outputs !== (i >= 4096 && i < 8192 ? 8'h11 : 8'h00))
                    $fatal(1,"Wrong timing at cycle %d",i);
            end
        end else repeat (cycles) @(negedge clk);
        $dumpoff;
        if (data[5:4] !== active_lanes) $fatal(1,"Unexpected running flags");
        if (active_lanes == 2'b10 && enables[3:0] !== 0) $fatal(1,"Inactive lane driving");
        for (lane=0;lane<2;lane=lane+1) begin
            command(0,lane[3:0]);
            command(7,12);
            if (data[3:0] !== 0) $fatal(1,"Undrained TX FIFO");
            command(7,13);
            if (data[3:0] !== ($test$plusargs("loopback") && active_lanes[lane] ? 8 : 0))
                $fatal(1,"Wrong RX depth");
            if ($test$plusargs("guard")) begin
                command(7,14);
                if (data[3:0] !== 4) $fatal(1,"Watchdog not armed");
            end
        end
        $finish;
    end
endmodule
