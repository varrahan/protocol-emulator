# SPDX-License-Identifier: Apache-2.0
# Measure the actual routed and trimmed clock tree, without the pruning overlay.
read_liberty $::env(CELLS)
read_liberty $::env(MEMORY)
read_verilog $::env(NETLIST)
link_design tt_um_varrahan_protocol_emulator
read_spef $::env(PARASITICS)
read_sdc $::env(CONSTRAINTS)
if {![check_setup -verbose]} {error "Incomplete constraints in hold screen"}
foreach mode {min max} {
    puts "BEGIN $mode"
    report_checks -path_delay $mode -group_path_count 100000 -endpoint_path_count 1 \
        -format end -digits 6 -no_line_splits
    puts "END $mode"
}
exit
