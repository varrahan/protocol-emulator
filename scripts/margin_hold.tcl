# SPDX-License-Identifier: Apache-2.0
read_liberty $::env(CELLS)
read_liberty $::env(MEMORY)
read_verilog $::env(NETLIST)
link_design tt_um_varrahan_protocol_emulator
read_spef $::env(PARASITICS)
read_sdc $::env(CONSTRAINTS)
# D also occurs on combinational cells. Match the flip-flops in Python.
foreach pin [get_pins */D] {
    puts "DATA [get_full_name $pin] [get_property $pin slack_min]"
}
report_checks -to [get_pins *gate/GATE] -path_delay min -group_path_count 128 \
    -endpoint_path_count 1 -digits 6 -format full_clock
exit
