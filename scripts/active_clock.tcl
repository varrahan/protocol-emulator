# SPDX-License-Identifier: Apache-2.0
source $::env(SCRIPTS_DIR)/openroad/common/io.tcl
read_current_odb
set block [ord::get_db_block]
proc clear_clock {net} {
    if {[$net getSigType] ne "CLOCK" || [llength [$net getBTerms]] || [$net getWireType] eq "FIXED"} {
        error "Protected clock [$net getName]"
    }
    if {[$net getWire] ne "NULL"} {odb::dbWire_destroy [$net getWire]}
}
global_route -start_incremental
set f [open [file join $::env(STEP_DIR) edits.txt] r]
while {[gets $f line] >= 0} {
    lassign $line op name arg1 arg2 arg3
    set inst [$block findInst $name]
    if {$inst eq "NULL"} {error "Missing clock instance $name"}
    set master [[$inst getMaster] getName]
    switch $op {
        move {
            set term [$inst findITerm $arg1]
            set old [[$block findInst $arg2] findITerm X]
            set new [[$block findInst $arg3] findITerm X]
            if {[[$term getNet] getId] != [[$old getNet] getId]} {error "Unexpected source $name"}
            clear_clock [$term getNet]
            clear_clock [$new getNet]
            $term disconnect
            $term connect [$new getNet]
        }
        remove {
            set net [[$inst findITerm X] getNet]
            if {![string match sg13cmos5l_buf_* $master] || [llength [$net getITerms]] != 1} {
                error "Unexpected remaining load at $name"
            }
            clear_clock $net
            clear_clock [[$inst findITerm A] getNet]
            odb::dbInst_destroy $inst
            odb::dbNet_destroy $net
        }
        size {
            if {$master ne "sg13cmos5l_buf_$arg1" || $arg1 <= $arg2} {error "Unexpected size $name"}
            foreach p {A X} {clear_clock [[$inst findITerm $p] getNet]}
            $inst swapMaster [[ord::get_db] findMaster sg13cmos5l_buf_$arg2]
            if {[[$inst getMaster] getName] ne "sg13cmos5l_buf_$arg2"} {error "Size edit failed"}
        }
        default {error "Unknown edit $op"}
    }
}
close $f
global_route -end_incremental -allow_congestion
check_placement -verbose
write_views
