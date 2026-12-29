# SPDX-License-Identifier: Apache-2.0
# Only one high tie and one inactive reset are allowed on each input net.
proc reset_pair {block reg name signal} {
    set ff [$block findInst $reg]
    set tie [$block findInst $name]
    set net [$block findNet $signal]
    if {$ff eq "NULL" || $tie eq "NULL" || $net eq "NULL" ||
        [[$ff getMaster] getName] ni {sg13cmos5l_dfrbpq_1 sg13cmos5l_dfrbpq_2} ||
        [[$tie getMaster] getName] ne "sg13cmos5l_tiehi" ||
        [[[$ff findITerm RESET_B] getNet] getId] != [$net getId] ||
        [[[$tie findITerm L_HI] getNet] getId] != [$net getId] ||
        [llength [$net getITerms]] != 2 || [llength [$net getBTerms]] ||
        [$net getSigType] ne "SIGNAL" || [$net getWireType] eq "FIXED"} {
        error "Expected private reset tie at $reg"
    }
    if {[$net getWire] ne "NULL"} {odb::dbWire_destroy [$net getWire]}
    return $net
}

proc share_resets {block} {
    set f [open [file join $::env(STEP_DIR) tie_groups.txt] r]
    set removed 0
    while {[gets $f group] >= 0} {
        if {[llength $group] ni {6 9 12}} {error "Invalid tie group: $group"}
        set target [reset_pair $block {*}[lrange $group 0 2]]
        foreach {reg name signal} [lrange $group 3 end] {
            set old [reset_pair $block $reg $name $signal]
            set pin [[$block findInst $reg] findITerm RESET_B]
            $pin disconnect
            $pin connect $target
            odb::dbInst_destroy [$block findInst $name]
            odb::dbNet_destroy $old
            incr removed
        }
    }
    close $f
    puts "Removed $removed private register high ties"
}
