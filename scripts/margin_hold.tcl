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
foreach {label starts ends} $::env(FIFO_PATHS) {
    foreach kind {min max} {
        puts "FIFO_PREVIEW $label $kind"
        report_checks -from [get_pins $starts] -to [get_pins $ends] \
            -path_delay $kind -group_path_count 128 -endpoint_path_count 1 \
            -format full -digits 6 -no_line_splits
    }
}
exit
