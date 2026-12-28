# SPDX-License-Identifier: Apache-2.0
# Only pad single-sink data paths after measuring the trimmed clock tree.
source $::env(SCRIPTS_DIR)/openroad/common/io.tcl
read_current_odb
set block [ord::get_db_block]
set dir $::env(STEP_DIR)
set fp [open [file join $dir targets.txt] r]
set targets [read $fp]
close $fp
global_route -start_incremental
foreach pin $targets {
    lassign [split $pin /] name port
    set reg [$block findInst $name]
    if {$reg eq "NULL"} {error "Missing hold target $pin"}
    set master [[$reg getMaster] getName]
    set memory [string match RM_IHPSG13_1P_256x32_* $master]
    if {!(($memory && [regexp {^A_DIN\[[0-9]+\]$} $port]) ||
          ([string match sg13cmos5l_dfrbpq_* $master] && $port eq "D"))} {
        error "Unexpected hold target $pin ($master)"
    }
    set input [$reg findITerm $port]
    set net [$input getNet]
    if {[$net getSigType] ne "SIGNAL" || [llength [$net getBTerms]] ||
        [llength [$net getITerms]] != 2 || [$net getWireType] eq "FIXED"} {
        error "Refusing to pad protected or shared net at $pin"
    }
    set signal [get_nets -of_objects [get_pins $pin]]
    if {[llength $signal] != 1} {error "Missing data net at $pin"}
    if {$memory} {
        lassign [$input getAvgXY] valid x y
        if {!$valid} {error "Unplaced SRAM pin $pin"}
        set y [expr {[[$reg getBBox] yMax] + 12000}]
    } else {
        lassign [$reg getLocation] x y
    }
    if {[$net getWire] ne "NULL"} {odb::dbWire_destroy [$net getWire]}
    insert_buffer -buffer_cell sg13cmos5l_dlygate4sd3_1 -net $signal \
        -buffer_name hold_margin_ -net_name margin_data_ \
        -location [list [ord::dbu_to_microns $x] [ord::dbu_to_microns $y]]
}
set fixed {}
set added {}
foreach inst [$block getInsts] {
    if {[string match hold_margin_* [$inst getName]]} {
        lappend added [$inst getName]
    } elseif {[$inst getPlacementStatus] eq "PLACED"} {
        lappend fixed $inst
        $inst setPlacementStatus FIRM
    }
}
if {[llength $added] != [llength $targets]} {error "Incorrect number of hold cells"}
if {[llength $added]} {detailed_placement -incremental}
foreach inst $fixed {$inst setPlacementStatus PLACED}
set fp [open [file join $dir added.txt] w]
puts $fp [join [lsort $added] "\n"]
close $fp
puts "Post-trim hold repairs: [llength $added]"
global_route -end_incremental -allow_congestion
check_placement -verbose
write_views
