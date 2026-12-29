# SPDX-License-Identifier: Apache-2.0
# The balance pass can also trim the two private SRAM clock stages.
source $::env(SCRIPTS_DIR)/openroad/common/io.tcl
read_current_odb
set block [ord::get_db_block]
proc records {name} {
    set f [open [file join $::env(STEP_DIR) $name] r]
    set result [read $f]
    close $f
    return $result
}
proc clear_signal {net} {
    if {[$net getSigType] ne "SIGNAL" || [llength [$net getBTerms]] || [$net getWireType] eq "FIXED"} {
        error "Protected signal [$net getName]"
    }
    if {[$net getWire] ne "NULL"} {odb::dbWire_destroy [$net getWire]}
}
global_route -start_incremental
set prefix [dict get {Project.RecoverHold fifo Project.FastHold fast
                      Project.MarginHold margin Project.BalanceHold balance} $::env(STEP_ID)]
if {$prefix eq "balance"} {
    source [file join [file dirname [info script]] balance_hold.tcl]
} else {
    if {$prefix eq "margin"} {set offsets [records offsets.txt]}
    foreach {name old new} [records drivers.txt] {
        set inst [$block findInst $name]
        if {[[$inst getMaster] getName] ne "sg13cmos5l_$old"} {error "Unexpected driver $name"}
        foreach pin {A X} {clear_signal [[$inst findITerm $pin] getNet]}
        $inst swapMaster [[ord::get_db] findMaster sg13cmos5l_$new]
        if {[[$inst getMaster] getName] ne "sg13cmos5l_$new"} {error "Failed to resize $name"}
        if {$prefix eq "margin"} {
            lassign [$inst getLocation] x y
            # Keep A on the original track, clear of the fixed symbol
            # clock at x=490080 on Metal2. The x2 master reverses A and X.
            if {$name eq "fanout1419"} {
                if {[$inst getOrient] ne "R0"} {error "Unexpected row orientation for $name"}
                $inst setOrient MY
            }
            $inst setLocation [expr {$x + [dict get $offsets $name]}] $y
        }
        puts "Changed $name from $old to $new"
    }
}
foreach {dest port x y orient} [records captures.txt] {
    set pin [[$block findInst $dest] findITerm $port]
    set net [$pin getNet]
    if {[llength [$net getITerms]] != 2} {
        if {$prefix ne "margin" || [$net getFirstOutput] eq "NULL" || $port ni {D A}} {
            error "Expected private data net at $dest"
        }
        # The planner has checked the bank fanout. Keep every other
        # receiver on its original net and split just this one load.
        if {[[$pin getMTerm] getIoType] ne "INPUT"} {error "Not an input at $dest"}
    }
    clear_signal $net
    insert_buffer -buffer_cell sg13cmos5l_buf_1 -load_pins [get_pins $dest/$port] \
        -buffer_name ${prefix}buf_eco_ -net_name ${prefix}_data_ \
        -location [list [ord::dbu_to_microns $x] [ord::dbu_to_microns $y]]
    set cell [[[$pin getNet] getFirstOutput] getInst]
    if {![string match ${prefix}buf_eco_* [$cell getName]]} {error "Failed to buffer $dest/$port"}
    if {[llength [[$pin getNet] getITerms]] != 2} {error "Shared repair at $dest/$port"}
    $cell setOrient [expr {$orient eq "N" ? "R0" : "MX"}]
    $cell setLocation $x $y
    $cell setPlacementStatus PLACED
    puts "Added [$cell getName] on $dest/$port"
}
global_route -end_incremental -allow_congestion
# The incremental detailed router can move nearby clock routes even
# when the edited nets only carry data. Preserve the critical branches.
source [file join [file dirname [info script]] lock_route.tcl]
foreach {name patches} [records locked.txt] {
    set net [$block findNet $name]
    if {$net eq "NULL"} {error "Missing clock $name"}
    lock_route $net $patches
}
check_placement -verbose
write_views
