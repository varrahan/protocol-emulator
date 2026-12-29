# SPDX-License-Identifier: Apache-2.0
# The global router omits FIXED nets from its resource map, but its
# antenna repair walks every routed net. Register protected clocks
# for that accounting step only. All dbWire paths remain FIXED.
rename repair_antennas repair_routed_antennas
proc repair_antennas {args} {
    set primary [[ord::get_db_block] findNet $::env(CLOCK_PORT)]
    if {[$primary getWireType] ne "FIXED"} {error "Primary clock was not fixed"}
    set protected [list $primary]
    if {$::env(STEP_ID) in {Project.RouteMarginHold Project.RouteBalanceHold}} {
        foreach net [[ord::get_db_block] getNets] {
            if {[$net getId] != [$primary getId] && [$net getSigType] eq "CLOCK" &&
                [$net getWireType] eq "FIXED"} {
                lappend protected $net
            }
        }
    }
    try {
        foreach net $protected {$net setWireType ROUTED}
        repair_routed_antennas {*}$args
    } finally {
        foreach net $protected {$net setWireType FIXED}
    }
}
source [file join [file dirname [info script]] route_repair.tcl]
