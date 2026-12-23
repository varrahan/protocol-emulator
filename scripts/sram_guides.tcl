# SPDX-License-Identifier: Apache-2.0
# Follow the physical nets of each SRAM bus through repeaters, inverters
# and hold cells. Stop at logic, registers, other macros or external pins.
proc sram_bus_nets {block} {
    set nets {}
    foreach inst {lane0.sram_lo lane0.sram_hi lane1.sram_lo lane1.sram_hi} {
        foreach pin [[$block findInst $inst] getITerms] {
            if {![regexp {^A_(DIN|DOUT|BM|ADDR)\[} [[$pin getMTerm] getName] -> bus]} {continue}
            set forward [expr {$bus eq "DOUT"}]
            set stack [list [$pin getNet]]
            while {[llength $stack]} {
                set net [lindex $stack end]
                set stack [lrange $stack 0 end-1]
                if {$net eq "NULL" || [dict exists $nets [$net getName]]} {continue}
                dict set nets [$net getName] [list $net $bus]
                foreach term [$net getITerms] {
                    if {([[$term getMTerm] getIoType] eq "OUTPUT") == $forward} {continue}
                    set cell [$term getInst]
                    if {![regexp {^sg13cmos5l_(buf_|inv_|dlygate)} [[$cell getMaster] getName]]} {continue}
                    foreach other [$cell getITerms] {
                        set master [$other getMTerm]
                        if {[$master getSigType] ne "SIGNAL"} {continue}
                        if {([$master getIoType] eq "OUTPUT") == $forward} {
                            lappend stack [$other getNet]
                        }
                    }
                }
            }
        }
    }
    return $nets
}

# Move the middle of long, unbranched vertical guides to Metal4. Preserve
# the Metal2 pin access and the Metal3 horizontal escape at both ends.
# Detailed routing may depart from these hints for pin access or DRC.
proc guide_sram_stems {block} {
    set grid [$block getGCellGrid]
    lassign [$grid getGridX] x0 x1
    lassign [$grid getGridY] y0 y1
    set dx [expr {$x1 - $x0}]
    set dy [expr {$y1 - $y0}]
    set tech [[ord::get_db] getTech]
    foreach i {2 3 4} {set metal($i) [$tech findLayer Metal$i]}
    set nets [sram_bus_nets $block]
    set stats {}
    set length 0
    foreach name [lsort [dict keys $nets]] {
        lassign [dict get $nets $name] net bus
        if {[llength [$net getBTerms]] || [$net getSigType] ne "SIGNAL"} {continue}
        set via23 {}
        set junctions {}
        set stems {}
        foreach g [$net getGuides] {
            set layer [[$g getLayer] getName]
            set up [[$g getViaLayer] getName]
            # Leave antenna jumps and nets already using Metal4 alone.
            if {[$g isJumper] || $layer eq "Metal4" || $up eq "Metal4"} {
                set stems {}
                break
            }
            set box [$g getBox]
            if {$layer eq "Metal1" || $up eq "Metal3"} {
                lappend junctions [list [$box xMin] [$box yMin]]
            }
            if {$layer ne "Metal2"} {continue}
            if {$up eq "Metal3"} {
                lappend via23 [list [$box xMin] [$box yMin]]
            } elseif {$up eq "Metal2" && [$box dx] == $dx && [$box dy] >= 9*$dy} {
                lappend stems $g
            }
        }
        foreach g $stems {
            set box [$g getBox]
            set x [$box xMin]
            set lo [$box yMin]
            set hi [expr {[$box yMax] - $dy}]
            set branched 0
            foreach via $junctions {
                lassign $via j k
                if {$j == $x && $k > $lo && $k < $hi} {set branched 1}
            }
            if {$branched} {continue}
            odb::dbGuide_create $net $metal(4) $metal(4) $box 0
            foreach y [list $lo $hi] {
                set end [odb::new_Rect $x $y [expr {$x+$dx}] [expr {$y+$dy}]]
                if {[list $x $y] ni $via23} {
                    set new [odb::dbGuide_create $net $metal(2) $metal(3) $end 0]
                    if {[$g isConnectedToTerm]} {$new setIsConnectedToTerm 1}
                }
                odb::dbGuide_create $net $metal(3) $metal(4) $end 0
                odb::delete_Rect $end
            }
            odb::dbGuide_destroy $g
            incr length [expr {$hi - $lo}]
            dict incr stats $bus
        }
    }
    puts "SRAM bus nets [dict size $nets], promoted $stats, length [ord::dbu_to_microns $length] um"
}
guide_sram_stems [ord::get_db_block]

