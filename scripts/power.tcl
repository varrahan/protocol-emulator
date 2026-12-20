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
report_power -instances [get_cells *sram] -digits 6
exit
