# SPDX-License-Identifier: Apache-2.0
# The global router omits FIXED nets from its resource map, but its
# antenna repair walks every routed net. Register the primary clock
# during that accounting step. All dbWire paths remain FIXED and the
# net flag is restored before the next detailed routing iteration.
rename repair_antennas repair_routed_antennas
proc repair_antennas {args} {
    set primary [[ord::get_db_block] findNet $::env(CLOCK_PORT)]
    if {[$primary getWireType] ne "FIXED"} {error "Primary clock was not fixed"}
    $primary setWireType ROUTED
    try {
        repair_routed_antennas {*}$args
    } finally {
        $primary setWireType FIXED
    }
}
source $::env(SCRIPTS_DIR)/openroad/drt.tcl
