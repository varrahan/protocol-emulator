# SPDX-License-Identifier: Apache-2.0
# Keep all placement and existing routes except the data nets being joined.
source $::env(SCRIPTS_DIR)/openroad/common/io.tcl
read_current_odb
set block [ord::get_db_block]
set primary [$block findNet $::env(CLOCK_PORT)]
if {[$primary getWire] eq "NULL"} {error "Expected a detailed primary clock route"}
# Setting the dbNet flag alone leaves ROUTED path records in the wire.
# Replay OpenROAD's detailed paths with FIXED records, including the
# per-layer non-default rules, pin extensions, vias and minimum-area patches.
proc lock_route {net file} {
    set wire [$net getWire]
    set fd [open $file r]
    set rects [read $fd]
    close $fd
    set d [odb::new_dbWireDecoder]
    set e [odb::new_dbWireEncoder]
    $d begin $wire
    $e begin $wire
    while {[set op [$d next]] != $::odb::dbWireDecoder_END_DECODE} {
        if {$op == $::odb::dbWireDecoder_PATH} {
            set layer [$d getLayer]
            if {[$d peek] == $::odb::dbWireDecoder_RULE} {
                $d next
                $e newPath $layer FIXED [$d getRule]
            } else {
                $e newPath $layer FIXED
            }
        } elseif {$op == $::odb::dbWireDecoder_POINT} {
            $e addPoint {*}[$d getPoint]
        } elseif {$op == $::odb::dbWireDecoder_POINT_EXT} {
            $e addPoint {*}[$d getPoint_ext]
        } elseif {$op == $::odb::dbWireDecoder_TECH_VIA} {
            $e addTechVia [$d getTechVia]
        } elseif {$op == $::odb::dbWireDecoder_RECT} {
            $e addRect {*}[lrange $rects 0 3]
            set rects [lrange $rects 4 end]
        } else {
            error "Unexpected clock wire record $op"
        }
    }
    if {[llength $rects]} {error "Unmatched primary clock patches"}
    $e end
    odb::delete_dbWireEncoder $e
    odb::delete_dbWireDecoder $d
    $net setWireType FIXED
}
lock_route $primary [file join $::env(STEP_DIR) clock_patches.txt]

proc prune_hold {block name} {
    set cell [$block findInst $name]
    if {$cell eq "NULL" || [[$cell getMaster] getName] ne "sg13cmos5l_dlygate4sd3_1"} {
        error "Unexpected hold cell $name"
    }
    set src [[$cell findITerm A] getNet]
    set dst [[$cell findITerm X] getNet]
    if {[llength [$dst getITerms]] != 2 || [llength [$src getITerms]] > 7} {
        error "Unexpected fanout at $name"
    }
    foreach net [list $src $dst] {
        if {[llength [$net getBTerms]] || [$net getSigType] ne "SIGNAL"} {
            error "Refusing to change [$net getName] at $name"
        }
        set wire [$net getWire]
        if {$wire ne "NULL"} {odb::dbWire_destroy $wire}
    }
    foreach it [$dst getITerms] {
        if {[[$it getInst] getId] == [$cell getId]} {continue}
        $it disconnect
        $it connect $src
    }
    odb::dbInst_destroy $cell
    odb::dbNet_destroy $dst
}
set f [open [file join $::env(STEP_DIR) selected.txt] r]
set names [read $f]
close $f
global_route -start_incremental
foreach name $names {prune_hold $block $name}
puts "Removed [llength $names] data hold cells"
# Protect short register inputs exposed by extraction, including paths
# without a delay cell. Allow for additional skew on the resized clock
# branches. Protect inputs close to the limit in either delay model.
proc protect_inputs {block} {
    set dir $::env(STEP_DIR)
    set reports [glob -directory $dir confirm-*.rpt trim-*.rpt]
    if {[llength $reports] != 6} {error "Expected three original and three trimmed hold reports"}
    foreach report $reports {
        set f [open $report r]
        while {[gets $f line] >= 0} {
            if {![regexp {^D_MARGIN (\S+)/D (\S+) (\S+)$} $line -> name hold setup]} {continue}
            if {![info exists checks($name)]} {
                set checks($name) 0
                set min_hold($name) Inf
                set min_setup($name) Inf
            }
            incr checks($name)
            set min_hold($name) [expr {min($min_hold($name), $hold)}]
            set min_setup($name) [expr {min($min_setup($name), $setup)}]
        }
        close $f
    }
    if {![array size checks]} {error "Missing extracted register input margins"}
    set count 0
    foreach name [lsort [array names checks]] {
        if {$min_hold($name) >= 0.075} {continue}
        set reg [$block findInst $name]
        if {$reg eq "NULL" || ![string match sg13cmos5l_dfrbpq_* [[$reg getMaster] getName]]} {continue}
        set net [[$reg findITerm D] getNet]
        if {$checks($name) != 6 || $min_setup($name) < 1.0 ||
            [llength [$net getITerms]] != 2 || [llength [$net getBTerms]] ||
            [$net getSigType] ne "SIGNAL"} {
            error "Recheck timing or fanout before padding $name/D"
        }
        if {[$net getWire] ne "NULL"} {odb::dbWire_destroy [$net getWire]}
        set input [get_nets -of_objects [get_pins "$name/D"]]
        lassign [$reg getLocation] x y
        puts "Padding $name/D, projected hold $min_hold($name) ns, setup $min_setup($name) ns"
        insert_buffer -buffer_cell sg13cmos5l_dlygate4sd3_1 -net $input \
            -buffer_name hold_guard_ -net_name guarded_data_ \
            -location [list [ord::dbu_to_microns $x] [ord::dbu_to_microns $y]]
        incr count
    }

    # In the four-bank placement a minimum NAND3 drives A_REN and
    # nearby logic across a 200 um span. Isolate that load while the
    # incremental router is active. Buffered A_REN branches stay intact.
    set repeaters 0
    foreach lane {lane0 lane1} {
        set pin [[$block findInst $lane.sram] findITerm A_REN]
        set net [$pin getNet]
        foreach term [$net getITerms] {
            if {[[$term getMTerm] getIoType] ne "OUTPUT"} {continue}
            set driver [$term getInst]
            if {[[$driver getMaster] getName] ne "sg13cmos5l_nand3_1"} {continue}
            lassign [$term getAvgXY] valid x y
            lassign [$pin getAvgXY] placed u v
            if {!$valid || !$placed} {error "Unplaced read enable on $lane"}
            if {[$net getWire] ne "NULL"} {odb::dbWire_destroy [$net getWire]}
            set signal [get_nets -of_objects [get_pins "$lane.sram/A_REN"]]
            set tx [ord::dbu_to_microns [expr {(3*$x+$u)/4}]]
            set ty [ord::dbu_to_microns [expr {(3*$y+$v)/4}]]
            puts "Buffering $lane.sram/A_REN driven by [$driver getName]"
            insert_buffer -buffer_cell sg13cmos5l_buf_4 -net $signal \
                -buffer_name read_enable_buf_ -net_name read_enable_net_ -location [list $tx $ty]
            incr repeaters
            break
        }
    }
    set f [open [file join $dir added.txt] w]
    if {$count || $repeaters} {
        # Only the new delays may move. Existing routes terminate at
        # the original pin locations, even on unrelated data paths.
        set fixed {}
        set added 0
        foreach inst [$block getInsts] {
            if {[string match hold_guard_* [$inst getName]]} {
                puts $f [$inst getName]
                incr added
            } elseif {[string match read_enable_buf_* [$inst getName]]} {
                incr repeaters -1
            } elseif {[$inst getPlacementStatus] eq "PLACED"} {
                lappend fixed $inst
                $inst setPlacementStatus FIRM
            }
        }
        if {$added != $count || $repeaters} {error "Missing local timing repair cells"}
        detailed_placement -incremental
        foreach inst $fixed {$inst setPlacementStatus PLACED}
    }
    close $f
}
protect_inputs $block
global_route -end_incremental -allow_congestion
check_placement -verbose
write_views
