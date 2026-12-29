# SPDX-License-Identifier: Apache-2.0
# Keep unrelated placements and routes fixed during the data repairs.
source $::env(SCRIPTS_DIR)/openroad/common/io.tcl
read_current_odb
set block [ord::get_db_block]
set primary [$block findNet $::env(CLOCK_PORT)]
if {[$primary getWire] eq "NULL"} {error "Expected a detailed primary clock route"}
source [file join [file dirname [info script]] lock_route.tcl]
set fd [open [file join $::env(STEP_DIR) clock_patches.txt] r]
lock_route $primary [read $fd]
close $fd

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
# The first pass can leave spacing conflicts at the closely packed CTS
# taps near the wait register. Reroute just the affected internal taps
# using the foundry default spacing. Keep the fixed input and every
# unmarked clock on their original routing rules. Re-extract after CTS.
if {[$block findNet waiting] ne "NULL"} {
    set markers [glob -nocomplain -directory [file dirname $::env(STEP_DIR)] *-openroad-detailedrouting/*.drc]
    if {[llength $markers] == 1} {
        set f [open [lindex $markers 0] r]
        set issues [regexp -all -inline {net:[^[:space:]]+} [read $f]]
        close $f
        foreach name {clknet_0_clk clknet_1_0__leaf_clk clknet_leaf_3_core_clk
                      delaynet_116_clk delaynet_117_clk delaynet_118_clk} {
            if {"net:$name" ni $issues} {continue}
            set net [$block findNet $name]
            if {[$net getSigType] ne "CLOCK" || [llength [$net getBTerms]] ||
                [$net getWireType] eq "FIXED" || [$net getNonDefaultRule] eq "NULL"} {
                error "Unexpected internal clock at $name"
            }
            if {[$net getWire] ne "NULL"} {odb::dbWire_destroy [$net getWire]}
            $net setNonDefaultRule NULL
            puts "Rerouting congested internal branch $name with default spacing"
        }
    }
}
foreach name $names {prune_hold $block $name}
puts "Removed [llength $names] data hold cells"

# Change only selected x1 data cells on the first extracted route.
# Free both incident routes since the pin coordinates can change.
proc size_setup_paths {block} {
    set f [open [file join $::env(STEP_DIR) setup.txt] r]
    set plan [read $f]
    close $f
    set resized {}
    foreach {name kind strength} $plan {
        set inst [$block findInst $name]
        if {$kind ni {buf inv nor2 nor2b nor3 nor4 nand2 nand2b and2 and3 and4 or2 or3 or4 mux2 a21o a21oi} ||
            $strength ni {2 4} || $inst eq "NULL" ||
            [[$inst getMaster] getName] ne "sg13cmos5l_${kind}_1"} {
            error "Unexpected setup driver $name"
        }
        foreach pin [$inst getITerms] {
            if {[[$pin getMTerm] getSigType] in {POWER GROUND}} {continue}
            set net [$pin getNet]
            if {[$net getSigType] ne "SIGNAL" || [llength [$net getBTerms]] ||
                [$net getWireType] eq "FIXED"} {error "Protected net at $name/[[$pin getMTerm] getName]"}
            if {[$net getWire] ne "NULL"} {odb::dbWire_destroy [$net getWire]}
        }
        set target "sg13cmos5l_${kind}_$strength"
        set master [[ord::get_db] findMaster $target]
        if {$master eq "NULL"} {error "Missing $target"}
        $inst swapMaster $master
        if {[[$inst getMaster] getName] ne $target} {error "Failed to resize $name"}
        puts "Sized setup driver $name to $target"
        lappend resized $name
    }
    set f [open [file join $::env(STEP_DIR) launch.txt] r]
    foreach {name drive} [read $f] {
        set cell [$block findInst $name]
        if {$drive ni {1 2} || $name in $resized ||
            [[$cell getMaster] getName] ne "sg13cmos5l_buf_$drive"} {
            error "Unexpected SNI data buffer $name"
        }
        foreach term {A X} {
            set net [[$cell findITerm $term] getNet]
            if {[$net getSigType] ne "SIGNAL" || [llength [$net getBTerms]] ||
                [$net getWireType] eq "FIXED"} {error "Protected SNI data at $name"}
            if {[$net getWire] ne "NULL"} {odb::dbWire_destroy [$net getWire]}
        }
        set stronger [[ord::get_db] findMaster sg13cmos5l_buf_[expr {2*$drive}]]
        $cell swapMaster $stronger
        lappend resized $name
    }
    close $f
    return $resized
}
# Use the first extracted route to find long gated clock branches and
# overloaded read outputs. Never add a driver on the primary clock.
proc repair_sram_drivers {block} {
    set reports [glob -directory $::env(STEP_DIR) single-nom_*.rpt]
    if {[llength $reports] != 3} {error "Missing SRAM electrical checks"}
    set ports {}
    foreach report $reports {
        set f [open $report r]
        set ended 0
        while {[gets $f line] >= 0} {
            if {$line eq "SRAM_ELECTRICAL_END"} {set ended 1; break}
            if {[regexp {^(lane[01]\.sram_(lo|hi)/A_(CLK|DOUT\[[0-9]+\]))\s+.*\(VIOLATED\)} $line -> pin]} {
                lappend ports $pin
            }
        }
        close $f
        if {!$ended} {error "Incomplete SRAM electrical report"}
    }
    set ports [lsort -unique $ports]
    foreach pin $ports {
        lassign [split $pin /] name term
        set ram [$block findInst $name]
        set iterm [$ram findITerm $term]
        set net [$iterm getNet]
        set driver [$net getFirstOutput]
        set clock [expr {$term eq "A_CLK"}]
        if {$clock && ([[$driver getInst] getName] ne "${name}_gate" ||
                       [$net getSigType] ne "CLOCK")} {error "Unexpected SRAM clock driver on $pin"}
        if {!$clock && [$driver getId] != [$iterm getId]} {error "Unexpected SRAM read driver on $pin"}
        lassign [$driver getAvgXY] valid x y
        if {!$valid} {error "Missing SRAM driver coordinates for $pin"}
        if {$clock} {
            # Split the route near the ICG to reduce the load on its ×1 output.
            lassign [$iterm getAvgXY] valid u v
            if {!$valid} {error "Missing SRAM clock pin coordinates"}
            set x [expr {round((5*$x+$u)/6.0)}]
            set y [expr {round((5*$y+$v)/6.0)}]
            set prefix clkbuf_sram_
        } else {
            set y [sram_access_y $ram 25000]
            set prefix readbuf_eco_
        }
        set signal [get_nets -of_objects [get_pins $pin]]
        if {[llength $signal] != 1} {error "Missing SRAM connection at $pin"}
        if {[$net getWire] ne "NULL"} {odb::dbWire_destroy [$net getWire]}
        puts "Isolating extracted SRAM load $pin"
        insert_buffer -buffer_cell sg13cmos5l_buf_2 -net $signal \
            -buffer_name $prefix -net_name sram_branch_ \
            -location [list [ord::dbu_to_microns $x] [ord::dbu_to_microns $y]]
        if {$clock} {
            if {[[$driver getNet] getId] == [[$iterm getNet] getId]} {error "Missing clock buffer at $pin"}
            [$driver getNet] setSigType CLOCK
            [$iterm getNet] setSigType CLOCK
        }
    }
    return [llength $ports]
}

# Split the long enable wires near the source. The read-enable branch
# needs slew headroom, and the execution enable has a weak NAND driver.
proc split_branch {net pins fraction} {
    set driver [$net getFirstOutput]
    if {$driver eq "NULL" || [$net getSigType] ne "SIGNAL" ||
        [llength [$net getBTerms]] || [$net getWireType] eq "FIXED"} {
        error "Protected signal [$net getName]"
    }
    lassign [$driver getAvgXY] valid x y
    if {!$valid} {error "Unplaced signal source"}
    lassign [[lindex $pins 0] getAvgXY] valid u v
    if {!$valid} {error "Unplaced signal load"}
    set names {}
    foreach pin $pins {
        lappend names "[[$pin getInst] getName]/[[$pin getMTerm] getName]"
    }
    set loads [get_pins $names]
    if {[llength $loads] != [llength $pins]} {error "Missing signal load $names"}
    if {[$net getWire] ne "NULL"} {odb::dbWire_destroy [$net getWire]}
    set x [expr {round($x + ($u-$x)*$fraction)}]
    set y [expr {round($y + ($v-$y)*$fraction)}]
    insert_buffer -buffer_cell sg13cmos5l_buf_2 -load_pins $loads \
        -buffer_name branchbuf_eco_ -net_name split_signal_ \
        -location [list [ord::dbu_to_microns $x] [ord::dbu_to_microns $y]]
    puts "Isolated signal loads $names"
}

proc split_signals {block} {
    set count 0
    foreach {name port fraction} {lane0.sram_hi A_REN 0.35 lane1.exec_gate GATE 0.10} {
        set pin [[$block findInst $name] findITerm $port]
        set net [$pin getNet]
        # In the R6 placement the shared read enable also feeds a NAND
        # input. Split only the selected load, keeping its peer upstream.
        set terms [$net getITerms]
        if {[llength $terms] != 2} {
            if {$port ne "A_REN" || [llength $terms] != 3} {error "Unexpected fanout at $name/$port"}
            foreach peer $terms {
                if {[$peer getId] == [$pin getId] || [[$peer getMTerm] getIoType] eq "OUTPUT"} {continue}
                set master [[[$peer getInst] getMaster] getName]
                if {[[$peer getMTerm] getIoType] ne "INPUT" ||
                    (![string match sg13cmos5l_buf_* $master] && $master ne "sg13cmos5l_nand3_1")} {
                    error "Unexpected shared read enable at $name/$port"
                }
            }
        }
        split_branch $net [list $pin] $fraction
        incr count
    }
    # A diode can take a fully loaded eight-sink branch over the limit.
    # Keep it and its local receivers together on the new branch.
    foreach inst [$block getInsts] {
        if {[[$inst getMaster] getName] ne "sg13cmos5l_antennanp"} {continue}
        set diode [$inst findITerm A]
        set net [$diode getNet]
        if {[llength [$net getITerms]] <= 9} {continue}
        lassign [$diode getAvgXY] valid x y
        if {!$valid} {error "Unplaced antenna diode"}
        set loads [list $diode]
        foreach pin [$net getITerms] {
            if {[$pin getId] == [$diode getId] || [[$pin getMTerm] getIoType] ne "INPUT"} {continue}
            lassign [$pin getAvgXY] valid u v
            if {$valid && abs($x-$u)+abs($y-$v) <= 25000} {lappend loads $pin}
        }
        if {[llength $loads] < 2 || [llength $loads] > 8} {error "Recheck diode fanout"}
        split_branch $net $loads 0.55
        incr count
    }
    return $count
}

# Protect short SRAM and register inputs exposed by extraction, including paths
# without a delay cell. Allow for additional skew on the resized clock
# branches. Protect inputs close to the limit in either delay model.
proc protect_inputs {block} {
    set dir $::env(STEP_DIR)
    set reports [glob -directory $dir confirm-*.rpt guard-*.rpt]
    if {[llength $reports] != 6} {error "Expected three original and three trimmed hold reports"}
    foreach report $reports {
        set trimmed [string match guard-* [file tail $report]]
        set f [open $report r]
        while {[gets $f line] >= 0} {
            if {![regexp {^(D_MARGIN|RAM_MARGIN) (\S+) (\S+) (\S+)$} $line -> type pin hold setup]} {continue}
            if {![info exists checks($pin)]} {
                set checks($pin) 0
                set min_hold($pin) Inf
                set min_setup($pin) Inf
                set trim_hold($pin) Inf
                set trim_setup($pin) Inf
                set previews($pin) 0
            }
            if {$trimmed} {
                incr previews($pin)
                set trim_hold($pin) [expr {min($trim_hold($pin), $hold)}]
                set trim_setup($pin) [expr {min($trim_setup($pin), $setup)}]
            }
            incr checks($pin)
            set min_hold($pin) [expr {min($min_hold($pin), $hold)}]
            set min_setup($pin) [expr {min($min_setup($pin), $setup)}]
        }
        close $f
    }
    if {[llength [array names checks lane*.sram_*/A_*]] != 296} {
        error "Missing split SRAM timing reports"
    }
    set count 0
    set pads [open [file join $dir padding.csv] w]
    # A Revision 5 checkpoint can predate the route-specific preview.
    set fifo_file [file join $dir fifo.txt]
    if {[file exists $fifo_file] || [$block findNet waiting] ne "NULL"} {
        set f [open $fifo_file r]
        while {[gets $f line] >= 0} {
            set fifo([lindex $line 0]) [lrange $line 1 end]
        }
        close $f
    }
    puts $pads "pin,master,min_hold_ns,trim_hold_ns,trim_setup_ns"
    foreach pin [lsort [array names checks]] {
        lassign [split $pin /] name term
        set reg [$block findInst $name]
        if {$reg eq "NULL"} {error "Missing input $pin"}
        set master [[$reg getMaster] getName]
        set memory [string match RM_IHPSG13_1P_256x32_* $master]
        if {!$memory && ![string match sg13cmos5l_dfrbpq_* $master]} {continue}
        if {$checks($pin) != 6 || $previews($pin) != 3} {error "Incomplete corner coverage on $pin"}
        # Keep the long delay for near-zero margins in either clock model.
        # For the extra hold reserve, use the smaller cell only when the
        # final clock preview still needs it. Budget its slow-corner cost.
        if {[info exists fifo($pin)]} {
            set delay [lindex $fifo($pin) 0]
            set required 2.65
        } elseif {$min_hold($pin) < 0.090} {
            set delay sg13cmos5l_dlygate4sd3_1
            set required 2.65
        } elseif {$trim_hold($pin) < ($memory ? 0.210 : 0.170)} {
            set delay sg13cmos5l_dlygate4sd1_1
            set required 2.25
        } else {
            continue
        }
        if {$trim_setup($pin) < $required} {error "Insufficient projected setup for $delay at $pin"}
        # A capture can be setup-limited until the read drivers have
        # actually been sized. Leave short, non-FIFO data repairs on
        # those pins to the extracted three-corner MarginHold pass.
        if {!$memory && ![info exists fifo($pin)] && $min_setup($pin) < 1.0 &&
            $trim_hold($pin) >= 0.090 && [$block findNet waiting] ne "NULL"} {
            puts "Defer $pin until setup recovery is routed and extracted"
            continue
        }
        set input [$reg findITerm $term]
        set net [$input getNet]
        if {$min_setup($pin) < 1.0 || [llength [$net getITerms]] < 2 ||
            [llength [$net getBTerms]] || [$net getSigType] ne "SIGNAL"} {
            error "Recheck timing or fanout before padding $pin"
        }
        if {[$net getWire] ne "NULL"} {odb::dbWire_destroy [$net getWire]}
        set signal [get_nets -of_objects [get_pins $pin]]
        if {[llength $signal] != 1} {error "Missing input net for $pin"}
        if {$memory} {
            # Keep the repair outside the pin edge of either bank row.
            lassign [$input getAvgXY] valid x y
            if {!$valid} {error "Unplaced SRAM pin $pin"}
            set y [sram_access_y $reg 12000]
        } else {
            lassign [$reg getLocation] x y
        }
        puts "Padding $pin with $delay, projected hold $trim_hold($pin) ns, setup $trim_setup($pin) ns"
        # Split only this load, even on a shared data net. The shortest
        # synchronizer crossings need extra stages after clock trimming.
        set stages 1
        foreach threshold {-0.075 -0.260 -0.460} {
            if {$trim_hold($pin) < $threshold} {incr stages}
        }
        set chain [lrepeat $stages $delay]
        if {[info exists fifo($pin)]} {
            set chain $fifo($pin)
            set stages [llength $chain]
            set delay $chain
        }
        puts $pads "$pin,$delay,$min_hold($pin),$trim_hold($pin),$trim_setup($pin)"
        if {$stages > 1 && $trim_setup($pin) < 2.65 + ($stages-1)*0.75} {
            error "Insufficient setup for $stages delays at $pin"
        }
        foreach delay $chain {
            insert_buffer -buffer_cell $delay -load_pins [get_pins $pin] \
                -buffer_name hold_guard_ -net_name guarded_data_ \
                -location [list [ord::dbu_to_microns $x] [ord::dbu_to_microns $y]]
            incr count
        }
    }

    close $pads
    set f [open [file join $dir added.txt] w]
    set drivers [repair_sram_drivers $block]
    incr drivers [split_signals $block]
    set resized [size_setup_paths $block]
    if {$count || $drivers || [llength $resized]} {
        # Only new or resized cells may move. Existing routes terminate at
        # the original pin locations, even on unrelated data paths.
        set fixed {}
        set added 0
        set isolated 0
        foreach inst [$block getInsts] {
            if {[string match hold_guard_* [$inst getName]]} {
                puts $f [$inst getName]
                incr added
            } elseif {[regexp {^(clkbuf_sram_|readbuf_eco_|branchbuf_eco_)} [$inst getName]]} {
                incr isolated
            } elseif {[$inst getPlacementStatus] eq "PLACED" && [$inst getName] ni $resized} {
                lappend fixed $inst
                $inst setPlacementStatus FIRM
            }
        }
        if {$isolated != $drivers} {error "Missing SRAM drivers"}
        if {$added != $count} {error "Missing local timing repair cells"}
        detailed_placement -incremental
        foreach inst $fixed {$inst setPlacementStatus PLACED}
    }
    close $f
}
proc sram_access_y {cell gap} {
    switch -- [$cell getOrient] {
        MX {return [expr {[[$cell getBBox] yMax] + $gap}]}
        R0 {return [expr {[[$cell getBBox] yMin] - $gap}]}
        default {error "Unexpected SRAM orientation for [$cell getName]"}
    }
}
protect_inputs $block
source [file join [file dirname [info script]] tie_groups.tcl]
share_resets $block
global_route -end_incremental -allow_congestion
check_placement -verbose
write_views
