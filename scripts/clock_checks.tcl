# SPDX-License-Identifier: Apache-2.0
# The default timing summary can truncate the endpoint list.
read_liberty $::env(CELLS)
read_liberty $::env(MEMORY)
read_verilog $::env(NETLIST)
link_design tt_um_varrahan_protocol_emulator
read_spef $::env(PARASITICS)
read_sdc $::env(CONSTRAINTS)
# Report sink arrival spread separately from the path-based skew metrics.
report_clock_latency -digits 6
report_worst_slack -min -digits 6
set pins [get_pins *gate/GATE]
foreach kind {min max} {
    report_checks -to $pins -path_delay $kind -group_path_count 128 -endpoint_path_count 1 -digits 6 -format full_clock
}
report_check_types -min_pulse_width -min_period -violators -digits 6
# Match the literal names from the fanout walk. Some SRAM bus pins
# contain brackets which a wildcard lookup can interpret as a pattern.
if {[info exists ::env(HOLD_ENDPOINTS)]} {
    foreach name [split $::env(HOLD_ENDPOINTS) "\n"] { set wanted($name) 1 }
    foreach pin [concat [get_pins */*] [get_ports *]] {
        set name [get_full_name $pin]
        if {[info exists wanted($name)]} {
            puts "HOLD_MARGIN $name [get_property $pin slack_min]"
        }
    }
}
# Limit the launch set to the peer's RX byte. Unrestricted timing to a
# storage bit can otherwise report local feedback instead of the FIFO route.
foreach {kind label} {min HOLD max SETUP} {
    if {$kind eq "max"} {puts "FIFO_SETUP_BEGIN"}
    foreach {direction starts ends} $::env(FIFO_PATHS) {
        puts "FIFO_${label} $direction"
        report_checks -from [get_pins $starts] -to [get_pins $ends] -path_delay $kind \
            -group_path_count 128 -endpoint_path_count 1 -digits 6 -format full_clock
    }
}
exit
