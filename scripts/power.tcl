# SPDX-License-Identifier: Apache-2.0
# Read the same extracted netlist and constraints as post-PNR STA.
read_liberty $::env(CELLS)
read_liberty $::env(MEMORY)
read_verilog $::env(NETLIST)
link_design tt_um_varrahan_protocol_emulator
read_spef $::env(PARASITICS)
read_sdc $::env(CONSTRAINTS)
read_vcd -scope power_tb/dut $::env(ACTIVITY)
report_activity_annotation
report_power -digits 6
set banks [get_cells {lane0.sram_lo lane0.sram_hi lane1.sram_lo lane1.sram_hi}]
if {[llength $banks] != 4} {error "Expected four SRAM power totals"}
report_power -instances $banks -digits 6
exit
