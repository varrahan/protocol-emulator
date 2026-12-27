# SPDX-License-Identifier: Apache-2.0
# Only the clock nets incident to the selected single-load stages may change.
set db [ord::get_db]
foreach idx [records cuts.txt] {
    set inst [$block findInst delaybuf_${idx}_clk]
    set src [[$inst findITerm A] getNet]
    set dst [[$inst findITerm X] getNet]
    if {[[$inst getMaster] getName] ne "sg13cmos5l_buf_2" ||
        [llength [$dst getITerms]] != 2 || [llength [$src getITerms]] != 3} {
        error "Unexpected branch at delaybuf_${idx}_clk"
    }
    foreach net [list $src $dst] {
        if {[$net getSigType] ne "CLOCK" || [llength [$net getBTerms]]} {
            error "Expected internal clock"
        }
        $net setWireType ROUTED
        if {[$net getWire] ne "NULL"} {odb::dbWire_destroy [$net getWire]}
    }
    foreach it [$dst getITerms] {
        if {[[$it getInst] getId] == [$inst getId]} {continue}
        $it disconnect
        $it connect $src
    }
    odb::dbInst_destroy $inst
    odb::dbNet_destroy $dst
    puts "Bypassed delaybuf_${idx}_clk"
}
foreach {name old new x y orient} [records drivers.txt] {
    set inst [$block findInst $name]
    if {[[$inst getMaster] getName] ne "sg13cmos5l_$old"} {error "Unexpected driver $name"}
    foreach term [$inst getITerms] {
        set net [$term getNet]
        if {$net ne "NULL" && [$net getSigType] eq "SIGNAL"} {clear_signal $net}
    }
    $inst swapMaster [$db findMaster sg13cmos5l_$new]
    if {[[$inst getMaster] getName] ne "sg13cmos5l_$new"} {error "Failed to resize $name"}
    $inst setOrient [expr {$orient eq "N" ? "R0" : "MX"}]
    $inst setLocation $x $y
    puts "Changed $name from $old to $new"
}
