# SPDX-License-Identifier: Apache-2.0
# Reroute the selected clock nets, including the packet launch taps.
source $::env(SCRIPTS_DIR)/openroad/common/io.tcl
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
foreach {name prev target} [filelist connect.txt] {
    set cell [$block findInst $name]
    if {[[$cell getMaster] getName] ni {sg13cmos5l_dfrbpq_1 sg13cmos5l_lgcp_1}} {
        error "Unexpected clock sink $name"
    }
    set term [$cell findITerm CLK]
    set src [$term getNet]
    set dst [[[$block findInst $target] findITerm X] getNet]
    if {[$src getId] != [[[[$block findInst $prev] findITerm X] getNet] getId]} {
        error "Unexpected clock parent for $name"
    }
    clearwire $src;clearwire $dst
    $term disconnect
    $term connect $dst
    puts "Moved $name/CLK from $prev to $target"
}
proc bypass {cell leaf} {
    set name [$cell getName]
    set src [[$cell findITerm A] getNet]
    set dst [[$cell findITerm X] getNet]
    if {$leaf} {
        # Four sinks per leaf. Before removing the second sibling,
        # its parent already drives four flops and one remaining leaf.
        if {[[$cell getMaster] getName] ne "sg13cmos5l_buf_1" ||
            [llength [$dst getITerms]] != 5 || [llength [$src getITerms]] > 6} {
            error "Unexpected clock leaf $name"
        }
    } elseif {[llength [$dst getITerms]] != 2 || [llength [$src getITerms]] != 2} {
        error "Not a 1:1 stage $name"
    }
    clearwire $src;clearwire $dst
    foreach it [$dst getITerms] {
        if {[[$it getInst] getId] == [$cell getId]} {continue}
        if {$leaf && [[$it getMTerm] getName] ne "CLK"} {error "Non-clock leaf load at $name"}
        $it disconnect
        $it connect $src
    }
    odb::dbInst_destroy $cell
    odb::dbNet_destroy $dst
    puts "Cut clock $name"
}
foreach name [filelist bypass.txt] {bypass [buf $block $name] 0}
foreach name [filelist leaves.txt] {bypass [$block findInst $name] 1}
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
    if {[string match *.packet_gate $root]} {
        set gate [$block findInst $root]
        if {[[$gate getMaster] getName] ne "sg13cmos5l_lgcp_1"} {error "Missing packet gate $root"}
        set target [[$gate findITerm GCLK] getNet]
    } else {
        set target [[[buf $block $root] findITerm X] getNet]
    }
    if {[[$input getNet] getId] == [$target getId]} {continue}
    clearwire [$input getNet]
    clearwire $target
    $input disconnect
    $input connect $target
    puts "Connected SNI launch inverter $name to $root"
}
# Legalize only the stronger repeaters. All other instances retain their
# coordinates, including both endpoints of the protected primary route.
set sized {}
foreach {name type old new} [filelist drive.txt] {
    set cell [$block findInst $name]
    if {$cell eq "NULL" || [[$cell getMaster] getName] ne "sg13cmos5l_buf_$old" ||
        [$cell getPlacementStatus] ne "PLACED" || $type ni {SIGNAL CLOCK} ||
        $new ni {2 4 8} || $new <= $old} {error "Unexpected drive edit at $name"}
    foreach port {A X} {
        set net [[$cell findITerm $port] getNet]
        if {[$net getSigType] ne $type || [llength [$net getBTerms]] ||
            [$net getWireType] eq "FIXED"} {error "Protected route at $name/$port"}
        if {[$net getWire] ne "NULL"} {odb::dbWire_destroy [$net getWire]}
    }
    $cell swapMaster [[ord::get_db] findMaster sg13cmos5l_buf_$new]
    if {[[$cell getMaster] getName] ne "sg13cmos5l_buf_$new"} {error "Failed drive edit $name"}
    lappend sized $name
}
if {[llength $sized]} {
    set fixed {}
    foreach cell [$block getInsts] {
        if {[$cell getPlacementStatus] eq "PLACED" && [$cell getName] ni $sized} {
            $cell setPlacementStatus FIRM
            lappend fixed $cell
        }
    }
    detailed_placement -incremental
    foreach cell $fixed {$cell setPlacementStatus PLACED}
}
global_route -end_incremental -allow_congestion
check_placement -verbose
write_views
