# SPDX-License-Identifier: Apache-2.0
# Reroute changed clock nets and any data net overloaded by new diodes.
source $::env(SCRIPTS_DIR)/openroad/common/io.tcl
source [file join [file dirname [info script]] diode_loads.tcl]
source [file join [file dirname [info script]] sni_mux.tcl]
read_current_odb
set block [ord::get_db_block]
set x1 [[ord::get_db] findMaster sg13cmos5l_buf_1]
if {$x1 eq "NULL"} {error "Missing IHP x1 buffer"}

proc filelist {name} {
    set f [open [file join $::env(STEP_DIR) $name] r]
    set s [read $f];close $f
    return $s
}
proc clearwire {net} {
    if {[$net getSigType] ne "CLOCK" || [llength [$net getBTerms]] || [$net getWireType] eq "FIXED"} {error "Protected net [$net getName]"}
    if {[$net getWire] ne "NULL"} {odb::dbWire_destroy [$net getWire]}
}
proc buf {block name} {
    set cell [$block findInst $name]
    if {$cell eq "NULL" || [[$cell getMaster] getName] ne "sg13cmos5l_buf_2"} {error "Expected x2 at $name"}
    return $cell
}
global_route -start_incremental
foreach name [filelist bypass.txt] {
    set cell [buf $block $name]
    set src [[$cell findITerm A] getNet]
    set dst [[$cell findITerm X] getNet]
    if {[llength [$dst getITerms]] != 2 || [llength [$src getITerms]] != 2} {error "Not a 1:1 stage $name"}
    clearwire $src;clearwire $dst
    foreach it [$dst getITerms] {
        if {[[$it getInst] getId] == [$cell getId]} {continue}
        $it disconnect
        $it connect $src
    }
    odb::dbInst_destroy $cell
    odb::dbNet_destroy $dst
    puts "Cut clock $name"
}
foreach name [filelist resize.txt] {
    set cell [buf $block $name]
    set src [[$cell findITerm A] getNet]
    set dst [[$cell findITerm X] getNet]
    clearwire $src;clearwire $dst
    $cell swapMaster $x1
    if {[[$cell getMaster] getName] ne "sg13cmos5l_buf_1"} {error "Not swapped $name"}
    puts "Downsized clock $name"
}
foreach {name root} [filelist launch_taps.txt] {
    set inv [$block findInst $name]
    if {![string match sg13cmos5l_inv_* [[$inv getMaster] getName]]} {
        error "Expected launch clock inverter $name"
    }
    set input [$inv findITerm A]
    set target [[[buf $block $root] findITerm X] getNet]
    clearwire [$input getNet]
    clearwire $target
    $input disconnect
    $input connect $target
    puts "Connected SNI launch inverter $name to $root"
}
map_sni_oe $block
source [file join [file dirname [info script]] sni_launch.tcl]
sni_launch::run $block
split_diode_loads $block 1
global_route -end_incremental -allow_congestion
check_placement -verbose
write_views
