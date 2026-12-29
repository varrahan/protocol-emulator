# SPDX-License-Identifier: Apache-2.0
# Report the worst path per destination for each pair of clock edges.
# Filtering the default endpoint report after STA would hide the rising
# launch whenever a falling launch is slower at the same output port.
read_liberty $::env(CELLS)
read_liberty $::env(MEMORY)
read_verilog $::env(NETLIST)
link_design tt_um_varrahan_protocol_emulator
read_spef $::env(PARASITICS)
read_sdc $::env(CONSTRAINTS)
if {![check_setup -verbose]} { error "Timing constraints incomplete" }
report_worst_slack -min -digits 6
report_worst_slack -max -digits 6
foreach launch {rise fall} {
    foreach capture {rise fall} {
        puts "SETUP $launch $capture"
        report_checks -${launch}_from [get_clocks clk] -${capture}_to [get_clocks clk] \
            -path_delay max -group_path_count 10000 -endpoint_path_count 1 \
            -sort_by_slack -digits 6 -format end
    }
}
puts "END SETUP"
exit
