`default_nettype none
`timescale 1ns / 1ps

/* This testbench just instantiates the module and makes some convenient wires
   that can be driven / tested by the cocotb test.py.
*/
module tb ();

  // Dump the signals to a FST file. You can view it with gtkwave or surfer.
`ifndef CHECK_SLEEP
  initial begin
    $dumpfile("tb.fst");
    $dumpvars(0, tb);
    #1;
  end
`endif

  // Wire up the inputs and outputs:
  reg clk;
  reg rst_n;
  reg ena;
  reg [7:0] ui_in;
  reg [7:0] uio_in;
  wire [7:0] uo_out;
  wire [7:0] uio_out;
  wire [7:0] uio_oe;

  tt_um_varrahan_protocol_emulator user_project (
      .ui_in  (ui_in),    // Dedicated inputs
      .uo_out (uo_out),   // Dedicated outputs
      .uio_in (uio_in),   // IOs: Input path
      .uio_out(uio_out),  // IOs: Output path
      .uio_oe (uio_oe),   // IOs: Enable path (active high: 0=input, 1=output)
      .ena    (ena),      // enable - goes high when design is selected
      .clk    (clk),      // clock
      .rst_n  (rst_n)     // not reset
  );

`ifndef GL_TEST
`ifdef CHECK_SLEEP
  wire [7:0] ref_out, ref_oe, ref_host;
  always_clocked_reference reference (
      .clk(clk), .rst_n(rst_n), .ena(ena), .ui_in(ui_in), .uio_in(uio_in),
      .uo_out(ref_host), .uio_out(ref_out), .uio_oe(ref_oe)
  );
  // Compare settled values after each active edge, including sleep and wake.
  always @(negedge clk)
      if (rst_n && {ref_host,ref_out,ref_oe} !== {uo_out,uio_out,uio_oe})
          $fatal(1, "sleep changed host/pins at %t", $time);
`endif
  sram_reference ref0 (
      .clk(user_project.lane0.clk), .addr(user_project.lane0.address),
      .read_word(user_project.lane0.read_word), .mem_write(user_project.lane0.mem_write),
      .mem_data(user_project.lane0.mem_data), .packet(user_project.lane0.access_packet),
      .offset(user_project.lane0.packet_addr[2:0]), .observed(user_project.lane0.ram)
  );
  sram_reference ref1 (
      .clk(user_project.lane1.clk), .addr(user_project.lane1.address),
      .read_word(user_project.lane1.read_word), .mem_write(user_project.lane1.mem_write),
      .mem_data(user_project.lane1.mem_data), .packet(user_project.lane1.access_packet),
      .offset(user_project.lane1.packet_addr[2:0]), .observed(user_project.lane1.ram)
  );
`endif
endmodule

`ifndef GL_TEST
// Keep a 64-bit reference in the RTL testbench. It sees the unsplit
// requests and derives its own byte mask, independent of the bank gates.
module sram_reference (
    input wire clk, read_word, mem_write, packet,
    input wire [7:0] addr,
    input wire [2:0] offset,
    input wire [63:0] mem_data, observed
);
  wire [63:0] mask = packet ? (64'hff << {offset, 3'b000}) : ~64'b0;
  wire [63:0] expected;
  RM_IHPSG13_1P_256x64_c2_bm_bist reference (
      .A_CLK(clk), .A_ADDR(addr), .A_DIN(mem_data), .A_DOUT(expected),
      .A_MEN(read_word || mem_write), .A_WEN(mem_write), .A_REN(read_word),
      .A_DLY(1'b1), .A_BM(mask), .A_BIST_CLK(1'b0), .A_BIST_EN(1'b0),
      .A_BIST_MEN(1'b0), .A_BIST_WEN(1'b0), .A_BIST_REN(1'b0),
      .A_BIST_ADDR(8'b0), .A_BIST_DIN(64'b0), .A_BIST_BM(64'b0)
  );
  // The unselected half retains its previous value on a packet read.
  reg [63:0] check_mask;
  always @(posedge clk) begin
      if (read_word && mem_write) $fatal(1, "%m simultaneous SRAM read and write");
      check_mask <= !read_word ? 0 : !packet ? ~64'b0 :
                    (offset[2] ? 64'hffffffff00000000 : 64'h00000000ffffffff);
  end
  always @(negedge clk)
      if (check_mask != 0 && (observed & check_mask) !== (expected & check_mask))
          $fatal(1, "%m split SRAM returned %h, expected %h under %h", observed, expected, check_mask);
endmodule
`endif
