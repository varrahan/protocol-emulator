# SPDX-License-Identifier: Apache-2.0
# Antenna repair adds diode inputs after fanout repair. Keep the diodes
# and split an overloaded data net at its remote loads. Include the new
# buffer input when dividing the load budget between the two branches.
proc split_diode_loads {block {routed 0}} {
    set candidates {}
    foreach inst [$block getInsts] {
        if {[[$inst getMaster] getName] ne "sg13cmos5l_antennanp"} {continue}
        set net [[$inst findITerm A] getNet]
        if {[$net getSigType] ne "SIGNAL" || [llength [$net getBTerms]]} {continue}
        if {[llength [$net getITerms]] > 9} {dict set candidates [$net getName] $net}
    }
    if {![dict size $candidates]} {return}
    # With existing routes, only new buffers may move. All other routes
    # still terminate at their original pin locations.
    set fixed {}
    if {$routed} {
        foreach inst [$block getInsts] {
            if {[$inst getPlacementStatus] eq "PLACED"} {
                lappend fixed $inst
                $inst setPlacementStatus FIRM
            }
        }
    }
    foreach name [lsort [dict keys $candidates]] {
        set net [dict get $candidates $name]
        set driver [$net getFirstOutput]
        lassign [$driver getAvgXY] valid x y
        if {!$valid} {error "Missing driver location on $name"}
        set loads {}
        foreach term [$net getITerms] {
            if {[$term getId] == [$driver getId]} {continue}
            lassign [$term getAvgXY] valid u v
            if {!$valid} {error "Missing load location on $name"}
            set pin "[[$term getInst] getName]/[[$term getMTerm] getName]"
            lappend loads [list [expr {abs($x-$u)+abs($y-$v)}] $u $v $pin]
        }
        set count [llength $loads]
        set n [expr {($count+1)/2}]
        if {$routed} {
            # The remote group on this route is six pins, including diodes.
            set n [expr {max($count-7, $count/2)}]
            if {[$net getWireType] eq "FIXED"} {error "Protected data net $name"}
            if {[$net getWire] ne "NULL"} {odb::dbWire_destroy [$net getWire]}
        }
        if {$n > 8 || $count-$n+1 > 8} {error "Cannot split $name with one buffer"}
        set far [lrange [lsort -integer -decreasing -index 0 $loads] 0 [expr {$n-1}]]
        set pins [get_pins [lmap entry $far {lindex $entry 3}]]
        if {[llength $pins] != $n} {error "Missing loads on $name"}
        lassign [lindex $far end] dist u v
        puts "Splitting $name with $count loads after antenna repair"
        insert_buffer -buffer_cell sg13cmos5l_buf_2 -load_pins $pins \
            -buffer_name fanout_antenna -net_name split_antenna \
            -location [list [ord::dbu_to_microns $u] [ord::dbu_to_microns $v]]
    }
    if {$routed} {
        detailed_placement -incremental
        foreach inst $fixed {$inst setPlacementStatus PLACED}
    }
}
