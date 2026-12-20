# SPDX-License-Identifier: Apache-2.0
# The default timing summary can truncate the endpoint list.
read_liberty $::env(CELLS)
read_liberty $::env(MEMORY)
read_verilog $::env(NETLIST)
link_design tt_um_varrahan_protocol_emulator
read_spef $::env(PARASITICS)
read_sdc $::env(CONSTRAINTS)
set pins [get_pins *gate/GATE]
foreach kind {min max} {
    report_checks -to $pins -path_delay $kind -group_path_count 128 -endpoint_path_count 1 -digits 6 -format full_clock
}
report_check_types -min_pulse_width -min_period -violators -digits 6
exit
